# C. 조건 추출 결과 (C1·C2)

브랜치 `feat/rule-based-selection`. 설계: 개선 설계도 §5. C3와 `/health` 기본 v3 전환은 포함하지 않는다.
결정: IMP-1·IMP-2·IMP-3.

## C1. 모델 없는 경로

- `FRS/agent/rule_selection.py`의 `RuleIDSelector`가 후보의 `field`대로 ID를 반환한다. 모델 응답과 같은 `decode_selection`·정규화 검증을 거친다.
- `AGENT_SELECTOR=rule|ollama`. `rule`은 digest를 요구하지 않고 Ollama에 어떤 요청도 보내지 않는다. 응답의 `versions.model`·`model_digest`·`selector`는 `unused`다.

### 설계와 다른 점: 선택기 기본값

설계의 "기본값 `rule`"은 **아직 적용하지 않았다.** `rule`은 `agent-health.v2`로 표현할 수 없고(모델 없음), 현재 웹은 v2만 받으며 상태 확인에 실패하면 전송을 막는다. 기본값을 바꾸면 기본 `/health` 응답도 바뀌므로 이번 범위(기본 응답 유지)와 맞지 않는다. W 병합 뒤 C1-후속이 `FRS/api/agent_runtime.py`의 두 값을 함께 바꾼다.

```python
DEFAULT_SELECTOR = "rule"  # 지금은 "ollama"
HEALTH_V3_DEFAULT = True  # 지금은 False
```

후속 PR에서는 `selector`를 지정하지 않고 모델 선택기를 만드는 기존 테스트에 `selector="ollama"`를 명시해야 한다.

## agent-health.v3

만드는 곳은 `AgentService.health(now, schema=None)`다. `schema`를 생략하면 `ollama`는 v2(기존과 같음), `rule`은 v3다. `rule`에 v2를 요청하면 오류다.

| 필드 | 형식 | 값 |
|---|---|---|
| `schema_version` | 문자열 | `"agent-health.v3"` |
| `status` | 문자열 | `"ready"`(HTTP 200) 또는 `"unavailable"`(HTTP 503) |
| `reason` | 문자열 또는 null | `null`(ready), `"not_configured"`, `"data_expired"`, `"model_unverified"`(`selector`가 `ollama`일 때만) |
| `data_mode` | 문자열 또는 null | `"synthetic"`, `"observed"`, `not_configured`면 `null` |
| `selector` | 문자열 또는 null | `"rule"`, `"ollama"`, `not_configured`면 `null` |
| `model` | 객체 또는 null | `selector`가 `rule`이거나 `not_configured`면 `null`. `ollama`면 v2와 같은 객체 |
| `material` | 객체 또는 null | `not_configured`면 `null`, 그 밖에는 v2와 같은 객체 |
| `busy` | 참/거짓 | 처리 중인 요청 여부 |

- `model` 객체: `name`(문자열), `digest`(64자리 16진), `verification`(`"startup_snapshot"`), `checked_at`(시간대 있는 ISO 문자열 또는 null), `ollama_version`(문자열 또는 null). `ready`면 뒤 두 값은 null이 아니다. `model_unverified`와 `data_expired`에서는 null일 수 있다.
- `material` 객체: `id`(64자리 16진), `batches`(문자열 → 문자열), `observed_at`, `valid_until`(ISO 문자열).

```json
{"schema_version":"agent-health.v3","status":"ready","reason":null,"data_mode":"synthetic","selector":"rule","model":null,"material":{"id":"…","batches":{"…":"…"},"observed_at":"…","valid_until":"…"},"busy":false}
```

**남은 것:** 설정 실패(`not_configured`) 응답은 `FRS/api/agent_app.py`가 직접 만든다. 지금은 v2이며, v3 전환 때 `schema_version`을 v3로 바꾸고 `selector: null`을 넣어야 한다. 이번 작업에서는 다른 담당 파일이라 고치지 않았다.

## C2. 받아들이는 표현

