"""
지오핀 - 배포용 백엔드 (FastAPI + Gemini)

Google Gemini API의 무료 티어를 사용합니다. 카드 등록 없이 사용 가능.
(gemini-2.5-flash 기준 하루 250회, flash-lite는 1000회)

필요한 환경변수
  GEMINI_API_KEY   (필수)  https://aistudio.google.com 에서 발급 (무료)
  APP_PASSWORD     (권장)  접속 비밀번호. 설정하면 이 값을 아는 사람만 사용 가능
  KAKAO_REST_KEY   (선택)  정밀 좌표용
  GEOPIN_MODEL     (선택)  기본 gemini-2.5-flash
                           할당량을 더 원하면 gemini-2.5-flash-lite
"""
import os
import json
import traceback
from typing import Optional, List

import requests
from fastapi import FastAPI, Header
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
KAKAO_REST_KEY_ENV = os.environ.get("KAKAO_REST_KEY", "").strip()
APP_PASSWORD = os.environ.get("APP_PASSWORD", "").strip()
MODEL = os.environ.get("GEOPIN_MODEL", "gemini-2.5-flash")

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)

HERE = os.path.dirname(os.path.abspath(__file__))
app = FastAPI(title="GeoPin")


# ---- 요청 모델 ----------------------------------------------------------------
class ExtractIn(BaseModel):
    caption: str


class GeoItem(BaseModel):
    name: str
    area: Optional[str] = ""


class GeocodeIn(BaseModel):
    items: List[GeoItem]


# ---- 인증 ---------------------------------------------------------------------
def check_pw(pw: Optional[str]) -> bool:
    """APP_PASSWORD가 비어 있으면 누구나 사용 가능."""
    if not APP_PASSWORD:
        return True
    return (pw or "").strip() == APP_PASSWORD


# ---- 분류 정규화 --------------------------------------------------------------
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


# ---- Gemini 위치 추출 ---------------------------------------------------------
PROMPT_HEAD = (
    "너는 한국어 인스타그램 캡션에서 실제 '장소'를 뽑아내는 추출기다.\n"
    "실제 물리적 위치(가게·카페·식당·랜드마크·동네·지역·역·자연 등)만 골라라. "
    "사람·감정·해시태그성 단어는 제외.\n"
    "각 장소에 대해: 대한민국 내 대략적 위도/경도, 분류, 한 줄 설명(20자 내외, 캡션 맥락 반영)을 채워라.\n"
    "분류(category)는 반드시 다음 중 하나: 카페, 음식점, 명소, 자연, 숙소, 기타\n"
    "장소가 없으면 빈 배열을 출력.\n\n캡션:\n\"\"\"\n"
)

# 응답을 반드시 JSON 배열로 받기 위한 스키마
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


def call_gemini(caption: str):
    url = GEMINI_URL.format(model=MODEL)
    body = {
        "contents": [
            {"parts": [{"text": PROMPT_HEAD + caption + "\n\"\"\""}]}
        ],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    r = requests.post(
        url,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": GEMINI_API_KEY,
        },
        json=body,
        timeout=30,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Gemini {r.status_code}: {r.text[:300]}")

    data = r.json()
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


# ---- 카카오 정밀 좌표 (서버 호출 → CORS 없음) ----------------------------------
def kakao_geocode(name: str, area: str):
    key = KAKAO_REST_KEY_ENV
    if not key:
        return None
    q = (name + " " + (area or "")).strip()
    try:
        r = requests.get(
            "https://dapi.kakao.com/v2/local/search/keyword.json",
            params={"query": q, "size": 1},
            headers={"Authorization": "KakaoAK " + key},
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


# ---- 엔드포인트 ---------------------------------------------------------------
@app.get("/api/status")
def status(x_app_password: Optional[str] = Header(default=None)):
    return {
        "ok": True,
        "needsPassword": bool(APP_PASSWORD),
        "authed": check_pw(x_app_password),
        "hasKey": bool(GEMINI_API_KEY),
        "kakao": bool(KAKAO_REST_KEY_ENV),
    }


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

    out = []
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
        }
        g = kakao_geocode(p["name"], p["area"])
        if g:
            p.update(lat=g["lat"], lng=g["lng"], placeUrl=g["placeUrl"], precise=True)
            if g["area"]:
                p["area"] = g["area"]
        out.append(p)
    return {"places": out}


@app.post("/api/geocode")
def geocode(inp: GeocodeIn, x_app_password: Optional[str] = Header(default=None)):
    if not check_pw(x_app_password):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    results = []
    for it in inp.items:
        g = kakao_geocode(it.name, it.area or "")
        results.append({**g, "precise": True} if g else {"precise": False})
    return {"results": results}


@app.get("/")
def index():
    return FileResponse(os.path.join(HERE, "index.html"))
