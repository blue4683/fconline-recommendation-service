# 에이전트 공용 기록

작성일: 2026-10-20. 웹 담당과 통합 담당의 설계 차이·의존성·공유 정보를 관리하는 단일 기록 파일이다. 작업 상태는 사실대로 적으며 메시지 전송/알림/상대의 확인을 이 파일만으로 보장하지 않는다.

## 읽기와 갱신 규칙

- 작업 시작/재개, 계약 사용 전, PR 생성/병합 전에 최신 develop의 이 파일과 [웹 설계도](web-agent-blueprint.md)를 읽는다. 별도 worktree/브랜치의 파일은 자동 동기화되지 않는다.
- 중요한 요청/계약 변경은 문서 PR로 먼저 공유하고 상대가 읽은 기준 SHA/계약을 자기 기록에 명시한다. 로컬에만 작성하고 전달이 끝났다고 보고하지 않는다. 새 사용자 결정·외부 수집/비용은 기존 승인 규칙을 따른다.
- 통합 담당은 확정 계약/소유권/통합 상태 표를 관리한다. 웹 담당은 자기 WEB-* 항목만 추가/갱신하고, 통합 담당은 INT-*로 응답한다. 상대 항목을 삭제하거나 상대가 동의/검증했다고 대신 적지 않는다.
- 상태는 제안 → 확인 → 구현 → 검증 → 병합으로 구분한다. 차단·보류·철회도 원인을 남긴다. 확인은 기술적 수신/영향 확인이며 사용자 승인이나 구현/병합 완료를 뜻하지 않는다.
- 설계 변경은 변경 전/후·이유·영향·호환성·결정 근거·대상 버전·담당·검증·PR/commit을 남긴다. 병합 후에도 과거 결정을 지우지 않고 대체 기록 ID를 연결한다.
- 같은 파일 충돌은 양쪽 항목을 보존해 해결한다. ours/theirs로 전체 파일을 덮어쓰지 않는다. 실제 기준 설계도 갱신은 통합 담당이 같은 PR에서 처리한다.
- 비밀값·실데이터·대화 전문·원본 응답·모델 파일은 적지 않는다. 필요한 최소 합성 재현만 남긴다.

## 현재 기준

| 항목 | 상태/소유자 |
|---|---|
| 이 문서 작성 시작 기준 | develop ec6ff24, 강화 설계 PR #55 병합 결과. 이후 작업자는 실제 최신 develop을 다시 확인 |
| 사용자 확정 스택 | Vue 3 + Vite + TypeScript 독립 프론트엔드 |
| 사용자 확정 분담 | 웹: 화면·통신 클라이언트·모의 테스트. 통합: 엔진·Agent·API·실제 연결 |
| 현재 작업 | W6#89/develop8221e6d 병합 후W7 결과 보고서·재현/시연 문서 준비(INT-031). 실제 호출 소진·외부 제출/PPT 미완료. 마감10/22 13:00 KST |
| 통합 담당 | 현재 대화. 엔진/Agent/API와 공유 계약 및 PR 병합 전담 |
| 웹 담당 | 별도 담당의 웹 모의 앱 PR #61 병합. 사용 기준/도구/제안은 WEB-001/002 유지 |
| 웹 계약 | web-agent.v0 구현/검증: agent-http-sse-contract.md·INT-022~025. 실제 브라우저3사례 확인·검증용 서버 종료 |
| 실제 기존 API | GET /health, GET /cards/{spid}, POST /recommend/position. 채팅/스쿼드 스트림 아님 |
| 보호 경로 | 웹은 frontend/ 웹 파일과 자기 WEB-* 기록만 수정. frontend/AGENTS.md·FRS/·기존 tests/·공통 설정 등은 읽기 전용 |
| 검증 기준 | Python 필수 검사 유지. 웹 CI 후속(INT-CI-001): 로컬Python2,089·웹 Node22.23.3/npm10.9.9·타입/129테스트/빌드 통과. 최신 head의 Python/웹 CI 결과는 해당 PR에서 확인 |
| 구현된 자동 보호 | Python CI와 별도 웹 CI. 경로 자동 차단·파일 권한 격리는 미구축. CI는 실제 브라우저/모델 E2E나 브랜치 보호 설정을 대신하지 않음 |
| 데이터/실행 | 합성 Agent MVP 우선. 1-D/1-F 미완료, 새 수집·실모델 실행/비용·외부 tracing 승인 확대 없음 |

## 계약·환경 확인 대기

| ID | 공유할 정보/의존성 | 담당 | 다음 조치 |
|---|---|---|---|
| INT-001 | web-agent.v0 HTTP/SSE wire | 통합 | web-agent.v0 DTO/HTTP·실제 모델 ASGI·브라우저3사례 통과(INT-022~025). 기능 기준 develop00623baa·지속 서버 없음 |
| WEB-001 | Node/npm·Vue/Vite/TypeScript·테스트 도구 버전과 설치/검증 명령 | 웹 | 구현. 버전 고정·명령은 아래 WEB-001과 frontend/README. 웹 CI 추가는 INT-004 대기 |
| INT-002 | 경로·주소/origin·CORS·실행/준비 상태 | 통합 | 별도 합성 앱/8001·origin2개/readiness·임시 실제 연결 검증(INT-023~025). 검증용 서버 종료 |
| INT-003 | 동시 실행·중복·취소·시간 상한/재시도 정책 | 통합 | 동시1/대기0/초과409·150초/보수적 종료 구현(INT-023). ID 상관관계만·중복 억제 없음·재시도0 |
| INT-004 | mock/live 계약 검사·보호 경로 확인·웹 CI 구성 | 통합 | 기존 가상 fixture 검사와 웹 CI는 INT-CI-001. 최신 백엔드 fixture 재생성·경로 자동 차단은 별도 후속 |
| INT-005 | 실제 합성 Agent 연결과 최종 만료/설명 검사 | 통합 | W1~W4 백엔드 구현 후 엔드포인트·PR·SHA·합성 대조 결과 공유 |

위 표의 ID는 추적 키다. 표에 항목이 있다고 요청이 확인/실행된 것은 아니다. 상세 갱신은 아래 기록에 남긴다.

## 진행·변경·질문 기록

### WEB-REDESIGN-001 — Apple HIG 기반 웹 리디자인 및 크롤링·추천 대기 경험 개선 (2027-01-02)

