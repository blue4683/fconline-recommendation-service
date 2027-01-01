from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from test_schema import OBSERVED
from test_synthetic_agent_api import settings

from FRS.api.agent_app import create_agent_app
from FRS.api.agent_cards import CardUnavailable, card_detail, search_cards
from FRS.api.agent_runtime import build_service
from FRS.utils.crawling.season_labels import season_codes

service = build_service(
    settings().model_copy(update={"selector": "rule", "model_digest": None}),
    clock=lambda: OBSERVED,
)
RECORDS = service.material.load(service.batches)
CARD = RECORDS["cards"][0]


def get(path, now=OBSERVED):
    app = create_agent_app(service_factory=lambda: service, clock=lambda: now)
    with TestClient(app) as client:
        return client.get(path)


def test_card_detail_returns_observed_base_values():
    body = get(f"/cards/{CARD.spid}?level={CARD.base_reinforce_level}").json()
    assert body["schema_version"] == "agent-card.v1"
    assert body["spid"] == str(CARD.spid) and body["season_id"] == CARD.season_id
    assert body["stats"] == CARD.stats and body["position_ovr"] == CARD.position_ovr
    assert body["season"] is None


def test_card_detail_applies_only_the_observed_delta():
    row = next(
        r
        for r in RECORDS["reinforcements"]
        if r.spid == CARD.spid and r.reinforce_level != CARD.base_reinforce_level
    )
    body = get(f"/cards/{CARD.spid}?level={row.reinforce_level}").json()
    assert body["stats"] == {
        name: value + row.stats_delta[name]
        for name, value in CARD.stats.items()
        if name in row.stats_delta
    }


@pytest.mark.parametrize(
    "path,now,status,code",
    [
        ("/cards/1?level=5", OBSERVED, 404, "card_not_found"),
        (f"/cards/{CARD.spid}?level=4", OBSERVED, 422, "unsupported_level"),
        (
            f"/cards/{CARD.spid}?level=5",
            CARD.valid_until + timedelta(seconds=1),
            409,
            "data_expired",
        ),
    ],
)
def test_card_detail_refuses_unknown_or_expired_cards(path, now, status, code):
    response = get(path, now)
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code


def row(code, spid):
    return (
        f'<div class="season"><img src="https://x.test/season/{code}.png" alt=""></div>'
        f'<div class="name">가</div><input type="hidden" name="Strong{spid}" />'
    )


def test_season_codes_come_from_rows_and_conflicts_are_dropped():
    bodies = [row("AAA", 100000001) + row("BBB", 101000002), row("CCC", 101000003)]
    assert season_codes(bodies) == {100: "AAA"}


def test_cards_of_an_unusable_season_are_hidden_from_search_and_detail():
    level = CARD.base_reinforce_level
    club = next(r.name for r in RECORDS["team_colors"] if r.spid == CARD.spid)
    spid = 110000001
    records = {
        **RECORDS,
        "cards": [CARD.model_copy(update={"spid": spid, "season_id": 110})],
        "team_colors": [
            r.model_copy(update={"spid": spid})
            for r in RECORDS["team_colors"]
            if r.spid == CARD.spid
        ],
    }
    found = search_cards(records, club, CARD.name, level, {}, OBSERVED)
    assert found["items"] == []
    with pytest.raises(CardUnavailable) as refused:
        card_detail(records, spid, level, {}, OBSERVED)
    assert (refused.value.code, refused.value.status_code) == ("card_not_found", 404)
