# G. 레거시와 의존성

브랜치 `chore/remove-legacy-code`, 기준 develop `7a3bd96`. 설계: 개선 설계도 §9 (IMP-7, IMP-8).

## G1. 2024년 코드 삭제

삭제(Git 이력에는 남는다):

- `FRS/core/squad_recommend/recommend.py`
- `FRS/core/position_recommend/recommend.py`, `preprocess.py`
- `FRS/utils/db/save_data.py`
- `FRS/utils/crawling/get_player_data.py`, `process_data.py`, `get_spid.py`, `parse_html.py`

함께 바꾼 것:

- 인자 없는 `python -m FRS`는 도움말을 출력한다. UTF-8 출력 설정과 `--check-environment`는 유지하고 확인 목록에서 삭제 모듈만 뺐다.
- `tests/test_database.py`에서 `save_data` 테스트 3개를 지웠다. DB 설정 검증은 그대로다.
- `tests/test_environment.py`에 도움말 테스트를 추가했다.

검증 (Windows 11, Python 3.11.18): `pytest -n 2` 2247 passed, `ruff check`·`ruff format --check` 통과, `--check-environment` 통과, 인자 없는 실행은 도움말 출력.

담당 밖이라 고치지 않은 참조:

- `docs/development-handoff.md`: "기존 `python -m FRS` 기본 실행은 아직 레거시 추천 흐름" 문장이 더는 맞지 않는다.
- `docs/FRS_2.0_설계도.md` §2 결함 표(C1·C2·C4), `docs/stage-1-b-parser-pilot.md`, `docs/stage-2-0-model-data-contract.md`: 삭제 파일을 당시 상태로 언급한다.

삭제 뒤 사용처가 없어진 것(삭제 목록에 없어 남김):

- `FRS/schema/player_info.json`
- `get_response`, `get_response_one` (`FRS/utils/crawling/get_response.py`): 테스트만 호출한다. 같은 파일의 `fetch_url`은 계속 쓰인다.
- 직접 의존성 `tqdm`: 코드에서 import하지 않는다.

G3(로컬 폴더 정리)는 하지 않았다.

## G2. 의존성

`requirements.txt`의 고정값 네 개를 올렸다. `requirements.in`·`requirements-dev.*`는 전이 의존성이 아니므로 바꿀 것이 없다.

| 패키지 | 이전 | 이후 | 2026-12-28 PyPI 최신 |
|---|---|---|---|
| certifi | 2026.7.22 | 2026.10.18 | 2026.11.20 |
| dnspython | 2.9.0 | 2.9.2 | 2.9.2 |
| opentelemetry-api | 1.45.1 | 1.45.2 | 1.46.2 |
| soupsieve | 3.0.3 | 4.0.0 | 4.1.6 |

설계도 표의 버전을 그대로 썼다. 더 새 버전으로의 상향은 하지 않았다.

**orjson 3.13.0 유지.** 2026-12-28 12:14 KST에 PyPI JSON API를 다시 조회했다. 3.13.0이 최신이고, 아래 권고 4건의 `fixed_in`이 모두 비어 있어 올릴 수정 버전이 없다. 다시 조회해야 한다.

| ID | 요지 |
|---|---|
| CVE-2026-111182 (GHSA-8w9h-qcf8-jg86) | `loads()` 객체 키 캐시의 해시 충돌 |
| CVE-2026-111186 (GHSA-gxwc-9pfr-x84p) | `dumps()` 압축 직렬화의 출력 공간 부족 |
| CVE-2026-111189 (GHSA-xx49-6mph-j9xm) | `loads()`가 해제된 `memoryview`를 읽음 |
| CVE-2026-120506 (GHSA-x24x-6cph-g679) | 압축 직렬화의 범위 밖 쓰기 |

**soupsieve 4.0.0.** 메타데이터의 Python 요구는 `>=3.11.5`이며 고정 버전 3.11.15는 충족한다. 파서 관련 테스트 11개 파일을 `DeprecationWarning`·`FutureWarning`을 오류로 두고 실행해 343개가 통과했다.

검증 (Windows 11, Python 3.11.18, 새 `.venv`, pip 26.2.1): `pip check` 통과, `pytest -n 2` 2247 passed, `ruff check`·`ruff format --check` 통과, `--check-environment` 통과.

확인하지 못한 것: GitHub CI(푸시 전), Linux·macOS, Python 3.11.15, Docker 이미지 빌드.
