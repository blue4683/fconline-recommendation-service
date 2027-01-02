"""live 공급기와 필요한 크롤링 계산을 합성 자료와 메모리 DB 대역으로 검증한다."""

from datetime import timedelta

import pytest
from test_load_live import (
    A100,
    A101,
    A110,
    A300,
    AT,
    B100,
    B101,
    Database,
    build,
    write_root,
)

from FRS.agent.live_material import LiveMaterial, LiveMaterialError
from FRS.core.candidate_search.search import CandidateQuery, candidate_search
from FRS.core.data_needs import EXPIRED, MISSING, Need, catalog_due
from FRS.core.freshness import SeasonPolicy, load_season_policy
from FRS.schema.live import CardPriceDoc
from FRS.utils.crawling.realdata_catalog import LIST_STAT_NAMES
from FRS.utils.db.load_live import load

CLUB, SINGLE = "affiliation:1001", "single_club:1745"
MS = timedelta(milliseconds=1)
DAY = timedelta(hours=24)
SOON = AT + timedelta(hours=1)
# 가팀의 소속은 1번 선수의 카드 가운데 A110을 뺀 셋이다.
MEMBERS_OF_CLUB = (A100, A101, A300)


@pytest.fixture(scope="module")
def documents(tmp_path_factory):
    return build(write_root(tmp_path_factory.mktemp("live")))[0]


@pytest.fixture
def database(documents):
    database = Database()
    load(database, documents)
    return database


def material(database, **options):
    return LiveMaterial(database, **options)


def set_price(database, spid, value=1000, observed=AT):
    collection = database["card_price"]
    collection.documents = [d for d in collection.documents if d["_id"] != spid]
    collection.insert_many(
        [
            CardPriceDoc(
                id=spid,
                prices={str(level): value for level in range(5, 12)},
                observed_at=observed,
                valid_until=observed + DAY,
                source_sha256="a" * 64,
            ).to_document()
        ]
    )


def price_all(database, observed=AT):
    for spid in MEMBERS_OF_CLUB:
        set_price(database, spid, observed=observed)


def stored(database, name, key):
    return next(d for d in database[name].documents if d["_id"] == key)


def search(snapshot, when, level=5):
    rows = snapshot.load_teams(snapshot.batches, ("가팀",))
    result = candidate_search(
        CandidateQuery(
            position="ST",
            salary_cap=315,
            price_cap=10**18,
            team_color="가팀",
            reinforce_level=level,
            when=when,
            batches=snapshot.batches,
        ),
        cards=rows["cards"],
        salaries=rows["salaries"],
        prices=rows["prices"],
        reinforcements=rows["reinforcements"],
        team_colors=rows["team_colors"],
        supported_clubs=("가팀",),
    )
    found = {c.card.spid: c for c in result.candidates}
    return found, {e.spid: f"{e.resource}:{e.reason}" for e in result.exclusions}


def test_snapshot_reads_members_without_the_excluded_card(database):
    snapshot = material(database).snapshot(SOON, teams=("가팀",))
    rows = snapshot.load_teams(snapshot.batches, ("가팀",))

    assert [card.spid for card in rows["cards"]] == list(MEMBERS_OF_CLUB)
    assert {row.name for row in rows["team_colors"]} == {"가팀"}
    assert A110 not in {row.spid for row in rows["team_colors"]}
    assert set(snapshot.batches.model_dump().values()) == {"live-20270101T010000000Z"}
    assert {row.batch_id for group in rows.values() for row in group} == {
        snapshot.batch_id
    }
    assert snapshot.load(snapshot.batches) == rows
    one = snapshot.load_cards(snapshot.batches, (A101,))
    assert [card.spid for card in one["cards"]] == [A101]
    assert len(one["salaries"]) == 7
    assert len(one["reinforcements"]) == 6


def test_snapshot_candidates_pass_the_existing_search(database):
    price_all(database)
    snapshot = material(database).snapshot(SOON, teams=("가팀",))

    found, excluded = search(snapshot, SOON)
    assert sorted(found) == list(MEMBERS_OF_CLUB)
    assert not excluded
    assert found[A100].price.price == 1000
    assert found[A100].salary.salary == 20

    upgraded, excluded = search(snapshot, SOON, level=8)
    assert sorted(upgraded) == list(MEMBERS_OF_CLUB)
    assert not excluded
    # 8강은 5강보다 보너스 15 - 6 = 9만큼 높다.
    assert upgraded[A100].reinforcement.position_ovr == {"ST": 129}


def test_missing_and_unknown_prices_are_not_filled(database):
    snapshot = material(database).snapshot(SOON, teams=("가팀",))

    found, excluded = search(snapshot, SOON, level=6)
    assert not found
    assert excluded == {
        A100: "card_price:status_unknown",
        A101: "card_price:missing",
        A300: "card_price:missing",
    }


def test_price_expires_exactly_after_a_day(database):
    price_all(database)
    live = material(database)

    before = live.snapshot(AT + DAY - MS, teams=("가팀",))
    assert sorted(search(before, AT + DAY - MS)[0]) == list(MEMBERS_OF_CLUB)
    assert live.needs(CLUB, AT + DAY - MS) == ()

    after = live.snapshot(AT + DAY, teams=("가팀",))
    assert set(search(after, AT + DAY)[1].values()) == {"card_price:expired"}
    (need,) = live.needs(CLUB, AT + DAY)
    assert (need.kind, need.reason, need.spids) == ("price", EXPIRED, MEMBERS_OF_CLUB)
    assert need.key == f"price:{CLUB}"
    # 전부 만료면 팀 전체를 검색한다.
    assert (need.season_ids, need.salary, need.stats_spids) == (None, None, ())


