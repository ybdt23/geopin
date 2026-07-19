"""
지오핀 - 배포용 백엔드 (FastAPI + Gemini + 공유 핀 저장소)

특징
  - Gemini 모델 자동 탐색: 후보를 순서대로 시도하고, 모두 실패하면
    사용 가능한 모델 목록을 조회해서 자동으로 고릅니다. (모델 단종에 강함)
  - 핀 공유: 같은 비밀번호로 접속한 사람들이 같은 핀 목록을 봅니다.

환경변수
  GEMINI_API_KEY   (필수)  https://aistudio.google.com 에서 무료 발급
  APP_PASSWORD     (권장)  접속 비밀번호
  KAKAO_REST_KEY   (선택)  정밀 좌표용
  DATABASE_URL     (권장)  Postgres 주소. 없으면 파일 저장(재배포 시 초기화됨)
  GEOPIN_MODEL     (선택)  특정 모델 강제 지정
"""
import os
import io
import json
import time
import uuid
import threading
import traceback
from typing import Optional, List

import requests
from fastapi import FastAPI, Header
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
KAKAO_REST_KEY_ENV = os.environ.get("KAKAO_REST_KEY", "").strip()
APP_PASSWORD = os.environ.get("APP_PASSWORD", "").strip()
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
FORCED_MODEL = os.environ.get("GEOPIN_MODEL", "").strip()

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"

# 시도할 모델 후보 (앞에서부터). 단종되면 자동으로 다음 것으로 넘어갑니다.
MODEL_CANDIDATES = [
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite-preview",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
]

HERE = os.path.dirname(os.path.abspath(__file__))
app = FastAPI(title="GeoPin")

_model_lock = threading.Lock()
_active_model: Optional[str] = FORCED_MODEL or None


# ============================================================================
# 저장소 (Postgres 우선, 없으면 파일)
# ============================================================================
FILE_PATH = os.path.join(HERE, "pins_store.json")
_store_lock = threading.Lock()


def _pg():
    import psycopg
    return psycopg.connect(DATABASE_URL)


