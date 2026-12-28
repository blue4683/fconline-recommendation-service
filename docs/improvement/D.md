# D. 서버 로그 결과

브랜치 `feat/server-logging`, 기준 develop `7a3bd96`. 설계: 개선 설계도 §7.

## 변경

`FRS/api/log.py`를 새로 두고 `frs.api` 로거가 표준 오류에 한 줄 JSON을 쓴다. 표준 `logging`만 쓰며 새 의존성은 없다. uvicorn은 루트 로거를 설정하지 않으므로 처리기를 직접 붙인다. 외부 응답의 상태 코드·본문·헤더는 바꾸지 않았다.

| `event` | 언제 | 필드 |
|---|---|---|
| `request` | `POST /recommend/squad/stream`마다 1줄(거절 포함) | `request_id`, `objective`, `status`, `http_status`, `reason`(409·503의 일부), `duration_ms` |
| `request_failed` | 실행 예외, DB 장애, 저장 자료 검증 실패 | `request_id` 또는 `reason`, `error_type`, `location` |
| `startup_failed` | 설정·자료·모델 산출물 준비 실패 | `settings`(변수 이름), `error_type`, `location` |
| `startup_unready` | 시작은 됐으나 모델 미검증·자료 만료 | `reason`, `settings` |
| `objective_unavailable` | 다요소 정책 불일치 | `reason`, `settings` |
| `request_rejected` | 포지션 API의 409·503 | `http_status`, `reason` |

- `status`는 실제로 보낸 종료 이벤트의 상태나 오류 코드다. 끊긴 연결은 `client_disconnected`, 기한 초과는 `request_deadline`, 동시 요청 거절은 `agent_busy`다.
- 요청 ID를 읽기 전에 거절하면 `request_id`는 `null`이다.
- `location`은 저장소 상대 경로와 줄 번호다. 저장소 밖 예외는 파일 이름만 적는다.
- `settings`는 원인을 하나로 좁힐 수 없으면 관련 변수를 모두 적는다(자료 준비 실패, 모드 조합 검사).
- 요청 원문, 예외 메시지, 자격 증명, 절대 경로, 선수별 결과는 로그 함수에 넘기지 않는다.

## 완료 기준

| 기준 | 확인 |
|---|---|
| 시작 실패·실행 예외·기한 초과·동시 거절이 각각 한 줄로 구분 | `tests/test_server_log.py`에서 확인. 실행 예외는 `request_failed` 한 줄과 그 요청의 `request` 한 줄이 남는다 |
| 원문·비밀값 미기록 테스트 | 모든 로그 줄에 대해 원문 단어·비밀 문자열·저장소 절대 경로가 없음을 검사 |
| 기존 응답 테스트 무수정 통과 | 기존 테스트 파일은 고치지 않았다 |

uvicorn 실제 실행(127.0.0.1, `AGENT_*` 환경 변수 없음)에서 `startup_failed`와 503 `request` 줄이 표준 오류에 출력됨을 확인했다. Ollama·MongoDB·외부 요청은 없었다.

## 남은 제한 (다른 담당 파일)

- `agent_runtime.build_service`가 모델 검증 예외를 삼켜, `model_unverified`의 예외 종류와 위치는 남지 않는다.
- `agent_projection.project_result`와 조건 선택 그래프가 내부에서 처리한 오류는 `request` 줄의 `status`(`internal_error`, `selection_provider_error` 등)만 남고 예외 종류·위치는 없다.
- uvicorn 자체의 접근 로그와 처리하지 않은 예외 traceback은 이번 변경 전과 같다. 접근 로그에는 `/cards/{spid}` 경로가 남는다.
- 문서 Q&A 앱(`FRS/knowledge/api.py`)과 MCP는 범위 밖이다.
