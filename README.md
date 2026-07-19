# 지오핀 · 배포 가이드 (Gemini 무료 + 핀 공유)

## 이번 버전의 변화
1. **모델 자동 탐색** — Gemini 모델이 단종돼도 자동으로 다음 모델을 찾아 씁니다.
2. **핀 공유** — 같은 비밀번호로 접속한 두 사람이 **같은 핀 목록**을 봅니다. 20초마다 자동 동기화.

---

## 1단계 · Gemini API 키 (무료, 카드 불필요)

1. [aistudio.google.com](https://aistudio.google.com) → 구글 로그인
2. **Get API key** → **Create API key** → 키 복사

---

## 2단계 · 무료 Postgres 만들기 (핀 영구 저장용, 권장)

DB 없이도 공유는 되지만, **재배포하면 핀이 사라져요.** 5분이면 되니 붙이는 걸 권해요.

1. [neon.com](https://neon.com) → 구글 계정으로 가입 (무료, 카드 불필요)
2. 프로젝트 생성 (이름 아무거나, 리전은 Singapore 등 가까운 곳)
3. 대시보드의 **Connection string** 복사
   - `postgresql://user:pass@ep-xxxx.aws.neon.tech/neondb?sslmode=require` 형태
4. 이 값을 3단계에서 `DATABASE_URL` 로 넣습니다.

---

## 3단계 · GitHub 업로드 → Render 배포

기존 저장소가 있다면 `main.py`, `index.html`, `requirements.txt` 를 **덮어쓰기** 업로드.

Render → 서비스 → **Environment** 에서 환경변수 설정:

| Key | Value | 필수 |
|---|---|---|
| `GEMINI_API_KEY` | 1단계 키 | 필수 |
| `APP_PASSWORD` | 둘이 쓸 비밀번호 | 권장 |
| `DATABASE_URL` | 2단계 Neon 주소 | 권장 |
| `KAKAO_REST_KEY` | 카카오 REST 키 | 선택 |

> 이전에 넣은 `ANTHROPIC_API_KEY` 는 삭제해도 됩니다.

마지막으로 **Manual Deploy → Deploy latest commit**.

---

## 사용법

- 링크 + 비밀번호를 친구에게 전달하면 끝.
- **한 사람이 핀을 꽂으면 상대 화면에도 20초 안에 나타나요.** 급하면 **새로고침** 버튼.
- 탭을 다른 곳 보다 돌아오면 즉시 동기화돼요.
- **전체 삭제는 두 사람 모두의 핀이 사라지니** 주의하세요.

---

## 문제가 생기면

- **`404 no longer available`** — 모델 단종. 이 버전은 자동으로 다음 모델을 찾지만,
  계속 실패하면 Render 환경변수에 `GEOPIN_MODEL` 로 특정 모델명을 직접 지정하세요.
- **`429`** — 무료 하루 한도 초과. 다음날 초기화돼요.
- **핀이 사라졌다** — `DATABASE_URL` 미설정 상태에서 재배포한 경우예요. 2단계를 진행하세요.
- **무료 플랜은 잠들어요** — 15분 미접속 후 첫 접속이 30초~1분 느립니다.
