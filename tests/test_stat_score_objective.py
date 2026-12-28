"""가상 선수로 능력치 점수 목적, 타 포지션 감점, 독립 검증과 기존 OVR 불변을 검증한다."""

import itertools

from test_candidate_search import BATCHES, CLUBS, changed
from test_gk_priority_objective import add as add_card
from test_gk_priority_objective import base as base_data
from test_gk_priority_objective import stats
from test_schema import OBSERVED
from test_squad_engine import SLOTS, forge, snapshot, solve

from FRS.core.squad_recommend.performance import PerformanceQuery
from FRS.core.squad_recommend.snapshot import SnapshotQuery, build_snapshot
from FRS.core.squad_recommend.solver import stat_score_engine_spec
from FRS.core.squad_recommend.stat_score import (
    _PROFILES,
    _SLOT_PROFILES,
    GK_CONCESSION_UNITS,
    StatScoreObjective,
    stat_score_spec,
)
from FRS.core.squad_recommend.validator import prepare_snapshot
from FRS.schema.models import Position
from FRS.schema.scope import FORMATION_SLOTS

# 상세 화면처럼 모든 포지션 OVR이 있는 가상 카드. 타 포지션 배치의 전제다.
ALL_OVR = {position: 100 for position in Position}


def base():
    data = base_data()
    data["cards"] = [changed(row, position_ovr=ALL_OVR) for row in data["cards"]]
    return data


def add(data, position, person, **kwargs):
    spid = add_card(data, position, person, **kwargs)
    data["cards"][-1] = changed(data["cards"][-1], position_ovr=ALL_OVR)
    return spid


def scored(data, **changes):
    values = dict(
        formation="4-2-2-2",
        team_color=CLUBS[0],
        salary_cap=100,
        price_cap=1000,
        allowed_reinforcements=(5,),
        batches=BATCHES,
        t0=OBSERVED,
    )
    values.update(changes)
    return build_snapshot(
        SnapshotQuery(**values),
        **data,
        supported_clubs=CLUBS,
        objective=StatScoreObjective(),
    )


def rows(snap, slot):
    return [c for c in snap.to_dict()["candidates"] if c["slot"] == slot]


def test_every_slot_has_weights_summing_to_one():
    slots = {slot for formation in FORMATION_SLOTS.values() for slot in formation}
    assert slots <= set(_SLOT_PROFILES)
    assert all(sum(w.values()) == 1000 for w in _PROFILES.values())


def test_score_uses_weighted_stats_weak_foot_and_off_position_penalty():
    # 모든 능력치 100, 약발 1 → 100.00점. 타 포지션이면 95.00점이다.
    snap = scored(base())
    units = {(c["slot"], c["placement_type"]) for c in snap.to_dict()["candidates"]}
    assert ("RS", "base") in units and ("RS", "off_position") in units
    for c in snap.to_dict()["candidates"]:
        expected = 10000 if c["placement_type"] == "base" else 9500
        assert c["score_units"] == expected


def test_weak_foot_bonus_and_half_up_rounding():
    data = base()
    values = stats(100)
    values["speed"] = 101  # ST: 0.175 증가 → 100.18점
    for index, card in enumerate(data["cards"]):
        feet = dict(left_foot=5, right_foot=5 if index % 2 else 4)
        data["cards"][index] = changed(card, stats=values, **feet)
    st = [c for c in rows(scored(data), "RS") if c["placement_type"] == "base"]
    assert sorted({c["score_units"] for c in st}) == [10118, 10318]


def test_goalkeeper_never_crosses_field_slots():
    snap = scored(base())
    keeper = {c["spid"] for c in rows(snap, "GK")}
    assert len(keeper) == 1
    assert all(c["placement_type"] == "base" for c in rows(snap, "GK"))
    for slot in SLOTS:
        if slot != "GK":
            assert not keeper & {c["spid"] for c in rows(snap, slot)}


def brute_score(snap):
    query = snap.to_dict()["query"]
    pools = [rows(snap, slot) for slot in SLOTS]
    feasible = []
    for picked in itertools.product(*pools):
        if len({r["spid"] for r in picked}) != 11:
            continue
        price = sum(r["observations"]["card_price"]["price"] for r in picked)
        salary = sum(r["observations"]["card_salary"]["salary"] for r in picked)
        if price > query["price_cap"] or salary > query["salary_cap"]:
            continue
        keeper = picked[SLOTS.index("GK")]["score_units"]
        field = sum(r["score_units"] for r in picked) - keeper
        feasible.append((field, keeper, price))
    # 필드 최댓값에서 양보 폭 안의 해 중 GK, 필드, 사용액 순으로 가장 큰 해다.
    floor = max(row[0] for row in feasible) - GK_CONCESSION_UNITS
    keeper, field, price = max((k, f, p) for f, k, p in feasible if f >= floor)
    return field + keeper, keeper, price


