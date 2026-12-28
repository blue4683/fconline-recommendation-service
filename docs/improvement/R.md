# R. README·기록 통합 결과

브랜치 `docs/improvement-wrap-up`, 기준 develop `53350eb`. 설계: 개선 설계도 §10 R. 문서만 바꿨다.

## 변경

- `README.md`를 소개·화면·구조·실행·핵심 수치·한계 순서로 새로 썼다. 단계별 기록은 `docs/README.md` 링크로 넘겼다. 화면 캡처는 저장소에 없어 글로 설명했다.
- 작업별 결과를 기준 설계도 §5(IMP-1~10)·§11, 인수인계, 공용 기록(INT-IMP-001)에 옮겼다.
- `docs/README.md`에 `improvement/`를 색인하고 보완 작업 설계도의 상태를 갱신했다.

## 병합 상태

| PR | 작업 | develop 커밋 |
|---|---|---|
| #173 | 설계도 | `51762c3` |
| #174 | A | `7a3bd96` |
| #175 | F1 | `dbdcc8b` |
| #176 | D | `8f8fcc1` |
| #177 | E | `e9071ce` |
| #178 | G1·G2 | `6581387` |
| #179 | C1·C2 | `31f4d12` |
| #180 | W | `60b9163` |
| #181 | C1 후속 | `5995dac` |
| #182 | H | `e6d2959` |
| #183 | C3 | `630cb88` |
| #184 | B | `53350eb` |

모두 MERGED이고 PR의 CI 검사는 성공이다(`gh pr view`로 확인). master(`b749e35`)는 갱신하지 않았다.

## 통합 검증 (develop `53350eb` 코드 + 이 문서 변경)

Windows 11, Python 3.11.18(고정 버전 3.11.15 아님).

| 항목 | 결과 |
|---|---|
| `python -m pytest` | 2390 passed |
| `python -m ruff check .` | 통과 |
| `python -m ruff format --check .` | 316 files 통과 |
| `python -m FRS --check-environment` | 통과 |
| `python -m FRS` | 도움말 출력 |
| 시연 설정의 Agent 앱(TestClient) | health v3·synthetic·rule, README 표의 세 문장 결과 일치 |
| 문서 상대 링크 | 변경 파일 확인 |

테스트와 코드는 README·설계도·인수인계·공용 기록을 경로나 해시로 읽지 않는다(검색 확인). Docker 빌드, 브라우저 화면, 웹 타입·테스트·빌드, Linux·macOS는 이번에 다시 실행하지 않았다(앞 작업 기록과 PR CI 참고).

## 미충족·남은 것

- B: 16초 이하 미달(17.5~17.7초, 8~11강은 전후 모두 `unknown`).
- C: 평가 도구가 `cases.v1.json`만 읽어 `U04` 불일치·모델 계획 17>16 거부. MCP는 새 별칭 미적용. qwen3:8b 인용 정확도 미측정.
- E: AGENTS.md 15,827 bytes(목표 15KB).
- F2 실제 평가 미실행. G3 로컬 폴더 미정리(사용자 몫). U2~U5 남음.
