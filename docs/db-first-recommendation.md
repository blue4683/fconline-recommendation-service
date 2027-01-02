# DB 우선 추천·자동 크롤링: 작업 지시서

작성 2027-01-02. 기준 `develop` `148a53a`. 저장소의 `docs/db-first-recommendation.md`에 두고 쓴다.

추천 요청이 오면 DB에서 팀컬러 소속 선수와 시즌카드를 찾고, 없거나 만료된 데이터만 자동으로 크롤링한 뒤 추천한다. 배경과 측정 근거는 [설계 문서](https://claude.ai/artifact/MyqJHbPCEMsUUZBtBrhEjv)에 있다. 두 문서가 다르면 이 지시서를 따르고 차이를 보고한다.

## 1. 시작하는 법

1. 이 파일을 `docs/`에 넣는다. PR 0에 함께 커밋한다.
2. 저장소 루트에서 아래처럼 시작한다.

```text
AGENTS.md와 docs/db-first-recommendation.md를 읽어 줘.
최신 develop에서 새 작업 디렉터리를 만들고 PR 0부터 순서대로 진행해 줘.
"멈춤 A, B, C"에서는 실행하지 말고 계획을 보여 준 뒤 내 확인을 기다려 줘.
```

기존 작업 디렉터리(`C:\fconline-worktrees` 아래)와 미병합 브랜치는 건드리지 않는다.

## 2. 사용자가 정한 것 (2027-01-02)

| ID | 결정 |
|---|---|
| U1 | 추천은 DB 값으로 한다. 추천에 쓸 가격·능력치가 없거나 만료됐을 때만 크롤링하고, 유효하면 하지 않는다 |
| U2 | 서비스의 크롤링은 실행마다 승인을 받지 않는다 |
| U3 | 게임의 모든 팀컬러를 추천 대상으로 한다 |
| U4 | 소속·특성·강화 팀컬러를 동시에 적용한다. 선수마다 소속 1개, 특성 1개, 강화는 가장 높은 것 1개 |
| U5 | 능력치, 약발, 신장, 몸무게, 체격, 특성을 시즌카드마다 저장한다 |
| U6 | 만료된 가격으로 추천하지 않는다. 대신 사용자에게 알린다 |
| U7 | 신장, 몸무게, 체격, 특성을 추천 점수에 넣는다 |
| U8 | 하루 요청 상한은 전체 팀의 절반을 받을 수 있는 수준으로 시작한다. 4,500회로 계산했다 |
| U9 | 10월 상세 자료 4,905장을 다시 쓰고 기한은 무기한으로 둔다 |
| U10 | 기본 추천 방식은 `stat_score`다. OVR 방식은 선택지로 남긴다 |

## 3. 코드와 대조해 정한 것

설계 문서에 없거나 그대로 구현하면 충돌하는 부분이다. 사용자 결정이 아니라 이 지시서의 선택이므로, 시작 전에 다르게 정하면 이 표를 고친다.

| ID | 선택 | 이유 |
|---|---|---|
| D1 | 새 컬렉션은 별도 DB `frs_live`에 둔다(`MONGO_LIVE_DATABASE`) | 기존 `player_card`, `card_price`, `team_color`와 이름은 같고 문서 형식이 다르다 |
| D2 | 새 공급기는 `AGENT_MATERIAL_SOURCE=live`로 켠다. `file`, `mongodb`, 묶음 방식은 그대로 둔다 | 되돌릴 수 있어야 한다 |
| D3 | 설계 문서의 `traits`, `skill_move`는 코드의 `skills`, `dribble_skill`로 저장한다 | 같은 값에 이름을 두 개 두지 않는다 |
| D4 | DB 문서를 읽은 뒤 기존 모델(`PlayerCard`, `CardSalary`, `CardPrice`, `ReinforceStats`, `TeamColor`)로 바꿔 스냅샷에 넘긴다. `batch_id`는 요청마다 `live-<t0 UTC>` 하나를 쓴다 | 스냅샷과 독립 검증기를 그대로 쓴다 |
| D5 | 크롤링 대기 중에는 `Gate`를 잡지 않는다. 계산할 때만 잡는다 | `Gate`는 한 번에 요청 하나만 허용한다. 잡은 채 크롤링하면 다른 사용자가 계속 `agent_busy`(409)를 받는다 |
| D6 | `web-agent.v1`과 MCP는 크롤링을 시작하지 않고 OVR 방식을 유지한다 | v1 응답 bytes와 MCP 계약 보존 |
| D7 | 이름이 여러 팀컬러에 걸리면 되묻는다 | 이름이 같은 소속 팀컬러가 13쌍 있다 |
| D8 | 신장·몸무게의 기준값은 설정 파일의 고정 숫자로 둔다 | DB에서 매번 계산하면 데이터가 늘 때마다 같은 카드의 점수가 달라진다 |
| D9 | 자동 크롤링은 `CRAWL_AUTO=0`으로 병합하고 사용자가 `.env`에서 켠다 | 시험 전에 실제 요청이 나가지 않게 한다 |

## 4. 허용 범위와 멈출 곳

- **허용:** 코드, 테스트, 문서, PR, CI 통과 후 `develop` squash 병합. 커밋·PR에 AI 표기는 넣지 않는다.
- **허용하지 않음:** `master` 병합, 배포, 모델 호출, LangSmith 전송, 기존 `data/` 원본 수정·삭제.

| 멈춤 | 시점 | 보여 줄 것 |
|---|---|---|
| A | PR 1 병합 뒤 | `frs_live`에 적재할 건수와 걸리는 시간. 확인 후 `--write` 실행 |
| B | PR 4 병합 뒤 | 시험 수집의 실행 ID, 대상, 요청 상한 30회 |
| C | PR 6 병합 뒤 | `CRAWL_AUTO=1`로 켜기 전의 하루 상한, 남은 횟수, 중단 장치 상태 |

기다리는 동안 답에 의존하지 않는 PR은 계속한다. 넥슨의 이용 허용 여부는 확인되지 않았으므로 "허용됐다"고 적지 않는다.

## 5. 바꾸지 않을 것

- 전체 서버에서 초당 최대 1회, 자동 재시도 0회, 기본 User-Agent, 리디렉션 따라가지 않음
- 로그인 자동화, 프록시, 출처 위장, CAPTCHA 우회 없음
- 302, 403, 429, 비정상 응답이면 즉시 전체 중단. 사람이 확인해야 재개
- 모르는 값은 `null`. 0, 평균, 다른 카드 값으로 채우지 않음
- 급여 상한 315, 강화 5~11, 시즌 110 제외
- 독립 검증기 생략 금지, 단위 테스트의 네트워크 차단 유지
- 수집 원본·DB·키는 커밋하지 않음

## 6. PR 순서

웹 파서는 모르는 값을 거부하므로 **웹 PR을 서버 PR보다 먼저** 병합한다. `frontend/`와 백엔드를 한 PR에 섞지 않는다.

| PR | 브랜치 | 내용 | 설계 순서 |
|---|---|---|---|
| 0 | `docs/db-first-contract` | 규칙과 결정 기록 | 1 |
| 1 | `feat/live-db-schema` | 새 스키마와 적재 명령 | 2 |
| **멈춤 A** | | 로컬 DB 적재 | 2 |
| 2 | `feat/live-material` | 선수 먼저 조회, 누락·만료 판정 | 3 |
| 3 | `feat/crawl-worker` | 수집기, 작업 대기열, 중단 장치 | 4 |
| 4 | `feat/team-color-catalog` | 팀컬러 목록·규칙, 특성 검색 | 5 |
| **멈춤 B** | | 시험 수집 30회 이하 | 5 |
| 5 | `feat/web-collect-progress` | 웹: 수집 진행과 알림 | 4 |
| 6 | `feat/request-time-crawl` | 추천 요청에 크롤링 연결 | 4 |
| **멈춤 C** | | 자동 크롤링 켜기 | 4 |
| 7 | `feat/team-color-effects` | 소속·특성·강화 동시 계산 | 6 |
| 8 | `feat/web-team-colors` | 웹: 팀컬러 찾기와 선택 | 7 |
| 9 | `feat/all-team-colors` | 국가·클래스·단일 팀·특성 지원 | 7 |
| 10 | `feat/body-trait-score` | 신체·특성 점수와 조건 | 8 |
| 11 | `feat/detail-backfill` | 백그라운드 상세 수집, 전체 가격 갱신 | 8 |
| 12 | `feat/web-stat-score-default` | 웹: 기본 방식 전환 준비 | 9 |
| 13 | `feat/stat-score-default` | 기본 방식 전환 | 9 |
| 14 | `docs/db-first-wrap-up` | 결과 기록 | |

모든 코드 PR은 `python -m pytest`, `python -m ruff check .`, `python -m ruff format --check .`를 통과해야 한다. 웹 PR은 기존 웹 CI를 통과해야 한다.

---

### PR 0. 규칙과 결정 기록

`AGENTS.md`의 아래 규칙을 바꾼다. 아직 구현하지 않은 항목은 "PR N 병합 전까지 미구현"이라고 적는다.

| 지금 규칙 | 바꿀 내용 |
|---|---|
| 수집마다 실행 ID·상한 승인 | 서비스의 자동 크롤링은 하루 상한 안에서 승인 없이 실행. 그 밖의 일회성 대량 수집은 지금처럼 승인 |
| 자동 갱신·최신 자료 자동 선택 금지 | `live` 공급기는 DB의 유효한 현재 값을 쓴다. 요청마다 스냅샷으로 고정 |
| 지원 클럽 고정 | `team_color`에 있는 모든 종류 지원 |
| 특성 팀컬러 범위 밖, 세부 보너스의 OVR 영향 제외 | 둘 다 계산에 포함 |
| 관측 기한을 연장하지 않음 | 10월 상세 4,905장만 예외로 무기한. 원본 파일은 그대로 보존 |
| 가중치를 임의로 정하지 않음 | 9장의 초기 가중치를 버전과 함께 사용 |
| 기본은 OVR, `stat_score`는 실험 방식 | `stat_score`가 기본, OVR은 선택지 |

`docs/FRS_2.0_설계도.md` §5와 §11, `docs/stage-1-f-freshness-policy.md`, `docs/README.md`에도 결정과 링크를 남긴다.

### PR 1. 새 스키마와 적재 명령

새 파일: `FRS/schema/live.py`, `FRS/utils/db/live_store.py`, `FRS/utils/db/load_live.py`

| 컬렉션 | `_id` | 필드 | 인덱스 |
|---|---|---|---|
| `team_color` | `affiliation:1001`, `feature:40018`, `enhancement:10002`, `single_club:1745` | `kind`, `type`, `name`, `tiers[]`, `search_filter`, `rule_observed_at`, `members_observed_at`, `members_valid_until` | `(kind, type)`, `name` |
| `team_color_member` | 자동 | `team_color_id`, `basis`(person·season·card), `ref_id`, `effect`(include·exclude), `observed_at`, `source_sha256` | `(team_color_id, basis, ref_id)` 고유, `(basis, ref_id)` |
| `player` | 선수 ID | `name`, `aliases` | `name` |
| `season` | 시즌 ID | `code`, `name`, `volatile`, `usable` | |
| `player_card` | spid | `person_id`, `season_id`, `name`, `positions`, `position_ovr`, `salary`, `stats`, `left_foot`, `right_foot`, `height`, `weight`, `physical`, `dribble_skill`, `skills`, `nation_id`, `list_observation`, `detail_observation` | `person_id`, `season_id` |
| `card_price` | spid | `prices`(`"5"`~`"11"`), `observed_at`, `valid_until`, `source_sha256` | `valid_until` |
| `crawl_job` | 대상 키 | 7장 | `(state, priority, created_at)` |
| `crawl_state` | `global` | 중단 여부·사유, 날짜별 요청 수 | |

- `tiers[]`는 `{tier, members, all_stats, stats: {능력치 키: 값}}`이다. 모르는 단계는 넣지 않는다.
- `list_observation`과 `detail_observation`은 `{observed_at, valid_until, source_sha256}`이다. 상세가 없으면 `detail_observation`은 `null`이다.
- 가격은 지금처럼 `Decimal128`로 저장한다. 0이나 누락은 `null`이다.
- 강화별 급여와 능력치 문서는 만들지 않는다. 읽을 때 `realdata_catalog.py`의 `build_list_cards`, `add_card`와 같은 규칙으로 만든다.

적재 명령 `python -m FRS.utils.db.load_live`는 계획만 출력하고 `--write`가 있어야 쓴다.

| 자료 | 원본 | 기대 건수 |
|---|---|---:|
| 카드·급여·가격 | `real-data-20270101-refresh-a` | 카드 94,055 |
| 클럽 소속 | `real-data-20270101-clubs-all-a` | 14개 클럽, 25,801건 |
| 시즌 코드 | `refresh-a/season_label.json` | 163 |
| 상세 | `real-data-20261022-b` | 4,905 |
| 팀컬러 목록 | `data/reference/search-page-20261231/index.html` | 소속 303, 특성 538, 강화 5 |

- **소속 압축:** 한 선수의 모든 카드가 소속이면 `person` 한 건으로 저장한다. 빠진 카드는 `card`의 `exclude`로 저장한다. 확인된 예외는 레알 마드리드 `325258185`, 파리 생제르맹 `201049370`이다.
- **10월 상세:** 시즌이 300·519가 아니고, 능력치 18개와 양발이 `refresh-a`와 모두 같은 카드만 쓴다. `observed_at`은 10월 그대로, `valid_until`은 `UNTIL_CHANGED`다.
- 만료된 가격도 그대로 적재한다. 만료 여부는 읽을 때 판정한다.
- `FRS/ops/purge.py`가 `frs_live`도 지울 수 있게 한다.

**완료 조건:** 표의 기대 건수와 일치한다. 카드별 값이 원본과 같다. 같은 명령을 두 번 실행해도 결과가 같다. 중간에 실패하면 이전 상태가 유지된다.

### PR 2. 선수 먼저 조회와 누락·만료 판정

새 파일: `FRS/agent/live_material.py`, `FRS/core/data_needs.py`

조회 순서:

1. `team_color_member`에서 팀컬러의 소속을 읽는다.
2. `person`이면 `player_card.person_id`, `season`이면 `season_id`, `card`면 `_id`로 카드를 찾는다.
3. 마지막에 `exclude` 카드를 뺀다.
4. 남은 카드의 가격을 읽는다.

`data_needs`는 I/O 없이 필요한 크롤링을 계산한다.

| 대상 | 유효기간 | 일찍 만료 |
|---|---|---|
| 가격 | 24시간 | |
| 목록 값(급여·OVR·능력치 18개·양발) | `season_policy.v1.json` 그대로 | 가격 목록에서 값이 다르면 그 카드만 |
| 상세 값(능력치 34개·신체·개인기·특성·국적) | 같은 카드의 목록 값과 동일 | 목록 값이 바뀐 카드 |
| 팀컬러 소속·규칙 | 35일 | 로스터 패치 |
| 전체 카드 목록 | 7일 | 모르는 카드가 응답에 나올 때 |

기한 계산은 `FRS/core/freshness.py`를 쓴다. 새 규칙을 다른 곳에 복사하지 않는다.

**완료 조건:** 같은 시각과 자료를 쓰면 14개 클럽 × 지원 포메이션의 후보 카드, 가격, 급여, OVR이 `file` 공급기와 같다. 모두 유효하면 필요한 크롤링이 0건이다. 만료 시각 직전과 직후, 일부 카드만 만료, 소속만 만료를 시험한다.

### PR 3. 수집기, 작업 대기열, 중단 장치

새 패키지 `FRS/crawl/`. 요청 전송은 기존 `live_fetch`, `SendStartPacer`, `RequestPolicy`를 쓴다. 파싱은 `player_list_parser`, `ability_parser`를 쓴다.

**작업**

- 키는 `price:<team_color_id>`, `members:<team_color_id>`, `detail:<spid>`, `price:all`처럼 대상별로 하나다. 같은 키가 대기·실행 중이면 새로 만들지 않고 함께 기다린다.
- 상태는 `queued`, `running`, `done`, `failed`다. 우선순위는 사용자 요청, 전체 가격, 백그라운드 순서다.
- 수집 스레드는 서버 전체에 하나다. `lease_until`로 중복 실행을 막고, 서버가 죽으면 lease가 끝난 뒤 다시 잡는다.
- 팀 목록은 마지막으로 성공한 검색 칸에서 시작한다. 200장이 차면 `split_cell`로 나눈다. 만료된 카드가 일부면 그 카드의 시즌과 급여 범위만 검색한다.
- 능력치 18개까지 만료됐으면 `STAT_ROUNDS` 5회를 모두 받는다.

**저장**

- 응답 하나를 검증한 뒤 그 응답의 카드만 갱신한다. 검증은 요청한 시즌·급여 범위, 파싱, 기존 값과의 충돌을 본다.
- 실패한 응답은 DB를 바꾸지 않는다. 원본은 `data/raw/live/<KST 날짜>/`에 해시와 함께 남긴다.
- 급여, OVR, 능력치 4개, 양발이 저장 값과 다르면 그 카드의 목록 값과 상세 값을 만료시킨다.

**중단과 상한**

| 설정 | 기본값 | 뜻 |
|---|---:|---|
| `CRAWL_AUTO` | 0 | 1이어야 실제로 요청한다 |
| `CRAWL_DAILY_LIMIT` | 4500 | KST 하루 요청 상한. 실패와 결과 미상도 센다 |
| `CRAWL_BACKGROUND_RESERVE` | 500 | 남은 횟수가 이보다 적으면 백그라운드 중지 |
| `CRAWL_WAIT_SECONDS` | 240 | 추천 요청 하나가 크롤링을 기다리는 최대 시간 |
| `CRAWL_DETAIL_LIMIT` | 90 | 추천 요청 하나가 받는 상세 카드 수 |

요청 수는 보내기 **전에** DB에 기록한다. 중단되면 `crawl_state.global`에 사유와 시각을 남기고 모든 작업을 멈춘다. 재개는 `python -m FRS.crawl resume --reason "..."`로만 한다. 상태는 `python -m FRS.crawl status`로 본다.

**완료 조건(가상 응답):** 유효한 자료면 요청 0회. 403·429·302 뒤 추가 요청 0회이며 서버를 다시 시작해도 중단이 유지된다. 같은 팀 요청 10개가 동시에 와도 크롤링은 한 번이다. 상한에 도달하면 더 보내지 않는다. 요청 간격이 1초 이상이다.

### PR 4. 팀컬러 목록·규칙과 특성 검색

- 저장한 검색 화면에서 소속 303개, 특성 538개, 강화 5개의 공식 ID와 이름을 읽는다. 같은 이름의 소속 팀컬러가 13쌍이므로 ID로만 구분한다.
- 소속은 국가 56, 클럽 145, 클래스 102로 나눈다. ID가 `20xx`이면 국가다. 클럽은 검색 화면의 클럽 목록과 대조하고, 이름이 다른 7개(서울 이랜드, RCD 에스파뇰, 상하이 선화, 울산 현대, 갈라타사라이, 스페치아, SD 우에스카)는 표로 연결한다.
- 공식 팀컬러 목록 `GET /datacenter/teamcolor`의 파서를 만든다. 최고 단계의 인원과 효과를 읽는다. 낮은 단계가 없으면 비워 두고 추측하지 않는다.
- 기존 검색 폼에 `teamcolorid`와 `strTeamColorCategory`(`affiliation`, `feature`)를 넣는 `TeamColorSpec`을 `realdata_catalog.py`의 기존 Spec과 같은 모양으로 추가한다.
- 클래스 팀컬러는 검색 결과의 시즌으로 `season` 소속을 만든다. 한 시즌의 모든 카드가 나온 경우에만 그렇게 하고, 아니면 `card`로 저장한다.
- 특성 소속은 우선 `card`로 저장한다. 그 선수의 모든 카드가 소속일 때만 `person`으로 묶는다.

`/datacenter/TeamColorDetail`과 `/DataCenter/TeamColorPlayerList`는 302로 실패한 경로이므로 호출하지 않는다.

#### 멈춤 B: 시험 수집 (상한 30회)

| 확인할 것 | 예상 요청 | 통과 기준 |
|---|---:|---|
| 코모 1907의 가격·소속 | 10 | 카드 501장, 저장한 소속과 일치 |
| 팀컬러 목록·규칙 | 1 | 소속·특성·강화의 이름과 인원, 효과를 읽음 |
| 2명, 5명, 8명 특성 각 1개 | 3~12 | 명단이 나오고, 사용자가 게임 화면과 대조해 일치 |
| 상세 | 5 | 신장, 몸무게, 체격, 특성, 개인기가 모두 있음 |

특성 검색이 동작하지 않으면 특성 팀컬러를 켜지 말고 결과를 보고한다. 소속과 강화 작업은 계속한다.

### PR 5. 웹: 수집 진행과 알림

- `progress`의 단계에 `collect`를 추가한다. 형식은 지금의 `{stage, message}`를 유지하고 같은 단계가 여러 번 올 수 있게 한다. 예: `가격 확인 중 12/28`
- 새 오류 코드와 결과의 `data_notice`를 읽는다.

| 상황 | 코드 | 문구 |
|---|---|---|
| 수집이 멈춤 | `price_unavailable` | 지금 가격을 확인할 수 없어 추천을 만들지 못했습니다. 마지막 가격 확인은 {시각}입니다. |
| 하루 상한 도달 | `crawl_limit_reached` | 오늘 확인할 수 있는 횟수를 모두 썼습니다. 내일 다시 요청해 주세요. |
| 대기 시간 초과 | `crawl_timeout` | 가격을 확인하는 데 시간이 걸리고 있습니다. 잠시 뒤 다시 요청해 주세요. |
| 일부 카드 제외 | `data_notice` | 가격을 확인하지 못한 카드 {n}장을 빼고 추천했습니다. |

만료된 가격의 금액은 보여 주지 않는다. 지금 서버의 응답도 그대로 읽어야 한다.

### PR 6. 추천 요청에 크롤링 연결

관련 파일: `FRS/api/{agent_app,agent_events,agent_runtime,agent_projection,agent_contract}.py`

1. 조건을 해석하고 팀컬러를 정한다.
2. DB를 읽고 필요한 크롤링을 계산한다.
3. 필요하면 `Gate` 밖에서 작업을 넣고 기다린다. 진행 이벤트를 보낸다.
4. DB를 다시 읽고 `t0`를 새로 잡는다.
5. `Gate`를 얻어 계산한다. 계산의 150초 제한은 이때부터 센다.

- 사용자가 연결을 끊어도 시작한 수집 작업은 끝까지 저장한다.
- 추천 도중 만료될 가격이 섞이지 않게, 남은 유효시간이 10분보다 짧은 가격은 만료로 본다.
- v1, MCP, `file`·`mongodb` 공급기에서는 2~4단계를 건너뛴다.
- `EventSequence.progress()`는 지금 고정 문구만 보낸다. `collect`만 `{완료}/{예상}`을 넣은 문구를 받게 한다. `PROGRESS`를 바꾸면 `event_version` 해시도 바뀌므로 v1 이벤트 bytes가 그대로인지 따로 시험한다.

**완료 조건:** 유효한 자료면 수집 이벤트가 없고 요청도 0회다. 크롤링 중에 다른 팀의 추천이 `agent_busy` 없이 끝난다. 일부 카드의 가격만 실패하면 나머지로 추천하고 제외 수를 알린다. 가격을 전혀 받지 못하면 추천하지 않고 알린다. v1 응답 bytes가 같다.

### PR 7. 소속·특성·강화 동시 계산

관련 파일: `FRS/core/team_color.py`, `FRS/core/squad_recommend/{solver,snapshot,validator,stat_score}.py`

**규칙**

- 발동 인원은 자격이 있는 선발 선수로 센다. 그 선수가 다른 팀컬러를 골랐어도 센다. 게임 화면으로 확인하지 않은 가정이다.
- 효과는 자격이 있는 선수만 받는다.
- 선수마다 소속 하나, 특성 하나를 고르고 강화는 자동으로 가장 높은 것을 받는다.

**효과 계산**

| 방식 | 전체 능력치 +N | 세부 능력치 |
|---|---|---|
| OVR | +N | Σ(8장의 포지션 비중 × 보너스) |
| `stat_score` | +N점 | Σ(`stat_score` 자리 가중치 × 보너스) |

- 탐색에는 소수점까지 있는 값을 쓴다.
- 화면의 적용 OVR은 능력치 34개가 모두 있으면 `floor(Σ 비중 × 적용 능력치)`로 계산한다. 없으면 전체 보너스만 더하고 "세부 보너스 제외"라고 적는다.

**탐색**

1. 특성 없이 소속과 강화만 적용해 푼다.
2. 후보로 발동 인원을 채울 수 있는 특성만 남긴다.
3. 특성을 하나씩 켜서 푼다. 얻을 수 있는 최대 효과가 기본 점수 손실보다 작으면 버린다.
4. 상위 10개의 조합을 비교한다. 모든 특성을 한 모델에 넣지 않는다.
5. 검증기가 선수별 선택, 발동 인원, 효과를 다시 계산한다.

**후보 축소:** 기존 지배 규칙은 팀컬러 단계 보너스가 있으면 성립하지 않는다. 이 경로에서는 d가 c를 지배하려면 가격·급여·점수 조건에 더해 강화가 같거나 높고, 지금 켠 모든 소속·특성에서 **c가 속한 곳에 d도 속해야** 한다.

시간 안에 모든 특성을 비교하지 못하면 `feasible`로 답하고 `optimal`이라고 하지 않는다.

**완료 조건:** 작은 가상 문제 60개 이상에서 전수 탐색과 값이 같다. 2·3·5·8명 경계, 소속 두 개에 모두 해당하는 선수, 특성 두 개에 모두 해당하는 선수, 8강과 11강 혼합을 시험한다. 리버풀·첼시·뮌헨 4-2-3-1 5~8강의 전체 시간을 PR에 적는다. 150초를 넘으면 병합하지 않고 보고한다.

### PR 8. 웹: 팀컬러 찾기와 선택

- 소속 팀컬러를 이름으로 찾아 고른다. 이름이 같으면 종류와 시즌을 함께 보여 준다.
- 선택 항목: 두 번째 소속(8명 + 3명), 특성 자동·고정·사용 안 함
- 결과에 선수별 적용 팀컬러와 발동 인원을 보여 준다.
- `webAgentV1.ts`와 `teamColor.ts`의 고정 클럽 목록 대신 서버 목록을 쓴다. v1 화면의 동작은 유지한다.

### PR 9. 모든 팀컬러 지원

- `GET /team-colors?q=&kind=`를 추가한다. 이름, 종류, 수집 상태를 돌려준다.
- `SERVICE_CLUBS`에 의존하는 곳(`scope`, `search`, `snapshot`, `conditions`, `candidates`, `rule_phrasing`, `agent_cards`, `agent_contract`, `release`)에서 `live` 공급기는 DB 목록을 쓴다. 기존 공급기의 동작은 바꾸지 않는다.
- 문장에서 이름이 하나로 정해지지 않으면 되묻는다.
- 전용 팀컬러가 없는 클럽은 `single_club:<클럽 ID>`로 만든다. 4단계는 전체 +4, 스태미너 +3, 적극성 +3이다.
- 기본은 11명 모두 선택한 소속이다. 클래스도 자격이 있는 카드 11장으로 구성하며, 효과 단계는 최대 8명 기준이다.
- 두 번째 소속을 고른 경우에만 8명 + 3명을 허용한다.

**완료 조건:** 클럽, 국가, 클래스, 단일 팀에서 하나씩 11명을 추천한다. 한 번도 수집하지 않은 팀은 소속과 가격을 받은 뒤 추천한다. 자격이 있는 선수가 모자라면 기존 진단으로 부족한 포지션을 알린다.

### PR 10. 신체·특성 점수와 조건

가중치는 9장의 JSON을 `FRS/core/squad_recommend/stat_score_policy.v1.json`으로 둔다. `stat_score` 사양의 version을 올리고 정책 해시를 넣는다.

**상세가 없는 카드의 처리**

1. 상세가 없는 카드의 신체·특성 점수를 가능한 최댓값으로 둔다.
2. 11명을 고른다. 상세가 없는 카드가 뽑히면 그 카드만 크롤링하고 다시 고른다.
3. 뽑힌 11명의 상세가 모두 있으면 끝낸다.

- 최댓값은 신체 자리별 최대 + 특성 4.5점이다. 이보다 작게 두면 최적해를 놓칠 수 있다.
- 기존 단계 중 필드 점수와 GK 점수는 위 방식으로 푼다. 마지막 **사용액 최대화는 상세가 있는 카드만으로** 한다. 상세가 없는 카드는 점수가 확정되지 않아 동점인지 알 수 없다.
- 크롤링하는 동안 `Gate`를 반납한다.
- 90장을 넘으면 상세가 없는 카드를 빼고 다시 풀어 답한다. 상태는 `feasible`이며 확인하지 못한 카드 수를 알린다.

**조건:** 신장·몸무게 범위, 체격, 특성 보유를 자리별 필수 조건으로 받는다. 상세가 없는 카드는 조건을 만족한다고 가정하고 뽑힌 뒤 확인한다.

응답의 점수 상한(`SCORE_LIMITS`)은 숫자를 다시 쓰지 않고 정책과 팀컬러 규칙에서 계산한다.

**완료 조건:** 작은 가상 문제에서 상세를 모두 아는 경우와 필드 합, GK 점수가 같다. 10월 자료의 리버풀·첼시·뮌헨으로 4-2-3-1과 4-1-2-3, 50억과 1,000억, 5~8강을 오프라인에서 확인한다. 설계 시험에서는 12개 조건 모두 점수가 같았고 상세 44~86장이 필요했다. 조건을 어긴 선수가 결과에 없다.

### PR 11. 백그라운드 상세 수집과 전체 가격 갱신

- 추천을 요청받은 팀의 남은 상세를 먼저 받고, 그다음 나머지 카드를 받는다.
- 하루에 가격을 받은 팀이 42개가 되면 다음 팀부터 전체 가격 갱신을 한 번 한다. 약 1,208회다. 남은 횟수가 모자라면 팀별 크롤링을 유지한다.
- 사용자 요청이 오면 현재 요청 하나만 마치고 사용자 작업을 먼저 한다.
- 특성 17종은 목록 검색의 특성 필터로도 확인할 수 있다. 카드마다 받는 것보다 적은지 계산해 PR에 적고, 구현은 하지 않는다.

### PR 12. 웹: 기본 방식 전환 준비

- `agentObjectives.ts`는 지금 `default`가 OVR이 아니면 거부한다. `ovr`과 `stat_score`를 모두 받고 서버가 준 값을 처음 선택으로 쓴다.
- `stat_score`의 "실험" 표시를 없앤다. 다른 실험 방식의 표시는 유지한다.
- 최저 비용 비교와 예산 10% 확장을 `stat_score` 결과에서도 읽는다. 점수는 소수점 두 자리까지 보여 준다.
- 신체·특성·팀컬러 점수를 선수별로 나눠 보여 준다.

### PR 13. 기본 방식 전환

- `live` 공급기에서 `objectives_listing()`의 `default`를 `stat_score`로 바꾼다. 가상 데이터에는 양발 정보가 없으므로 `ovr`을 유지한다. `file`, `mongodb`에는 상세가 없으므로 이 경우도 `ovr`을 유지한다.
- **최저 비용 비교:** 최고 점수와 3.00점 이내에서 가장 싼 조합을 찾는다. 같은 점수로는 더 싼 조합이 거의 없다. 설계 시험에서는 12개 조건 모두 없었고, 3점 이내로 넓히면 비용이 33~66% 줄었다.
- **예산 10% 확장:** 110% 안에서 점수를 최대화한 뒤 그 점수에서 비용을 최소화한다.
- OVR 방식의 두 기능은 그대로 둔다.

비교 기준이 되는 점수는 필드 10명과 GK 점수의 합이다. 기본 조합은 필드를 먼저 채우므로 이 합이 가장 높은 조합은 아닐 수 있다. 비교 조합은 **기본 조합의 합 - 3.00점 이상**으로 정한다.

**완료 조건:** `live`에서 방식을 고르지 않으면 `stat_score`로 추천한다. 두 비교 기능이 동작하고 검증기를 통과한다. v1과 MCP 결과가 같다.

### PR 14. 결과 기록

구현한 것, 실제로 측정한 시간과 요청 수, 확인하지 못한 것을 이 문서 끝과 설계도 §11에 적는다. 추천 품질은 사람이 비교하기 전까지 "좋아졌다"고 적지 않는다.

---

## 7. `crawl_job` 형식

```json
{
  "_id": "price:affiliation:1001",
  "reason": "expired",
  "priority": 0,
  "state": "queued",
  "scope": {"team_color_id": "affiliation:1001", "season_ids": null, "salary": null},
  "requests": {"done": 0, "expected": 28},
  "created_at": "...", "lease_until": null, "finished_at": null, "failure": null
}
```

- `reason`: `missing`, `expired`, `changed`, `background`
- `priority`: 사용자 요청 0, 전체 가격 1, 백그라운드 2
- 끝난 작업은 같은 키로 다시 쓸 수 있게 `done`에서 `queued`로 되돌린다. 요청별 이력은 `frs_live.crawl_log`에 기존 `CrawlLog` 모델로 남긴다.

## 8. 포지션 OVR 비중

`FRS/core/position_ovr_weights.v1.json`으로 둔다. 5강 능력치에 비중을 곱해 더하고 **소수점을 버리면** 관측 OVR이 된다. `real-data-20261022-b`의 5,445장 × 16개 포지션에서 모두 일치했다. 공식 발표 값이 아니라 자료에서 구한 값이다.

```json
{
  "GK": {"gk_positioning": 21, "gk_reaction_speed": 21, "gk_diving": 21, "gk_handling": 21, "reaction_speed": 11, "gk_kick": 5},
  "CB": {"tackle": 17, "man-to-man_defense": 14, "intercept": 13, "struggle": 10, "sliding_tackle": 10, "header": 10, "positiveness": 7, "short_pass": 5, "reaction_speed": 5, "ball_control": 4, "jump": 3, "speed": 2},
  "SW": {"sliding_tackle": 15, "man-to-man_defense": 15, "tackle": 15, "header": 10, "struggle": 10, "positiveness": 8, "intercept": 8, "ball_control": 5, "short_pass": 5, "reaction_speed": 5, "jump": 4},
  "LB": {"sliding_tackle": 14, "intercept": 12, "tackle": 11, "cross": 9, "man-to-man_defense": 8, "stamina": 8, "reaction_speed": 8, "short_pass": 7, "speed": 7, "ball_control": 7, "accelartion": 5, "header": 4},
  "LWB": {"cross": 12, "intercept": 12, "sliding_tackle": 11, "short_pass": 10, "stamina": 10, "ball_control": 8, "reaction_speed": 8, "tackle": 8, "man-to-man_defense": 7, "speed": 6, "accelartion": 4, "dribble": 4},
  "CDM": {"short_pass": 14, "intercept": 14, "tackle": 12, "ball_control": 10, "long_pass": 10, "man-to-man_defense": 9, "reaction_speed": 7, "stamina": 6, "sliding_tackle": 5, "positiveness": 5, "struggle": 4, "field_of_vision": 4},
  "CM": {"short_pass": 17, "ball_control": 14, "long_pass": 13, "field_of_vision": 13, "reaction_speed": 8, "dribble": 7, "positioning": 6, "stamina": 6, "intercept": 5, "tackle": 5, "mid-distance_shot": 4, "goal_determination": 2},
  "CAM": {"short_pass": 16, "ball_control": 15, "field_of_vision": 14, "dribble": 13, "positioning": 9, "reaction_speed": 7, "goal_determination": 7, "mid-distance_shot": 5, "accelartion": 4, "long_pass": 4, "speed": 3, "agility": 3},
  "LM": {"dribble": 15, "ball_control": 13, "short_pass": 11, "cross": 10, "positioning": 8, "reaction_speed": 7, "field_of_vision": 7, "accelartion": 7, "speed": 6, "goal_determination": 6, "long_pass": 5, "stamina": 5},
  "LW": {"dribble": 16, "ball_control": 14, "goal_determination": 10, "cross": 9, "short_pass": 9, "positioning": 9, "accelartion": 7, "reaction_speed": 7, "speed": 6, "field_of_vision": 6, "mid-distance_shot": 4, "agility": 3},
  "CF": {"ball_control": 15, "dribble": 14, "positioning": 13, "goal_determination": 11, "reaction_speed": 9, "short_pass": 9, "field_of_vision": 8, "accelartion": 5, "shooting_power": 5, "speed": 5, "mid-distance_shot": 4, "header": 2},
  "ST": {"goal_determination": 18, "positioning": 13, "header": 10, "ball_control": 10, "shooting_power": 10, "reaction_speed": 8, "dribble": 7, "speed": 5, "short_pass": 5, "struggle": 5, "accelartion": 4, "mid-distance_shot": 3, "volley_shot": 2}
}
```

- 단위는 백분율이고 각 행의 합은 100이다. 정수로 계산해 오차를 막는다: `sum(비중 × 능력치) // 100`
- `RB`는 `LB`, `RWB`는 `LWB`, `RM`은 `LM`, `RW`는 `LW`와 같다.
- 좌우 자리(`RCB`, `LDM`, `RAM`, `LS` 등)는 가운데 포지션 값을 쓴다.

## 9. 신체·특성 점수의 초기 가중치

```json
{
  "version": 1,
  "body": {
    "weights": {"height": 40, "weight": 30, "physical": 30},
    "physical": {"마름": 0, "보통": 50, "건장": 100, "unique": 50},
    "profiles": {
      "st": {"rule": "max", "max_units": 300, "height": [176, 191], "weight": [72, 89]},
      "wide": {"rule": "small", "max_units": 300, "height": [170, 184], "weight": [67, 78]},
      "cam": {"rule": "small", "max_units": 300, "height": [172, 188], "weight": [67, 83]},
      "central": {"rule": "large", "max_units": 200, "height": [174, 189], "weight": [69, 84]},
      "fullback": {"rule": "small", "max_units": 200, "height": [170, 185], "weight": [65, 79]},
      "center_back": {"rule": "large", "max_units": 300, "height": [182, 194], "weight": [76, 94]},
      "gk": {"rule": "height", "max_units": 300, "height": [186, 199], "weight": null}
    }
  },
  "traits": {
    "first_percent": 100,
    "second_percent": 50,
    "selectable_from_level": 8,
    "profiles": {
      "st": {"스피드스터": 300, "아크로바틱 피니셔": 300, "라인 브레이커": 300, "트릭스터": 300},
      "wide": {"스피드스터": 300, "트릭스터": 300, "2개의 심장": 300},
      "cam": {"스피드스터": 300, "트릭스터": 300, "2개의 심장": 300},
      "central": {"레이저 슈터": 300, "2개의 심장": 300, "파이터": 300},
      "fullback": {"파이터": 300, "2개의 심장": 300, "체이서": 300},
      "center_back": {"파이터": 300, "체이서": 300, "프레데터": 100},
      "gk": {"GK 데드아이": 300, "GK 빠른 반응": 300}
    }
  }
}
```

단위는 1/100점이며 프로필 이름은 `stat_score.py`의 기존 이름이다.

**신체 점수**

1. 신장과 몸무게를 `[하한, 상한]`에서 0~1로 바꾸고 범위 밖은 0 또는 1로 둔다.
2. `large = 0.4 × 신장 + 0.3 × 몸무게 + 0.3 × 체격`, `small = 1 - large`
3. `large`, `small`, 둘 중 큰 값(`max`), 신장만(`height`)에 `max_units`를 곱한다.
4. 마지막에 한 번만 반올림한다. 체격 이름 끝에 `(고유)`가 있으면 `unique`를 쓴다.

기준값은 10월 3개 클럽 자료의 자리별 하위 10%와 상위 10%다.

**특성 점수**

- 카드가 가진 특성 중 표에 있는 것을 점수가 높은 순서로 두 개까지 센다. 첫 번째는 전부, 두 번째는 절반이다.
- 8강 이상이면 아직 없는 300점 특성 하나를 고른 것으로 계산한다. GK 전용 신규 특성이 이미 있는 골키퍼는 추가하지 않는다.
- 결과 화면에는 8강에서 고른 것으로 계산한 특성 이름을 보여 준다.
- 표에 없는 특성은 0점이다.

300점과 100점은 2026-12-31 랭커의 8강 특성 선택 비율 15% 이상, 5~15%를 기준으로 정했다. GK 값은 랭커 자료가 없어 임시로 정했다. 인기를 바탕으로 한 값이며 성능을 측정한 것이 아니다.

## 10. 게임 화면에서 확인할 것

사용자가 확인한다. 결과가 다르면 PR 7의 규칙을 고친다.

- [ ] 두 소속에 모두 해당하는 선수가 한쪽을 골랐을 때 다른 쪽 인원에도 포함되는지
- [ ] 특성 팀컬러의 세부 보너스를 더한 OVR이 8장의 식과 같은지
