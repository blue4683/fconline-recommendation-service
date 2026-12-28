# FC온라인 스쿼드 추천 서비스 (FRS 2.0)

## 소개

"리버풀, 4-2-3-1, 8강, 예산 1조"처럼 조건을 말로 적으면, 조건에 맞는 FC온라인 스쿼드 11명을 만드는 개인 포트폴리오 프로젝트입니다.

- **선수 선택은 코드가 합니다.** 기본 방식은 CP-SAT으로 OVR 합이 가장 큰 조합을 찾고, 별도 검증기가 인원·인물 중복·클럽·예산·급여를 다시 확인합니다. 급여 상한은 315 고정입니다. 추천 탐색 제한은 90초입니다.
- **모델 없이 동작합니다.** 정형 조건문은 규칙으로 읽습니다. 로컬 LLM(Ollama)은 규칙이 읽지 못한 자유 문장에서 조건을 그대로 인용하게 하는 선택 기능이며 기본은 꺼져 있습니다.
- **모르면 되묻습니다.** 조건이 빠지거나, 해석하지 못한 글자가 남으면 추천하지 않습니다.
- **시연 자료는 가상 데이터입니다.** 가상 선수와 가상 가격이며 실제 게임 추천이 아닙니다.

지원 범위: 리버풀·첼시·바이에른 뮌헨(`뮌헨`, `바이에른`), 4-2-3-1·4-1-2-3·4-2-2-2(하이픈 생략 가능), 5~11강(`8강`, `8강 이상`, `8강부터 10강`).

## 화면

저장소에는 화면 캡처를 넣지 않았습니다. 웹 화면(Vue 3)은 다음 순서로 씁니다.

1. 연결 방식에서 **실제 연결**을 고릅니다. "모의 응답"은 서버 없이 보는 가상 예시이며 원문을 해석하지 않습니다.
2. 서버 상태(시연에서는 "모델 없이 동작")와 추천 방식을 확인합니다. 시연에서는 기존 OVR만 쓸 수 있습니다.
3. 조건 문장을 보냅니다.
4. 해석한 조건, 배치도, 선수 표(자리·강화·가격·급여·OVR)와 합계가 나옵니다. 조건이 빠지거나 해가 없으면 표 대신 사유가 나옵니다.

## 구조

```mermaid
flowchart LR
    U[웹<br/>localhost:5173] -->|HTTP / SSE| A[Agent API<br/>:8001]
    A --> R[규칙 선택기<br/>모델 없음, 기본]
    R -.->|읽지 못한 문장만,<br/>ollama 설정 시| L[로컬 LLM<br/>원문 인용]
    R --> N[조건 정규화<br/>오류면 여기서 중단]
    L -.-> N
    M[(자료<br/>합성 · 관측 파일 · MongoDB)] --> S
    N --> S[요청별 스냅샷] --> E[CP-SAT 탐색] --> V[독립 검증 · 만료 확인] --> O[코드가 만든 결과]
```

| 경로 | 내용 |
|---|---|
| `FRS/core/` | 정규화, 후보 검색, 스냅샷, 탐색·검증, 포지션 분류 모델 |
| `FRS/agent/`, `FRS/api/` | 조건 선택, 자료 공급기, HTTP/SSE, 서버 로그(한 줄 JSON) |
| `frontend/` | 웹 화면 |
| `FRS/mcp/`, `FRS/knowledge/`, `FRS/evaluation/` | 로컬 MCP, 문서 Q&A, 평가 도구 |

## 실행

### 합성 시연 (Docker 한 명령)

`.env`, MongoDB, Ollama는 필요 없습니다. 첫 빌드는 이미지와 패키지를 내려받습니다.

```sh
docker compose -f docker-compose.demo.yml up --build
```

`http://localhost:5173`을 열고 **실제 연결**을 고른 뒤 아래 문장을 보냅니다.

| 문장 | 결과 |
|---|---|
| `리버풀, 4-2-3-1, 5강, 예산 1조` | 11명 추천 (541억 BP, 급여 205, OVR 합 1033) |
| `리버풀, 4-2-3-1, 5강` | 예산을 되물음 |
| `리버풀, 4-2-3-1, 5강, 예산 100억` | 해 없음 |

- 종료: `Ctrl+C` 뒤 `docker compose -f docker-compose.demo.yml down`
- 5173·8001 포트가 비어 있어야 합니다. 합성 가격은 24시간 뒤 만료되므로 그때는 다시 시작합니다.
- 관측 모드 설정(`AGENT_DATA_MODE=observed` 등)이 있으면 시연 실행기는 시작을 거부합니다.

### 개발 환경

Python 3.11.15를 사용합니다. Windows에서는 활성화 명령이 `.venv\Scripts\activate`입니다.

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install pip==26.2.1
python -m pip install -r requirements-dev.txt
python -m FRS --check-environment   # import 확인만. 인자 없이 실행하면 도움말
```

Docker 없이 시연하려면 터미널 두 개를 씁니다. 웹은 Node 22(22.12 이상)가 필요합니다.

```sh
# 터미널 1: Agent 127.0.0.1:8001
python -m scripts.demo_agent

