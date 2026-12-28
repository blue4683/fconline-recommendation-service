"""팀컬러 표시 보너스의 인원 경계, 선택 상세 조회, v2 계약 검사를 가상 자료로 확인한다."""

from datetime import timedelta

import pytest
from pydantic import ValidationError
from test_agent_cards import CARD, RECORDS, get
from test_schema import OBSERVED
from test_web_agent_v2 import body, make_service, post
from test_web_agent_v2 import processed as processed  # noqa: F401
from test_web_agent_v2_stat_score import final

from FRS.api.agent_contract import WebFinalV2
from FRS.core.team_color import rules_version, squad_team_color

CLUB = next(r.name for r in RECORDS["team_colors"] if r.spid == CARD.spid)


def squad(levels, club="리버풀"):
    return squad_team_color(club, [(level, 100) for level in levels])


@pytest.mark.parametrize(
    "eights,names,bonuses",
    [
        (4, {"은빛 물결": 2}, (7, 7)),
        (5, {"금빛 물결": 1, "은빛 물결": 2}, (7, 7)),
        (7, {"금빛 물결": 1, "은빛 물결": 2}, (7, 7)),
        (8, {"금빛 물결": 2, "은빛 물결": 2}, (8, 7)),
        (11, {"금빛 물결": 2}, (8, 8)),
    ],
)
def test_enhancement_member_boundaries(eights, names, bonuses):
    color, result = squad([8] * eights + [5] * (11 - eights))
    assert {e["name"]: e["tier"] for e in color["enhancements"]} == names
    # 8강 카드와 5강 카드의 전체 보너스(소속 4 + 강화 최댓값)다.
    if eights:
        assert result[0] == bonuses[0]
    if eights < 11:
        assert result[-1] == bonuses[1]
    assert color["total_ovr"] == 1100 + sum(result)


def test_each_card_takes_only_its_largest_enhancement():
    color, bonuses = squad([11] * 9 + [10] * 2)
    assert bonuses == [9] * 9 + [8] * 2
    assert [e["name"] for e in color["enhancements"]] == ["금빛 물결", "백금빛 물결"]
    assert color["club"]["stats"] == {"speed": 3, "reaction_speed": 3}


def test_unknown_club_is_not_guessed():
    assert squad([8] * 11, club="가상 클럽") is None


def card_path(club=CLUB, members8=0, members11=0, level=5, spid=CARD.spid):
    return (
        f"/cards/{spid}/team-color?level={level}&club={club}"
        f"&members8={members8}&members11={members11}"
    )


def test_card_team_color_adds_bonuses_to_observed_values_only():
    plain = get(f"/cards/{CARD.spid}?level=5").json()
    body_ = get(card_path()).json()
    assert body_["schema_version"] == "agent-card-team-color.v1"
    assert body_["rules_version"] == rules_version()
    # 5강 11명은 은빛 물결 2단계(+3)와 소속 +4다.
    assert body_["all_stats"] == 7 and body_["enhancement"]["name"] == "은빛 물결"
    extra = body_["club"]["stats"]
    assert body_["stats"] == {
        name: value + 7 + extra.get(name, 0) for name, value in plain["stats"].items()
    }
    assert body_["position_ovr"] == {
        name: value + 7 for name, value in plain["position_ovr"].items()
    }
    assert body_["missing_stats"] == [n for n in extra if n not in plain["stats"]]


@pytest.mark.parametrize(
    "path,now,status,code",
    [
        (card_path(club="가상 클럽"), OBSERVED, 422, "unsupported_club"),
        (card_path(members8=11), OBSERVED, 422, "invalid_members"),
        (card_path(members8=1, members11=2), OBSERVED, 422, "invalid_members"),
        (card_path(members8=-1), OBSERVED, 422, "invalid_members"),
        (card_path(level=4), OBSERVED, 422, "unsupported_level"),
        (card_path(spid=1), OBSERVED, 404, "card_not_found"),
        (card_path(), CARD.valid_until + timedelta(seconds=1), 409, "data_expired"),
    ],
)
def test_card_team_color_refuses_bad_requests(path, now, status, code):
    response = get(path, now)
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code


def test_card_of_another_club_has_no_membership():
    other = next(
        name
        for name in ("리버풀", "첼시", "바이에른 뮌헨")
        if not any(
            r.spid == CARD.spid and r.name == name for r in RECORDS["team_colors"]
        )
    )
    response = get(card_path(club=other))
    assert response.json()["detail"]["code"] == "club_not_observed"


@pytest.mark.parametrize("objective", ["ovr", "stat_score"])
def test_v2_squad_carries_checked_team_color(processed, objective):  # noqa: F811
    result = final(post(make_service(processed), body(objective)))
    color = result["squad"]["team_color"]
    assert color["club"]["name"] == result["conditions"]["team_color"]
    assert color["total_ovr"] == sum(
        r["team_color_ovr"] for r in result["squad"]["rows"]
    )
    WebFinalV2.model_validate(result)

    for change in (
        lambda s: s["team_color"].update(total_ovr=0),
        lambda s: s["rows"][0].update(team_color_bonus=0),
        lambda s: s["team_color"]["club"].update(name="첼시"),
        lambda s: s.pop("team_color"),
    ):
        broken = final(post(make_service(processed), body(objective)))
        change(broken["squad"])
        with pytest.raises(ValidationError):
            WebFinalV2.model_validate(broken)


def test_v1_response_has_no_team_color(processed):  # noqa: F811
    result = final(post(make_service(processed), body(contract="web-agent.v1")))
    assert "team_color" not in result["squad"]
    assert all("team_color_bonus" not in row for row in result["squad"]["rows"])