- 날짜/담당/ID: 2027-01-02 / 웹 / WEB-REDESIGN-001. 상태: 구현(PR 웹 CI 검증 대상, 통합 담당 검토·병합 대기).
- 읽은 기준: `origin/develop` `1d0a59868d7a7fe13e46087bd22cd44d14102834`(PR #290·#291) 기반으로 구현 후 `38cac9d`(PR #292, `WEB-TRAIT-001` 8강 특성 가정·상세 미확인 안내·`자료 확인` 단계명)을 병합해 양쪽 변경을 보존했다. `AGENTS.md`, `frontend/AGENTS.md`, `docs/web-agent-blueprint.md`, 이 공용 기록을 확인했다. 새 작업 디렉터리 `C:\fconline-worktrees\web-redesign`, 작업 브랜치 `feat/web-redesign`. 기존 `C:\fconline-worktrees` 디렉터리와 메인 체크아웃은 건드리지 않았다.
- 사용자 확인 방향(시안 검토 후 확정): Apple Design / HIG(머티리얼·Liquid Glass·동심원 곡률·시스템 색상·진행 과정 표시기) 적용, OS 설정(`prefers-color-scheme`) 자동 추종 + 상단 수동 테마 전환(`자동`/`라이트`/`다크`), Apple System Green 주 강조색, 추천·크롤링 대기 중 작업 진행 명확화.
- 변경(`frontend/`와 이 항목만):
  1. `index.html`, `src/styles/base.css`, `src/utils/theme.ts`: Apple HIG 적응형 라이트/다크 토큰과 Apple System Green 주 강조색, Liquid Glass 플로팅 바/시트, `useTheme()` OS 자동 추종 + `localStorage` 수동 전환.
  2. `src/utils/progress.ts`, `src/components/ActivitySpinner.vue`, `src/components/ProgressSteps.vue`, `src/components/WaitingStage.vue`: 서버가 실제로 보낸 `collect` 단계의 `done/expected` 문구에서만 확정 진행률(`role="progressbar"`·원형 링·광택 진행 바)을 계산하고, `agent`/`render` 및 비율 미상 구간에는 가짜 `%` 없이 Apple 12-틱 Activity Indicator·미확정 슬라이딩 트랙·실시간 경과 타이머·빈 포지션 와이어프레임 피치 위 Liquid Glass 시트를 표시한다.
  3. `src/App.vue`, `src/components/{StatusStrip,RequestComposer,ObjectivePicker,ServerStatus,AdjustmentPanel,FormationPitch,ResultView,SquadTable,StretchPanel,TieCompare}.vue`: Apple Segmented Control·그룹드 카드·인스펙터·적응형 글래스 선수 카드로 일괄 리디자인하고 버튼·상태 바·예산 확장·카드 상세·선수 검색 대기 상태에도 활동 표시기를 통일했다.
  4. `tests/redesign-ui.test.ts`: `parseCollectRatio` 정직성 경계, 크롤링/탐색 대기 시각화, 테마 자동 추종·수동 전환 테스트 추가.
- 호환성·경계: `web-agent.v1`/`v2`·`agent-objectives.v1`·`agent-health`·카드·팀컬러·수집 진행(`collect`·`data_notice`·오류 코드) 계약과 v1 화면 동작, BigInt/문자열 수치 경계, 기존 `data-testid`를 모두 유지한다. `frontend/AGENTS.md`·`FRS/`·기존 `tests/`·CI·공통 설정 변경 없음.
- 확인 범위: 로컬 Node가 `v16.20.1`이어서 웹 타입검사·Vitest·빌드는 로컬에서 실행하지 못했고 PR의 원격 웹 CI(`frontend.yml`, Node 22.23.3/npm 10.9.9) 결과로 검증한다. 루트 Python 3.11.18 `pytest` 3,300개 통과·`ruff check`·`ruff format --check` 통과를 로컬에서 확인했다. 가상 자료만 사용했고 실제 서버·브라우저 E2E는 미실행이다.

### WEB-DBF-001 — 가격 확인 진행과 알림 (2027-01-02)

- [DB 우선 추천 작업 지시서](db-first-recommendation.md) PR 5. 읽은 기준 develop 187dd7f. 상태: 구현(서버 연결 PR 6 전).
- 웹이 읽는 값: `progress`의 `stage: "collect"`(같은 단계가 여러 번 오면 마지막 것만 표시), 오류 코드 `price_unavailable`·`crawl_limit_reached`·`crawl_timeout`(제목은 웹, 본문은 서버 `message`), web-agent.v2 final의 선택 필드 `data_notice: {"unpriced_cards": 1 이상의 정수}`.
- 통합 담당 요청: 서버는 위 모양으로 보낸다. `message`에 마지막 가격 확인 시각을 넣고 만료된 가격의 금액은 싣지 않는다. web-agent.v1 응답은 바꾸지 않는다.
- 확인 범위: 로컬 Node가 16이라 웹 타입 검사·테스트·빌드를 로컬에서 실행하지 않았다. PR의 웹 CI 결과를 본다. 가상 자료만 썼고 실제 브라우저 확인은 없다.

### INT-MF3-BENCH-001 — GK 우선 모드 독립 합성 진단과 상태 오류 수정 (2026-10-23)

- 사용자 병행 작업 요청 / 시작 developced4573, 최신 공용 기록·웹 설계도 확인. 웹 담당의 frontend/와 WEB-*를 보존하며 별도 [24문제 합성 진단](gk-priority-synthetic-benchmark.md)을 구현한다. 작업 중 외부 병합된 #157과 #158/develop6b22b2c를 기반에 포함했다. 웹 PR의 병합은 이 작업에서 수행하지 않았다.
- 3포메이션·강화3종·예산2종18문제, 급여 하한 증명3문제, 독립 Fraction/전수 대조3문제를 두 모드에서 비교한다. 같은 후보 풀·기준 해/급여 증명·자료/질의/스냅샷/정책/소스 해시·실패 보존·명시 CLI·소켓 차단·별도 지연 분모다. 실제 관측·판단·모델·DB·.env·서버/브라우저·수집·배포는 사용하지 않는다.
- 수정 전001의 급여 부족3문제에서 GK 모드 internal_error를 재현했다. 선택 해 없이 종료할 때 strict zip 길이 불일치가 원인이다. 해당 경로만 수정하고 INFEASIBLE/UNKNOWN/모델 오류 회귀3개를 추가했다. 목적·가중치·15/5/2·시간/스레드·OVR/v1/v2 계약은 유지한다.
- 수정 후002는24완료·불일치0. 두 모드 주 목적 optimal21/해 없음3, 가격 optimal은 OVR21·GK14(나머지7 미완료), 전수3문제 모두 단계/점수/가격 일치. 해 존재18문제 요청 p50/p95: OVR0.098/2.675초·GK0.192/30.241초. 운영 SLA/선호 개선·D6 대체 판정이 아니며 criteria/passed=null. 두 실행24자료/질의/스냅샷 동일, 원본 실행은 Git 제외 보존한다.
- 신규14/전체pytest2,191·Ruff·문서/diff 확인. 최신 PR head CI는 실제 상태로 확인하며 master#143 초안/충돌·종료 실행/기한·타 담당 체크아웃을 보존한다.

### INT-WEB-V2-001 — web-agent.v2 방식 선택 계약과 웹 변경 요청 (2026-10-23)

- 사용자 결정 / develop898cb64 기반. 계약 docs/web-agent-v2-contract.md: `GET /objectives`(agent-objectives.v1), v2 요청 `objective` 필수, v2 final의 `objective`·`squad.outfield_ovr/gk_ovr/total_score_units/total_score`·`rows[].score_units/score`. v1 요청·응답 bytes 유지.
- 서버 구현(feat/web-agent-v2): v2 요청/응답·`GET /objectives`·409·정책 설정 env. v1 사양 해시·응답 불변 확인, 합성25개·전체2,175 통과. 계약 §8. 병합 SHA는 PR 병합 후 이 기록을 기준으로 확인한다.
- WEB-V2-001(PR #157) 검토·병합: 파일 경계(frontend/와 WEB 항목)·계약 대조·최신 head CI 확인 후 2789463. 제안 반영(fix/v2-stage-order): 서버 DTO 단계 순서·중복 검사, 계약 §4·§9에 단계 값 의미·search_seconds 표기.
- 웹 담당 요청(WEB 후속): 방식 목록 조회·선택 UI(기본 OVR·사용 가능 방식만), v2 파서와 점수/단계/정책·실험 표시, v1 파서 유지. 실제 연결 전 서버 구현 PR SHA를 이 기록에서 확인한다. 통합 담당은 frontend/를 수정하지 않는다.

### INT-RD-PRICE-001 — 가격만 갱신하는 목록 실행과 파생 배치 (2026-10-26)

- 사용자 결정 / develop 490f7e7 기반. 수집기 `--prices-only`(능력치 요청 없음, `prices_collected`), `verify_realdata` 지원, `refresh_prices.py`(기준 카드·급여·강화 + 새 가격·자격, 제외 보고, 재생성 대조). 공급기·엔진·API·웹 계약 변경 없음. 실제 실행·DB·서비스 전환은 별도 승인. 상세 real-data-branch-design §12.23.

### INT-WEB-V2-002 — web-agent.v2 실제 관측 자료 E2E (2026-10-26)

- 사용자 승인 / develop 2379b59. 리버풀 재수집 `real-data-20261023-a`(1,656회 completed) 후 `observed-web-e2e-20261026-008`: 정적 빌드 웹(5173)→Agent 8001(파일 모드·정책 해시 지정)→qwen3:8b. 같은 문장으로 OVR·다요소 각 1회 optimal, 저장 final WebFinalV2 통과, 화면에 방식·실험 표시·점수·단계 요약 표시 확인.
- 웹 파일·WEB-* 기록은 바꾸지 않았다. 웹 자동 조회(`/health`·`/objectives`)는 각 3회였고 모델 호출이 아니다. 상세 docs/web-agent-v2-observed-e2e.md.

### WEB-V2-001 — web-agent.v2 방식 선택 화면·파서 (2026-10-23)

- 날짜/담당/ID: 2026-10-23 / 웹 / WEB-V2-001. INT-WEB-V2-001에 대한 응답. 상태: 구현·로컬 검증. 병합 아님(통합 담당이 검토·병합).
- 기준: develop `ced4573`(PR #156, 서버 v2 병합). 작업 브랜치 `feat/web-agent-v2-ui`, 별도 작업 트리. web-agent-v2-contract.md §2~§8, FRS/api/agent_contract.py·agent_events.py·agent_runtime.py·agent_app.py, tests/test_web_agent_v2.py를 읽기 전용으로 확인했다.
- 변경(frontend/와 이 항목만):
  1. `contracts/agentObjectives.ts`: `GET /objectives`(agent-objectives.v1) 엄격 파서. 두 방식 각1회, 기본 `ovr`, available⇔사유 없음, OVR은 정책·설정 없음·`agent_unavailable`만, 다요소는 설정 필수·사용 가능일 때만 정책, `agent_unavailable`⇔HTTP 503. `/health`(agent-health.v2) 처리는 그대로다.
  2. `contracts/webAgentV2.ts`: 서버 WebFinalV2처럼 v2 필드를 떼어 v1 `parseFinal`을 그대로 거친 뒤 점수 표기(`score`=`score_units`의 BigInt 두 자리 표기)·행 합계·`total_score`·GK 1명/`gk_ovr`·필드+GK=OVR 합·방식별 정책/단계·비성공 단계 없음·다요소 성공 단계3개를 검사한다. 모르는 필드는 거부한다. envelope도 `web-agent.v2`만 받는다. v1 파서는 envelope 공통 함수로 나눈 것 외에 동작이 같다.
  3. 세션: 요청 버전에 맞는 파서를 쓰고, v2 final의 방식이 요청과 다르면 프로토콜 오류다. live 전송은 409 본문의 `detail.code`만 읽어 `objective_unavailable`과 그 밖의 409(사용 중)를 구분한다. 재시도·OVR 대체 전송 없음.
  4. 화면: 추천 방식 선택(기본 OVR, 사용 불가 방식은 끄고 사유 표시, 다요소는 "실험"·정책 ID·해시 앞자리·고정 탐색 설정 표시). 고른 방식이 목록에서 사용 불가가 되면 선택을 바꾸지 않고 보내기를 막는다. 목록 조회 실패도 보내기를 막는다. 결과에 방식·정책, 필드/GK OVR 합, 다요소일 때만 선수별 점수 열·합계(서버 문자열), 단계 요약(필드 OVR 최대·GK OVR·다요소 합, 최적 확인/시간 내 미확정/실행 안 함)을 보인다. OVR 표시·만료·관측/합성 문구는 유지한다.
  5. 앱의 실제·모의 요청을 v2로 바꿨다. 이 때문에 기존 화면 테스트 중 v1 envelope를 직접 보내던 것과 v1 기록을 화면에 재생하던 것은 v2 envelope·v2 기록으로 옮겼다. v1 파서·세션·health·거절 테스트는 그대로 통과한다.
  6. 대조 기록: `frontend/tests/fixtures/generate_backend_v2_fixture.py`가 실제 앱을 TestClient·합성 리그·선택 대역·저장소 예제 정책으로 호출한다(소켓 차단, 양발·신체는 tests/test_web_agent_v2.py와 같은 가상 값). SSE10·거절5(409 objective_unavailable 2·422 3)·/objectives5건, 두 번 생성한 바이트가 같다. 모의 자료의 다요소 점수·정책 ID·해시는 가상 값이다.
- 웹 쪽 해석(서버 DTO보다 좁게 받는 부분): 다요소 성공의 단계 이름이 `outfield_ovr→gk_ovr→multi_factor` 순서여야 한다(서버 DTO는 개수만 검사, solver·테스트는 이 순서). 목록의 `default`는 `ovr`만 받는다. 단계 값은 그 단계의 목표값으로 보고 최종 합과 대조하지 않는다(기록에서 필드 단계1023·최종 필드1020처럼 다를 수 있음).
- 통합 담당에게 제안(서버 수정 요청 아님, 필요 시 판단): 단계 순서·이름 중복을 서버 DTO에서도 검사하면 양쪽 검사가 같아진다. 계약 문서에 "단계 값은 단계 시점 값이며 최종 합과 다를 수 있음"과 `parameters.search_seconds`가 실수(30.0)로 직렬화됨을 적어 두면 좋다. 서버 계약의 오류는 찾지 못했다.
- 검증(로컬, ced4573 기준): Node 22.23.3·npm 10.9.9(Homebrew node@22, CI 고정값과 같음)로 `npm ci`·typecheck·Vitest 8개 파일 245개(기존129 유지·조정 + 신규116)·build 통과. lock·engines 변경 없음. 루트 Python 3.11.15 pytest 2,175개·`ruff check`·`ruff format --check` 통과(새 생성기 포함). 미실행: 실제 서버·모델·브라우저 E2E, headless 화면 확인, PR의 원격 CI(PR에서 확인).
- 영향 경로·호환성: frontend/ 하위와 이 WEB-V2-001 항목만 변경. FRS/·tests/·scripts/·CI·Docker·루트 설정·frontend/AGENTS.md·설계 문서·다른 WEB/INT 항목 변경 없음. 이전 서버(`/objectives` 없음)에 연결하면 목록 확인 실패로 보내기를 막는다(v1 대체 전송 없음).
- 다음 담당: 통합 담당. PR 검토·CI 확인·병합, 필요하면 위 제안 반영. 실제 관측 모드 연결 확인은 별도 실행 범위다.

### INT-MF3-004 — GK 우선 모드 지연 단축 (2026-10-23)

- 사용자 요청. 프로파일 후 정책 해시 캐시·검증 정책 점수 경로·이 모드만 probing 0. 지배 후보 제거·선형/생략 가격 상한·at-most-one·멀티스레드·대칭 끄기는 효과 없음 또는 불안정으로 미채택.
- 9개 조건 결과 값 동일, 기준 3클럽 전체 시간 약 절반. OVR 모드 설정·결과 불변. 계약 §9. 독립 검증의 이중 재읽기는 유지.

### INT-MF3-003 — 실데이터 비교와 GK 양보폭·탐색 시간 결정 (2026-10-23)

- 실데이터 오프라인 비교 mf3-real-compare-20261023-001(읽기 전용·소켓 차단·해시 불변): 필드 고정 GK 단계가 GK OVR 66~93으로 떨어지고 10초 내 단계 미완료. 진단 교환 곡선 제시 후 사용자 결정: GK 단계 필드≥F*−15 안 GK 최대(동점 필드 최대), 다요소 허용폭 기준을 그 필드값으로, 이 모드만 30초.
- 계약 §1~3·§7 갱신. 구현·재비교는 별도 기능 PR.
- 구현(feat/gk-exchange-stage): 합성35개·전체pytest2,148·Ruff 통과, 재비교002 3클럽 모두 최적·GK 122~125·필드 +4~+10. 계약 §8. API/웹 노출·기본 모드·가중치·새 수집·모델·DB 쓰기·배포 없음.

### INT-MF3-002 — 필드 우선·GK 단계·다요소 보조 목적 결정 (2026-10-23)

- 사용자 결정 / develop92b5ec2 기반. MF-2 파일럿 결과를 근거 범위(OVR 근접 쌍)로 해석해 다요소를 OVR 근접 해 사이의 보조 기준으로 쓴다. GK는 사용자 운용(필드 우선, 남은 급여로 GK)에 맞춰 단계로 분리한다. 허용폭 필드합 −5·GK −2, 마지막 단계 사용액 최대.
- MF3-D1 명시 core-stat-foot 정책, D2 OVR 없는 후보 제외 유지, D3/D4 위 4단계 사전식 목적, D5 wire 미노출, D6 엔진·검증·합성까지·명시 선택만. 계약 docs/mf3-gk-priority-objective.md. 구현은 별도 기능 PR.
- 실제 관측 비교·API/웹 노출·기본 모드 변경·가중치 조정·새 수집·모델·DB 쓰기·배포 없음.
- 구현(feat/gk-priority-objective): 목적 모듈·스냅샷/검증기/탐색기 연결·합성32개·전체pytest2,145·Ruff 통과. OVR 모드 bytes/사양/dump 불변, 코드 출력은 다른 목적 거부. 상세 계약 §6.

### INT-MF3-001 — 다요소 엔진 연결 전 영향 분석 (2026-10-23)

- 사용자 요청 / 기준 develop6446504ce4cb42614b2ff2de21df1a054ca24f2d. MF-2 실제 선호 평가는 다른 담당이 수행하며 자료/판단/보고서를 열거나 수정하지 않는다. [영향 분석](multi-factor-integration-impact.md)에 현재 사실·제안·결정 대기를 나눠 기록한다. 상대 수신/확인을 주장하지 않는다.
- 스냅샷/후보·주/가격 보조 목적·성능 탐욕·경계/간극·독립 검증·버전 전파·build/Agent·코드 출력/HTTP/SSE/MCP·웹 parser/표시·합성 생성/전수 오라클의 변경 지점을 현재 코드와 대조했다. 기존 OVR 계약과0.5단위 웹 경계에 MF-1의0.01점 값을 그대로 넣을 수 없으며, 벤치마크 능력치/합성 Agent 양발 준비가 별도임을 확인했다.
- MF3-D1~D6은 정책/체형·OVR 없는 후보·주 목적/역할 합산·가격 동점·wire 범위·적용/실행의 미확정 목록이다. 새 결정 채택·가중치 조정·MF-3 구현으로 표시하지 않는다. 선행 결정별 구현 순서와 합성 회귀 행렬은 제안이다.
- 문서·링크·소스 심볼/경로·diff·기능 파일 무변경을 확인한다. 로컬 기능 테스트/엔진/벤치마크는 문서 변경이라 실행하지 않는다. 실제 관측/모델/DB/.env 미조회, 새 수집·모델/metadata·학습·DB 쓰기·서버/브라우저·배포0. 기존 운영/잠금/기한·1-D/F 미완료·타 담당·master#143 초안/충돌은 보존한다. 최신 문서 PR CI/병합은 실제 상태로 따로 확인한다.

### INT-SCORE-006 — MF-2 파일럿 사람 판단 가져오기·평가 (2026-10-23)

- 사용자 판단 / develop6446504 기준. `judge-01`의 24쌍 판단을 가져와 기존 평가기로 측정했다. 첫 파일은 `st-02` 근거 누락으로 거부됐고, 평가 전 사용자가 그 쌍을 다시 판단한 파일(`f1b4044f…`)을 사용했다. 거부 파일을 보존했다.
- 판단 후 세트 `b7b4e02a…`, 대기0. 보류8: 다요소6/8·OVR2/8, 조정16: 다요소14/16·OVR7/16. 약발 제거11/16·주력 제거12/16. `passed=null`·기준 없음. OVR 근접 쌍만 고른 선택 편향·판단자1명·프로필별 보류1쌍 제한을 유지한다.
- 가중치 조정·운영 승격·MF-3·새 수집·모델·DB 쓰기·배포 없음. 쌍별 자료·판단·보고서는 Git 제외 로컬. 상세 multi-factor-preference-pilot.md §7.

### INT-SCORE-005 — MF-2 판단 양식의 수치 비교 개선 (2026-10-22)

- 사용자 요청 / develop3d112bd 기반. 같은 항목의 A/B·차이(A−B)를 한 행에 정렬하고 기존 키워드 사전의 한글 이름·같은 색의 수치 강조·신체 비강조·그룹별 반응형 표·쌍 이동을 제공한다. 로컬 HTML 템플릿만 분리하며 서비스 frontend/·API/wire·운영 점수는 유지한다.
- 기존 브라우저 저장 키·입력 이름·판단 파일 계약·시점을 유지한다. 실제24쌍의 form.html만 같은 경로로 갱신하고 원본과 별도 영수증을 보존했다. 기존JSON5개·세트44becdaf·쌍/A/B/정책은 불변이다. 실제 판단을 작성하지 않았으며 선호 평가·가중치 조정은 실행하지 않았다.
- 합성 회귀3개 추가·전체pytest2,113(32.93초/4worker)·Ruff lint/format281파일·diff 검사 통과. 합성 브라우저와 jsdom에서 기존 임시 입력 복원·쌍 이동/경계·시점·부분 저장→가져오기(2판단/22대기)를 확인했다. 실제 자료·판단·상세 영수증은 Git 제외 로컬에만 둔다. MF-3·새 수집·모델·DB·기존 서버 교체·배포·master#143 병합 없음.

### INT-SCORE-004 — MF-2 실제 선호 평가 결정·준비 (2026-10-22)

- 통합 / 사용자 결정: MF2-D1~D6 모두 권장안(배치 b·원래 유효 구간, core-stat-foot, 24쌍·사용자 단독·규칙 추출 후 검토, 프로필별 2:1·시드123, 현재 지표, 측정만, ability만). 기준 develop b568efbacc50a8d1c4bb2f541c4de4e5aca272a4. docs/multi-factor-preference-pilot.md에 결정·도구·실제 준비 결과·판단 방법을 기록한다.
- FRS/evaluation/preference_prep.py에 명시 선정 규칙(mf-pair-selection.v1)·결정적 쌍 추출·블라인드 판단 양식·판단 파일(mf-judgment-sheet.v1) 가져오기를 추가하고, 평가기의 필드 감사를 field_issues로 분리했다(예제 보고서 해시 불변). 다요소 점수는 선정에 쓰지 않는다.
- 실제 준비: real-data-20261022-b 읽기 전용, 24쌍·인물48·조정16/보류8·필드 문제0, 판단 전 세트44becdaf. 쌍별 OVR/점수는 판단자인 사용자에게 공개하지 않았다. 사람 판단 없음, 실제 일치율 미평가. 상세 자료는 Git 제외 artifacts/multi-factor-evaluation/mf2-pilot-20261022-b.
- 검증: 신규21/전체pytest2,110·Ruff lint·format283파일·환경/pip 통과, 합성 양식 jsdom 저장→가져오기 확인. 최신 head CI/PR은 실제 상태로 확인한다. 웹·frontend/·WEB-*·운영 엔진/API/MCP 변경 없음, 상대 수신 주장 없음. 수집·모델·DB 쓰기·학습·서버·배포0, 관측 상태/기한·종료 실행·타 담당 체크아웃·master PR#143 보존.

### INT-CI-001 — 웹 타입·테스트·빌드 자동 검증 (2026-10-22)

- 통합 / 사용자가 MF-2 실제 평가 준비를 다른 담당에게 맡겼음을 확인한 후 독립 웹 CI를 진행했다. 기준 developb568efbacc50a8d1c4bb2f541c4de4e5aca272a4의 공용 기록/웹 설계도 확인. docs/frontend-ci.md에 기존 미구축 상태의 후속과 검증 한계를 기록한다.
- 새 frontend.yml은 기존 Python CI와 같은 세 대상 PR/push에서 Node22.23.3/npm10.9.9·lock 설치·타입 검사·테스트·빌드를 수행한다. checkout/setup-node는 SHA 고정, contents:read·10분·npm lock 캐시이며 기존 Python workflow는 유지한다.
- 로컬 웹 타입/129테스트/빌드, 전체pytest2,089(35.17초/4worker)·Ruff lint/format278·환경/pip·문서 링크, YAML 이벤트/작업 경로/캐시/SHA/실패 정책을 확인했다. 최신 head의 실제 Python/웹 CI 결과는 PR에서 확인한다.
- frontend 문서/지침의 CI 상태만 갱신하고 웹 앱·package/lock·API/엔진·MF-2/3·WEB-*는 수정하지 않는다. 경로 보호/브랜치 보호 설정·실모델·브라우저·DB·수집·배포는 포함하지 않으며 상대 수신/확인을 주장하지 않는다. master#143 초안/충돌·소진 승인·기존 자료/기한·타 담당은 보존한다.

### INT-SCORE-003 — MF-2 선호 평가 계약·도구 (2026-10-22)

- 통합 / 사용자 MF-2 진행 요청, 기준 develop77e4fe2079675c16ffb51702e62308bea7f243c0(#141·#142 병합 후)과 INT-SCORE-001/002 확인. docs/multi-factor-preference-evaluation.md에 코드·설계 차이 검토, 세트/보고서 계약, 사용법, 결정 대기 MF2-D1~D6을 기록한다.
- FRS/evaluation/multi_factor.py에 PreferenceSet(쌍·슬롯·관측 키·강화·배치/정책 버전·출처·판단·근거·판단자·성향·시점·조정/보류)·순수 평가기·오프라인 CLI를 추가했다. 정답은 판단 자료이며 scorer 출력으로 만들지 않는다. 사람/합성 판단·조정/보류 분할을 합치지 않고, 보류 평가용 사람 판단이 없으면 품질 not_evaluated, 기준 없음(criteria/passed=null)이다.
- 검증: 신규37/전체pytest2,089(32.92초/4worker)·Ruff lint·format280파일·환경/pip 통과. 합성 예제는 가상 카드8·합성 판단4건이며 실제 선호 일치율이 아니다. 최신 head CI/PR은 실제 상태로 확인한다.
- 운영 OVR scorer/스냅샷/CP-SAT/탐욕/독립 스쿼드 검증/Agent/API/MCP/웹 및 WEB-*·frontend/는 수정하지 않았다. 웹 영향 없음(새 wire 없음). 상대 수신/확인을 주장하지 않는다. 실자료/DB·모델/metadata·수집·학습·서버/브라우저·배포0, 이전 실행/잠금·관측 상태/기한·1-D/F 미완료·타 담당 체크아웃과 master PR#143 상태 보존.

### INT-SCORE-002 — MF-1 순수 다요소 scorer 구현 (2026-10-22)

- 통합 / 사용자 설계 기반 구현 요청, 기준 develop6c07be70bea0d3209d501bdab6e1ca6346f65367 및 INT-SCORE-001/웹 설계도 확인. 첫 증분은 명시 실험 정책·순수 계산·합성 검증이다. docs/multi-factor-performance-implementation.md에 입력/출력·검증·후속 경계를 기록한다.
- ScoringPolicy의 불변 중첩 입력/완전성/정규 해시, 명시 버전/슬롯 프로필, 기본5강+정확 강화 차이, 유리수/HALF_UP 정수 점수, 그룹/약발/명시 신체 선호·기여/원시 값·입력/관측 출처·제외 사유를 추가했다. 초안 수치는 명시 experimental JSON 예제로 제공하고 자동 로드/운영 채택하지 않는다.
- 신규155/전체pytest2,052(36.94초/4worker)·Ruff lint/format274(Python273·문서예제1)·환경/pip 통과. 예시6378/7369·범위/누락/기한·역할별 체형·변조/행 순서·수기 산술/반올림·입력 불변/I/O 부재를 확인했다. 최신 head CI/PR은 별도 확인하며 실제 선수 선호/추천 품질 검증으로 보고하지 않는다.
- 운영 OVR scorer/스냅샷/CP-SAT/탐욕/독립 스쿼드 검증/Agent/API/MCP/웹 및 WEB-*는 유지한다. 향후 새 목적/동점/출력 wire와 MF-2 비교 자료/판정은 별도 확정 범위다. 상대 수신/확인·정책 합의를 주장하지 않는다. 실자료/DB·모델/metadata·수집·서버/브라우저·배포0, 이전 실행/잠금·관측 상태/기한·1-D/F 미완료·타 담당 보존.

### INT-SCORE-001 — 다요소 선수 성능 평가 설계 (2026-10-22)

- 통합 / 기준 develop58c954e7a64753fda0e0dc7fbeca053f46472ed5의 공용 기록·웹 설계도·실제 코드를 확인했다. 사용자 요청은 약발·체형·주력·포지션별 핵심 능력치를 반영하는 평가의 설계다. docs/multi-factor-performance-design.md에 MF-0 초안을 작성한다.
- 현재 D7 OVR/2와 동점 예산 계약은 유지한다. 세부 능력치 중심 가중합·비선형 약발·신체 선호 함수·core/body 정책 분리·정수 점수·전수/선호 검증·이행은 제안이다. 사용자 방향 동의를 수치/품질 기준/구현 승인으로 확대하지 않는다.
- 웹 영향: 향후 새 점수·구성 근거·정책/프로필·합계 단위를 표시하려면 wire/출력 계약을 별도 확인해야 한다. 현행 web-agent.v1/healthv2·frontend/·WEB-*는 수정하지 않는다. 이 기록으로 상대 수신/확인이나 새 계약 합의를 주장하지 않는다.
- 현재 scorer/스냅샷/solver/validator/출력의 OVR 의존성을 함께 기록했다. 구현·실제 추천/관측 파일 읽기·수집·학습·모델/metadata·DB/서버/브라우저·배포는 실행하지 않는다. 과거 실행/잠금·자료 기한·1-D/F 미완료와 타 담당 체크아웃을 보존한다.
- 문서 로컬 링크·내부 합7개/프로필 합8개·34고유 키/20슬롯·약발표·가상6378/7369점수단위·Git diff 검증을 통과했다. 새 기능이 없어 로컬 기능 테스트는 미실행이며 PR CI의 기존 회귀 결과/병합 상태는 실제 확인 뒤 보고한다. 문서 병합은 미확정 점수 정책 채택을 뜻하지 않는다.

### INT-034 — W8 문서 Q&A·선택적 LangSmith 구현 (2026-10-21)

- 통합 / 사용자 확정 범위 구현·대역 검증. 별도 API·CLI, 기존 qwen3:8b와 로컬 검색을 사용한다. 새 실제 호출/전송은 아직 미실행이다.
- #95는 최신 head9468cb3/CI39552920296 성공 후4711d8f로 develop Squash·트리/메시지 확인·완료 브랜치 정리를 마쳤다. 현재 feat/document-rag-observability는 작업 중 들어온 문서#96/ecfb6fb까지 fast-forward했다. #96은 다른 실행 주체가 병합했다.
- FRS/knowledge/와 docs/knowledge/에 corpus hash·허용 구간, TF-IDF 검색, 단일 생성/출처 검증, 관측, 독립 HTTP/CLI, 고정7질문 평가를 추가했다. LangSmith SDK 실제 Client는 대역 전송으로 검증했다. 기본0회, 원문/답변/환경 metadata 제외, 전송 전 payload 재비교, 재시도/redirect0, pending/fsync/잠금을 유지한다.
- 검증: 신규91/전체 pytest1,662(60.48초), Ruff lint/format, 환경/pip 통과. 대역7/7은 실모델 지표가 아니다. 모델/metadata/LangSmith/서버/브라우저/수집0회. 기존 엔진/Agent/API/MCP/평가·frontend/·WEB-*·의존성/CI는 수정하지 않았다.
- 웹 전달: 독립 POST /knowledge/query·GET /health와 knowledge-answer.v1/knowledge-health.v1은 rag-langsmith-implementation.md에 명시했다. 기존 추천 SSE/DTO 변경 없음. 새 Q&A UI와 실제 브라우저 검증은 후속이며 상대 수신/동의를 주장하지 않는다.
- 사용자 지정 주 체크아웃.env의 LANGCHAIN_* 설정으로 미국 endpoint/FRS 프로젝트·키 보유를 값 노출 없이 확인했다. 파일 수정/복사 없음. 전송 미리보기와 상태최대2/추론7/LangSmith29요청 범위를 확인한 뒤 실제 실행한다.
- WEB-007은 별도 실데이터 설계로 남긴다. 이번 범위에서 수집/자격 계약을 변경하지 않고 과거24/25·원본/잠금·실데이터 미완료와5분 발표 일정을 보존한다. 새 실제 결과 후 보고/발표 자료를 갱신한다.

### INT-033 — W8 RAG·LangSmith 추가 경계 (2026-10-21)

- 통합 / 사용자 결정: RAG+LangSmith, 계정/API 키 보유. Multi-Agent는 이번 추가 범위에서 제외한다. 후속 답변으로 기존qwen3:8b·로컬검색의 별도 문서 Q&A API·CLI를 확정했다. 추천 자동 설명은 추가하지 않는다.
- WEB-006(#94)을 읽고 요청을 접수했다. 문서 diff/CI39550791870 확인 뒤dee6c46으로develop Squash·명시 메시지 확인. 웹 소스/WEB 기록은 변경하지 않는다. 상대 대화로 메시지 전송/수신을 주장하지 않는다.
- docs/rag-langsmith-contract.md에 corpus/검색/생성/근거·기존 추천 보호·명시 관측/최소 전송 초안과 W8-0~5 증분을 기록한다. 단순 검색/로컬 JSON을 RAG 생성/실제 LangSmith 연동 완료로 보고하지 않는다.
- 기존 langsmith0.14.11·명시 tracing off·로컬 모델을 확인했다. 두 작업 디렉터리에.env가 없고 실행 환경에도LangSmith key/endpoint/project 미설정임을 값 출력 없이 확인했다. 키를 채팅/커밋으로 받지 않는다.
- 새 실제 모델/metadata/외부 전송/서버/브라우저/수집 없음. 기능·평가 결과는 후속이며 기존25문장/잠금·실데이터 상태·5분 발표 일정을 보존한다.

### INT-032 — W7 PPTX·5분 발표 자료 (2026-10-21)

- 통합 / 사용자확정:10/22(목)13:00 KST 시작·5분·PPTX.7장/300초는이형식에맞춘편집구성이다. 이전발표형식/시각미정중이번결정을해제한다.
- #91은head894fb84/CI39546597140 성공 뒤b46e32b로develop Squash·메시지/트리확인·로컬/원격브랜치정리완료. master#90은별도실행주체가392211a로병합. 이대화의master병합/배포없음.
- 발표구성/대본/출처/로컬PPTX위치·해시는presentation-5min.md. 실제24/25·모델15/16·N01합계·M02실패와합성한계를유지하고노트에근거를기록했다. PPTX구조/글꼴·재가져오기/7장렌더를확인했다. PowerPoint앱검증은미실행이다.
- docs/루트README/AGENTS만변경하고웹/WEB-*·엔진/Agent/API/평가코드·고정원문/정답/잠금을보존한다. 새모델/metadata/서버/브라우저/수집·업로드/외부제출/발표/배포0. 로컬기능테스트미실행(문서/산출물만), 문서PR CI는실제결과를확인한다.
- 웹담당의새변경요청없음. INT-031의frontend README 초기상태문구확인요청은남겨두며상대수신/수정을확인했다고주장하지않는다. W7은자료준비까지로실제제출/발표완료가아니며1-D/F·호출소진은유지한다.

### INT-031 — W7 제출용 보고서·재현 안내 (2026-10-21)

- 통합 / 기존 로드맵의 후속 문서 정리. 새 제품 기능/실행/정책 결정이 아니다. 기준develop8221e6d(#89), docs/submission-report-and-demo-guide. #89는head69d1793/CI39545826615 성공 뒤8221e6d811e92aeff50fcd77da7397e588284a71로Squash·메시지/트리 확인·완료 브랜치 로컬/원격 정리 완료. master 검토 PR#90 생성, 별도 요청 없는 master 병합/배포 없음.
- ai-mini-project-results.md에목표/책임 분리·아키텍처·기존/신규 자산·대역25/25/실모델24/25·모델 대상15/16·M02 안전 차단과명확화 실패·지연/토큰·미구현 범위를 정리했다. demo-reproduction-guide.md에는추가 모델 요청 없는검사/대역재현과저장된실제결과·모의UI/실제연결의구분을 적었다. root README의과거API/웹미완료 표현도현재확인된상태로바로잡았다.
- 실제 모델/metadata/서버/브라우저/설치/수집/업로드/외부제출을새로실행하지 않았다. docs와루트README만수정하며코드/웹/WEB-*·원본/잠금을보존한다. 문서개수·로컬링크/명령/실측분모·Git diff를검토하고문서 PR CI는실제결과를확인한다. 로컬기능테스트미실행(문서만).
- 웹 담당 공유: frontend/README.md 상단의최초 “API/SSE가아직없음” 문구가후속 INT-023~030 및실제코드와다르다. 웹 담당 소유권을지켜수정하지 않았으며향후문서정리시확인요청으로남긴다. 메시지전송/수신·상대수정을확인했다고주장하지않는다.
- W7은보고서/안내준비까지다. PPT·녹화·발표시각/형식·외부제출/등록·새라이브실행·배포는미완료/미정, 실제호출승인은소진됐다. 실데이터1-D/F 상태와10/22 13:00 KST 마감을유지한다.

### INT-030 — W6 실모델 실행기·새1회 결과 (2026-10-21)

- 통합 / 사용자 승인·구현·실패 포함 측정. 기준develop7a1c93f(#87), feat/real-model-agent-evaluation. #87은head38b628bf/CI39521655518 성공 뒤7a1c93f로Squash·메시지/트리 확인·완료 브랜치 정리했다. 생성한master PR#88은별도 실행 주체가467af76로 병합한 사실을 확인했으며 이 대화에서master병합을 실행하지 않았다.
- 사용자 승인:실모델 실행기+합성 검증 후고정25문장·qwen3:8b 새1회, 준비9개 미호출·최대16추론/2상태·순차/각120초·재시도/다운로드/외부 전송 없음·서버/연결 오류 즉시 중단·로컬 보존·필요 시Ollama 시작/이번 서버 종료. 새승인 루트와실행ID는stage-w6-model-evaluation.md.
- FRS/evaluation/model.py의계획/소스 불변·독립 사전 증명·전송 전 pending/fsync·상한/소진 잠금·실제 t0/응답 시계·보고서를 구현했다. 기존대역 실행기/agent/core/api/mcp/웹/WEB-*·의존성/CI·고정 코퍼스는수정하지 않았다.
- 실행 소스056b0ea에서상태2·추론16회로completed. 스키마16/16·모델 근거/의미15/16·전체E2E24/25·정상11명8/8·해없음3/3·준비차단9/9. M02가급여ID를예산에도배정해field_mismatch로거부/자료읽기0, 기대명확화에실패한것으로채점했다. 추가호출/정답·프롬프트 조정 없음.
- 신규17개/전체pytest1,570·Ruff/환경/pip를실행전에통과했다. 실제 응답 원본을커밋하지않고M02 오류구조의합성회귀1개를추가했다. 최종신규18/전체pytest1,571·Ruff통과. 최신head CI·develop병합·브랜치정리·master기능묶음PR은실제상태를확인한다. 이번Ollama만종료하고11434 listener없음확인. 승인소진/잠금·원본보존/자동재시작금지.
- 웹변경/상주API/외부업로드·수집 없음·상대수신주장없음. W7 제출자료/시연·발표시각 미정/마감10/22 13:00 KST·실데이터1-D/F 미완료 유지.

### INT-029 — W6 평가 코드·합성 대역 검증 (2026-10-21)

- 통합 / 사용자 승인·구현·합성 검증. 문서#86은 최종head20cf4dd/CI39519844754 성공 뒤developc0d2f04로 Squash 병합·메시지/트리/완료 브랜치 로컬·원격 정리 확인. 현재feat/offline-agent-evaluation은c0d2f04 기준이다.
- 사용자 선택: 외부 요청 없이25문장 평가 실행기·합성 테스트·로컬 보고서 생성. FRS/evaluation의 고정 JSON/문서 SHA·독립 근거·정답ID 선택 대역·사전11명/양수하한 증명·기존 그래프/엔진/출력 투영·독립 채점/보고서 구현. 기존 core/agent/api/mcp·웹/WEB-*·의존성·CI 변경 없음.
- 최종w6-offline-20261021-003:대역25/25·선택16/16·정상 유효11명8/8·해없음3/3·준비차단9/9. 초기001의 급여0 구간 선택 오류24/25와002는 보존했고 원문/정답은 바꾸지 않았다. 모델/HTTP/넥슨/업로드0·토큰/실제 모델 의미·지연 미측정.
- 신규61/전체pytest1,553개·Ruff·환경/pip 통과. 표/조건/상태/기한 변조·선택 실패·만료·중단/미실행 고정 분모·N/A·덮어쓰기 금지 검증. 문서/원본 해시·명시 시각/자료·제한은stage-w6-evaluation-implementation.md.
- 웹 wire/화면 변경 요청 없음·상대 수신/검증 주장 없음. 마감10/22 13:00 KST·발표 시각 미정/실데이터1-D/F 미완료 유지. 최신head CI/develop Squash·완료 브랜치 정리·기능묶음master PR은 실제 결과를 확인한다. 실모델 평가/호출은 별도 범위다.

### INT-028 — W6 사전 정답·지표·실제 마감 (2026-10-21)

- 통합 / 사용자 결정·문서 고정. 기준develop83c7eed(#84)/docs/agent-evaluation-contract. W5 최종head0f51b5b/CI39518543150 성공 후83c7eed로 Squash 병합·메시지/트리 확인·완료 브랜치 로컬/원격 정리를 마쳤다. master 대상#85는 다른 실행 주체가2026-10-21 09:08:43 KST에7bcdf9a566a1488867202d4f743d523959e2ecc3로 병합한 사실을 확인했다. 이번 대화에서 master 병합을 실행하지 않았다.
- 사용자 답변: 정상8/해없음3/미지원5/필수누락4/모호·금액·정정5의25문장·사전 정답·지표 계약부터 문서화. 통과율 목표90%/85%는 보류. “내일 오후1시”는2026-10-22 13:00 KST 완료·제출 준비 마감이며 실제 발표 시각/외부 제출 절차는 미확정이다.
- stage-w6-evaluation-cases.md·stage-w6-evaluation-contract.md에 정답5조건·구간/사유·차단 단계·정적 합성 자료 경계·분모/미실행/대역 구분·후속 일정 고정. 준비 차단9개/선택 대상16개는 산정이며 새 호출 승인이 아니다.
- 영향은문서/설계 결정·검증 로그·인수인계뿐. 엔진/Agent/API/웹/WEB-*·종료 실행·사용자 파일 보존. 웹 wire/화면 변경 요청과 상대 수신 주장 없음. 이번 평가 코드/실제 모델·메타데이터/엔진/자료 생성/외부 업로드0.
- 검증:25개 고유ID·그룹 수·내용/링크·diff/보호 경로 확인. 로컬 기능 테스트 미실행(문서만). 문서 PR 최신CI/병합 결과는 완료 후 확인한다. 다음 구현/실제 호출 범위는 별도이며 발표 시각도 미정이다.

### INT-027 — W5 로컬 stdio 구현·합성 대조 (2026-10-21)

- 통합 / 구현·합성 검증. 계약#82는 head7abfd24/CI39516249397 성공 후develop45d518a로 Squash 병합·메시지/트리 확인·완료 브랜치 정리. feat/local-mcp-tools는 최신 계약을 반영했다. #81은 별도 실행 주체가 masterf409db5로 병합한 사실을 확인했고 이 대화에서 master 병합을 실행하지 않았다.
- FRS/mcp의 엄격 mcp-build.v1·ID/원문·고정 합성 context·Tool1/Resource/Prompt·단일 worker/lease·stdio CLI/단일 전송 client를 구현했다. 기존 HTTP/core/graph/presentation·웹/WEB-* 보존, 환경 import 목록과 고정 SDK/전이 의존성만 추가했다. 이후 upstream develop8e4dee9/웹#83을 그대로 병합하고 Node22 타입/웹108테스트/빌드·Python1,492개를 통합 상태로 재검증했다.
- 신규52/전체pytest1,492·Ruff/환경/pip 통과. 실제stdio12개(정상9·누락/충돌2·미지원1)와 직접 결과 전체 일치·프로토콜2026-07-28·subprocess EOF 정상 종료. 취소/실제종료까지busy·마지막 만료·큰수/변조·SDK HEADER_MISMATCH 재전송 없음 확인. stage-w5-mcp-implementation.md에 실행/해시/한계를 기록했다.
- 모델/HTTP/넥슨·호스트 등록/지속서버/외부tracing0. Prompt는 후보 제공이며 실제 LLM tool-use가 아니다. 웹은 기존 web-agent.v0 HTTP 그대로이며 주소/화면 변경 요청 없음. 실제 모델 정확도/일반 MCP host/운영 SLA·W6 완료 주장 없음.
- 최신 기능 PR CI/develop Squash/완료 브랜치 정리·master 기능 묶음 PR은 실제 결과를 확인한다. 상대 수신/검증을 대신 주장하지 않는다.

### INT-026 — W5 로컬 MCP 계약 확정 (2026-10-21)

- 통합 / 계약·사용자 결정. 기준 developc0c47bef(#80), docs/mcp-integration-contract. #80은 headdebdacd/CI39514966847 성공 후c0c47bef로 Squash 병합·표기/트리 확인·완료 브랜치 정리했고 기능 묶음#81 생성까지 완료했다.
- 사용자 승인: stdio·공식SDK2.3.0 호환/고정·build_squad Tool/지원 Resource/후보 선택 Prompt·합성 직접/MCP 대조. 원문+candidate-selection.v1→서버 registry검증/고정 context→mcp-build.v1, 동시1/대기0/150초/재시도·직접fallback0/실제 작업 종료까지 슬롯·ID상관관계만.
- 이번 문서 PR은 계약/최신 로드맵 정리다. SDK 설치/서버/실제 프로토콜 검증 완료가 아니다. 다음 별도 기능 PR에서 기존 엔진/그래프를 재사용하며 HTTP/웹/WEB-*·실데이터/과거실행은 보존한다.
- 실제 모델/호스트 등록/HTTP MCP/배포/외부 tracing/새 수집 제외. 현재 웹 wire나 실제 연결 주소 변경 요청 없음. 공식SDK v2/배포 metadata 확인 근거와 잠금/취소 검증 계획은 stage-w5-mcp-contract.md.

### INT-025 — 실제 브라우저3사례·임시 서버 종료 (2026-10-21)

- 통합 / 실제 소량 검증. API#79는 head09b744a/CI39514039395 성공 후develop00623baa로 Squash 병합·원문/트리 확인·완료 브랜치 로컬/원격 삭제. 웹 PR#75/#78 포함·WEB-004 계약 유지. 웹/WEB-*·엔진/Agent 소스 수정 없음.
- 사용자 승인001은 상태1회 연결 거부·추론0/브라우저0에서 중단. 이후 Ollama 시작/새002를 별도 승인받아 상태2/추론3·실제 브라우저POST3회 완료, 원래001/잠금 보존·재시도0. Node22.23.3/기존 lock npm ci·타입/87테스트/빌드 통과.
- web-agent.v0/실제 연결127.0.0.1:5173→8001→qwen3:8b/명시 digest·새 합성 배치·시각에서 정상optimal11명·누락/충돌명확화·이전 표 제거를 확인했다. 실제 SSE 무호출3/3 검사와 실행 중 AX/PNG 수동 화면 확인을 구분한다. AX 저장본은 diff뿐인 한계도 agent-browser-e2e.md에 기록했다.
- 검증 뒤 이번에 시작한 Ollama11434/Agent8001/Vite5173·임시 탭을 종료하고 listener 부재 확인. 모델/배치 자동 선택·다운로드/외부전송/넥슨0·두 승인 종료/재사용 금지. 지속 데모 서버 준비 완료가 아니다.
- 웹 공유 기준은 develop00623baa/API#79 및 agent-browser-e2e.md다. 새 웹 소스 변경 요청 없음. fixture 재생성/웹 추가 기능/CI·경로 보호는 별도 후속이며 상대 수신/검증을 대신 주장하지 않는다. master에는 기능 묶음 PR만 생성·병합/배포하지 않는다.

### INT-024 — W4-2 실제 모델 ASGI 결과와 재개 (2026-10-21)

- 통합 / 실제 실행2026-10-20·재개 기록2026-10-21. 사용자 승인 agent-api-e2e-20261020-001, 상태2회·추론3회 사용·잠금/원본 보존·추가 호출0. 실제 모델qwen3:8b/고정digest와 합성 배치·관측 시각은 synthetic-agent-api.md에 기록했다.
- 정상optimal11명·급여 누락/예산 충돌needs_clarification. 최초 검사기 급여 int/문자열 비교 실패 manifest 보존, 저장 응답만 계약 타입으로 검증해3/3 통과. 모델/제품 오류를 숨기기 위해 재시도하거나 결과를 고치지 않았다.
- 최신 develop d337535의 WEB-004/PR#78 반영 후 저장 실제3스트림/12이벤트가 TS파서 통과(Node24.19.0). 웹 코드/WEB-* 변경 없이 읽기 전용 대조. 선택 issue.span/coverage 제안 철회는 WEB-004를 확인했으며 백엔드 wire 추가 없음.
- 이번 PR은 HTTP 앱 구현과 실제 ASGI 검증까지다. 8001 상주 서버·브라우저 live 연결/신규 넥슨 수집0. VITE_FRS_API_BASE_URL=http://127.0.0.1:8001은 앱을 새 승인 범위로 실제 시작한 뒤 사용한다. 기존 mock을 live로 표시하지 않는다.
- 합성/실모델 제한·검사기 오류·해시·후속은 synthetic-agent-api.md. 이전 INT-023의 실제 실행 대기 상태는 이 결과가 대체한다. 병합 SHA·CI는 PR의 실제 결과를 따른다. 상대 확인/메시지 전송 주장 없음.

### INT-023 — W4-2 합성 Agent HTTP/SSE 앱 (2026-10-20)

- 통합 / 구현·합성 검증. 기준 develop0d9f9a3(#77), feat/synthetic-agent-api. #77은 head3d0147c/CI39391464235 성공 후0d9f9a3로 Squash 병합·메시지/트리 확인·완료 브랜치 로컬/원격 삭제.
- 구현: 별도 FRS.api.agent_app 앱, GET /health·POST /recommend/squad/stream. wire web-agent.v0, health agent-health.v1. origin2개/credentialsfalse·64KiB/ID/150초·단일실행/409·보수적 중단. 기존 core/graph/presentation/API8000/웹·WEB-* 보존.
- 요청별 worker/lease·후속 검사와 실제 Future 완료 기반 슬롯 해제, 캐시한 시작 메타데이터 기반 health/미검증·만료503, 명시 설정/합성 배치·시각 고정. 실제 시작 시 상태 조회2회가 있으므로 별도 실행 범위 확인 필요.
- 검증: 신규31개/전체pytest1,440개·Ruff·환경/pip 통과. ASGI2.4 끊김/기한 후409유지·후속 자료 차단·전송 전 만료/헤더 실패·모델 오류를 대역으로 검증. 실제 ASGI9스트림/36이벤트 TS파서 통과(Node24.19.0). 원문/큰수/단일terminal 유지.
- 웹 공유: 백엔드 wire 구현/합성 대조 기준은 이 PR 병합 SHA부터다. VITE_FRS_API_BASE_URL 후보는 http://127.0.0.1:8001이나 아직 상주 서버/모델 E2E를 실행하지 않아 연결 준비 완료가 아니다. 기존 mock을 실제 성공으로 위장하지 않는다. 보호 코드 수정 요청 없음·상대 수신/검증 주장 없음.
- 실제 Nexon/Ollama 요청0회. 정상/누락/충돌의 새 소량 실제 모델 E2E(최대2상태+3추론)는 별도 질문 대기이며 답변 전 실행하지 않는다. 상세 synthetic-agent-api.md.

### INT-022 — W4-1 웹 경계 순수 코드 (2026-10-20)

- 통합 / 구현·합성 검증. 기준 develop53446d6(#76), feat/agent-web-contract. 정책 #76은 headebe7fe3/CI39390911643 성공 후53446d6로 Squash 병합·메시지/트리 확인.
- DTO/원문·준비/정규화 투영·안전한 선택 오류·명시 버전/모델 출처·불변 bytes/최종 만료·64KiB 엄격 요청·요청별 SSE를 추가. 기존 core/graph/presentation·웹/WEB-* 변경 없음.
- 신규55개/전체pytest1,409개·Ruff·환경/pip 통과. TS parser 읽기 전용 대조는12final/42envelope·추가필드12거부 통과(번들Node24.19.0). 전체 웹 빌드/브라우저/실제 HTTP·모델 E2E 아님.
- 후속 사용자 확정: 8001 GET /health는 설정/합성 유효기간/시작 시 모델명·digest·검증 시각을 표시, 미검증·만료503·조회마다 모델 HTTP 없음. 실제 상태 확인/서버 실행은 별도 범위.
- 다음: 최신 head CI/develop 병합 후 HTTP 앱 수명주기/동시성·기한/연결 종료를 대역으로 구현. 실제주소 준비·웹 live 연결 완료 아님. 상세 agent-web-contract-implementation.md.

### INT-021 — 웹 경계 구현 재개·HTTP 정책 확정 (2026-10-20)

- 통합 / 상태: 사용자 결정·계약. 기준 develop b82e1c9(#74), docs/agent-http-runtime-policy.
- 사용자 다음 단계 요청으로 DTO/준비 사유·결과 투영/요청·SSE 직렬화·합성 검증부터 구현. 기존 core/graph/presentation·웹/WEB-*는 보존한다.
- 후속 확정: localhost:5173/127.0.0.1:5173 두 HTTP origin·credentials=false, ID ASCII 영숫자/-/_ 1~64자·64KiB, 전체 응답150초·진행 작업 종료까지 슬롯 보유. 새 실제 호출/서버 실행 승인은 아님.
- 실제 HTTP 앱/취소·readiness/웹 합성 계약 검증은 후속. 기존 v0 strict 필드를 기준으로 구현하며 실행하지 않은 진행/모델·단계를 사용으로 표시하지 않는다.
- 문서 내용/링크/diff 검토. 기능 테스트 재실행 없음(본 PR은 문서만). 모델/메타데이터·넥슨 요청0. 구현/검증 완료와 구분한다.

### INT-020 — 모델 채택·HTTP/SSE 경계 설계 (2026-10-20)

- 통합 / 상태: 사용자 결정·문서 설계. 기준 develop7c56bbc(#72), docs/agent-http-sse-contract. C4는 headc0cadee/CI39386783038 성공 후7c56bbc로 Squash 병합하고 최종 표기/트리 확인·완료 브랜치 로컬/원격 삭제.
- 사용자 확정: qwen3:8b를 첫 정형 입력 데모 추출로 채택. 다음은 HTTP/SSE 설계만이며 API 코드/새 모델 호출/웹 수정 제외.
- WEB-002의 strict v0/seq0/terminal/문자열 수치/상태 불변 조건을 실제 frontend 소스와 읽기 전용 대조했다. 내부 presentation 필드/모델 출처·준비 사유 투영·그래프 진행 hook 부재·기존 Mongo lifespan의 간극을 agent-http-sse-contract.md에 기록.
- 설계안: 기존 도메인 보존·HTTP DTO/실행 계층만 추가, 준비 명확화/선택 기술 오류 구분, 원문/ID/기한/정밀도 유지. 실제 API/v0 호환성 통과·서버 주소 준비 완료 아님. 그래프 완료 목록을 실시간 진행으로 위장하지 않음.
- 후속 사용자 확정: 별도 합성 앱/127.0.0.1:8001, 동시1/대기0/초과409/끊김 뒤 보수적 종료, seed123/members_per_family3/명시 배치·관측 시각 고정. 구현/서버/생성 실행 승인은 아님. origin/본문/총 기한 등은 미정. 웹은 live 연결/보호 코드 수정 대기, 상대 수신/동의/재검증을 주장하지 않음.
- 문서/링크/diff 검토, 기능 테스트 재실행 없음(문서만). 이전 전체pytest1,354개·Ruff·실제12회 결과는 #72 기준. 이번 새 Nexon/Ollama 요청0회·기존 잠금/기록 보존.

### INT-019 — C4 코드·실제 소량 비교 결과 (2026-10-20)

- 통합 / 상태: 구현·검증·실제 비교 완료. 기준 develop1f05b44(#71), feat/ollama-candidate-selection. INT-018/C4 계약을 구현.
- ollama_selection·공통 ollama_transport·candidate_comparison을 추가하고 직접 구간 추출기 공개 계약을 보존. 기존 normalizer/core/graph/presentation/API·웹/WEB-* 변경 없음.
- 신규37개/전체pytest1,354개·Ruff·환경/pip 통과. 실제 candidate-selection-20261020-001은 상태4회·추론12회 completed, 서버/연결/기한/재시도0.
- 2b 전체근거/의미5/6·8b6/6. 2b의 순서/쉼표 사례 강화ID 누락은 incomplete_coverage로 거부. 두 모델 각 미지원1개 준비 차단/미호출. 중앙 지연4.59/9.00초(로드 포함). 스키마는 모두6/6.
- 8b를 정형 데모 후보로 추천하되 모델 채택/HTTP·SSE 운영 정책은 사용자 확인 후 결정. 실제 비교에서 엔진/DB/수집/API/웹은 미실행. 웹 DTO 확정 아님·웹 담당 수정 요청 없음.
- 결과/계획/manifest/모델 digest·해시는 ollama-candidate-selection-results.md. 기존 실행/잠금 보존, 새12회 소진·재실행 금지. 최신 head CI/PR/병합은 실제 완료 후 기록.

### INT-017 — 후보 선택 C1~C3 코드

- 날짜/담당: 2026-10-20 KST / 통합. 상태: 구현·로컬 합성 검증 완료, 원격 CI 대기.
- 기준: develop 88a1b28(PR #69), feat/controlled-candidate-selection. C0는 head 47c9f3c/CI39383810778 성공 후 88a1b28로 Squash 병합, 최종 메시지/트리 확인 후 완료 브랜치 로컬·원격 삭제. 구현 브랜치에 계약을 통합.
- 변경: candidates/selection/wrapper의 순수 준비·불변 registry·엄격 ID·전체 출현 커버리지·SourceSpan 복원→기존 요청별 그래프. 준비 사유·선택 오류는 별도 결과로 종료하고 정상 입력만 기존 AgentRunResult에 위임.
- 검증: 신규 84개/전체 pytest 1,317개·Ruff·환경/pip 통과. 3클럽×3포메이션 실제 CP/독립 검증/표·순서120개·값/구간/ID/변조·상한/Unicode/중첩·미호출/만료/외부 tracing 비활성화를 확인. 실제 모델 호출 0회. 상세 controlled-candidate-selection.md.
- 호환: 기존 Ollama JSON 함수를 공통 모듈로 이동/재노출하고 회귀 확인. core/기존 graph/presentation/API/frontend·WEB-* 변경 없음. 새 wrapper는 HTTP/v0가 아니며 입력 사유 직렬화는 후속.
- 다음: 최신 head CI/병합/브랜치 정리 후 기능 묶음 develop→master PR 생성. 실제 Ollama ID 선택 C4는 모델/범위·새 호출 승인 필요. 두 직접 구간 모델은 여전히 채택 보류.



### INT-016 — 후보 선택 구현 계약 확정

- 날짜/담당: 2026-10-20 KST / 통합. 상태: 사용자 결정 반영·C0 계약.
- 기준: develop 2aef28b(PR #68), docs/candidate-implementation-contract. master PR #65가 다른 실행 주체에 의해 790907b로 병합됐음을 읽기 전용 확인. 파일 내용은 당시 develop과 같고 이 대화에서 master를 병합하지 않음.
- 사용자 결정: 정형 조건문 우선·순서 자유·누락/중복 보존, 미해결/부정/정정은 전체 명확화. 값 후보 128개/문맥 64개 상한·초과 전체 명확화, 잘못된 모델 ID/응답은 기술 오류·재시도/기본값 없음.
- 구현 범위: 후보 생성/불변 registry·엄격 ID 선택/원문 복원·새 입력 준비/선택 결과 wrapper→기존 SquadAgent. 정상 문맥은 한 값씩이므로 전체 ID 커버리지로 대조, 미해결 문맥을 모델 filler 판정으로 무시하지 않음.
- 경계: 실제 모델 호출/선정·새 수집·웹/기존 엔진/API·공개 정규화 의미 변경 없음. 상세 candidate-selection-implementation-contract.md. 코드/합성 검증은 후속 기능 PR에서 기록.



### INT-015 — 후보 구간·ID 선택 설계

- 날짜/담당: 2026-10-20 KST / 통합. 상태: 사용자 선택에 따른 설계 초안, 구현 아님.
- 기준: develop 22b7073(PR #67). 비교 기록은 head 12cda58/CI 39381098614 성공 후 22b7073으로 Squash 병합하고 최종 메시지/트리를 확인, 완료 브랜치 로컬·원격 삭제.
- 사용자 결정: 코드가 원문 후보 구간/ID를 생성하고 모델이 ID를 선택하는 어댑터의 설계부터. 기존 정규화/엔진 원문 검증 유지, 추가 모델 호출 없음.
- 설계: 값/문맥 registry·원문/집합 바인딩·출현별 ID·ID 존재/필드/중복 검증·문맥 커버리지·SourceSpan 복원 후 기존 정규화. 전 출현 자동 채택·인덱스 보정·fallback/재호출 없음.
- 미정/간극: 통제 문형/허용 표현·후보 상한(128/64는 제안)·새 명확화 사유/출력 형태. 현재 ExtractedConditions/ExtractionError 인터페이스만으로 입력 명확화를 전달하는 계약이 없으므로 새 준비 결과/래퍼를 후속 제안으로 구분. 실패를 missing이나 normalizer 결과로 위장하지 않음.
- 영향: 문서만. frontend/·WEB-*·엔진/Agent/API 코드/의존성 변경 없음. 원본 정규화/스냅샷/독립 검증/만료 유지. 상세 candidate-selection-adapter-design.md.
- 다음: 설계 검토 뒤 최초 구현의 문형·제한·오류 전달/범위를 사용자와 확정. 두 번째 비교 10회는 소진됐고 추가 실행 없음.



### INT-014 — 승인된 새 Ollama 비교 결과

- 날짜/담당: 2026-10-20 KST / 통합. 상태: 실제 소량 비교 완료·현재 방식 모델 채택 보류.
- 기준: develop 768e0a5(PR #66), docs/ollama-model-comparison. 코드/프롬프트/스키마/정답은 PR #64와 동일.
- 사용자 결정: 첫 실행/잠금 보존, 설치 서버 시작과 같은 조건의 새 비교 1회. 새 승인 디렉터리 approval-20261020-002·실행 ollama-extraction-20261020-002, 최대 10회·각 120초·순차·재시도/다운로드/외부 전송 없음.
- 실제 결과: 상태 확인 4회·추론 10회 완료, HTTP/연결/타임아웃/재시도 0. qwen3.5:2b/qwen3:8b 모두 스키마 5/5, 전체 구간/근거/의미 0/5. 지연 중앙값 9.39/11.81초(매 요청 로드 포함). 값 접두어·조사 포함/분절 오류도 있어 인덱스 보정만으로 성공을 만들지 않음.
- 모델/후속: 둘 다 현재 직접 구간 생성 방식에서 채택 보류. 코드 후보 구간/ID 선택 설계 또는 현 계약 프롬프트 개선 설계를 질문. 답변 전 새 계약/추가 호출 없음. 서버는 loopback/cloud 비활성화로 시작하고 종료하지 않음.
- 검증/보관: 실제 완료 manifest/계획/소스 해시와 집계를 비교 기록에 수록. 원래 중단 manifest와 새 content/상세 지표는 Git 제외 보존. 문서만 변경, 로컬 기능 테스트 재실행 없음. 원격 CI는 실제 완료 후 기록.
- 웹 공유: 원문 근거 실패는 검증 단계에서 거부, 실제 Agent API/SSE·웹 연결 없음. frontend/와 WEB-* 항목은 수정하지 않음. 1-D/1-F·실데이터/공식 보너스도 미완료.



### INT-013 — 기능 묶음 master PR과 후속 정리

- 날짜/담당: 2026-10-20 KST / 통합. 상태: PR 생성·정리/검증 기록.
- 사용자 기준: 기존 완료분 포함 로컬·원격 정리, 동작 가능한 기능 묶음 검증 후 develop→master PR 생성. 병합/배포는 별도 요청.
- 결과: 기능 묶음 PR #65 생성, master 미병합. master 밖 두 커밋은 과거 merge이며 파일 차이 없음; merge-tree로 충돌 없음/develop과 동일 tree 확인. master 대상 CI 자동 실행은 기존 설정에 없음을 PR에 명시.
- 추가 확인: 보류했던 docs/llm-candidate-comparison·feat/position-api는 각각 PR #53/#32 최종 squash 커밋을 가리키며 develop에 포함됐다. 현재 head/원격 부재/활성 작업 부재를 확인해 로컬 두 개 삭제. 완료 PR #62/#63/#64의 로컬·원격도 삭제. 현재 누계 로컬 58·원격 56, 사용 중/별도 담당은 보존.
- 계약/웹 영향: frontend와 WEB-* 수정 없음. 원격에 반영된 웹 모의 구현을 보존하고 실제 채팅 연결을 완료로 표시하지 않음. 새 LLM 실행/모델 선정은 사용자 판단 대기.
- 다음: 이 문서 PR 검증/병합 후 그 브랜치도 정리하고 PR #65 본문을 최신 SHA/검증으로 갱신. develop은 보존하고 master 병합하지 않음.



### INT-012 — R4 로컬 추출 어댑터·비교 사전 점검 중단

- 날짜/담당: 2026-10-20 KST / 통합. 상태: 코드/합성 검증 병합 완료, 실제 비교 대기.
- 기준: develop 7604585(PR #63 정책 병합), feat/local-condition-extraction. R3 PR #62는 최신 head 58e0484/CI 39378396213 통과 후 be2b720으로 Squash 병합. 정책 PR #63은 head 546f979/CI 39378812926 통과 후 7604585로 Squash 병합. 최종 메시지/트리 확인, 두 완료 작업 브랜치 로컬·원격 삭제(이전 53개와 별도).
- 변경: 고정 loopback Ollama 추출기, 여섯 필수 배열/엄격 JSON·원문 근거, 120초 전체 기한·재시도 없음. 같은 5문장/정답의 최대 10회 비교, pending 선기록/승인 잠금·지표 분리.
- 실제 결과: 첫 실행 ollama-extraction-20261020-001은 서버 연결 거부로 사전 점검 1회·추론 0회에서 종료. 기록을 보존했으며 재호출하지 않았다. 서버 시작/새 비교는 사용자 답변 대기. 모델 선정·실측 성공률 없음.
- 검증: 신규 합성 41개, 목킹한 Ollama→그래프→실제 CP-SAT/독립 검증/표 연결 포함. 전체 pytest 1,233개·Ruff·환경/pip 통과. head 2b67f93의 CI 39379359111 성공 후 PR #64를 aeb23a4로 Squash 병합하고 최종 표기/트리를 확인. 상세 ollama-extraction-comparison.md.
- 웹 공유: v0 모의 DTO를 확정/변경하거나 실제 API/SSE를 추가하지 않는다. 모델 메타데이터·서버 주소/CORS/동시성/취소 정책과 INT-001~005는 후속.



### INT-011 — 완료 브랜치와 기능 묶음 PR

- 날짜/담당: 2026-10-20 KST / 통합. 상태: 사용자 결정 반영·1차 정리 완료.
- 변경: 기존 완료분 포함 로컬·원격 삭제, 기능 묶음 검증 완료 시 develop→master PR 생성. master 병합·배포는 별도 요청.
- 검증: 현재 head와 develop에 도달한 병합 PR을 대조해 53개씩 정리. 보호 브랜치·원래 작업 디렉터리·별도 웹 담당 브랜치·확인 불충분 로컬 브랜치는 보존. 상세 git-workflow-policy.md.
- 웹 공유: 웹 PR #61이 다른 실행 주체에 의해 develop 35fa218에 일반 merge된 것을 관찰했다. 이 대화에서 병합한 것으로 보고하지 않으며 기존 이력을 재작성하지 않는다. WEB-* 기록을 보존해 백엔드 출력 PR에 최신 develop을 통합했다. 웹/API 실제 연결은 아직 미완료다.
- 다음 조치: 이후 각 작업 완료 때 같은 확인/정리. 현재 추출 비교 후 동작 가능한 내부 백엔드 기능 묶음의 master 대상 PR에 제한과 검증 범위를 명시.



### INT-010 — R3 코드 출력과 최종 만료

- 날짜/담당: 2026-10-20 KST / 통합.
- 상태: 구현 / 로컬 검증 완료, 원격 CI 대기.
- 기준: develop 4260a8d(PR #60), feat/validated-agent-presentation.
- 변경: 정규화/build/스냅샷 일치와 독립 검증 재확인 후 11명 표·정확한 문자열 BP/급여/ID·코드 템플릿·출력 직전 만료. 비성공/변조/비합성 자료는 성공 표 없음.
- 검증: 신규 16개·전체 pytest 1,192개·Ruff·환경/pip 통과, 최신 head CI는 완료 후 기록.
- 웹 공유: 내부 kind=code_presentation이다. web-agent.v0/HTTP 계약 확정은 아님. 모델 메타데이터는 미제공으로 기록하며 실제 API에서 모델 출처/요청 ID/전송 직전 기한을 추가 연결해야 함.
- 다음 조치: 검증/병합 후 승인된 R4 로컬 추출 비교. 웹 파일/실데이터/새 수집·실제 모델 서술 없음.

### INT-009 — R2 테스트 대역 그래프

- 날짜/담당: 2026-10-20 KST / 통합.
- 상태: 병합 완료.
- 기준: develop 2ce7ddb(PR #59), feat/injected-agent-graph, backend-agent-mvp 전용 작업 디렉터리.
- 변경: 추출기/자료/배치/시계 주입·extract/normalize/조건부 build, 단일 요청·재시도/이력 없음. LangGraph 1.2.16/LangSmith SDK 0.14.11 및 새 22패키지 고정, 기존 고정값 유지.
- 검증: 신규 23개·전체 pytest 1,176개·Ruff·환경/pip·고정 해석 통과. head f5d5159의 CI 39357471708에서 새 환경 설치/전체 검사 성공, PR #60을 4260a8d로 Squash 병합하고 최종 표기/트리 확인.
- 웹 공유: 내부 AgentRunResult만 추가. 표/HTTP final 이전의 최종 기한 확인은 R3 이후 필요하다. 웹 모의 v0/주소/취소 정책은 확정하지 않음.
- 다음 조치: 검증/병합 후 R3 코드 출력과 R4 승인된 로컬 모델 비교. 아직 실제 추론/외부 tracing/새 수집 없음.

### INT-008 — R1 합성 자료 공급기

- 날짜/담당: 2026-10-20 KST / 통합.
- 상태: 병합 완료.
- 기준: develop a4c98ad(PR #58), feat/synthetic-agent-material, backend-agent-mvp 전용 작업 디렉터리.
- 변경: 명시 run_id/seed/시각/생성량의 합성 리그, 원본 1강→현재 5강·5~11강 자료, 명시 배치 공급기. 가격/급여/자격 규칙은 독립 합성으로 기록.
- 검증: 신규 22개·전체 pytest 1,153개·Ruff·환경/pip 통과. head 46a6518의 CI 39356577729 성공 후 PR #59를 2ce7ddb로 Squash 병합하고 최종 표기/트리를 확인.
- 웹 공유: 내부 자료 주입 계층만 추가. 웹 파일/DTO/API/SSE 제안은 변경하지 않음. 실제 서버 경로·계약·접속 정보는 아직 대기.
- 다음 조치: 전체 검증/병합 후 R2 테스트 대역 그래프. 실데이터/학습/모델 호출/새 수집 없음.

### INT-007 — R0 강화 계산기

- 날짜/담당: 2026-10-20 KST / 통합.
- 상태: 병합 완료.
- 기준: develop 101e2e8(PR #57). backend-agent-mvp 작업 디렉터리, feat/reinforcement-derivation.
- 변경: FRS/core/reinforcement.py 순수 계산, 34개 키 공유 상수, 기존 학습 입력의 상수 재사용. 누적값·현재 40피처 해시·추천 5~11 범위 유지.
- 검증: 신규 합성 34개·전체 pytest 1,131개·Ruff·환경/pip 검사 통과. 최신 head 1a451b6의 CI 39355861243 성공, PR #58을 a4c98ad로 Squash 병합하고 최종 표기/트리 확인. 가격·급여·메타데이터·원본 상태/기한·웹 파일 변경 없음.
- 계약 영향: web-agent.v0/API는 바꾸지 않음. source payload 해시는 HTML/manifest 검증을 뜻하지 않으며 결과는 독립 파생 자료로만 반환.
- 다음 조치: 전체 검증/PR 병합 후 R1 합성 MaterialProvider에서 현재 5강 계약에 연결.

### INT-006 — 백엔드 개발 재개

- 날짜/담당: 2026-10-20 KST / 통합.
- 상태: 사용자 요청 반영 / 구현 준비.
- 기준: develop 47c43f1(PR #56). backend-agent-mvp 전용 작업 디렉터리, docs/backend-resume-contract에서 범위를 먼저 기록한다.
- 변경 전 → 후: 웹 인계 문서 단계 → 웹 담당 범위를 제외한 백엔드 기능 개발 재개. R0 강화 계산 후 R1 합성 자료/R2 테스트 대역 그래프/R3 백엔드 출력/R4 모델 비교 순서.
- 계약 영향: web-agent.v0는 여전히 모의 제안이다. 이 재개로 실제 채팅 API/접속 정보를 확정하거나 웹 파일을 변경하지 않는다.
- 사용자 결정: qwen3.5:2b/qwen3:8b에 합성 5개씩 총 최대 10회 로컬 비교, 순차·120초·재시도/다운로드/외부 전송 없음. 모델 선택/설정·동시성 등 남은 정책을 이미 확정한 것으로 간주하지 않는다.
- 검증/차단: 구현/실행은 후속 증분에 실제 결과를 남긴다. frontend/와 WEB-* 항목을 수정하지 않는다. 새 넥슨 수집·실데이터 변환·학습 없음.
- 다음 조치: docs/backend-resume-plan.md를 기준으로 별도 기능 PR에서 R0 구현/전체 회귀 검증.

### INT-000 — 초기 분담 설계

- 날짜/담당: 2026-10-20 KST / 통합.
- 구분/상태: 사용자 결정 반영 / 문서화.
- 근거: 사용자가 웹을 다른 에이전트에 맡길 설계도와 공용 기록, 기존 엔진/Agent 변경 방지책을 요청했다. 후속 답변으로 Vue 3/Vite/TypeScript·웹 클라이언트 한정·백엔드 통합 전담을 확정했다.
- 변경 전 → 후: 공동 작업 경계 없음 → frontend/ 소유권·읽기 전용 보호 경로·변경 요청 절차·v0 모의 계약·통합 병합 게이트.
- 영향: 웹 모의 개발을 백엔드와 분리한다. 실제 연결과 공통 설정 변경은 통합 담당이 처리한다. 제품/데이터/비용 정책을 확대하지 않는다.
- 검증/제한: 현재 코드의 세 API·정규화/엔진 상태·정수 범위·Python CI를 읽어 경계를 확인했다. 웹 앱/자동 경로 차단/웹 CI/채팅 API를 구현한 것은 아니다.
- 관련 문서: web-agent-blueprint.md, frontend/AGENTS.md, 루트 AGENTS.md, 로드맵, 기준 설계도 §5/§11.
- PR/기준 SHA: 이 문서 PR은 최종 원격 상태에서 확인. 시작 기준 ec6ff24.
- 다음 담당/차단: 웹 배정 시 WEB-*에 사용 기준 SHA·작업 브랜치·도구 버전 계획을 기록. 실제 연결은 INT-001/002/005 반영 대기.

### WEB-001 — 웹 도구 버전 고정과 모의 클라이언트 구현

### INT-RD-008 — 급여310 고정 구현·검증

- 날짜/담당:2026-10-22 / 통합. 상태:구현·합성 검증. 계약PR#115(91d700f) 후 별도 `feat/fixed-salary-310` 기능 PR. [확정 계약·결과](fixed-salary-310-contract.md). 일반 develop 기준/대상보다 사용자 실데이터 전용 feat/real-data 기준/대상을 우선한다.
- 새 API 서비스 불변310·MCP310, 환경/HTTP 해제 없음. 원문 급여 생략은 시스템310·원문 근거 미생성, 다른 명시 급여는 모델/자료 전 수정 안내. 원문 필수4조건, 같은 정책을 후보/ID해시·그래프/build/웹 재검증에 전달한다. 내부 순수 명시 급여/기존 normalizer 해시와 고정 평가/과거 실행/원래 관측 급여를 보존한다.
- 웹 네 조건·급여310 고정/생략 안내·예시·모의 누락 사유를 수정했다. 합성 fixture SSE16/거절6/health7 두 번 바이트 동일, 코드0e97801·SHA256 a34b00ee0c8e378acbff9f1479d06ad237aa286e9a42f42eadaebd1bf787e8c4. 큰 급여 wire 검사는 사용자 예시에서 빼고 파서/컴포넌트 회귀로 보존. 다른 WEB 기록·다른 담당 활성 체크아웃 불변.
- 검증:신규17·전체pytest1,792(89.58초), Ruff/format256·환경/pip, Node22.23.3/npm10.9.9 웹 타입/Vitest129/build 통과. 310 합계 성공·최소311 거부·급여 생략/명시 동등·다른 값 준비 차단 확인. 기존 lock 의존성 사용/새 다운로드0. PR 최신 head CI는 별도 확인한다.
- 실제 모델/metadata·브라우저·수집·DB읽기/쓰기·외부 tracing0. 원본/종료 잠금·이전E2E003·평가 사전 정답/실패·가격 기한·기존5173 v0/DB·master/develop·사용자 파일 보존. 새 실제 E2E는 급여 생략 성공/급여 불일치 차단으로 계획을 바꾸고 새 실행 상한 승인이 필요하다.

### 기록 양식 — 실제 작업 시 새 WEB-* 또는 INT-* 항목으로 복사

- 날짜/시간(KST), 담당/역할, 고유 ID: 2026-10-20 / 웹 / WEB-001.
- 구분: 진행. 상태: 구현·로컬 검증. 병합 아님.
- 사용한 develop SHA·작업 브랜치·작업 디렉터리 식별: 작업 시작 develop `47c43f1`(PR #56) → PR 전 `2ce7ddb`(PR #59)로 재기준. 그 사이 INT-006~008을 읽었으며 web-agent.v0·웹 경계 변경 없음을 확인 / `feat/squad-web-ui` / 통합 담당과 다른 새 클론.
- 적용한 설계도/계약 버전·의존 기록 ID: web-agent-blueprint.md, frontend/AGENTS.md, `web-agent.v0` 모의 제안. 의존 INT-001~005.
- 변경 전 → 후: 프론트엔드 앱 없음 → frontend/에 Vue 3 + Vite + TypeScript 클라이언트, 모의 transport, 동작 테스트, README.
- 고정 버전: Node 22.x(`>=22.12.0 <23`, `.nvmrc`, `engine-strict`), npm 10.9.x 이상, vue 3.5.44, vite 8.3.4, @vitejs/plugin-vue 6.0.10, typescript 5.9.3, vue-tsc 3.3.13, vitest 5.0.5, jsdom 27.4.0, @vue/test-utils 2.4.6, @types/node 22.20.5. 근거: Vite 8·Vitest 5의 Node 요구, TypeScript 7은 vue-tsc 호환 미확인, jsdom 30·test-utils 2.5는 Node `^22.22.2` 이상을 요구해 검증 환경 v22.22.0에서 설치 거부. lock 파일은 frontend/package-lock.json.
- 웹 검증 명령: `cd frontend && npm ci && npm run typecheck && npm test && npm run build`. CI 통합(INT-004)은 통합 담당 결정 대기이며 스크립트 이름은 위와 같이 제안한다.
- 영향 경로·호환성: frontend/ 하위와 이 기록의 WEB-* 항목만 변경. FRS/·tests/·scripts/·Python 의존성·Docker·CI·설계 문서 변경 없음. 실제 연결은 `VITE_FRS_API_BASE_URL`이 있을 때만 선택 가능하며 기본값 없음. 개발 서버 proxy·CORS 미설정.
- 사용자 결정 필요 여부: 없음(확정 스택·분담 범위 안).
- 검증 결과(재기준 2ce7ddb, 로컬): `npm ci` 후 typecheck 통과, Vitest 5개 파일 62개 통과, build 통과. headless Chromium으로 1360px·390px 화면의 정상·되묻기·큰 금액·프로토콜 오류 상태 확인. 루트 Python 필수 검사 pytest 1,153개 통과·ruff check·ruff format --check 통과(Python 3.11.17, 고정값 3.11.15와 패치 버전 차이). 미실행: 웹 CI(미구축), 실제 합성 Agent와의 대조(백엔드 경로 부재), 원격 CI는 PR에서 확인.
- 다음 담당/해야 할 일: 통합 담당이 WEB-002의 DTO 피드백을 검토하고 INT-001에서 확정 버전을 기록. 확정·병합 SHA가 공유되면 웹이 live transport를 조정한다.

### WEB-002 — v0 DTO 피드백 (웹 구현에서 정한 해석)

- 날짜/담당/ID: 2026-10-20 / 웹 / WEB-002. 구분: 설계 차이·변경 요청. 상태: 제안. 통합 담당의 확인 전이며 확정 계약이 아니다.
- 기준: develop `2ce7ddb`의 web-agent-blueprint.md §4~§5(47c43f1 이후 변경 없음). 아래는 설계도가 열어 둔 부분을 모의 구현에서 정한 해석이다. 백엔드 어댑터가 다르게 정하면 웹을 맞춘다.
  1. envelope와 payload는 정의된 필드만 허용한다(알 수 없는 필드는 프로토콜 오류). 첫 이벤트는 seq 0의 started다.
  2. `versions`는 문자열 값의 객체이며 `web_contract: "web-agent.v0"`를 필수로 본다. 모델 미사용은 `model: "unused"`로 표기했다.
  3. `answer`는 `narration_source`가 none이면 null, 그 외에는 문자열이다.
  4. 성공(optimal/feasible)은 `conditions`·`squad`·`snapshot.valid_until`이 필수이고 `issues`가 비어 있어야 한다. needs_clarification은 `conditions: null`, issues 1개 이상이다. 그 밖의 상태는 `squad: null`이다.
  5. 행의 `spid`·`person_id`는 10진 정수 문자열, `price`는 최대 34자리, `salary`는 2^63-1 이하 문자열이다. `total_price`·`total_salary`도 문자열이다. `raw_ovr`·`total_ovr`는 정수, `performance`는 0.5 단위 number다.
  6. 클라이언트는 행 11개·포메이션 자리 집합·인물/카드 중복·허용 강화·합계·상한을 대조하고 불일치 시 성공 표시를 거부한다. 보정은 하지 않는다. 포메이션 자리표는 FRS/schema/scope.py의 FORMATION_SLOTS를 읽기 전용으로 옮겨 적었다.
  7. 시각은 `Z` 또는 `±HH:MM`이 있는 ISO 8601만 받는다.
  8. 종료 이벤트를 받은 읽기 단위의 뒤 이벤트는 프로토콜 오류로 처리하고, 종료 이벤트 뒤에는 서버의 연결 종료를 기다리지 않고 읽기를 멈춘다.
- 영향: 백엔드 웹 어댑터(통합 담당 소유)의 직렬화 규칙. 기존 Python 도메인 모델 변경은 요청하지 않는다.
- 다음 담당: 통합 담당. 받아들이거나 다르게 정한 항목을 INT-001에 적용 버전과 함께 기록.

### WEB-003 — 정형 조건문 입력 안내와 v0 선택 필드 제안

- 날짜/담당/ID: 2026-10-20 / 웹 / WEB-003. 구분: 진행 + 설계 차이·변경 요청. 상태: 구현·로컬 검증(웹), 계약 부분은 제안. 통합 담당의 확인 전이다.
- 기준: develop `7c56bbc`(#72). INT-015~019, FRS/agent/candidates.py·candidate_graph.py·presentation.py를 읽기 전용으로 확인했다. 백엔드 파일은 바꾸지 않았다.
- 설계 차이 1 — 입력 예시: 웹 예시(`리버풀 4-2-3-1, 예산 6조 BP, 급여 210 이하, 5~8강 카드로 스쿼드 짜줘` 등 3개)는 7c56bbc의 `prepare_candidates`에서 모두 needs_clarification이 된다. 최소 재현 `리버풀 4-2-3-1, 예산 6조 BP, 급여 210 이하, 5~8강으로 구성해줘` → `unrecognized_context`("리버풀 4-2-3-1", 클럽·포메이션 한 절), `missing_coefficient`("6조 BP"), `invalid_salary`("210 이하").
- 변경 전 → 후(웹): 예시와 입력 안내를 쉼표로 나눈 정형 조건문(`예산 X, 급여 N, 클럽, 포메이션, N강|N~M강|N강,M강` + 선택 접미사 `(으)로 구성해줘`)으로 바꿨다. 새 예시 3개(`frontend/src/contracts/requestFormat.ts`)는 같은 기준에서 `prepare_candidates` issues 0개, 선택 ID를 모두 고른 뒤 `normalize_conditions` 통과를 확인했다. 브라우저는 여전히 원문을 검사·수정하지 않는다.
- 설계 차이 2 — 결과 필드: CodePresentation·후보 준비 결과에는 v0 final에 없는 `coverage`, 오류 사유 코드, 확인 시각, 문제 절의 원문 구간이 있다. 웹 v0 파서는 모르는 필드를 프로토콜 오류로 처리하므로 그대로 보내면 표시가 거부된다.
- 변경 요청(제안) — v0 final에 선택 필드 추가. 모두 생략 또는 null 허용, 그 밖의 모르는 필드는 계속 거부:
  1. `code`: `^[a-z][a-z0-9_:.-]{0,63}$`. 예: provider_error의 `selection_provider_error`·`invalid_selection`.
  2. `coverage`: `[{slot, count}]`. count는 0 이상 정수, slot 중복 금지, conditions가 있으면 FORMATION_SLOTS 순서와 같아야 한다.
  3. `evaluated_at`: 오프셋이 있는 ISO 8601.
  4. `issues[].span`: `{start, end, text}`. 0 ≤ start < end ≤ 4,000(Python 코드포인트, end 미포함), text는 비어 있지 않다. 웹은 text만 표시하고 위치로 원문을 자르지 않는다.
- 어댑터 매핑 요청(통합 담당 소유, 제안):
  1. `input_issues` → `needs_clarification`. PreparationIssue는 `{field, kind, code, message, occurrence, span}`으로 보낸다. 웹 모의 값은 field `original`이면 kind `invalid`, 값 파싱 실패도 `invalid`, occurrence 0이다. `context_id`는 보내지 않는다.
  2. `provider_error` → `llm_unavailable`(선택 호출 실패) 또는 `internal_error`(선택 결과 검증 실패)이며, `code`에 RunResult.error를 담는다.
  3. `agent_result` → CodePresentation의 status·conditions·squad·snapshot·coverage·evaluated_at을 그대로 옮긴다. kind·presentation_version·model_metadata는 `versions` 문자열 값으로 접어 넣거나 보내지 않는다. 템플릿 설명은 `narration_source: "template"`이다.
- 웹 표시: 되묻기 사유 옆에 원문 구간, infeasible·unknown에 자리별 후보 수(0인 자리 강조), 오류에 사유 코드, 출처 영역에 확인 시각을 보인다. 성공 결과에는 coverage를 따로 보이지 않는다. 모의 시나리오 `input_format`을 추가했고, infeasible·unknown·optimal·feasible에 coverage·evaluated_at, internal_error·llm_unavailable에 code를 넣었다.
- 영향 경로·호환성: frontend/ 하위와 이 WEB-003 항목만 변경했다. 새 필드가 없는 기존 v0 payload도 그대로 통과한다. FRS/·tests/·scripts/·CI·Docker·설계 문서 변경 없음.
- 사용자 결정 필요 여부: 없음(웹 범위). 계약 반영 여부는 통합 담당이 INT-001에서 정한다.
- 검증(로컬, 7c56bbc 기준): `npm run typecheck` 통과, Vitest 5개 파일 74개 통과(신규 12), `npm run build` 통과. headless Chromium으로 1360px·390px 화면의 입력 안내·input_format·infeasible·llm_unavailable·optimal 상태를 확인했고, 가로 넘침은 없었다. 루트 pytest 1,354개 통과, `ruff check`·`ruff format --check` 통과(Python 3.11.17). 미실행: 실제 Agent API 연결(경로 없음), 웹 CI(INT-004 대기).
- 다음 담당: 통합 담당. 선택 필드 4개와 어댑터 매핑을 INT-001에 수락/수정해 기록한다. 다르게 정하면 웹이 맞춘다.
- 후속(2026-10-20): 계약 제안 부분(선택 필드 4개·어댑터 매핑)은 INT-020 §4에 맞춰 WEB-004에서 철회했다. 입력 안내 변경은 유지한다.

### WEB-004 — 백엔드 W4-1 투영에 웹 맞춤·WEB-003 계약 제안 철회

- 날짜/담당/ID: 2026-10-20 / 웹 / WEB-004. 구분: 진행 + 철회. 상태: 구현·로컬 검증. live 연결 완료는 아니다.
- 기준: develop `4ff544d`(#75 병합). INT-020~022, agent-http-sse-contract.md §2~§8, agent-web-contract-implementation.md, FRS/api/agent_{contract,projection,events}.py를 읽기 전용으로 확인했다.
- 철회: INT-020 §4는 v0 final에 내부 kind·code·coverage·evaluated_at을 추가하지 않고, 준비 사유의 span·context_id를 내부에 둔다. 새 필드는 계약 버전과 양쪽 검사를 함께 바꾸는 방식이다. #75의 웹 파서는 그중 4개를 선택 필드로 받아서, INT-022의 "추가 필드 거부" 대조와 어긋났다. 그래서 파서를 #72 시점의 엄격한 v0로 되돌리고 관련 표시도 걷어냈다. 문제 절 구간 표시는 필요하면 다음 계약 버전 제안으로 다시 올린다.
- 변경 전 → 후(웹, frontend/만):
  1. 모의 응답을 실제 투영 모양으로 바꿨다: 준비 사유 `prepare.*`·occurrence null·field `original`, 정규화 누락 `missing_condition`, 템플릿 안내 문장, versions 13개 키, 진행 단계 `agent`·`render`만.
  2. 선택 실패와 기한 초과는 final이 아니라 `error` 이벤트(`selection_provider_error`·`request_deadline`)로 재생한다. v0의 llm_unavailable은 예약 상태로 화면 처리만 유지하고, 모의 목록에서는 뺐다.
  3. 공개 error 코드별 제목을 붙이고, 안내 문장은 서버 message를 그대로 쓴다.
  4. 스트림 전 HTTP 409·413·422·503을 상태 코드로만 구분해 안내한다. 본문은 해석하지 않고 다시 보내지 않는다.
  5. 개발 서버를 5173 포트로 고정했다(`strictPort`, INT-021 origin 두 개와 일치). `.env.example`에 8001 설계값을 적었다. 단, HTTP 앱은 아직 구현 전이다.
- 백엔드 대조: `frontend/tests/fixtures/generate_backend_fixture.py`가 백엔드 순수 투영/SSE 코드와 기존 테스트 대역(selection·OBSERVED·합성 config)을 읽기 전용으로 호출한다. 이것으로 `backend-w4-1.json`(성공 3·준비 사유 2·정규화 사유 1·error 2, 결정적)을 만들었다. 웹 테스트는 이 SSE 바이트를 1·7바이트 청크로 세션에 통과시키고, 파싱 결과가 payload와 같은지, 화면의 표·합계·만료 처리가 맞는지 확인한다. 모델·네트워크·DB·서버 호출은 없다.
- 영향 경로·호환성: frontend/ 하위와 WEB-003·WEB-004 항목만 바꿨다. FRS/·tests/·scripts/·CI·Docker·설계 문서 변경 없음. 서버가 v0를 그대로 보내면 웹 쪽 추가 조정은 필요 없다.
- 사용자 결정 필요 여부: 없음.
- 검증(로컬, 4ff544d 기준): typecheck 통과, Vitest 6개 파일 87개 통과, build 통과. headless Chromium으로 1360px·390px 화면을 확인했다(정형 조건문 아닌 요청·조건 추출 모델 오류·최적 결과, 그리고 409를 돌려주는 로컬 대역 서버로 실제 연결 모드). 가로 넘침은 없었다. 루트 pytest 1,409개 통과, `ruff check`·`ruff format --check` 통과(Python 3.11.17). 미실행: 실제 8001 HTTP 앱 연결(미구현), 웹 CI(INT-004 대기).
- 다음 담당: 통합 담당. 8001 HTTP 앱이 병합되면 기준 SHA를 INT-*에 남겨 주면 된다. 웹은 그 SHA로 fixture를 다시 만들고 live 연결을 확인한다.

### WEB-005 — 서버 상태 표시·HTTP 거절 안내·8001 앱 기준 대조

- 날짜/담당/ID: 2026-10-21 / 웹 / WEB-005. 구분: 진행. 상태: 구현·로컬 검증. 상주 서버 운영이나 새 실제 모델 호출은 아니다.
- 기준: develop `c0c47be`(PR #79 `00623ba` + 문서). INT-023~025, synthetic-agent-api.md, agent-browser-e2e.md, FRS/api/agent_app.py·agent_runtime.py를 읽기 전용으로 확인했다. INT-025의 "새 웹 소스 변경 요청 없음"에 따라 계약(web-agent.v0)은 바꾸지 않고, 후속으로 열어 둔 fixture 재생성과 웹 기능만 다룬다.
- 변경(frontend/만):
  1. 서버 상태: 실제 연결을 고르면 `GET {base}/health`(agent-health.v1)를 한 번 읽는다. ready면 모델·digest 앞자리·시작 시 확인 시각·자료 기준·유효 기한을 보인다. unavailable(data_expired·model_unverified·not_configured)이나 연결 실패면 사유를 보이고 보내기를 막는다.
     - 다시 조회하는 경우는 세 가지뿐이다: "다시 확인" 버튼, 연결 방식 재선택, 실제 요청 종료 직후. 주기 조회·재시도는 없다.
     - 브라우저 시계로 기한이 지났으면 안내만 한다. busy는 조회 시점 정보로 안내만 하고 막지 않는다.
  2. health 검사(`contracts/agentHealth.ts`): 정확한 필드, 스키마 버전, 사유 집합을 검사한다. HTTP 200⇔ready·503⇔unavailable도 대조한다. ready에는 모델 확인 기록과 자료 정보가 필수다.
  3. 스트림 전 거절 안내 추가: 403 origin_not_allowed, 408, 415. 서버 연결 실패 문구에는 8001 실행 여부와 5173 개발 서버로 열었는지를 안내한다.
  4. 대조 fixture를 `backend-agent-app.json`으로 교체했다. 실제 `create_agent_app()`을 TestClient와 테스트 대역 selector로 호출해 기록했으며, 출력은 실행할 때마다 같다.
     - SSE 7건: 성공 3, 준비 사유 2, 정규화 사유 1, 모델 오류 1
     - 스트림 전 거절 5건: 403, 415, 413, 422, 503
     - /health 4건
     - 409(busy)는 TestClient로 동시 요청을 재현하지 않아 웹 단위 테스트로만 확인한다.
- 영향 경로·호환성: frontend/ 하위와 이 WEB-005 항목만 바꿨다. 백엔드 wire·FRS/·tests/·scripts/·CI·Docker·설계 문서 변경 없음. 기존 모의 모드 동작은 같다.
- 사용자 결정 필요 여부: 없음.
- 검증(로컬, c0c47be 기준):
  - typecheck 통과, Vitest 6개 파일 108개 통과, build 통과.
  - 루트 pytest 1,440개·`ruff check`·`ruff format --check` 통과(Python 3.11.17).
  - 실제 8001 앱 코드를 테스트 대역 selector와 현재 시각 합성 자료로 127.0.0.1:8001에 임시로 띄웠다. Vite 5173 실제 연결 모드의 headless Chromium에서 다음을 확인했다.
    - 정상: optimal 11명, 진행 `agent`·`render`
    - 급여 누락·형식 오류: 되묻기
    - 서버 상태: 준비됨, 모델 미확인(보내기 막힘), 서버 꺼짐(연결 실패 안내·보내기 막힘)
  - Ollama·실제 모델·외부 요청은 0회이고, 띄운 임시 서버는 확인 뒤 종료했다.
  - 미실행: 실제 qwen3:8b 연결(통합 담당 승인 범위), 웹 CI(INT-004).
- 다음 담당: 통합 담당. 필요하면 상주 데모 실행 시 이 상태 표시를 같이 확인한다. 백엔드 wire나 health가 바뀌면 생성기로 fixture를 다시 만든다.

### WEB-006 — 최종 발표 기술 요소 공백과 백엔드 구현 요청 (Multi-Agent·RAG·LangSmith)

- 날짜/담당/ID: 2026-10-21 / 웹 / WEB-006. 구분: 변경 요청. 상태: 요청만 등록. 웹 소스·백엔드 변경과 실행은 없다.
- 배경: 사용자가 최종 발표 자료에 넣어야 할 기술 요소로 Multi-Agent, MCP, RAG, 의존성 주입, LangSmith, 모듈화, 단위 테스트를 제시했다. master `5ae7440` 기준으로 앞의 세 가지(Multi-Agent, RAG, LangSmith)가 구현되지 않았음을 보고했다. 사용자는 "일부라도 구현 요청"을 선택했다.
- 확인한 사실(master `5ae7440`, 읽기 전용):
  - Multi-Agent: 단일 LangGraph Agent 안의 역할별 노드(준비, ID 선택, 검증, 탐색, 표시)만 있다. 모델 판단 지점은 ID 선택 한 곳이다.
  - RAG: 문서 검색이나 임베딩 경로가 없다. 고정 합성 자료를 구조화 조회한다.
  - LangSmith: `FRS/agent/graph.py`, `candidate_graph.py`, `ollama_selection.py`가 `tracing_context(enabled=False)`로 추적을 끈다. 지연과 토큰은 로컬 manifest에만 기록한다.
  - 적용 근거가 있는 요소: MCP(W5), 의존성 주입(`AgentDependencies`, `create_agent_app(service_factory, clock)`), 모듈화, 단위 테스트(2026-10-21 로컬에서 pytest 1,571개, Vitest 108개 통과).
- 통합 담당에게 요청(백엔드 범위이므로 웹은 구현하지 않는다):
  1. 가능한 최소 범위로 세 항목 중 일부를 구현할 수 있는지 판단한다. 예: 조건 해석 Agent와 스쿼드 검증 Agent를 나누는 두 노드 구성, 지원 조건 문서 조각 검색을 근거로 쓰는 보완 안내, 로컬 추적 기록을 LangSmith 형식으로 남기는 선택 옵션.
  2. LangSmith 업로드는 외부 전송과 API 키가 필요하다. 기존 규칙대로 사용자 승인 없이 켜지 않는다.
  3. 새 실제 모델 호출이 필요하면 기존 승인 소진 규칙에 따라 별도 승인을 받는다.
- 마감 영향: 작업 완료 마감은 2026-10-22 13:00 KST다. 그때까지 구현되지 않으면 발표 자료는 세 항목을 "미적용"으로 표기하고 이유와 후속 계획만 말한다. 현재 발표 자료가 그렇게 작성되어 있다.
- 영향 경로·호환성: 이 WEB-006 항목만 추가했다. frontend/, FRS/, tests/, scripts/, CI, Docker, 설계 문서 변경 없음.
- 사용자 결정 필요 여부: 구현 범위와 LangSmith 외부 전송 여부는 통합 담당이 사용자에게 확인한다.
- 검증: 문서 변경만 했다. 링크와 경로, diff를 확인했다. 기능 테스트는 변경이 없어 실행할 필요가 없다(위 테스트 수는 사실 확인용으로 별도 실행).
- 다음 담당: 통합 담당.

### WEB-007 — 실데이터 브랜치 설계와 사용자 결정 RD-1·RD-2 전달

- 날짜/담당/ID: 2026-10-21 / 웹 / WEB-007. 구분: 사용자 결정 전달 + 설계 제안 + 변경 요청. 상태: 문서만. 수집·코드 변경과 넥슨 요청은 없다.
- 기준: develop `4711d8f`. 읽은 자료: AGENTS.md "외부 요청과 데이터 수집", 설계도 Stage 0(0-B·0-C), stage-1-d-reinspection·membership-inspection·search-feasibility·enrichment, stage-1-f-observation-policy·freshness-policy·manual-refresh, reinforcement-derivation-contract, `FRS/utils/crawling/refresh_run.py`(읽기 전용).
- 사용자 요청: "master에는 합성 데이터로 수행할 수 있게 두고, develop에서 브랜치를 하나 만들어서 거기서 실데이터를 수집해서 사용할 수 있도록 설계해서 PR". 웹 담당은 평소 설계 문서를 쓰지 않지만 사용자가 직접 요청했으므로 **새 문서 `docs/real-data-branch-design.md` 하나**를 추가했다. 기존 설계도·AGENTS.md·코드·테스트는 바꾸지 않았다.
- 사용자 결정(2026-10-21, 대화에서 확인):
  - RD-1: 게임에서 클럽 경력이 있는 카드도 그 클럽의 소속 팀컬러를 받는다. 클럽 경력 검색을 자격 근거로 쓴다. 기존 관측 계약("경력은 보조")보다 이 결정이 우선한다.
  - RD-2: 포트폴리오 용도의 수집·저장·사용은 문제없다고 사용자가 판단했다. 설계도 0-B의 사용자 판단으로 기록하며 넥슨 공식 확인은 아니다.
  - 브랜치: master·develop은 합성 경로 유지, develop에서 만든 `feat/real-data`에서 실데이터를 수집·사용.
  - 사용자 관찰: 공식 팀컬러 페이지의 `DataCenter.GetTeamColorDetail(1001)` 상세 창은 사용자 브라우저에서 소속 선수를 보여 주지만 한 번에 보이는 수가 정해져 있다. 사용자는 클럽 소속(경력) 검색 뒤 급여·능력치로 나눠 찾는 방식을 제안했다.
- 설계 요지(상세는 새 문서):
  1. 목록은 `POST /datacenter/PlayerList` 클럽 경력 검색을 클럽 3 × 급여 5구간으로 시작하고, 응답이 정확히 200장인 칸만 급여·포지션으로 더 나눈다. 페이지 넘김은 쓰지 않는다(2페이지가 1페이지와 같은 바이트였음).
  2. 5~11강 가격은 목록 한 줄에 함께 있으므로 따로 요청하지 않는다. 능력치는 카드당 5강 1회 요청하고 6~11강은 검증된 누적 보너스로 파생한다(1,813회 → 카드 수만큼).
  3. 급여는 5강 값을 쓰고, 실행마다 클럽별 11강 목록 1회로 동일성을 대조한다. 다르면 중단.
  4. 상세 팝업은 대조용(전체 명단 근거 아님). 직접 HTTP 상세는 302였으므로 브라우저 확인 또는 요청 계약 기록 후에만 자동화.
  5. 실데이터 공급기·자료 모드·`/health` 확장, `data_mode` 새 값은 계약 버전을 올려(`web-agent.v1` 제안) 양쪽을 함께 바꾼다. v0는 master에서 유지.
- 통합 담당에게 요청: RD-1·RD-2를 설계도·AGENTS.md에 반영할지 판단, `feat/real-data` 생성, 새 문서 §9 순서로 구현. 넥슨 요청이 있는 단계(§9의 2·3·7)는 run-id·상한을 사용자에게 승인받는다.
- 웹 담당 후속: 계약 v1이 정해지면 `feat/real-data`에서 웹 파서·자료 모드 표시·fixture를 맞춘다. master·develop의 웹은 바꾸지 않는다.
- 영향 경로·호환성: `docs/real-data-branch-design.md`(새 파일)와 이 WEB-007 항목만. frontend/, FRS/, tests/, scripts/, CI, Docker, 기존 설계 문서 변경 없음. master 동작 변화 없음.
- 사용자 결정 필요 여부: 이 PR 검토로 설계 방향 확인. 실수집 실행 범위는 통합 담당 단계에서 별도 승인.
- 검증: 문서 변경만 했다. 새 문서의 상대 링크와 참조한 코드 위치(`.gitignore` 168행, `agent_contract.py` 144행, `refresh_run.py` `BANDS`)를 확인했다.
- 다음 담당: 통합 담당.

### INT-018 — C4 실제 ID 선택 어댑터·새 비교 승인 (2026-10-20)

- 담당: 통합 / 상태: 사용자 승인·계약. 기준 develop e234567 (#70), docs/candidate-ollama-contract.
- 의존: INT-017·candidate-ollama-comparison-contract.md. 기존 모델 제외 중 실제 어댑터/새 비교만 확대한다.
- 두 모델×7사례·준비 차단 미호출·최대12추론, 로컬 순차/각120초/재시도·다운로드·외부 전송 없음/서버·연결 오류 즉시 중단. 기존 기록 보존.
- 실제 비교는 정규화까지만, 엔진/DB/수집/API/웹 제외. 웹 DTO 변경 없음·웹 담당 조치 없음. 모델 운영 채택은 후속.
- 계약 PR은 문서/링크/diff 검토, 코드 테스트 미실행(문서만). 실제 구현/결과는 후속 기능 PR에 기록한다.

### INT-035 — W8 실제 RAG·LangSmith1회 검증과 발표 반영

- 날짜/담당:2026-10-21 / 통합. 상태:실제 검증 완료·품질5/7·실패2건. 기준 develop baf6fab, 후속 docs/rag-langsmith-results.
- PR#97은head d7d0f91/CI39556588989 성공 뒤 baf6fab Squash·트리/메시지 확인·자체 완료 브랜치 정리. 새 사용자 승인으로 w8-rag-20261021-001을 실행했다.
- 상태2·추론6·LangSmith 미국FRS POST26 성공 응답/첫root GET200·ID일치. 원문/답변/본문은 전송하지 않았다. 이번 Ollama 종료·승인/잠금 소진, 재호출 없음.
- 고정7질문5/7. K03은 정답 검색 후 답변 누락, K05는 근거 부족에 출처를 남겨 invalid_output. [결과](rag-langsmith-results.md)·보고서·발표에 실패를 포함한다. 기존24/25와 별도 지표다.
- 영향:문서/발표 산출물만. frontend/·WEB-*·기존 엔진/Agent/API/MCP/평가 코드 불변. 웹 담당은 별도knowledge-answer.v1 계약을 검토할 수 있으나 새 UI 구현/실제 연결은 미완료다. 기존 SSE 경로는 그대로다.
- 남은 범위:Q&A 실제 웹 E2E·기존 추천 tracing·Multi-Agent·실데이터 통합·배포. 이 기록은 새 호출 승인이 아니다. 다음 담당은 통합(발표/검증 증거 정리).

### INT-036 — 인계 후 M02·K03·K05 출력 계약 보완

- 날짜/담당:2026-10-21 / 통합. 상태:구현·합성 검증 완료. 기준 develop `37f7f27`, `fix/model-output-contracts`, 별도 작업 트리.
- 인계 뒤 GitHub 조회:열린 PR 없음·#100 master 병합/CI 성공, 원격 develop/master SHA 일치. 주 체크아웃의 사용자 파일4개와 기존 백엔드 detached HEAD·다른 담당의 활성 브랜치를 보존한다.
- M02 필드별 후보ID/개수·빈 필드/unsupported 제약, K03 규칙Q&A와 실제 구성 요청의 프롬프트 구분, K05 상태별 생성 객체를 추가했다. 사후 검증·오류 거부·재시도0을 유지한다. [구현/검증](model-output-contract-hardening.md).
- 영향:Ollama 요청 형식/selector 사양v2·Q&A 프롬프트·합성 회귀만. candidate-selection.v1/knowledge-answer.v1 외부 계약과 엔진/API/MCP는 유지한다. frontend/·WEB-* 변경 없음·웹 담당 조치 없음.
- 실제 모델/metadata·넥슨·LangSmith·서버/브라우저0회. 기존 소진 승인·실행/잠금·실제24/25와5/7·M02/K03/K05 실패 보존. 생성 개선의 실제 효과/새 형식의 Ollama 수용은 미검증이다.
- 검증:새21/전체pytest1,683개(55.70초)·Ruff239파일/환경/pip 통과, Q&A대역7/7·실제 요청0회. 기존 W8 manifest SHA256도 인계값과 일치한다. PR/병합은 실제 상태로 별도 보고한다. 다음 실제 평가는 새 실행범위·상한 승인 필요. 다른 실데이터 작업은 인수하지 않는다.

### INT-RD-001 — 실데이터 자료 모드와 계약 v1 백엔드 반영 (2026-10-21)

- 날짜/담당: 2026-10-21 / 통합. 구분: 변경 요청·통합 결과. 상태: 백엔드 구현·검증, 웹 대기. 브랜치 `feat/real-data`(develop `37f7f27` 병합 후).
- 식별자: `feat/real-data`에서 `c65e1cd`까지 INT-036으로 기록했다. develop의 INT-036(M02·K03·K05 출력 계약 보완)과 겹쳐 develop 병합 시 실데이터 브랜치 전용 식별자로만 바꿨다. 내용과 결정은 바꾸지 않았다.
- 사용자 결정: [실데이터 설계](real-data-branch-design.md) §6 제안 채택. `web-agent.v1`·`agent-health.v2`·`data_mode` `"synthetic"|"observed"`. master/develop의 v0는 유지한다.
- 변경 전 → 후: 요청·SSE의 `contract_version`과 `versions.web_contract`가 `web-agent.v1`이다. v0 요청은 422 `invalid_request`다. `started.payload.data_mode`와 최종 `data_mode`가 `"observed"`일 수 있다. `/health`는 `schema_version: "agent-health.v2"`, `data_mode`는 `"synthetic"`/`"observed"`, 설정 실패 시 `null`이다. `material` 키는 같다. 관측 모드의 성공/해 없음 `answer` 문구와 `progress.agent` 문구가 바뀐다(설계 §12.2).
- 웹 담당에게 필요한 작업(`feat/real-data`에서만): v1 파서(`data_mode` 두 값, 요청 `contract_version` v1), health v2 파서(`data_mode` null 허용), 자료 모드별 안내·관측 시각 표시(설계 §7), v1 앱 코드로 fixture 재생성. 실제 선수명은 fixture에 넣지 않는다. 이 브랜치의 현재 웹은 v0라 실제 연결 시 요청이 거절된다.
- 검증: 신규11·전체 pytest1,706·Ruff 통과. 실데이터 run b 읽기 전용 대조는 선택기/모델 검증 대역·네트워크0(설계 §12.3). 실제 모델·브라우저 미실행.
- 다음 담당: 웹(파서·표시). 통합은 §9의 7 승인 대기. 가격 단위는 현재 기준 절대 BP로 확인됨(설계 §12.4).

### WEB-008 — 실데이터 브랜치 v1 파서·자료 모드 표시

- 날짜/담당:2026-10-21 / 웹 구현·통합. 상태:구현·로컬 합성 검증 완료. 최초 기준 c65e1cd에서 작업을 시작했고, 다른 담당의 develop 동기화2998c1c를 fast-forward로 받아 최종 검증했다. 작업 브랜치 feat/observed-web-client·별도 작업 트리다.
- 사용자 “다음 단계 진행”에 따라 INT-RD-001(이전 실데이터 INT-036)과 real-data-branch-design §7의 웹 작업을 진행했다. 일반 frontend/AGENTS.md의 develop 기준/대상보다 실데이터 전용 사용자 결정(설계 §3)을 우선해 feat/real-data를 기준/PR 대상으로 한다. master/develop의 웹은 바꾸지 않는다.
- frontend/: webAgentV1으로 요청/응답 v1·health v2·synthetic/observed·설정 실패 null 조합을 검사한다. 한 스트림의 started/final 모드 불일치는 거부한다. 관측 자료/참고가격·관측 시각/기한을 표시하고 요청 기준 시각과 구분한다. 모드 전환 시 이전 표를 제거하며 가격 배율 변환은 하지 않는다.
- fixture는2998c1c의 v1 앱을 합성 자료/선택기 대역으로 호출해 재생성했다. SSE12·HTTP거절6·health7, 두 번 생성한 바이트가 같다. 관측 형식의 파일도 합성 리그에서 임시 생성하며 실제 선수/원본·DB·모델·외부 네트워크/상주 서버는 쓰지 않는다.
- 통합 소유 변경: 설계도 §11과 실데이터 설계 §11·§12.5에 검증을 기록한다. 기존 Python CI의 PR/push 대상을 feat/real-data까지 추가한다. Python 검사·기준은 그대로이고 새 웹 CI는 만들지 않았다. FRS/·기존 tests/·의존성/lock·frontend/AGENTS.md와 기존 WEB 기록은 변경하지 않는다.
- 검증:Node22.23.3/npm10.9.9, 웹 typecheck·125테스트(기존108+17)·build 통과. Python3.11.15 전체pytest1,727(65.60초)·Ruff247파일/환경/pip 통과. 새 패키지 설치 없이 같은 lock의 기존 로컬 의존성을 복사해 사용했다. PR 최신 CI는 별도 확인한다.
- 미실행:실제 모델/metadata·관측 자료 브라우저 E2E·Ollama/Agent/Vite 실행·새 수집·LangSmith/외부 전송·배포. 기존 잠금/소진 승인·실측/데이터/기한은 보존했다. 다음 단계7은 새 실행범위·상한 승인 후 통합 담당이 수행한다.

### INT-RD-002 — 관측 자료 브라우저 E2E 001 중단

- 날짜/담당:2026-10-21 / 통합. 상태:사용자 새1회 승인 후중단. 기준 feat/real-data `1f1ad25`(#106), 별도 코드/기록 작업 트리. [실데이터 설계 §12.6](real-data-branch-design.md#126-관측-자료-브라우저-e2e-001-승인중단).
- 사용자 지정 data 체크아웃의 기존b 경로를 명시하고 report/가공5파일·기한을 검증했다. 자료 복사/수정·타담당 체크아웃/브랜치 변경 없음.
- 승인 상한:metadata2/추론3·Agent POST3/health GET4/OPTIONS3, 순차/재시도0·설치서버 임시 시작/이번 것만 종료. 실제 metadata2회200·내부observed ready, 나머지0회다.
- 브라우저 도구가127.0.0.1:5173 origin 권한을 사용자 거부로 차단해 stopped(browser_origin_permission_denied). 정상·급여 누락·예산 충돌3사례/UI는 전부 미실행, 품질통과로 보고하지 않는다. 다른 브라우저/직접HTTP 우회 없음.
- 이번 Ollama/Agent/Vite만 종료하고 해당PID/세 포트 listener 없음 확인. 수집/다운로드/LangSmith0. 승인루트/001 잠금·manifest·원본로그·summary.json을 Git 제외로 보존한다. 승인 소진/남은 횟수 재사용 금지.
- 문서 내용/경로/링크·diff 확인, 기능테스트 미실행(문서만). 웹/백엔드 코드·WEB-* 기존 기록 불변. 다음 담당은 통합이며, 재개에는 새ID·상한 승인과 브라우저 로컬 origin 접근 허용이 필요하다. 단계7 미완료/기한2026-10-22 17:03 KST 유지.

### INT-RD-003 — 새 E2E 002 승인 뒤 저장된 브라우저 권한/관리 정책 차단

- 날짜/담당:2026-10-21 / 통합. 상태:중단·단계7 미완료. [실데이터 설계 §12.7](real-data-branch-design.md#127-새-승인-002도-저장된-브라우저-권한관리-정책으로-중단). 기준코드1f1ad25/기존b/같은3사례·상한을 재검증했다.
- 사용자가 새002와127.0.0.1:5173 접근 허용을 명시했다. 별도잠금 뒤 metadata2회200·내부observed ready, 추론/Agent POST/health/OPTIONS0회. 브라우저는 저장 권한 또는 관리 정책으로 해당origin 접근이 금지된다고 반환했다. stopped(browser_saved_permission_or_managed_policy_denied),3사례 미실행.
- 이번PID19796/19813/19830만 종료·해당PID/세 포트 listener 없음 확인. 수집/다운로드/LangSmith0·우회/재시도0. 001/002 승인 소진·잠금/manifest/원본로그/summary 보존·남은 횟수 재사용 금지. 다른 담당 data 체크아웃의 미추적 verify_realdata.py와 체크아웃/브랜치/원본 자료는 보존했다.
- 문서만 변경·내용/경로/링크/diff·실제 종료 증거 대조. 기능테스트 재실행 없음. 다음은 사용자 브라우저 권한 설정/관리 정책 해결 확인이며, 그 전003 자동 생성/승인 반복 요청은 하지 않는다. 해결 뒤 새실행ID·상한 확정 필요, 기한2026-10-22 17:03 KST 유지.

### INT-RD-004 — 새 003의 실제 관측 자료·qwen3·웹 v1 E2E 완료

- 날짜/담당:2026-10-21 23:19:39~23:23:46 KST / 통합. 상태:승인된3사례 검증 완료. 기준문서 feat/real-data37a48ed·실행코드1f1ad25(FRS/frontend tree 동일). 결과 문서는 별도 `docs/observed-browser-e2e-results`에서 feat/real-data 대상으로 처리한다. 일반 develop 기준/대상 규칙보다 현재 실데이터 전용 사용자 요청을 우선한다.
- 사용자 새003/기존v0 임시 종료 후복원 승인. 같은 세션 브라우저에서127.0.0.1:5173 접근을 먼저 확인하고 계획·실행기 해시·명시b 자료/기한을 대조했다. 신규 승인루트/소진 잠금을 사용했으며 이전001/002는 보존했다. [실데이터 설계 §12.9](real-data-branch-design.md#129-새-승인-003의-실제-관측-자료모델브라우저-3사례-완료).
- 실제 모델/브라우저 O01 optimal11명·총액37,220 BP/급여200/OVR1,174·독립 검증과 wire/화면 일치. O02급여누락/O03예산충돌 needs_clarification, 두 요청 자료load/엔진0·이전표 제거 확인. 관측 안내/시각·기한/참고가격·요청t0 구분도 AX/PNG로 확인했다.
- 실제 metadata2/추론3·Agent POST3/health GET4/OPTIONS3, 모두200·승인상한 이내·순차/재시도0·넥슨/다운로드/LangSmith0. 임시 서버/탭 종료, 기존 주 체크아웃 v0는 새PID31483으로복원/브라우저확인. 8001/11434 listener 없음.
- report/가공5파일·이전manifest/잠금 종료후 불변 확인. completed manifest SHA256은 `8d658988e46e455b60b79b878597f912fe3b091ae1c9756bd11041afd4bdd8e2`. 증거는 주 체크아웃 Git제외 새승인루트에만 보존한다. 준비 오프라인 recorder·Ruff/format 통과, 이번 결과 PR은 문서만이라 전체 기능검사는 재실행하지 않았다. 원격CI는최신head 확인.
- 003승인 소진/재사용금지·가격기한2026-10-22 17:03:29.357 KST 유지. 타담당 data 체크아웃의 활성 브랜치와 작업 중 staged문서, 사용자미추적4파일은 수정하지 않았다. 웹/엔진/Agent/API/WEB-* 변경 없음. 전체실데이터/모델평가/운영SLA·1-D/F완료로 확대하지 않는다. 과거001/002차단과W6/W8실패·발표의합성경로를보존한다.

### INT-RD-005 — 기존 b의 로컬 MongoDB 적재·전량 대조

- 날짜/담당:2026-10-21 23:49:53~23:49:56 KST / 통합. 상태:RD-3·단계4(DB 사본) 실제 검증 완료. 기준 feat/real-data `e0cf3a6`, 별도 `chore/observed-db-validation`. [DB 검증 기록](observed-db-load-validation.md).
- 사용자 다음단계 요청 후 전용계정 자동생성/.env 로컬보관·고정이미지 설치·적재를 명시 승인했다. 기존비어있지않은설정/파일바이트보존·권한0600·Git제외, 비밀값출력/커밋0. 새MongoDB7.0.45는127.0.0.1:27017/frs와새영속볼륨에서실행했다. 기존다른컨테이너/볼륨·v0 PID31483보존.
- 기존b를직접읽어report/가공5파일해시·35,948건BSON왕복·DB초기0건검증후실제적재1회. 카드1,634/급여11,438/가격11,438/강화9,804/자격1,634 전량파일일치·감사기록1건. 가격unknown91·관측시각/기한유지, 5인덱스확인.
- 같은명시배치/시각·정확ST/급여99/예산130,000의5강265·11강0은DB/파일검색결과전체동일. 중복배치probe는쓰기전거부·건수/감사불변. 실데이터롤백실패주입/새추천실행은없음.
- completed manifest SHA256 `7193899fafb680981c1168ab202203833d83469b6e4b29b87ce0438e35ba2fa9`. Git제외새실행루트/잠금보존. 새수집/모델/metadata/LangSmith0·기존E2E승인/기한변경0. MongoDB는유지하고Agent파일공급/기존웹·엔진코드는변경하지않았다.
- 문서전용PR의내용/링크/diff·실제증거검토, 로컬전체기능검사는재실행하지않음. 최신head CI는별도확인한다. 사용자파일·다른담당활성브랜치/관측자료·master/develop보존, 일반develop기준/대상보다사용자실데이터전용 feat/real-data기준/대상을우선한다. 전체1-D/F·운영SLA완료승격없음.

### WEB-RD-001 — 서버 상태에 관측 실행 ID 표시

- 날짜/담당/ID: 2026-10-21 / 웹(사용자가 이 세션에 웹 보완을 지시) / WEB-RD-001. 실데이터 브랜치 전용 식별자. 상태: 구현·로컬 검증.
- 기준: `feat/real-data` `e0cf3a6`(INT-RD-004 E2E 완료 뒤). WEB-008·INT-RD-004를 읽었다.
- 변경(`frontend/`만): 관측 모드의 `/health`가 ready/unavailable이면 서버 상태에 "관측 실행"으로 `material.batches`의 실행 ID를 보인다. 서버가 명시한 값만 쓰며 최신 실행을 추측하지 않는다. 합성 모드에서는 보이지 않는다. 계약·파서·fixture는 바꾸지 않았다.
- 함께 검토한 보완 후보 중 관측 기준 해 없음 안내와 v0 요청 422 fixture는 WEB-008(#106)에 이미 있어 추가하지 않았다.
- 검증: 웹 타입 검사·Vitest 125개(기존 테스트에 관측/합성 표시 단언 추가)·빌드, 루트 pytest·Ruff. 실제 서버·모델·브라우저 실행 없음.

### INT-RD-006 — 로컬 DB 관측 공급기와 Agent 연결

- 날짜/담당:2026-10-22 / 통합. 상태:구현·합성/실제 로컬 대역 대조 완료. 사용자 다음 단계 요청으로 DB 공급기 계약·구현/검증을 진행했다. 기준736dfde에서 별도 `feat/observed-db-provider`, 다클럽 PR#112의26d82bb를 병합해 보존했다. [계약·검증](observed-db-provider.md).
- `FRS/agent/mongo_material.py`와 runtime의 명시 `AGENT_MATERIAL_SOURCE=file|mongodb` 선택. 기본 파일·합성 유지, DB는 관측 모드만·로컬 전용. 원본 보고서/가공해시·전체 typed 행 SHA/건수·적재 기록을 요청마다 대조하고 DB 행을 반환한다. 누락/변조/오류면 중단, fallback/쓰기/재시도/최신 선택 없음. shared Client는 명시 retry_reads=False 옵션만 추가, 기존 기본 동작 보존.
- 시작 DB 무결성 실패는 모델 검증 전 not_configured, 만료는 data_expired. health는 기존 시작 스냅샷이며 실시간 DB ping을 추가하지 않는다. 실행 중 DB 오류는 기존 안전 error SSE/스쿼드 없음·슬롯 해제다. wire v1/health v2·엔진/웹 파일·다른 WEB 기록 불변.
- 합성 경계·장애/변조·명확화·파일/DB 최종 wire 비교 검증. 실제 `observed-db-provider-20261022-002`는 기존b35,948행/unknown91/감사1건을 읽어3사례 HTTP 최종 응답·health 동일, 정상11명/37,220 BP/급여200/OVR1,174·독립검증. 누락/충돌 요청 DB0. 모델 검증/선택 대역, 실제 모델/metadata/수집/전송/DB쓰기/브라우저0.
- 초기001 검사기 입력13만 BP의 준비차단/기대불일치 중단 기록 보존, 002는 기존 E2E 문장으로 별도 읽기 전용 검사. completed manifest SHA256 `91ebfda11ca6d9507fa126748e2c74ae382214560a2937eeca42662b0d88e8d7`. 원본 해시·DB 행/감사 전후 불변, 기한2026-10-22 17:03:29.357 KST 유지.
- 검증:신규 합성30개·PR#112/113 최신1f1e385 포함 전체pytest1,775개(87.07초)·Ruff/format254파일·환경/pip 통과. 후속 병합의 공급기/Agent/DB/엔진 코드 불변 확인. 웹 파일/계약 불변으로 웹 검사 재실행 없음. 실제 로컬 대조 검사기 Ruff/format 통과.
- 일반 develop 기준/대상보다 사용자 실데이터 전용 feat/real-data 기준/대상을 우선한다. master/develop·사용자 파일·기존v0/DB·다른 담당 체크아웃/자료/브랜치와 종료 잠금 보존. 실제 모델+DB+브라우저 E2E는 별도 새 계획/상한 승인 후이며 완료로 보고하지 않는다. PR 최신 head CI는 별도 확인한다.

### INT-RD-007 — 추천 급여310 고정 계약

- 날짜/담당:2026-10-22 / 통합. 사용자 고정 요청과 후속 “항상310·생략 자동·다른 값 수정 안내” 답변 확인. [계약](fixed-salary-310-contract.md). 기능/새 실제 실행은 아직 미실행이다.
- 기존 원문 급여 필수/기본값 금지 중 새 웹/API·MCP 추천 범위를 변경한다. 시스템 정책310과 원문 근거를 구분하며 기존 내부 계약·과거 평가/실행·관측 자료·다른 담당·master/develop을 보존한다. 계약 문서 PR과 기능 PR을 분리한다.
- 문서 내용/경로/링크·diff 검증, 문서만이라 기능 검사는 재실행하지 않음. PR 최신 head CI는 별도 확인한다. 새 수집/모델/metadata/브라우저/DB쓰기/전송0회. 일반 develop 기준보다 사용자 실데이터 전용 feat/real-data 기준/대상을 우선한다.

- 날짜/시간(KST), 담당/역할, 고유 ID:
- 구분: 진행 / 설계 차이 / 변경 요청 / 질문 / 통합 결과.
- 상태: 제안 / 확인 / 구현 / 검증 / 병합 / 차단 / 보류 / 철회.
- 사용한 develop SHA·작업 브랜치·작업 디렉터리 식별:
- 적용한 설계도/계약 버전·의존 기록 ID:
- 변경 전 → 후·이유·최소 합성 재현:
- 영향 경로·호환성·상대에게 필요한 작업:
- 사용자 결정 필요 여부·결정 근거/답변:
- 검증 명령·실제 결과·미실행 항목:
- PR URL·검증 head·병합 SHA(실제 확인 후):
- 다음 담당/해야 할 일·현재 차단:

### INT-RD-009 — 급여310·DB·실제 브라우저 E2E004 중단

- 날짜/담당:2026-10-22 / 통합. 상태:stopped·실제2/4검증. 기준 feat/real-data be14ee6, 결과 별도 docs/observed-salary-e2e-results. [종료 기록](observed-salary-browser-e2e.md)·[실데이터 설계 §12.11](real-data-branch-design.md#1211-급여310mongodb실제-웹-e2e004-중단).
- 새004/기존v0임시교체·복원 승인 후 해시/기한/PID/브라우저접근재확인. 기존b/실제qwen3/로컬MongoDB/웹v1, 급여생략과명시310은 동일optimal11명·129,720 BP·급여283·OVR1,295,독립검증/wire/화면일치. 300/예산충돌은미실행.
- O02뒤페이지초기화, 재연결하면health상한초과로추가요청없이중단. 원인미확인·권한거부/모델·HTTP오류증거없음. Vite로그준비후reload없음. metadata2/추론2/POST2/health3/OPTIONS2,실행DB4연결/find28+중단후읽기감사1/7=5/35·모두종료·쓰기/수집/다운로드/LangSmith0.
- 임시PID15837/15880/15912종료·8001/11434없음·기존v0 PID16148복원/화면확인·DB유지. 원본해시/35,948행/unknown91/감사1·기한2026-10-22 17:03:29.357 KST불변. stopped manifest SHA256 `71231feac1aa63030a6304074fa744558b0c7d1ffb262e661771fe938111b02f`·잠금/기존001~003보존.
- O01전체AX도구관측/PNG보존,저장txt는변경없음diff만이라증거한계기록. O02전체AX11행/합계대조. 최초사후검사기의O01전체파일기대assertion은추가요청/증거교체없이한계로정정. 빈결과“다섯조건”잔존문구는실행범위밖으로미수정. 제품코드/WEB-*불변·문서전용검증,최신head CI별도확인.
- 일반develop기준보다사용자실데이터전용feat/real-data대상을우선. 사용자파일/타담당체크아웃·수집·브랜치/보호브랜치·과거평가/1-D/F미완료보존. 004승인소진·자동재시작/005없음. 다음은모델없는브라우저수명원인확인과새계획/승인,4사례완료로보고하지않는다.

### INT-RD-010 — 모델 없는 브라우저 상태 비교·관측 보완

- 날짜/담당:2026-10-22 / 통합. 기준 feat/real-data0f39112, 별도 docs/browser-state-diagnostics. 사용자 다음 단계 요청으로 [모델 없는 진단](browser-state-diagnostics.md)을 수행했다.004 승인/잠금을 재사용하지 않았다.
- 실제 IAB 같은 origin에서 v0·v1 개발·v1 정적 모의 화면 각각2회/총6회 제출, 기본/전체 AX 결합 캡처 뒤 입력/연결/11명 표 유지. 초기화 미재현·원인 미확인.004 캡처~다음 입력은 약3초로 장시간 방치가 아니며, 관련 로컬 로그/현재 세션 도구 시각에서 확정 원인은 찾지 못했다. 앱/권한 변경·우회/외부 로그 전송 없음.
- 전체 AX를 PNG 전후 저장하고 origin/연결/입력/자료/결과 변화를 거부하는 Git제외 관측 가드·합성 경계 검사·실제 preview 모의 검증 통과. 클릭/전송/복구는 하지 않는다. 제품 수정이나 실제 E2E 성공으로 대체하지 않는다.
- 임시v1 PID19340/19669와 탭 종료, 기존v0 PID19940 복원/브라우저 확인·DB유지·8001/11434 없음. 모델/metadata/Agent/DB/수집/LangSmith0.004 manifest/기존b 해시 불변·기한 원래대로·사용자/다른 담당/보호 브랜치 보존.002 completed_no_reset_reproduced manifest SHA256 `fdf6623cd3bbb26df4566f0fdfa0cdfeb830ef296bd4b8cff2f5701b98f48a6a`.
- 문서/증거/diff·Node 경계 검사·모의 브라우저 비교·웹 빌드 통과. 문서만 변경해 전체 pytest/Vitest 재실행 없음·최신CI 별도 확인. 미실행 급여300/예산 충돌·빈 결과 다섯 조건 문구는 남아 있고 자동005/새 실제 모델 호출 없음. 후속 실제 검증은 새 계획/상한 승인 필요.

### INT-RD-011 — 새 승인005의 실제 급여300·예산 충돌 검증 완료

- 날짜/담당:2026-10-22 / 통합. 상태:005 completed·남은2사례 실제 검증 통과. 소스09ac7d7/최신문서a36f916의 FRS/frontend tree동일·사용자 새005/원인미확인수용/v0임시교체·복원 승인. [실제 결과·한계](observed-salary-edge-e2e.md).
- 기존b/로컬MongoDB/실제qwen3:8b/정적웹v1. O03 급여300은 prepare.fixed_salary_cap·모델/요청DB/엔진0, O04 예산 충돌은 conflicting_values·모델1/요청DB/엔진0. 전후전체AX/PNG·원문/실제연결/관측ID/제목/표없음과 POST전증거해시 확인.005페이지초기화없음·004원인은미확인유지.
- metadata2/추론1/Agent POST2/health3/OPTIONS2·모두200·순차/재시도0. DB시작2+후검증1=3연결/3종료/find21,원본35,948행/unknown91/감사1대조·기한/해시/이전001~004불변.쓰기/수집/다운로드/LangSmith0.005승인소진·재사용/자동재시작금지.
- 임시PID46088/46207/46419와 탭 종료·8001/11434없음·v0 PID48865복원/브라우저확인·DB유지. completed manifest SHA256 `7eae4c801f21f4d34cd0f97e307d45869d84ca783a62e927fac8a9507b4b87c4`.004정상2+005명확화2로요청별4사례검증,동일세션4연속이나이전정상표제거검증으로합치지않는다.
- 준비 socket차단대역·정확상한/증거누락·변조/선차단/연결종료/승인·증거·종료게이트,실행기Ruff/format·정적웹타입/빌드통과.결과문서PR만변경·내용/링크/diff/실제증거확인·전체로컬pytest/Vitest재실행없음·최신CI별도확인.제품코드/WEB-*·타담당수집중단기록·사용자/보호브랜치·과거평가/1-D/F보존.일반develop대상보다사용자실데이터전용feat/real-data요청우선.

### WEB-RD-002 — 빈 결과 안내를 네 입력·급여310 정책에 맞춤

- 날짜/담당: 2026-10-22 / 통합 겸 이번 웹 문구 수정 담당(사용자가 이 세션에 1번만 지시). 기준 `feat/real-data` `21fcbc54b60ff5e2606d4f44c899af9f96163878`, 별도 `fix/fixed-salary-empty-state` 작업 트리. WEB-008·INT-RD-008/011·급여310 계약을 확인했다.
- 변경: `frontend/src/App.vue` 빈 결과의 “조건 다섯 가지”를 예산·클럽·포메이션·강화 네 가지로 수정하고 급여 상한310 고정·급여 입력 생략 가능을 명시했다. 입력란의 기존 안내와 일치시킨 문자열 두 줄 수정이다. 요청/계약/엔진/Agent/API·자료/기한은 그대로다.
- 이번 사용자 웹 문구 수정 요청을 과거 통합 담당의 웹 수정 제외보다 우선한다. 실데이터 전용 기준/PR 대상은 일반 develop 규칙보다 사용자 확정 `feat/real-data`를 우선한다. 설계도 검증 로그는 통합 담당으로서 함께 기록한다.
- 검증: 웹 typecheck·기존 Vitest129개·build 통과. 전체 pytest1,792개(75.48초)·Ruff/format259파일 통과. 단순 안내 문자열 수정으로 새 테스트는 추가하지 않았다. 실제 모델/metadata/Agent/DB/수집/다운로드/브라우저/전송0, 실행 중 v0·DB와 타담당 첼시/뮌헨 작업 및 사용자 파일 보존. PR 최신 head CI는 별도로 확인한다.

### INT-RD-PACE-001 — 수집 페이싱 A 격리 구현·설계 보완

- 날짜/담당:2026-10-22 / 통합. 사용자 검토 보완·별도 worktree 요청으로 `dd8d182` 기준 `fix/real-data-pacing`에서 A를 구현하고 B/C는 설계만 보완했다. [범위·형식·B/C 결정 조건](real-data-collection-speedup.md). 원래 Git제외 인계문은 보존했다.
- A: 공용 전송의 기본1초 대기/정책은 유지하고 catalog만 명시 대기 훅·단조 ns 페이서를 사용한다. 새 CLI 실행은 timing_version2·세션 호출 직전UTC/단조 시각, 엄격1초 간격을 기록·검증·재생한다. 기존 형식/관측·1ms 허용 오차는 소급 변경하지 않는다. 요청 전 예약·순차/재시도0·오류중단·기한을 유지한다.
- 작은 합성92개(0.90초)·변경5개 Python파일 Ruff/format·diff 통과. 새/기존 한카드 재생/독립검증·새 파일공급기,0.999초/1ns미달·시각누락/오류·형식불일치 거부,0.3초 응답+0.1초 기록 흡수/긴응답 추가대기0/이른sleep/UTC보정/30초응답/단일시도·기본전송 호환을 확인했다. 실제 HTTP/소켓/모델/DB/수집0.
- 09:30 KST 수집PID20802·caffeinate20803과 data담당 checkout(feat/real-data/dd8d182,clean)을 읽기 전용 확인했다. 해당경로/환경/자료/프로세스·주checkout 사용자파일/기존v0/DB는 수정하지 않았다. 사용자와 정한 순서에 따라 전체검사·실제배치 검증/속도측정·PR/CI/병합은 수집종료 후다. 해당 준비 시점에는 부분검증이며 실측13%단축·전체검증/병합 완료를 뜻하지 않았다. 새실제실행 승인은 없다.
- 일반 develop 생성/대상보다 사용자 실데이터 전용 feat/real-data 기준을 우선한다. 다른 담당의 진행중 수집/체크아웃과 원래종료기록/잠금을 보존했다. 준비 시점에는 원격반영을 보류하고 작업 worktree를 후속 검증용으로 유지했다.

- 후속 사용자 “계속 진행” 요청: 09:34 KST 수집running·3,501/5,800회 확인. 수집중 로컬부하를 피하기 위해 원격CI/draft PR부터 준비하고, 로컬전체검사/실제완료배치 호환검증/병합은 종료뒤 진행한다. 원격검사 미확인 상태를 통과로 보고하지 않는다. 이전 준비단계의 원격반영 보류보다 이번 진행 순서를 우선한다.

- 수집 종료 후 사용자 재개: PR#126의 3클럽 완료 기록 `616d39a`를 일반 merge로 반영했다. data담당 checkout clean·completed5,531회·활성수집 없음 확인. 전체pytest1,829(74.22초)·Ruff/format262·환경/pip 통과. 기존리버풀b(1,656회/1,634장·54.030초)와 새3클럽b(5,531회/5,445장·387.140초)를 새 검증기로 전체재생/독립대조해 가공5파일 일치를 확인했다. 소켓차단·네트워크0, 원본/가공해시·기한·이전실행/잠금·타담당checkout·기존v0/DB 보존. 이전 중단된 부분재생은 통과로 세지 않았다. 새실제수집/모델/DB0, B/C는 설계만·개선후실수집속도 미측정. PR#125 최신head CI·최종diff·base/head를 확인한 뒤 사용자 확정 feat/real-data로 Squash하며 결과는 별도 로컬receipt로 보관한다.

## INT-RD-INTEGRATE-001 — 실데이터 소스의 mainline 통합 (2026-10-22)

- 사용자 요청: feat/real-data → develop → master 순서의 PR·검증·Squash 병합. 과거 합성/실데이터 브랜치 분리보다 이번 명시 요청을 우선하며 배포·새 실제 실행은 포함하지 않는다.
- 기준: develop 67adaa1 / feat/real-data bfd6b6a / master 3862a8b. 별도 worktree의 chore/real-data-integration에서 준비하며 최신 develop 테스트 개선 두 개와 급여310 문서 결정을 모두 보존한다. Python CI에 master 대상도 추가한다.
- 검증: Python1,829(24.41초/4 worker)·Ruff/format263·환경/pip·고정 의존성86건 대조 통과. 웹 타입/129테스트/빌드 통과. 첫 환경의 의존성 누락 실패는 통합 기록에 보존하고 올바른 경로로 전체 재검증했다.
- 범위·결과·제한은 [통합 기록](real-data-mainline-integration.md)을 따른다. 실제 자료/비밀값·기존 프로세스·다른 담당 체크아웃·사용자 파일·종료 승인/잠금/기한을 보존한다. E2E007은 백엔드 성공/전체 stopped를 구분하고, 사용자 별도 탭 클릭 가능성을 미확정 원인으로 기록한다.

## INT-RD-SALARY-LINK-001 — 강화별 급여·능력치 파생 연결 수정 (2026-10-22)

- 사용자 요청: develop에서 별도 브랜치를 만들어 전원5강 추천 오류 수정. 기준 origin/develop ec9a1a7, 작업 fix/derived-reinforcement-salary. 주 체크아웃 master·사용자 미추적4개·타 담당 체크아웃·자료/DB·기존 프로세스는 보존한다.
- 후보 검색/독립 검증의 직접 관측 버전 일치를 유지하고, 같은 원본의 수집기 파생 쌍만 카드·강화·출처·배치·시각/기한 대조 후 허용한다. 버전 덮어쓰기/원본 변환/DB 적재는 없다. 스냅샷 정책 해시를 갱신한다.
- 합성29개 추가, 전체pytest1,858(29.06초)·Ruff/format265·환경/pip 통과. 최초 경계 테스트의 유효기간 구성 오류1건은 합성 입력을 고친 뒤 재검증했다. 실제 파일 전후 해시 불변·첨부 화면 조건의 전원11강 optimal/독립검증 통과. 모델·HTTP·DB·새수집·외부전송0이다.
- 상세 수치·예산 경계·출처 변조 거부·남은 실행 범위는 [수정 기록](derived-salary-link-fix.md)을 따른다. CI는 최신 PR head에서 확인한다. master 병합/실제 브라우저 재실행·서버 교체는 이번 범위가 아니다.

## INT-BUDGET-001 — OVR 동점 내 예산 활용 (2026-10-22)

- 사용자 선택: OVR 최대 유지·동점이면 예산 더 활용. 기준 develop5d83876, 별도 feat/budget-tiebreak. 기존 국적 수집/빈 목록 수정과 타 담당 작업·주 체크아웃/서버/DB를 보존한다.
- CP-SAT의 OVR 최적을 고정한 뒤 사용액을 최대화한다. 10초/1스레드/시드123을 모든 단계가 공유하고 작은 금액 안전 정수 목적·큰 BP 잔액 자리별 비교로 손실 없이 처리한다. 미확정 때 같은 OVR의 기존 더 비싼 유효해를 보존하고 코드 출력에서 예산 최적 미확정을 알린다.
- 추가19개 포함 전체pytest1,883(29.92초)·Ruff/format·환경/pip, 합성 시간/금액/오류/출력 회귀와 동일60문제 D6를 통과했다. 실제 파일의 리버풀 사례는 OVR1538·급여310 유지/총595억3,728만 BP로 개선했고 독립검증/원본해시 불변이다. 최초 시간 미확정 결과도 보존한다. 원본/모델/DB/네트워크·기존 종료 승인·시각/기한 변경은 없다.
- 상세 계약·수치·미실행 범위는 [동점 예산 활용](budget-tiebreak-contract.md)을 따른다. CI는 최신 head에서 확인하며 이번 선택을 master 병합/서버 교체/실제 모델 호출 승인으로 확대하지 않는다.

## INT-IMP-001 — 보완 작업 병합 결과와 계약 변화 (2026-12-28)

- 기준: develop `53350eb`(PR #173~#184). master 미반영. 위 "현재 기준"·"계약·환경 확인 대기" 표는 2026-10 시점 기록이며 다음 항목은 이 기록이 대체한다.
- 웹 영향: `/health` 기본 응답은 `agent-health.v3`(`selector` 추가, `rule`이면 `model: null`). 웹은 v2·v3를 모두 받는다(#180, 웹 담당 범위 `frontend/`) 뒤 서버를 전환했다(#181). `web-agent.v1`·`v2` 응답 필드와 형식은 바꾸지 않았다. 버전 해시 값은 바뀌었다.
- 입력: 별칭(`뮌헨`, `4231`, `8강 이상`/`이하`/`부터`)과 요청 어미·공백 구분을 받는다. MCP는 별칭을 받지 않는다.
- 로컬 실행: 합성 시연용 `docker-compose.demo.yml`(Agent 8001·웹 5173). `frontend/Dockerfile`·`nginx.conf` 추가(#182).
- 검증: 통합 `pytest` 2,390·Ruff 통과(Windows). #180의 웹 타입/258테스트/빌드는 [W 기록](improvement/W.md), 화면 3사례는 [H 기록](improvement/H.md). 저장 fixture `backend-agent-app.json`의 v3 재생성은 하지 않았다.
- 남은 것: 추천 시간 16초 미달, 평가 도구 v1 불일치, MCP 별칭, 인용 정확도 미측정, F2 미실행([R](improvement/R.md)).

## WEB-STAT-001 — `stat_score` 실험 방식의 웹 연결 (2026-12-28)

- 기준: develop `5f4f58a`(계약 [web-agent-v2 §10](web-agent-v2-contract.md)). 범위는 `frontend/`와 이 기록이다. 별도 작업 디렉터리에서 작업했다.
- 방식 목록은 OVR·다요소 필수, `stat_score` 선택이다. 2개·3개 목록을 모두 받고 모르는 ID·중복은 거부한다. 점수 상한은 방식별(다요소 10000/110000, `stat_score` 20300/223300)이며 `stat_score`에 단계가 있으면 거부한다. `off_position`은 "타 포지션"으로 보인다.
- 검증(로컬): Node 24.22.1·npm 10.9.9로 lock 설치 후 Vitest 292개·타입 검사·빌드 통과. CI 고정 Node 22.23.3 결과는 PR에서 확인한다. 합성 자료만 사용했고 서버·브라우저 E2E는 하지 않았다.
- 통합 담당 요청: 서버는 이 웹이 병합된 뒤 3개 목록을 내보낸다.

## WEB-TEAMCOLOR-001 — 팀컬러 표시 전환 (2026-12-28)

- 기준: develop `f18c228` 이후 [계약](gk-concession-team-color.md) 병합본. 범위는 `frontend/`와 이 기록이다. 별도 작업 디렉터리에서 작업했다.
- v2 `squad.team_color`와 행의 `team_color_bonus`·`team_color_ovr`을 선택 항목으로 받고 합이 맞지 않으면 거부한다. 기본/팀컬러 적용 전환, 선수 상세 `GET /cards/{spid}/team-color` 조회, `stat_score` 문구의 필드 우선 설명을 더했다.
- 검증(로컬): Node 24.22.1·npm 10.9.9로 lock 설치 후 Vitest 307개·타입 검사·빌드 통과. CI 고정 Node 22.23.3 결과는 PR에서 확인한다. 합성 자료만 사용했고 서버·브라우저 E2E는 하지 않았다.
- 통합 담당 요청: 서버는 이 웹이 병합된 뒤 `team_color`를 내보낸다.

## WEB-PLAYER-001 — 선수 조건 선택 항목 표시 (2026-12-29)

- 기준: develop `7dba6ab`([계약](player-conditions-contract.md) §3). 범위는 `frontend/`와 이 기록이다. 별도 작업 디렉터리에서 작업했다.
- v2 `conditions.player_rules`·`focus`와 행의 `weak_foot`을 선택 항목으로 받고 맞지 않으면 거부한다. v1 파서는 바꾸지 않았다. 조건 목록에 실제 자리를 함께 보이고, `focus`가 있으면 대상 자리의 급여·비용 합과 비율을 보인다.
- 검증: 로컬 런타임이 Node 16뿐이라 타입 검사·Vitest·빌드는 PR의 CI(Node 22.23.3)에서 확인한다. 합성 자료만 썼고 서버·브라우저 E2E는 실행하지 않았다.
- 통합 담당 요청: 서버는 이 웹이 병합된 뒤 새 항목을 내보낸다.

## WEB-PLAYER-002 — 선수 조건 입력 예시 (2026-12-29)

- 기준: develop `e31ccab`([계약](player-conditions-contract.md) §6). 범위는 `frontend/`와 이 기록이다. 별도 작업 디렉터리에서 작업했다.
- 입력 예시 2개와 작성 형식 안내(새 금액·클럽·강화 표현, 선수 약발, 공격 투자)를 더했다. 새 예시 문장은 서버 규칙 경로와 정규화에서 ready를 확인했다.
- 검증: 로컬 런타임이 Node 16뿐이라 타입 검사·Vitest·빌드는 PR의 CI(Node 22.23.3)에서 확인한다. 서버·브라우저 E2E는 실행하지 않았다.

## INT-CLUBS-001 — 지원 클럽 11개로 확대 (2027-01-01)

- 급여 315 응답의 `supported.clubs`가 11개가 되고 `conditions.team_color`에 새 8개 이름이 올 수 있다: 레알 마드리드, FC 바르셀로나, 맨체스터 유나이티드, 맨체스터 시티, 아스널, 토트넘 홋스퍼, 파리 생제르맹, 유벤투스.
- 웹 담당 요청: `SUPPORTED_CLUBS`와 클럽 선택 목록·입력 안내에 8개를 더한다. 반영 전에는 새 클럽 응답이 계약 검사에서 거부된다. 기존 3개 클럽 응답은 영향 없다.
- 새 8개는 `squad.team_color`가 없고 `GET /cards/{spid}/team-color`가 `unsupported_club`(422)이다.

## WEB-CLUBS-001 — 지원 클럽 11곳 반영 (2027-01-01)

- 기준: develop `c79d73e`. INT-CLUBS-001에 대한 응답. 범위는 `frontend/`와 이 기록이다. 별도 작업 디렉터리에서 작업했다.
- `SUPPORTED_CLUBS`를 서버 순서의 11곳으로 늘렸다. 선택 목록·모의 지원 목록·입력 안내가 함께 바뀐다. 새 8곳은 정식 이름만 안내한다.
- 팀컬러 보너스 규칙이 없는 클럽의 결과는 전환 버튼 대신 미지원 안내를 보인다. `squad.team_color`가 없으면 `GET /cards/{spid}/team-color`를 호출하지 않아 422 `unsupported_club` 오류가 화면에 나타나지 않는다.
- 검증: 로컬 런타임이 Node 16뿐이라 타입 검사·Vitest·빌드는 PR의 CI(Node 22.23.3)에서 확인한다. 합성 자료만 썼고 서버·브라우저 E2E는 실행하지 않았다.

## WEB-CLUBS-002 — 지원 클럽 14곳 반영 (2027-01-01)

- 기준: develop `757d2b8`. 서버 PR #281의 `INT-CLUBS-002`에 대한 응답이다. 범위는 `frontend/`와 이 기록이다.
- `SUPPORTED_CLUBS` 끝에 AS 로마, 피오렌티나, 코모 1907을 더했다. 선택 목록·모의 지원 목록·입력 안내가 함께 바뀐다. 팀컬러 미지원 안내는 그대로 쓴다.
- 검증(로컬): Node 22.23.3·npm 10.9.9에서 타입 검사·Vitest 410개·빌드 통과. 합성 자료만 썼고 브라우저 E2E는 하지 않았다.

## WEB-BUDGET-001 — 진단·동점 비교·예산 확장 응답 읽기 (2027-01-01)

- 기준: develop `c797f49`, [계약](budget-options-contract.md) §3. 범위는 `frontend/`와 이 기록이다. 별도 작업 디렉터리에서 작업했다.
- v2 `diagnosis`, `tie`, `conditions.budget_stretch`, `squad.over_budget`을 선택 항목으로 받고 맞지 않으면 거부한다. 최저 비용 스쿼드에는 기본 스쿼드와 같은 검사를 쓴다. 확장 결과에서만 지불액 상한이 예산의 110%다. 화면은 바꾸지 않았다.
- `tie`가 없는 `ovr` 응답도 받는다. 서버 최저 비용 PR이 병합된 뒤의 웹 PR에서 필수로 바꾼다.
- 검증(로컬): Node 22.23.3·npm 10.9.9에서 타입 검사·Vitest 382개·빌드 통과. 합성 자료만 썼고 서버·브라우저 E2E는 하지 않았다.
- 통합 담당 요청: 서버는 이 웹이 병합된 뒤 새 항목을 내보낸다.

## WEB-BUDGET-002 — 해 없음 진단과 동점 비교 표시 (2027-01-01)

- 기준: develop `eefedeb`, [계약](budget-options-contract.md) §3. 범위는 `frontend/`와 이 기록이다. 별도 작업 디렉터리에서 작업했다.
- 해 없음 결과에 확인한 사유와 최소 필요 예산을 적는다(요약 바와 결과 영역). 금액은 반올림하지 않는 억·만 표기와 BP 전체를 함께 쓴다.
- `tie.status=found`면 "예산 활용"과 "최저 비용"을 나란히 보이고(좁은 화면은 위아래), 고른 쪽으로 전술 보드·선수 표·선수 상세·지정 버튼이 바뀐다. 기본은 "예산 활용"이며 어느 쪽이 낫다고 적지 않는다. `same`·`unchecked`는 한 줄만 적는다.
- `WEB-BUDGET-001`에서 선택이던 `tie`를 확장이 아닌 `ovr` `optimal`에서 필수로 바꿨다. v2 합성 서버 기록을 생성기로 다시 만들었다.
- 검증(로컬): Node 22.23.3·npm 10.9.9에서 타입 검사·Vitest 389개·빌드 통과. 모의 응답만 켠 개발 서버에서 넓은 화면과 390px를 확인했고 가로 스크롤은 없었다. 실제 서버 연결·E2E는 하지 않았다.

## WEB-BUDGET-003 — 예산 10% 확장 버튼과 비교 (2027-01-01)

- 기준: develop `ef0fe4b`(서버 PR #273 포함), [계약](budget-options-contract.md) §2 C. 범위는 `frontend/`와 이 기록이다.
- "예산 10%까지 넘겨 보기"는 `ovr` 결과가 `optimal`이거나 해 없음의 최소 필요 예산이 110% 이하이고, 만료 전이며, 확장 결과가 아닐 때 보인다. 누르면 기본 결과를 만든 요청에 `budget_stretch: 10`만 더해 보내고, 기본 결과는 남긴다. 새 일반 요청은 둘 다 지운다.
- 버튼은 실제 연결용이다. 모의 모드는 확장 비교 시나리오 세 가지(오름·그대로·해 없음)에서만 보인다. 그 밖의 모의 시나리오에는 확장 응답이 없다.
- OVR이 오르면 초과액·초과율·바뀌는 선수 수·확장 스쿼드를, 그대로면 한 줄만 적는다. 자료 버전이나 OVR 기준이 다르면 비교하지 않고, 확장이 `feasible`이면 최적성을 확인하지 못했다고 적는다.
- 응답의 `conditions.budget_stretch`가 요청과 다르면 프로토콜 오류로 본다. v2 합성 서버 기록에 확장 3건을 더해 다시 만들었다.
- 검증(로컬): 타입 검사·Vitest 407개·빌드 통과. 모의 응답만 켠 개발 서버에서 세 경우와 390px를 확인했고 가로 스크롤은 없었다. 실제 서버 연결·브라우저 E2E는 하지 않았다.

## INT-CLUBS-002 — 지원 클럽 14개, ICONTM_B 제외 (2027-01-01)

- 급여 315 응답의 `supported.clubs`가 14개가 되고 `conditions.team_color`에 AS 로마, 피오렌티나, 코모 1907이 올 수 있다(이 순서로 11개 뒤에 붙는다).
- 웹 담당 요청: `SUPPORTED_CLUBS`와 클럽 선택 목록·입력 안내에 3개를 더한다. 반영 전에는 새 3개 클럽 결과가 계약 검사에서 거부된다. 기존 11개 클럽 응답은 영향 없다.
- 새 3개는 `squad.team_color`가 없다(기존 미지원 안내를 그대로 쓴다).
- ICONTM_B 카드는 추천·`/cards/search`·`/cards/{spid}`에 나오지 않는다(`card_not_found`). 응답 형식은 같다.

## WEB-TRAIT-001 — 8강 특성 가정과 상세 미확인 안내 (2027-01-02)

- 기준: develop `1d0a598`, [작업 지시서](db-first-recommendation.md) PR 10. 범위는 `frontend/`와 이 기록이다. 서버 PR 10보다 먼저 병합한다.
- `stat_score` 점수 상한을 선수 21,050·합계 231,550(100배 정수)으로 올렸다. 능력치 200 + 약발 3 + 신체 3 + 특성 4.5다.
- 8강 이상 행의 선택 필드 `assumed_trait`(8강에서 고른 것으로 계산한 특성 이름)를 표와 선수 상세에 보인다. 다른 방식의 결과와 8강 미만 행에 있으면 거부한다.
- `data_notice`는 `unpriced_cards`·`unchecked_cards` 가운데 하나 이상이다. `unchecked_cards`는 상세를 확인하지 못해 뺀 카드 수이며 `stat_score` 결과에만 있다.
- 수집 진행 단계의 이름을 "가격 확인"에서 "자료 확인"으로 바꿨다. 상세를 받을 때도 같은 단계를 쓴다.
- 검증: 웹 CI. 로컬 Node가 16이라 로컬에서는 실행하지 않았다.

## 인계/병합 체크

1. 양쪽은 각자 최신 develop과 이 기록을 읽고 자기 범위/의존 버전을 확인한다. 공유 파일은 실시간 채널이 아니므로 기준 SHA를 남긴다.
2. 웹은 자기 파일과 WEB-* 기록만 PR에 포함한다. 보호 파일 변경 요청은 별도 INT-* 응답과 통합 담당의 백엔드 PR로 해결한다.
3. 통합 담당만 PR 병합을 진행한다. 최신 head·필수 CI·전체 경로/내용·계약/설계 기록을 확인하고 Squash 제목/본문에 공동저자/생성 도구 표기가 없도록 한다.
4. 다른 PR 병합으로 develop이 바뀌면 충돌/호환 여부를 다시 확인한다. 현재 head의 검사 실패/미완료를 과거 성공으로 대신하지 않는다.
5. mock 완료 / 실제 합성 Agent 연결 완료 / 실데이터 완료를 각각 구분한다. 모바일 알림/상대 수신·배포·외부 실행을 확인 없이 완료로 기록하지 않는다.

## WEB-DETAIL-001 — 선수 정보 확인 중의 표시 (2027-01-02)

- 기준: develop `348c627`(WEB-REDESIGN-001 포함). 범위는 `frontend/`와 이 기록이다. 서버 PR 10보다 먼저 병합한다.
- 서버 PR 10은 뽑힌 선수의 상세를 받을 때 `collect` 단계에 "선수 정보 확인 중 {done}/{expected}"를 보내며, 자료 확인과 계산이 여러 번 번갈아 온다.
- 진행 단계 목록은 단계마다 마지막 항목만 보이고, 대기 화면·상태 줄·버튼은 확인 대상(가격/선수 정보)에 맞는 문구를 쓴다. 계약은 바꾸지 않았다.
- 검증: 웹 CI. 로컬 Node가 16이라 로컬에서는 실행하지 않았다.