def init_store():
    if not DATABASE_URL:
        return
    try:
        with _pg() as conn, conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS geopin_pins (
                    id   TEXT PRIMARY KEY,
                    n    INTEGER,
                    data TEXT,
                    created_at DOUBLE PRECISION
                )
            """)
            conn.commit()
    except Exception:
        traceback.print_exc()


def load_pins() -> List[dict]:
    if DATABASE_URL:
        try:
            with _pg() as conn, conn.cursor() as cur:
                cur.execute("SELECT data FROM geopin_pins ORDER BY n ASC")
                return [json.loads(r[0]) for r in cur.fetchall()]
        except Exception:
            traceback.print_exc()
            return []
    with _store_lock:
        if not os.path.exists(FILE_PATH):
            return []
        try:
            with io.open(FILE_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []


def _save_file(pins: List[dict]):
    with _store_lock:
        with io.open(FILE_PATH, "w", encoding="utf-8") as f:
            json.dump(pins, f, ensure_ascii=False)


def add_pins(new_pins: List[dict]) -> List[dict]:
    """번호(n)를 서버가 매기고 저장한 뒤, 저장된 핀들을 반환."""
    existing = load_pins()
    next_n = max([p.get("n", 0) for p in existing], default=0) + 1
    saved = []
    for p in new_pins:
        p = dict(p)
        p["id"] = "p" + uuid.uuid4().hex[:12]
        p["n"] = next_n
        p["createdAt"] = time.time()
        next_n += 1
        saved.append(p)

    if DATABASE_URL:
        try:
            with _pg() as conn, conn.cursor() as cur:
                for p in saved:
                    cur.execute(
                        "INSERT INTO geopin_pins (id, n, data, created_at) VALUES (%s,%s,%s,%s)",
                        (p["id"], p["n"], json.dumps(p, ensure_ascii=False), p["createdAt"]),
                    )
                conn.commit()
        except Exception:
            traceback.print_exc()
    else:
        _save_file(existing + saved)
    return saved


def update_pin(pin: dict):
    if DATABASE_URL:
        try:
            with _pg() as conn, conn.cursor() as cur:
                cur.execute(
                    "UPDATE geopin_pins SET data=%s WHERE id=%s",
                    (json.dumps(pin, ensure_ascii=False), pin["id"]),
                )
                conn.commit()
        except Exception:
            traceback.print_exc()
    else:
        pins = load_pins()
        for i, p in enumerate(pins):
            if p.get("id") == pin.get("id"):
                pins[i] = pin
        _save_file(pins)


def delete_pin(pin_id: str):
    if DATABASE_URL:
        try:
            with _pg() as conn, conn.cursor() as cur:
                cur.execute("DELETE FROM geopin_pins WHERE id=%s", (pin_id,))
                conn.commit()
        except Exception:
            traceback.print_exc()
    else:
        _save_file([p for p in load_pins() if p.get("id") != pin_id])


def clear_pins():
    if DATABASE_URL:
        try:
            with _pg() as conn, conn.cursor() as cur:
                cur.execute("DELETE FROM geopin_pins")
                conn.commit()
        except Exception:
            traceback.print_exc()
    else:
        _save_file([])


# ============================================================================
# 요청 모델 / 인증
# ============================================================================
class ExtractIn(BaseModel):
    caption: str
    link: Optional[str] = ""


class DeleteIn(BaseModel):
    id: str


class GeocodeIn(BaseModel):
    ids: Optional[List[str]] = None


def check_pw(pw: Optional[str]) -> bool:
    if not APP_PASSWORD:
        return True
    return (pw or "").strip() == APP_PASSWORD


CATS = {"카페", "음식점", "명소", "자연", "숙소", "기타"}


def norm_cat(x: Optional[str]) -> str:
    import re
    x = (x or "").strip()
    if x in CATS:
        return x
    if re.search(r"카페|커피|디저트|베이커리|브런치", x): return "카페"
    if re.search(r"음식|식당|맛집|레스토랑|바|포차|술집", x): return "음식점"
    if re.search(r"자연|바다|해변|산|공원|계곡|호수|섬", x): return "자연"
    if re.search(r"숙소|호텔|펜션|게스트|리조트|모텔", x): return "숙소"
    if re.search(r"명소|관광|문화|미술|박물|전시|랜드마크|거리|역", x): return "명소"
    return "기타"


# ============================================================================
# Gemini
# ============================================================================
PROMPT_HEAD = (
    "너는 한국어 인스타그램 캡션에서 실제 '장소'를 뽑아내는 추출기다.\n"
    "실제 물리적 위치(가게·카페·식당·랜드마크·동네·지역·역·자연 등)만 골라라. "
    "사람·감정·해시태그성 단어는 제외.\n"
    "각 장소에 대해: 대한민국 내 대략적 위도/경도, 분류, 한 줄 설명(20자 내외, 캡션 맥락 반영)을 채워라.\n"
    "분류(category)는 반드시 다음 중 하나: 카페, 음식점, 명소, 자연, 숙소, 기타\n"
    "장소가 없으면 빈 배열을 출력.\n\n캡션:\n\"\"\"\n"
)

RESPONSE_SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "name": {"type": "STRING"},
            "area": {"type": "STRING"},
            "category": {"type": "STRING"},
            "desc": {"type": "STRING"},
            "lat": {"type": "NUMBER"},
            "lng": {"type": "NUMBER"},
            "confidence": {"type": "STRING"},
        },
        "required": ["name", "lat", "lng", "category"],
    },
}


def discover_models() -> List[str]:
    """API가 실제로 제공하는 모델 중 generateContent 가능한 flash 계열을 찾음."""
    try:
        r = requests.get(
            API_ROOT + "/models",
            headers={"x-goog-api-key": GEMINI_API_KEY},
            timeout=15,
        )
        if r.status_code != 200:
            return []
        names = []
        for m in r.json().get("models", []):
            if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                continue
            name = (m.get("name") or "").replace("models/", "")
            if not name:
                continue
            names.append(name)
        # flash 계열 우선, 최신(숫자 큰) 우선
        flash = sorted([n for n in names if "flash" in n], reverse=True)
        return flash or names
    except Exception:
        return []


def _post_generate(model: str, caption: str):
    body = {
        "contents": [{"parts": [{"text": PROMPT_HEAD + caption + "\n\"\"\""}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    return requests.post(
        f"{API_ROOT}/models/{model}:generateContent",
        headers={"Content-Type": "application/json", "x-goog-api-key": GEMINI_API_KEY},
        json=body,
        timeout=40,
    )


def _parse(resp) -> List[dict]:
    data = resp.json()
    try:
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts).strip()
    except (KeyError, IndexError):
        return []
    text = text.replace("```json", "").replace("```", "").strip()
    s, e = text.find("["), text.rfind("]")
    if s < 0 or e < 0:
        return []
    return json.loads(text[s:e + 1])


def call_gemini(caption: str):
    """활성 모델로 호출. 404(단종)면 다음 후보 → 그래도 안 되면 목록 조회."""
    global _active_model
    last_err = ""

    with _model_lock:
        current = _active_model

    tried = []
    order = ([current] if current else []) + [m for m in MODEL_CANDIDATES if m != current]

    for model in order:
        tried.append(model)
        r = _post_generate(model, caption)
        if r.status_code == 200:
            with _model_lock:
                _active_model = model
            return _parse(r)
        last_err = f"{model} → {r.status_code}: {r.text[:200]}"
        # 404(모델 없음)만 다음 후보로 넘어감. 429/400 등은 즉시 보고.
        if r.status_code != 404:
            raise RuntimeError(last_err)

    # 후보가 전부 404 → 실제 제공 목록에서 찾기
    for model in discover_models():
        if model in tried:
            continue
        r = _post_generate(model, caption)
        if r.status_code == 200:
            with _model_lock:
                _active_model = model
            return _parse(r)
        last_err = f"{model} → {r.status_code}: {r.text[:200]}"

    raise RuntimeError("사용 가능한 모델을 찾지 못했어요. " + last_err)


# ============================================================================
# 카카오
# ============================================================================
def kakao_geocode(name: str, area: str):
    if not KAKAO_REST_KEY_ENV:
        return None
    q = (name + " " + (area or "")).strip()
    try:
        r = requests.get(
            "https://dapi.kakao.com/v2/local/search/keyword.json",
            params={"query": q, "size": 1},
            headers={"Authorization": "KakaoAK " + KAKAO_REST_KEY_ENV},
            timeout=6,
        )
        if r.status_code != 200:
            return None
        docs = r.json().get("documents") or []
        if not docs:
            return None
        d = docs[0]
        return {
            "lat": float(d["y"]),
            "lng": float(d["x"]),
            "placeUrl": d.get("place_url", ""),
            "area": d.get("road_address_name") or d.get("address_name") or area,
        }
    except Exception:
        return None


# ============================================================================
# 엔드포인트
# ============================================================================
@app.on_event("startup")
def _startup():
    init_store()


@app.get("/api/status")
def status(x_app_password: Optional[str] = Header(default=None)):
    return {
        "ok": True,
        "needsPassword": bool(APP_PASSWORD),
        "authed": check_pw(x_app_password),
        "hasKey": bool(GEMINI_API_KEY),
        "kakao": bool(KAKAO_REST_KEY_ENV),
        "shared": True,
        "durable": bool(DATABASE_URL),
        "model": _active_model or "auto",
    }


@app.get("/api/pins")
def get_pins(x_app_password: Optional[str] = Header(default=None)):
    if not check_pw(x_app_password):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return {"pins": load_pins()}


@app.post("/api/extract")
def extract(inp: ExtractIn, x_app_password: Optional[str] = Header(default=None)):
    if not check_pw(x_app_password):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    if not GEMINI_API_KEY:
        return JSONResponse({"error": "GEMINI_API_KEY_missing"}, status_code=500)

    try:
        arr = call_gemini(inp.caption)
    except Exception as ex:
        traceback.print_exc()
        return JSONResponse({"error": "extract_failed", "detail": str(ex)}, status_code=502)

    prepared = []
    for o in arr:
        if not isinstance(o, dict):
            continue
        try:
            lat, lng = float(o["lat"]), float(o["lng"])
        except (KeyError, TypeError, ValueError):
            continue
        name = (o.get("name") or "").strip()
        if not name:
            continue
        p = {
            "name": name,
            "area": o.get("area", ""),
            "category": norm_cat(o.get("category")),
            "desc": o.get("desc", ""),
            "lat": lat, "lng": lng,
            "confidence": o.get("confidence", "medium"),
            "precise": False, "placeUrl": "",
            "link": inp.link or "",
        }
        g = kakao_geocode(p["name"], p["area"])
        if g:
            p.update(lat=g["lat"], lng=g["lng"], placeUrl=g["placeUrl"], precise=True)
            if g["area"]:
                p["area"] = g["area"]
        prepared.append(p)

    saved = add_pins(prepared) if prepared else []
    return {"places": saved}


@app.post("/api/geocode")
def geocode(inp: GeocodeIn, x_app_password: Optional[str] = Header(default=None)):
    if not check_pw(x_app_password):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    pins = load_pins()
    done = 0
    for p in pins:
        if p.get("precise"):
            continue
        if inp.ids and p.get("id") not in inp.ids:
            continue
        g = kakao_geocode(p.get("name", ""), p.get("area", ""))
        if g:
            p.update(lat=g["lat"], lng=g["lng"], placeUrl=g["placeUrl"], precise=True)
            if g["area"]:
                p["area"] = g["area"]
            update_pin(p)
            done += 1
    return {"updated": done, "pins": load_pins()}


@app.post("/api/pins/delete")
def pin_delete(inp: DeleteIn, x_app_password: Optional[str] = Header(default=None)):
    if not check_pw(x_app_password):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    delete_pin(inp.id)
    return {"ok": True}


@app.post("/api/pins/clear")
def pin_clear(x_app_password: Optional[str] = Header(default=None)):
    if not check_pw(x_app_password):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    clear_pins()
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(os.path.join(HERE, "index.html"))