| 입력 | 해석 |
|---|---|
| `뮌헨`, `바이에른` | 바이에른 뮌헨 |
| `4231`, `4123`, `4222` | 4-2-3-1, 4-1-2-3, 4-2-2-2 |
| `8강 이상` / `8강 이하` / `8강부터 10강` | 8~11강 / 5~8강 / 8~10강 |
| `예산은 1조`, `1조 이하`, `예산 1조 이하` | 예산 1조 |
| `(으)로 짜줘`, `스쿼드 추천해줘`, `(으)로 스쿼드 추천해줘` | 요청 어미로 제외 |
| 공백, `/`, 줄바꿈 | 조건 구분자 |

- 해석은 후보 선택 뒤 `canonical_request`가 정식 표기 문장을 만들어 기존 정규화에 넘기는 방식이다. 핵심 정규화기(`FRS/core/request_normalization`)는 바꾸지 않았다. 줄임 표현이 없으면 원문을 그대로 넘긴다. 해석 결과는 응답 `conditions`에 정식값으로 나온다.
- 공백 분리는 한 절 안에서 조건이 둘 이상 보일 때만 한다. 남는 글자는 그 부분을 메시지에 보여 주고 되묻는다. 사유 코드는 기존 `prepare.unrecognized_context`다.
- 급여 310 고정 규칙은 그대로다.
- `candidate_version`, 선택기·어댑터·투영 버전 해시가 바뀐다. 응답 필드와 형식(v1·v2)은 같다.

## 평가 문장

- 25개 중 결과가 달라지는 것은 `U04`(`뮌헨`) 하나다. 새 기대값은 `FRS/evaluation/cases.v2.json`에 달라진 문장만 담았다. `cases.v1.json`은 고치지 않았다.
- 규칙 선택기: v2 적용 시 준비 단계를 지나는 17개가 모두 기대 조건과 일치한다(합성 테스트, 모델 호출 없음). W6 실모델 24/25 기록과는 별개다.
- 기존 평가 도구(`FRS/evaluation/offline.py`, `model.py`)는 v1만 읽는다. 현재 규칙으로 돌리면 offline은 `U04`가 불일치하고, model 계획은 추론 16회 상한과 달라(17) 거부한다. v1 도구 테스트는 별칭을 끈 당시 범위로 고정했다. v2를 읽게 하는 변경은 F 담당 파일이라 하지 않았다.

## 완료 기준

| 기준 | 결과 |
|---|---|
| Ollama 없이 정형 문장이 끝까지 추천 | 충족(`AGENT_SELECTOR=rule`, 합성 자료). 기본값은 위 사유로 아직 `ollama` |
| C2 표의 모든 행과 반대 사례 테스트 | 충족. `tests/test_rule_selection.py` |
| v1·v2 응답 형식 유지 | 충족 |
| 정형 문장 모델 호출 0회 | 충족. 상태 확인 함수와 모델 전송을 호출 시 실패하게 두고 확인 |

## 제한

- MCP(`FRS/mcp/service.py`)는 원문을 그대로 정규화하므로 별칭·`이상/이하/부터`를 여전히 되묻는다. 공백 분리와 새 어미는 적용된다.
- 실제 Ollama, 웹, 실데이터로는 실행하지 않았다.

## C1-후속. 기본값 전환

브랜치 `feat/health-v3-default`. 웹이 `agent-health.v3`를 받게 된 뒤(W) 위 "기본값 미적용"과 "남은 것"을 처리했다.

- `AGENT_SELECTOR`가 비었거나 없으면 `rule`이다. 모델을 쓰려면 `AGENT_SELECTOR=ollama`와 `AGENT_MODEL_DIGEST`를 명시한다.
- `/health` 기본 응답은 선택기와 무관하게 `agent-health.v3`다. `HEALTH_V3_DEFAULT` 값은 없앴다. v2는 `ollama`에서 `AgentService.health(now, schema=HEALTH_SCHEMA)`로만 만든다.
- 설정 실패(`not_configured`) 응답도 v3이며 `selector`·`model`·`material`·`data_mode`는 null이다. 웹 파서(`frontend/src/contracts/agentHealth.ts`)의 조건과 대조했다(웹 코드는 실행하지 않음).
- 모델 선택기를 쓰는 기존 테스트는 `selector="ollama"`를 명시했다. digest 누락·`model_unverified` 시작 로그는 `ollama`에서 그대로 확인한다.
- 실제 Ollama, 웹, 실데이터로는 실행하지 않았다. `README.md`의 health 버전 설명은 이 작업의 파일 범위 밖이라 고치지 않았다.
