# W. 웹 반영 결과

브랜치 `feat/health-v3-web`, 기준 develop `6581387`. 설계: 개선 설계도 §10 W. 서버 대조는 C 작업 트리 `db39aae`를 읽기만 했다.

## 변경 (`frontend/`)

| 대상 | 내용 |
|---|---|
| `agentHealth.ts` | `agent-health.v2`와 `v3`를 받는다. v3는 `selector`가 필수이고 설정 실패일 때만 null이다. `rule`은 `model: null`, `model_unverified`는 `ollama`만. 모르는 필드·버전, selector가 있는 v2는 거부 |
| `ServerStatus.vue` | `selector`가 `rule`이면 "모델 없이 동작". 설정 실패 안내에서 "모델" 표현 제거 |
| `requestFormat.ts`, `RequestComposer.vue` | C2 표현 안내와 예시 3개 추가(기존 3개 유지), 나눔 기호에 공백·`/` 추가 |
| `README.md` | 첫머리와 계약 설명을 web-agent.v2, health v2·v3 기준으로 수정 |
| 테스트 | `agent-health-v3.test.ts` 추가. `app.test.ts`의 입력 안내 검사를 새 표현에 맞게 수정("이하"·"짜줘"를 금지하던 조건 제거) |

## 검증

Node 22.23.3·npm 10.9.9(이 작업용으로 npm 레지스트리에서 임시 폴더에 받음, 시스템 설치·`package.json`·lock 변경 없음).

| 항목 | 결과 |
|---|---|
| `npm ci` | 통과 (166 packages) |
| `npm run typecheck` | 통과 |
| `npm test` | 9 files, 258 passed |
| `npm run build` | 통과 |
| 예시 문장 | C 트리의 `prepare_candidates`(급여 310)와 정규화에서 6개 예시와 안내의 표현이 문제 없이 해석됨. "BP" 접미사와 "살라 빼고"는 되묻기 |
| 서버 v3 응답 | C 트리의 규칙 선택기 합성 서비스 `health()`가 만든 ready·data_expired 본문을 웹 파서가 받음 |

## 실행하지 않은 것과 남은 점

- Python `pytest`·`ruff`, 실제 서버·브라우저 E2E, 웹 CI는 실행하지 않았다.
- v3 테스트 본문은 저장된 v2 fixture를 바꾼 합성값이다. 서버 v3 기본 전환(C1-후속) 뒤 `backend-agent-app.json`을 다시 만들면 실제 기록으로 대조할 수 있다.
- 예시는 C1·C2가 병합된 서버에서만 그대로 통한다. W를 먼저 병합하면 그 전까지 새 예시 3개는 기존 서버에서 되묻기가 된다.
- 모의 모드의 "정형 조건문이 아닌 요청" 사유는 이전 서버 기록 형식의 예시 그대로다. 모의 모드는 원문을 해석하지 않는다.
- `package.json`의 description(v1 표기)은 고치지 않았다.
