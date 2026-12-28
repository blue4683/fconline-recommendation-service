# H. Docker 시연 결과

브랜치 `feat/demo-compose`. 설계: 개선 설계도 §10 H. 결정: IMP-9.

## 실행

저장소 루트에서 한 명령이다. `.env`, MongoDB, Ollama는 필요 없다.

```sh
docker compose -f docker-compose.demo.yml up --build
```

1. `http://localhost:5173`을 연다. 포트는 CORS 허용 origin이므로 바꾸지 않는다.
2. 연결 방식에서 **실제 연결**을 고른다.
3. 끝낼 때는 `Ctrl+C` 뒤 `docker compose -f docker-compose.demo.yml down`.

## 구성

- `agent`(127.0.0.1:8001): 기존 `Dockerfile` 이미지에서 `python -m scripts.demo_agent`를 실행한다. 규칙 선택기와 합성 자료만 쓴다.
- `web`(127.0.0.1:5173): `frontend/Dockerfile`에서 Node 22.23.3·npm 10.9.9로 정적 빌드하고 nginx가 제공한다. API 주소는 빌드 때 `http://127.0.0.1:8001`로 넣는다.
- `docker-compose.yml`은 `MONGO_*`를 요구하므로 고치지 않고 별도 파일로 분리했다. Compose 프로젝트 이름은 `frs-demo`다.
- `scripts/demo_agent.py`는 합성 모드에서만 시작 시각을 관측 시각으로 넣는다. 기존에 적힌 합성 관측 시각은 시작 시각으로 바뀌고, 선택기는 `rule`로 고정한다. 환경이나 `.env`에 `AGENT_DATA_MODE=observed` 또는 `AGENT_MATERIAL_SOURCE=mongodb`가 있으면 종료 코드 2로 거부한다.
- Docker 없이도 `python -m scripts.demo_agent`로 같은 서버(127.0.0.1:8001)를 띄울 수 있다.

## 확인 사례

방식은 기존 OVR이다.

| 사례 | 문장 | 결과 |
|---|---|---|
| 정상 | `리버풀, 4-2-3-1, 5강, 예산 1조` | `optimal`, 11명, 541억 BP, 급여 205, OVR 합 1033 |
| 조건 누락 | `리버풀, 4-2-3-1, 5강` | `needs_clarification`, 예산 `missing_condition` |
| 해 없음 | `리버풀, 4-2-3-1, 5강, 예산 100억` | `infeasible` |

## 검증

- 커밋한 브랜치를 새로 clone한 폴더(`.env` 없음)에서 Docker 29.9.2로 빌드·실행했다. 두 컨테이너가 떴고 포트는 127.0.0.1에만 열렸다. 확인을 위해 `-d --wait`를 붙였다.
- HTTP: `/health` ready(`agent-health.v3`, synthetic, model null), 세 사례의 SSE 최종 결과, `Origin: http://localhost:5173`의 CORS 헤더, 웹 200을 확인했다.
- 화면: 데스크톱 앱의 내장 브라우저에서 실제 연결로 세 사례를 확인했다. 콘솔 오류는 없었다.
- 컨테이너에 `AGENT_DATA_MODE=observed`를 넣으면 거부(종료 코드 2)됨을 확인했다.
- `python -m pytest` 2340 passed(Windows), `ruff check`, `ruff format --check` 통과.
- 확인 뒤 만든 컨테이너·네트워크·이미지를 지웠다.

## 제한

- 합성 가격의 유효 기간은 24시간이다. 지나면 다시 시작한다.
- 합성 자료에는 양발 정보가 없어 다요소 방식은 꺼져 있다.
- 첫 빌드는 기본 이미지와 패키지를 내려받으므로 인터넷이 필요하다.
- 5173 또는 8001을 다른 프로그램이 쓰고 있으면 시작하지 못한다.
- 웹 CI·Python CI에서 Docker 빌드는 검사하지 않는다.
- 다른 운영체제에서는 실행하지 않았다. README와 설계도 §5·§11 반영은 R의 범위다.
