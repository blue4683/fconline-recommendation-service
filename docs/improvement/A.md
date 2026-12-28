# A. Windows 호환 결과

브랜치 `fix/windows-compatibility`, 기준 develop `3a6768a`. 설계: 개선 설계도 §4.

## 변경

| ID | 내용 |
|---|---|
| A1 | `tests/conftest.py`의 `forbid_network`로 차단을 모으고 `socketpair` 호출 중의 연결만 통과시킨다. `test_model_evaluation.py`, `test_agent_evaluation.py`도 사용한다. 127.0.0.1:11434·27017 차단 회귀 테스트는 `tests/test_network_block.py` |
| A2 | `.gitattributes`에 `* text=auto eol=lf` |
| A3 | `collect_cards.py`의 잠금을 Windows는 `msvcrt.locking`(첫 바이트), 그 외는 `fcntl.flock`으로 분기. 충돌은 `BlockingIOError`·`PermissionError` 처리 |
| A4 | 텍스트 파일 입출력과 `text=True` 하위 프로세스에 `encoding="utf-8"`, 쓰기에 `newline="\n"` 명시(AST 검사 기준 `FRS/` 43, `scripts/` 7, `tests/` 128곳 수정) |
| CI | `quality-windows` 작업 추가. Ubuntu 작업은 변경 없음 |

## 설계도에 없던 Windows 원인

- 소스 해시 목록의 키가 `\` 구분자로 생성돼 `test_agent_evaluation.py`가 실패했다. `offline.py`, `candidate_comparison.py`, `gk_priority_benchmark.py`, `knowledge/evaluate.py`에서 `as_posix()`를 쓴다. Linux·macOS 값은 같다.
- 매우 긴 parametrize 값이 테스트 ID가 되어 Windows 환경 변수 길이 제한에 걸려 오류 6건이 났다. 세 테스트 파일에 짧은 ID를 지정했다. 입력값은 같다.

## Windows CI의 Python

`actions/python-versions` 목록에 Windows용 3.11.15가 없어(linux·rhel만 있음) `astral-sh/setup-uv` v10.4.2(커밋 SHA 고정)와 `uv python install 3.11.15`를 쓴다.

## 검증 (실제 Windows 11, Python 3.11.18)

| 항목 | 결과 |
|---|---|
| `python -m pytest` | 2248 passed |
| `python -m ruff check .` | 통과 |
| `python -m ruff format --check .` | 300 files 통과 |
| `python -m FRS --check-environment` | 통과 |

작업 전 같은 PC의 기준은 225 failed, 1671 passed, 78 errors였다. 줄바꿈만 LF로 맞춘 상태에서는 173 failed, 1777 passed, 24 errors였다.

## 확인하지 못한 것

- GitHub의 Ubuntu·Windows CI 실행(푸시 전). Windows 작업의 uv 설치 단계는 로컬에서 실행하지 않았다.
- Linux·macOS에서의 이 브랜치 테스트.
- 로컬 Python은 3.11.18이며 고정 버전 3.11.15가 아니다.
- `scripts/`의 검증 스크립트는 Docker·서버가 필요해 실행하지 않았다.

## 남은 것

- `core/position_recommend/compare.py`, `diagnostics/model_input_report.py`에도 `str(relative_to(...))` 키가 있다. 테스트 실패가 없어 고치지 않았다.
- 병합 뒤 기존 작업 폴더는 `git status`가 깨끗한지 확인한 다음 `git rm --cached -r .`와 `git reset --hard`로 줄바꿈을 맞춘다. 커밋하지 않은 변경은 사라진다.

## Windows CI 첫 실행

영어 로캘(cp1252) Windows에서 `python -m FRS --check-environment`의 한글 출력이 `UnicodeEncodeError`로 실패했다. `FRS/__main__.py`에서 표준 출력을 UTF-8로 설정하고 회귀 테스트를 추가했다.
