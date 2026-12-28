# 골키퍼 급여 배분과 팀컬러 능력치 표시

2026-12-28 사용자 결정. 아래는 계약이며 구현·검증 결과는 [결과](#구현과-검증-결과)에 따로 적는다.

| 결정 | 내용 |
|---|---|
| 필드 양보 폭 Δ | 10~15점 범위를 승인받았고 **10점**(1000 units)으로 구현한다 |
| 적용 방식 | `stat_score`만. OVR·다요소·MCP·`web-agent.v1`은 바뀌지 않는다 |
| 팀컬러 용도 | 표시만. 추천 점수·후보·탐색에는 쓰지 않는다 |

## 1. 골키퍼: 필드를 먼저 채우고 남은 급여로 고른다 (`stat_score` 사양 version 3)

11명 점수를 똑같이 더하면 골키퍼가 급여 315 중 25~28을 쓴다. 다음 순서로 바꾼다.

1. 11명 제약을 모두 건 채 필드 10명의 점수 합을 최대화한다(F\*).
2. 필드 합을 F\*−Δ 이상으로 묶고 `(Δ+1) × GK 점수 + 필드 점수`를 최대화한다. 필드 변동 폭이 Δ
   이하라 "GK 점수 최대, 같으면 필드 합 최대" 순서가 정확히 지켜진다.
3. 필드 합과 GK 점수를 고정하고 사용액을 최대화한다.

- 세 단계가 90초를 공유한다. 1·2단계가 모두 증명됐을 때만 `optimal`이고, 그렇지 않은 유효해는
  `feasible`이다. 사용액 최적화 상태는 지금처럼 따로 기록한다.
- Δ는 점수 사양의 `gk_concession_units`에 기록하므로 `objective_version`이 바뀐다.
- `total_score_units`는 그대로 11명 점수 합이다. 다만 그 합이 최대인 조합은 아니므로 화면·답변
  문구는 "필드 점수를 먼저 채우고 남은 급여로 골키퍼를 고른 조합"이라고 쓴다.
- 후보 축소(지배 후보 제외)는 그대로 쓴다. 지배되는 필드 후보를 바꾸면 GK는 그대로이고 필드 합이
  오르며, 지배되는 GK 후보를 바꾸면 필드는 그대로이고 GK 점수가 오른다. 두 경우 모두 가격·급여는
  늘지 않으므로 지배되는 후보는 어느 단계의 최적해에도 들어가지 않는다.

## 2. 팀컬러 표시

### 2.1 규칙

규칙표는 `FRS/core/team_color_rules.v1.json`에 출처·확인일과 함께 둔다. 수치를 넥슨이 바꾸면
사람이 고친다. 규칙표에 없는 클럽은 보너스를 추측하지 않고 `team_color`를 비운다.

소속 팀컬러 4단계(11명):

| 클럽 | 전체 능력치 | 세부 능력치 |
|---|---|---|
| 리버풀 | +4 | `speed` +3, `reaction_speed` +3 |
| 첼시 | +4 | `ball_control` +3, `cross` +3 |
| 바이에른 뮌헨 | +4 | `short_pass` +3, `shooting_power` +3 |

강화 팀컬러(전체 능력치):

| 이름 | 대상 카드 | 5명 이상(1단계) | 8명 이상(2단계) |
|---|---|---|---|
| 은빛 물결 | 5강 이상 | +1 | +3 |
| 금빛 물결 | 8강 이상 | +3 | +4 |
| 백금빛 물결 | 11강 이상 | +4 | +5 |

- 소속과 강화는 함께 적용한다. 강화 팀컬러가 여러 개 켜져도 카드마다 가장 큰 것 하나만 받는다.
- 관계(특성) 팀컬러는 범위 밖이다.
- 전체 보너스 = 소속 + 그 카드의 강화 보너스. 능력치 = 기본값 + 전체 보너스 + 세부 보너스.
- OVR = 기본 OVR + 전체 보너스. 세부 보너스의 OVR 영향(추정 최대 약 0.7)은 더하지 않고 화면에
  "세부 보너스 제외"라고 적는다.
- 수집하지 않은 능력치의 값은 만들지 않고 "+3 (기본값 미수집)"으로 보인다.
- 능력치 점수는 추천에 쓴 기본 값 그대로다.

출처: [넥슨 강화 콘텐츠 공지](https://fconline.nexon.com/news/notice/view?n4ArticleSN=5083),
[인벤 팀컬러 목록](https://fconline.inven.co.kr/dataninfo/teamcolor2/),
[나무위키 팀컬러](https://namu.wiki/w/FC%20%EC%98%A8%EB%9D%BC%EC%9D%B8/%ED%8C%80%EC%BB%AC%EB%9F%AC).
2026-12-28 확인. "전체 능력치 +N이면 OVR +N"은 강화 자료의 규칙을 적용한 가정이며 게임 화면의
스쿼드와 대조하지 않았다.

### 2.2 `web-agent.v2` 응답

성공 결과의 `squad`에 선택 항목 `team_color`를 더한다. 세 방식 모두에 적용한다. 있으면 11개 행
모두에 `team_color_bonus`·`team_color_ovr`이 있고, 없으면 행에도 없다.

```json
"squad": {
  "team_color": {
    "rules_version": "<규칙표 sha256>",
    "club": {"name": "리버풀", "tier": 4, "members": 11, "all_stats": 4,
             "stats": {"speed": 3, "reaction_speed": 3}},
    "enhancements": [{"name": "금빛 물결", "tier": 2, "min_level": 8, "members": 11, "all_stats": 4}],
    "total_ovr": 1550
  },
  "rows": [{"slot": "ST", "raw_ovr": 138, "team_color_bonus": 8, "team_color_ovr": 146}]
}
```

- `enhancements`는 실제로 적용받는 카드가 있는 것만, 규칙표 순서로 넣는다. `members`는 `min_level`
  이상 카드 수다.
- `team_color_ovr = raw_ovr + team_color_bonus`, `total_ovr`은 `team_color_ovr` 11개의 합이다.
- `rules_version`이 있으므로 규칙이 바뀌면 값이 달라진다. `web-agent.v1` 응답 bytes는 바뀌지 않는다.
- 웹을 먼저 병합한다. 이전 웹은 모르는 필드를 거부한다.

### 2.3 선수 상세 `GET /cards/{spid}/team-color`

`GET /cards/{spid}`와 `agent-card.v1`은 바뀌지 않는다. 새 경로의 질의는 `level`(5~11), `club`,
`members8`(8강 이상 인원, 0~11), `members11`(11강 이상 인원, 0~`members8`)이며 11명 전원이 같은
클럽·5강 이상이라는 추천 전제를 쓴다. 인원은 이 카드를 포함해야 한다.

응답은 `agent-card-team-color.v1`이다: `rules_version`, `spid`, `reinforce_level`, `all_stats`,
`stats`(수집한 능력치의 적용 후 값), `position_ovr`(기본 + 전체 보너스), `club`, `enhancement`
(이 카드가 받는 것 하나, 없으면 `null`), `missing_stats`(세부 보너스가 있지만 기본값이 없는 키).

- 규칙표에 없는 클럽 `unsupported_club`(422), 인원 모순 `invalid_members`(422), 카드의 그 클럽 소속
  관측이 없으면 `club_not_observed`(404)다. 나머지 오류는 [카드 계약](agent-card-contract.md)과 같다.

### 2.4 화면

- 전술 보드 위 **기본 / 팀컬러 적용** 전환. 처음은 기본이며 선택은 다음 추천에도 유지한다.
- 전환하면 보드·표·선수 상세의 OVR과 능력치가 함께 바뀌고 증가분을 `+8`처럼 적는다.
- 보드 아래 적용된 팀컬러 한 줄과 "추천은 기본 능력치로 골랐습니다" 안내를 둔다.
- `team_color`가 없으면 전환을 보이지 않는다.

## 구현과 검증 결과

아직 구현 전이다.
