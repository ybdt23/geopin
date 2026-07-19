# 지오핀 · 배포 가이드

한 번 배포하면 **파이썬 실행 없이** 어느 기기(폰·노트북)에서든 링크로 접속해서 씁니다.
API 키는 서버에만 있어서 접속자에게 노출되지 않습니다.

## 파일
```
geopin_deploy/
├─ main.py
├─ index.html
├─ requirements.txt
├─ render.yaml
└─ README.md
```

---

## 1단계 · GitHub에 올리기

1. [github.com](https://github.com) 로그인 → 우측 상단 **+** → **New repository**
2. 이름은 `geopin`, **Private** 선택 → Create
3. 만들어진 페이지에서 **uploading an existing file** 클릭
4. 위 5개 파일을 **드래그해서 업로드** → Commit changes

> Git 명령어 몰라도 됩니다. 웹에서 드래그 업로드로 충분해요.

---

## 2단계 · Render에 배포

1. [render.com](https://render.com) 접속 → **GitHub 계정으로 가입**
2. 대시보드에서 **New +** → **Web Service**
3. 방금 만든 `geopin` 저장소 선택 (권한 요청하면 승인)
4. 설정 확인 (대부분 자동으로 채워짐):
   - **Language**: Python
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Instance Type**: Free
5. **Environment Variables** 에 아래 추가:

   | Key | Value | 필수 |
   |---|---|---|
   | `ANTHROPIC_API_KEY` | `sk-ant-...` | 필수 |
   | `APP_PASSWORD` | 둘이 쓸 비밀번호 (예: `yongbeom2026`) | 권장 |
   | `KAKAO_REST_KEY` | 카카오 REST API 키 | 선택 |

6. **Create Web Service** 클릭 → 3~5분 기다리면 배포 완료
7. 상단에 나오는 주소(`https://geopin-xxxx.onrender.com`)가 완성된 앱 링크

---

## 3단계 · 사용

- 링크를 열면 **비밀번호 화면**이 먼저 뜹니다. 한 번 입력하면 그 기기에 저장돼 다음부터 바로 들어와요.
- 친구에게는 **링크 + 비밀번호**만 알려주면 끝. 친구는 API 키가 필요 없어요.
- 폰에서도 잘 열립니다. 크롬 메뉴 → "홈 화면에 추가" 하면 앱처럼 쓸 수 있어요.

---

## 알아둘 점

- **무료 플랜은 잠들어요.** 15분간 접속이 없으면 서버가 대기 상태가 되고,
  다음 접속 때 깨어나느라 **30초~1분 정도 느립니다.** 그 뒤로는 정상 속도예요.
  (항상 빠르게 하려면 유료 플랜으로 올리면 됩니다.)
- **비용**: 추출 1회당 토큰이 적어서 Haiku 기준 매우 저렴합니다. 둘이 쓰는 정도면
  월 몇백 원 수준. 걱정되면 [console.anthropic.com](https://console.anthropic.com) →
  Limits 에서 월 사용 한도를 걸어두세요.
- **핀 목록은 기기별 저장**입니다. 내 폰과 친구 노트북의 핀은 따로 관리돼요.
  공유하려면 CSV/GeoJSON 내보내기로 주고받으면 됩니다.
  (공용 저장이 필요하면 DB 연결이 필요한데, 그때 다시 도와드릴게요.)
- 키를 바꾸려면 Render → 서비스 → **Environment** 에서 수정 후 재배포하면 됩니다.
