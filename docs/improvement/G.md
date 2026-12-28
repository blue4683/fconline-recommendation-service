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