def test_valid_material_needs_no_crawl(database):
    price_all(database)

    assert material(database).needs(CLUB, SOON) == ()


def test_only_the_expired_cards_narrow_the_search(database):
    price_all(database, observed=AT + timedelta(hours=12))
    set_price(database, A101, observed=AT)

    (need,) = material(database).needs(CLUB, AT + DAY)

    assert need == Need(
        "price", CLUB, EXPIRED, spids=(A101,), season_ids=(101,), salary=(20, 20)
    )


def test_a_margin_treats_a_nearly_expired_price_as_expired(database):
    price_all(database)
    live = material(database)
    at = AT + DAY - timedelta(minutes=5)

    assert live.needs(CLUB, at) == ()
    (need,) = live.needs(CLUB, at, price_margin=timedelta(minutes=10))
    assert need.spids == MEMBERS_OF_CLUB


def test_a_card_without_any_price_is_missing(database):
    (need,) = material(database).needs(CLUB, SOON)

    assert (need.reason, need.spids) == (MISSING, (A101, A300))


def test_only_the_membership_can_expire(database):
    expires = AT + timedelta(days=35)
    price_all(database, observed=expires - timedelta(hours=1))
    live = material(database)

    assert live.needs(CLUB, expires - MS) == ()
    assert live.needs(CLUB, expires) == (Need("members", CLUB, EXPIRED),)

    snapshot = live.snapshot(expires, teams=("가팀",))
    assert set(search(snapshot, expires)[1].values()) == {"team_color:expired"}


def test_a_team_color_never_collected_only_needs_members(database):
    assert material(database).needs("feature:40018", SOON) == (
        Need("members", "feature:40018", MISSING),
    )


def test_unknown_team_color_is_refused(database):
    with pytest.raises(LiveMaterialError):
        material(database).needs("affiliation:1", SOON)
    with pytest.raises(LiveMaterialError):
        material(database).snapshot(SOON, teams=("없는 팀",))


def test_a_roster_patch_expires_live_season_values_and_membership(database):
    price_all(database, observed=AT + timedelta(days=1))
    data = load_season_policy().to_dict()
    patched = SeasonPolicy({**data, "last_roster_patch": "2027-01-02"})
    live = material(database, season_policy=patched)
    at = AT + timedelta(days=1, hours=1)

    members, price = live.needs(CLUB, at)
    assert members == Need("members", CLUB, EXPIRED)
    # 26 LIVE 카드만 목록 값까지 다시 받는다.
    assert (price.spids, price.stats_spids) == ((A300,), (A300,))
    assert (price.season_ids, price.salary) == ((300,), (20, 20))

    snapshot = live.snapshot(at, teams=("가팀",))
    assert search(snapshot, at)[1][A300] == "player_card:expired"


def test_detail_values_follow_their_own_deadline(database):
    snapshot = material(database).snapshot(SOON, spids=(A100,))
    (card,) = snapshot.load_cards(snapshot.batches, (A100,))["cards"]
    assert (card.height, card.weight, card.physical) == (180, 75, "보통")
    assert card.stats["curve"] == 90

    stored(database, "player_card", A100)["detail_observation"]["valid_until"] = SOON
    snapshot = material(database).snapshot(SOON, spids=(A100,))
    (card,) = snapshot.load_cards(snapshot.batches, (A100,))["cards"]
    assert (card.height, card.weight, card.physical, card.skills) == (None,) * 4
    assert set(card.stats) == set(LIST_STAT_NAMES)


def test_a_card_keeps_every_club_it_belongs_to(database):
    database["team_color_member"].insert_many(
        [
            dict(
                team_color_id=SINGLE,
                basis="card",
                ref_id=A101,
                effect="include",
                observed_at=AT,
                source_sha256="b" * 64,
            )
        ]
    )
    snapshot = material(database).snapshot(SOON, spids=(A101, B100))
    rows = snapshot.load_cards(snapshot.batches, (A101, B100))

    assert [(row.spid, row.name) for row in rows["team_colors"]] == [
        (B100, "작은팀"),
        (A101, "가팀"),
        (A101, "작은팀"),
    ]


def test_requests_outside_the_snapshot_are_refused(database):
    live = material(database)
    snapshot = live.snapshot(SOON, teams=("작은팀",))

    with pytest.raises(LiveMaterialError):
        snapshot.load_teams(snapshot.batches, ("가팀",))
    with pytest.raises(LiveMaterialError):
        snapshot.load_cards(snapshot.batches, (A100,))
    other = live.snapshot(SOON + MS, teams=("작은팀",))
    with pytest.raises(LiveMaterialError):
        snapshot.load(other.batches)
    assert [c.spid for c in snapshot.load(snapshot.batches)["cards"]] == [B100, B101]


def test_material_id_changes_only_with_the_values(database):
    price_all(database)
    live = material(database)
    first = live.snapshot(SOON, teams=("가팀",)).material_id

    assert live.snapshot(SOON + MS, teams=("가팀",)).material_id == first
    set_price(database, A101, value=2000)
    assert live.snapshot(SOON, teams=("가팀",)).material_id != first


def test_the_full_card_list_is_due_after_a_week():
    assert catalog_due(None, AT)
    assert not catalog_due(AT, AT + timedelta(days=7) - MS)
    assert catalog_due(AT, AT + timedelta(days=7))
