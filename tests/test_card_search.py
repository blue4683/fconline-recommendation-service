"""이름으로 요청 클럽 카드를 찾는 API. 자료는 합성 리그다."""

from datetime import timedelta
from urllib.parse import urlencode

import pytest
from test_agent_cards import RECORDS, get
from test_schema import OBSERVED

from FRS.api.agent_cards import search_cards

CLUB = next(row.name for row in RECORDS["team_colors"] if row.type == "club")
MEMBERS = {row.spid for row in RECORDS["team_colors"] if row.name == CLUB}
CARD = next(card for card in RECORDS["cards"] if card.spid in MEMBERS)


def search(now=OBSERVED, **params):
    values = dict(club=CLUB, q=CARD.name, level=5)
    values.update(params)
    return get(f"/cards/search?{urlencode(values)}", now)


def test_search_returns_the_card_with_its_observed_values():
    body = search().json()
    assert body["schema_version"] == "agent-card-search.v1"
    assert body["truncated"] is False
    item = next(i for i in body["items"] if i["spid"] == str(CARD.spid))
    assert item["person_id"] == str(CARD.person_id)
    assert item["position_ovr"] == {
        str(p): CARD.position_ovr[p] for p in CARD.positions
    }
    assert item["salary"] is not None and item["price"] is not None


def test_names_match_partially_ignoring_spaces():
    spaced = " ".join(CARD.name)
    assert str(CARD.spid) in {i["spid"] for i in search(q=spaced).json()["items"]}


def test_results_are_ordered_and_limited():
    body = search(q=CARD.name[0]).json()
    items = body["items"]
    assert len(items) == 20 and body["truncated"] is True
    keys = [(-max(i["position_ovr"].values()), int(i["spid"])) for i in items]
    assert keys == sorted(keys)


def test_level_values_come_from_the_observed_delta():
    row = next(
        r
        for r in RECORDS["reinforcements"]
        if r.spid == CARD.spid and r.reinforce_level != CARD.base_reinforce_level
    )
    items = search(level=row.reinforce_level).json()["items"]
    item = next(i for i in items if i["spid"] == str(CARD.spid))
    assert item["position_ovr"] == {str(p): row.position_ovr[p] for p in CARD.positions}


@pytest.mark.parametrize(
    "params,now,status,code",
    [
        (dict(q=" "), OBSERVED, 422, "invalid_query"),
        (dict(q="가" * 31), OBSERVED, 422, "invalid_query"),
        (dict(level=4), OBSERVED, 422, "unsupported_level"),
        (dict(club="없는 클럽"), OBSERVED, 422, "unsupported_club"),
        (dict(), OBSERVED + timedelta(days=30), 409, "data_expired"),
    ],
)
def test_search_refuses_unsupported_or_expired_requests(params, now, status, code):
    response = search(now, **params)
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code


def test_unknown_name_is_an_empty_result():
    assert search(q="존재하지않는이름").json()["items"] == []
    assert search_cards(RECORDS, CLUB, "존재하지않는이름", 5, {}, OBSERVED) == dict(
        schema_version="agent-card-search.v1", items=[], truncated=False
    )