# 터미널 2: 웹 localhost:5173
cd frontend && npm ci
VITE_FRS_API_BASE_URL=http://127.0.0.1:8001 npm run dev
```

검증 명령은 다음과 같습니다. 단위 테스트는 외부 네트워크를 차단합니다.

```sh
python -m pytest
python -m ruff check .
python -m ruff format --check .
```

### 그 밖의 실행

설정 이름은 [`.env.example`](.env.example)에 있습니다. `.env`는 커밋하지 않습니다. 옛 `HOST`·`USERID` 형식은 읽지 않으며 `MONGO_*`를 씁니다.

| 대상 | 방법·문서 |
|---|---|
| 자유 문장 LLM | `AGENT_SELECTOR=ollama`와 `AGENT_MODEL_DIGEST` ([C3](docs/improvement/C3.md)) |
| 관측 자료 추천 | `AGENT_DATA_MODE=observed`와 명시 실행 ID ([DB 공급기](docs/observed-db-provider.md)). 저장 배치는 기한이 지났습니다 |
| 포지션 분류 API (:8000, MongoDB·모델 필요) | `docker compose up -d --build` ([2-C](docs/stage-2-c-api.md)) |
| 로컬 MCP, 문서 Q&A, 평가 | [문서 안내](docs/README.md) |

의존성을 바꿀 때는 `requirements*.in`의 직접 버전을 고치고 깨끗한 가상환경에 설치한 뒤, `pip freeze`와 대조해 `requirements*.txt`를 갱신합니다(Linux 전용 `nvidia-nccl-cu12` 조건부 고정은 유지). DB 이미지·계정 설정은 [환경 정비 기록](docs/stage-1-0-foundation.md)을 따릅니다.

## 핵심 수치

모두 적힌 범위에서만 유효한 측정입니다. 일반 성능이나 추천 품질을 뜻하지 않습니다.

| 항목 | 결과 | 범위 |
|---|---|---|
| 테스트 | 2,390개 통과, Ruff 통과 | 2026-12-28, develop `53350eb`, Windows 11·Python 3.11.18, 1회 |
| LLM 조건 선택 | 24/25 | 정형 문장 25개를 qwen3:8b로 **1회**(2026-10-21). 준비 단계에서 끝난 9개를 포함하며 모델 호출 대상은 15/16 ([기록](docs/stage-w6-model-evaluation.md)). 당시의 ID 선택 방식이며 지금 서버는 쓰지 않음 |
| 정형 문장의 모델 호출 | 0회 | 규칙 선택기(기본), 대역·합성 테스트 ([C](docs/improvement/C.md), [C3](docs/improvement/C3.md)) |
| 탐색 정확성 | 해 있는 45문제 모두 optimal, 작은 최적값 15/15 일치 | 합성 60문제, 2026-10-20 ([기록](docs/stage-3-e-benchmark-results.md)) |
| 추천 시간 | 약 25초 → 17.5~17.7초 (**목표 16초 미달**) | 가상 5,445장, 4-2-3-1, 8~11강. 전후 모두 10초 탐색 안에 해를 못 찾아 `unknown` ([B](docs/improvement/B.md)) |
| 추천 방식 비교 | OVR 합 1,538(기본) / 1,528(다요소), GK 136 / 122 | 당시 관측 자료, 같은 문장 1회(2026-10-26, [E2E](docs/web-agent-v2-observed-e2e.md)) |
| 선호 일치 | 다요소 6/8, OVR 2/8 | 보류 표본 8쌍, 평가자 1명. 결론을 내기에 부족 ([파일럿](docs/multi-factor-preference-pilot.md)) |
| 포지션 분류 | 라벨 포함률 69.40% | 1,104카드, 카드 그룹 분할 1회. 선수 성능 점수가 아님 ([2-B](docs/stage-2-b-evaluation.md)) |
| 문서 Q&A | 5/7 | 고정 질문 7개 1회 ([기록](docs/rag-langsmith-results.md)) |

## 한계

**자료와 이용 범위**

- 넥슨의 수집 허용 여부는 확인되지 않았습니다. 수집 데이터·모델은 Git에 넣지 않으며 시연은 합성 자료만 씁니다.
- 저장된 관측 배치(5,445장 등)는 모두 가격 기한이 지나 현재 추천에 쓸 수 없습니다. 자동 갱신은 없습니다.
- 지원 클럽은 세 곳이고, 팀컬러 보너스(소속 4단계·강화)는 결과 표시에만 적용하며 추천에는 쓰지 않습니다.

**성능과 품질**

- 후보가 많은 조건(8~11강)은 제한 시간 안에 해를 찾지 못할 수 있습니다.
- 어느 추천 방식이 나은지는 아직 모릅니다. 스쿼드 비교 도구만 있고 그 실제 평가는 하지 않았습니다. `stat_score` 방식은 웹·API의 "실험" 선택지로 연결했지만 추천 품질은 평가하지 않았습니다([계약](docs/stat-score-objective.md)).
- 자유 문장에 쓰는 qwen3:8b의 인용 정확도는 측정하지 않았습니다.

**알려진 불일치**

- MCP는 새 별칭(`뮌헨`, `8강 이상` 등)을 받지 않고 되묻습니다.
- 25문장 평가 도구는 `cases.v1.json`만 읽습니다. 현재 규칙에서는 offline 평가의 `U04`가 불일치하고, 모델 평가 계획은 호출 상한(16회)을 넘어(17회) 거부합니다.
- 2026-12-28 보완 작업은 `develop`에 병합한 뒤 `master`에 승격했습니다(#186). 배포한 서비스는 없습니다.

## 문서

- [문서 안내](docs/README.md): 현재 계약, 단계별 구현 기록, 평가 결과, 지난 기록
- [기준 설계도](docs/FRS_2.0_설계도.md) · [보완 작업 설계도](docs/improvement-blueprint.md) · [작업별 결과](docs/improvement/)
- [작업 규칙](AGENTS.md)

## 기술

Python 3.11 · FastAPI · LangGraph · OR-Tools CP-SAT · XGBoost · MongoDB · Vue 3 · TypeScript · Docker · Ollama(선택)