def test_solver_matches_brute_force_field_then_goalkeeper_then_spend():
    data = base()
    # 최고 ST 후보는 예산 때문에 다른 자리를 낮춰야만 쓸 수 있는 가상 구성이다.
    add(data, "ST", 40, stats=stats(150), price=40, left_foot=1, right_foot=5)
    add(data, "CB", 41, stats=stats(130), price=30, left_foot=3, right_foot=5)
    add(data, "GK", 42, stats=stats(140), price=45, left_foot=1, right_foot=5)
    snap = scored(data, price_cap=140)
    # 전수 탐색이 가능하도록 자리별 기본 후보와 신규 2명만 남긴다.
    keep = {123000040, 123000041, 123000042}

    def prune(content):
        # data_set은 슬롯 순서대로 자리마다 한 명씩 만든다.
        own = {slot: 123000000 + i for i, slot in enumerate(SLOTS, 1)}
        content["candidates"] = [
            c
            for c in content["candidates"]
            if c["spid"] in keep or own[c["slot"]] == c["spid"]
        ]
        used = {
            (name, str(row)): row
            for c in content["candidates"]
            for name, row in c["observations"].items()
            if row is not None
        }
        content["metadata"]["used_observation_count"] = len(used)

    snap = forge(snap, prune)
    result = solve(snap)
    assert result.status == "optimal" and result.objective == "stat_score"
    assert result.price_optimization_status == "optimal"
    assert result.engine_version == stat_score_engine_spec()["engine_version"]
    assert result.best_bound is None and result.absolute_gap is None
    report = result.validation
    keeper = next(p.spid for p in report.players if p.slot == "GK")
    score = next(c["score_units"] for c in rows(snap, "GK") if c["spid"] == keeper)
    assert (report.total_score_units, score, report.total_price) == brute_score(snap)


def test_validator_rejects_forged_score_placement_and_weights():
    snap = scored(base())

    def first_off(content):
        return next(
            c for c in content["candidates"] if c["placement_type"] == "off_position"
        )

    def raise_score(content):
        first_off(content)["score_units"] += 500

    def claim_base(content):
        first_off(content)["placement_type"] = "base"

    def weights(content):
        content["metadata"]["objective"]["off_position_units"] = 0

    for change, reason in (
        (raise_score, "multi_factor_mismatch"),
        (claim_base, "placement_mismatch"),
        (weights, "objective_mismatch"),
    ):
        result = solve(forge(snap, change))
        assert result.status == "internal_error" and result.reasons == (reason,)


def test_missing_stat_or_foot_excludes_without_fallback():
    data = base()
    data["cards"][0] = changed(data["cards"][0], left_foot=None)
    snap = scored(data)
    spid = data["cards"][0].spid
    assert spid not in {c["spid"] for c in snap.to_dict()["candidates"]}
    assert any(
        e["spid"] == spid and e["resource"] == "stat_score"
        for e in snap.to_dict()["exclusions"]
    )


def test_default_ovr_snapshot_is_unaffected():
    data = base()
    plain = snapshot(data)
    content = plain.to_dict()
    assert "objective" not in content["metadata"]
    assert {c["placement_type"] for c in content["candidates"]} == {"base"}
    assert solve(plain).objective == "ovr"
    assert plain.snapshot_id != scored(data).snapshot_id


def test_reinforced_stats_use_linked_delta():
    snap = scored(base())
    prepared = prepare_snapshot(snap, when=OBSERVED)
    card = prepared.candidates[0].observations.player_card
    query = PerformanceQuery(
        spid=card.spid, slot="RS", reinforce_level=5, when=OBSERVED
    )
    result = StatScoreObjective().score(
        query, card=card, reinforcement=None, off_position=False
    )
    assert result.score_units == 10000
    assert stat_score_spec()["sub_position"] == "not_used_no_observation"


def test_off_position_without_observed_ovr_stays_excluded():
    # OVR 관측이 없는 자리는 점수 목적에서도 대체하지 않는다.
    snap = scored(base_data())
    assert {c["placement_type"] for c in snap.to_dict()["candidates"]} == {"base"}
