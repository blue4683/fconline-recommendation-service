# 카드 상세 조회 `agent-card.v1`

2026-12-28 사용자 요청으로 추가했다. 추천 응답(`web-agent.v1`/`v2`)은 바꾸지 않는 별도 읽기 전용 조회다.

`GET /cards/{spid}?level=5..11` (기본 5). 현재 서비스 배치에서만 읽는다.

| 필드 | 내용 |
|---|---|
| `schema_version` | `agent-card.v1` |
| `spid`, `name`, `season_id` | `spid`는 문자열. `season_id`는 spid의 앞자리 |
| `season` | 시즌 코드(예: `26TOTS`). 코드 파일이 없으면 `null` |
| `reinforce_level` | 요청한 강화 |
| `positions`, `position_ovr` | 등록 포지션과 그 강화의 OVR. 등록 외 포지션은 만들지 않는다 |
| `stats` | 능력치 → 값. 6~11강은 관측한 차이값을 더하고, 차이값이 없는 항목은 뺀다. 목록 수집 배치는 18개다 |
| `left_foot`, `right_foot` | 1~5 또는 `null` |
| `salary` | 그 강화의 급여 문자열 또는 `null` |
| `observed_at` | 카드 관측 시각 |

`stats` 키: `speed`, `accelartion`(기존 철자), `struggle`(몸싸움), `stamina`, `goal_determination`(골 결정력), `composure`, `short_pass`, `cross`, `dribble`, `agility`, `intercept`, `tackle`, `man-to-man_defense`, `header`, `jump`, `gk_reaction_speed`, `gk_diving`, `gk_positioning`.

오류는 `{"detail":{"code":…}}`: `card_not_found`·`level_not_observed`(404), `data_expired`(409), `unsupported_level`(422), `agent_unavailable`(503).

시즌 코드는 저장해 둔 목록 응답에서 네트워크 없이 만든다. 배치마다 한 번 실행하며 가공 파일 해시에는 들어가지 않는다. 가격 갱신 합치기(`refresh_prices`)는 기준 배치의 코드에 가격 실행 응답의 코드를 덮어 이 파일을 함께 만들고, 코드가 없는 시즌을 보고서의 `unlabelled_seasons`에 남긴다.

```sh
python -m FRS.utils.crawling.season_labels --run-id real-data-… --root <자료 체크아웃>
```
