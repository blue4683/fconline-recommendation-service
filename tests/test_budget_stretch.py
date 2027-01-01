"""예산 10% 확장 탐색을 전수 탐색·1 BP 경계와 대조한다. 자료는 모두 가상이다."""

import pytest
from test_candidate_search import CLUBS
from test_schema import OBSERVED
from test_squad_adjustments import build, exhaustive, pool, random_adjustments
from test_squad_build import inputs
from test_squad_engine import clone_card, data_set, forge, selection, snapshot, solve
from test_team_color_objective import exhaustive as colored_exhaustive
from test_team_color_objective import problem

from FRS.core.squad_recommend import solver as engine
from FRS.core.squad_recommend.adjustments import Adjustments
from FRS.core.squad_recommend.build import build_squad_request
from FRS.core.squad_recommend.diagnosis import diagnose
from FRS.core.squad_recommend.lowest_cost import paid_price
from FRS.core.squad_recommend.objective import OvrValueObjective
from FRS.core.squad_recommend.snapshot import SnapshotQuery, spend_cap
from FRS.core.squad_recommend.solver import greedy_squad
from FRS.core.squad_recommend.validator import (
    SnapshotError,
    prepare_snapshot,
    validate_squad,
)


def stretched(data=None, **changes):
    return snapshot(data, budget_stretch=10, **changes)


def reached(result):
    return result.validation.total_ovr, paid_price(result.validation)


def query_of(snap):
    return SnapshotQuery.model_validate(snap.to_dict()["query"])


def test_plain_requests_keep_their_bytes_and_engine_versions():
    plain = snapshot()
    content = plain.to_dict()
    assert "budget_stretch" not in content["query"]
    assert "budget_stretch" not in content["metadata"]
    assert snapshot(budget_stretch=None).snapshot_id == plain.snapshot_id
    assert [
        spec()["engine_version"][:16]
        for spec in (
            engine.engine_spec,
            engine.gk_priority_engine_spec,
            engine.stat_score_engine_spec,
            engine.stat_score_focus_engine_spec,
            engine.ovr_value_engine_spec,
        )
    ] == [
        "8a57c14796e882ab",
        "ed7f51c9c7180538",
        "a0c34147e5b9adc9",
        "7bb17737af9c4935",
        "451a75ba8eb9c6fd",
    ]
    assert engine.team_color_engine_spec(False)["engine_version"][:16] == (
        "ccd0487d19ae86ec"
    )
    assert engine.team_color_engine_spec(True)["engine_version"][:16] == (
        "c46646c520d98c21"
    )


def test_stretch_has_its_own_engine_version_and_keeps_the_entered_budget():
    snap = stretched(price_cap=101)
    content = snap.to_dict()
    assert (content["query"]["price_cap"], content["query"]["budget_stretch"]) == (
        101,
        10,
    )
    assert content["metadata"]["budget_stretch"]["percent"] == 10
    result = solve(snap)
    assert result.objective == "ovr" and result.max_ovr is None
    assert (
        result.engine_version == engine.budget_stretch_engine_spec()["engine_version"]
    )
    assert result.engine_version != engine.engine_spec()["engine_version"]
    assert result.price_optimization_status is None


@pytest.mark.parametrize("price_cap, cap", [(100, 110), (101, 111), (9, 9), (19, 20)])
def test_spend_cap_is_the_floor_of_110_percent(price_cap, cap):
    assert spend_cap(query_of(stretched(price_cap=price_cap))) == cap
    assert spend_cap(query_of(snapshot(price_cap=price_cap))) == price_cap


# 기본 자료의 11명은 110 BP다. 10의 배수가 아닌 예산을 섞는다.
CAPS = [(115, 100), (140, 100), (127, 57), (109, 55)]


@pytest.mark.parametrize("seed", range(32))
def test_stretch_matches_exhaustive_search(seed):
    data, added = pool(seed)
    adjustments = random_adjustments(seed, added) if seed % 2 else None
    price_cap, salary_cap = CAPS[seed % len(CAPS)]
    applied = adjustments or Adjustments(exclude=[dict(scope="card", id=999999999999)])
    feasible = exhaustive(
        build(data, price_cap=10**9), applied, price_cap * 110 // 100, salary_cap
    )
    snap = build(
        data,
        adjustments,
        price_cap=price_cap,
        salary_cap=salary_cap,
        budget_stretch=10,
    )
    result = solve(snap)
    if not feasible:
        assert result.status == "infeasible"
        return
    top = max(o for o, _ in feasible)
    assert result.status == "optimal"
    assert reached(result) == (top, min(p for o, p in feasible if o == top))


@pytest.mark.parametrize("seed", range(32))
def test_team_color_stretch_matches_exhaustive_search(seed):
    price_cap, salary_cap = [(365, 100), (200, 100), (365, 57), (183, 60)][seed % 4]
    spend = price_cap * 110 // 100
    found = colored_exhaustive(problem(seed, price_cap=spend, salary_cap=salary_cap))
    snap = problem(seed, price_cap=price_cap, salary_cap=salary_cap, budget_stretch=10)
    result = solve(snap)
    assert (
        result.engine_version
        == (engine.budget_stretch_engine_spec(True)["engine_version"])
    )
    if not found:
        assert result.status == "infeasible"
        return
    top = max(total for total, _ in found)
    assert result.status == "optimal"
    assert (
        result.validation.team_color_ovr,
        result.validation.total_price,
    ) == (top, min(price for total, price in found if total == top))


def test_card_between_100_and_110_percent_becomes_a_candidate():
    data = data_set()
    clone_card(data, 123000001, 20, cost=105, ovr={"GK": 100})
    clone_card(data, 123000001, 21, cost=111, ovr={"GK": 100})

    def spids(snap):
        return {row["spid"] for row in snap.to_dict()["candidates"]}

    assert 123000020 not in spids(snapshot(data, price_cap=100))
    assert 123000020 in spids(stretched(data, price_cap=100))
    assert 123000021 not in spids(stretched(data, price_cap=100))


@pytest.mark.parametrize("price_cap, status", [(100, "optimal"), (99, "infeasible")])
def test_spending_exactly_110_percent_passes_and_one_bp_more_fails(price_cap, status):
    snap = stretched(price_cap=price_cap)
    assert solve(snap).status == status
    report = validate_squad(snap, selection(snap), when=OBSERVED)
    assert report.errors == (() if status == "optimal" else ("over_budget",))
    assert greedy_squad(snap, method="cheapest", clock=lambda: OBSERVED).status == (
        "feasible" if status == "optimal" else "greedy_failed"
    )


@pytest.mark.parametrize("base", [10**20 + 7, 10**32 + 3])
def test_one_bp_is_distinguished_beyond_int64(base):
    data = data_set(cost=base)
    # 같은 OVR의 1 BP 싼 GK와, OVR이 1 높고 1 BP 비싼 RB.
    clone_card(data, 123000001, 20, cost=base - 1, ovr={"GK": 100})
    clone_card(data, 123000004, 21, cost=base + 1, ovr={"RB": 101})
    price_cap = 10 * base
    # 110%는 11 x base다. 비싼 RB와 싼 GK를 함께 쓰면 딱 맞는다.
    result = solve(stretched(data, price_cap=price_cap))
    assert (result.status, reached(result)) == ("optimal", (1101, 11 * base))
    # 예산이 1 BP 작으면 상한은 11 x base - 2다. 가장 싼 조합보다 1 BP 작다.
    assert solve(stretched(data, price_cap=price_cap - 1)).status == "infeasible"
    # 1 BP 싼 GK를 하나 더 두면 같은 예산에서 그 조합만 남는다.
    clone_card(data, 123000001, 22, cost=base - 2, ovr={"GK": 100})
    result = solve(stretched(data, price_cap=price_cap - 1))
    assert (result.status, reached(result)) == ("optimal", (1100, 11 * base - 2))


def test_stretch_is_only_for_the_ovr_objective():
    with pytest.raises(ValueError, match="예산 확장"):
        build(data_set(), objective=OvrValueObjective(), budget_stretch=10)
    # 확장 표시만 끼워 넣은 스냅샷은 메타데이터가 맞지 않아 거부한다.
    forged = forge(
        snapshot(price_cap=100),
        lambda content: content["query"].update(budget_stretch=10),
    )
    with pytest.raises(SnapshotError):
        prepare_snapshot(forged, when=OBSERVED)


@pytest.mark.parametrize("value", [5, 11, "10", True, 10.0])
def test_only_the_integer_ten_is_accepted(value):
    with pytest.raises(ValueError):
        snapshot(budget_stretch=value)


def test_stretch_diagnosis_reports_a_minimum_above_the_stretched_cap():
    found = diagnose(
        query_of(stretched(price_cap=99)),
        objective=None,
        clock=lambda: OBSERVED,
        **data_set(),
        supported_clubs=CLUBS,
    )
    assert (found.reason, found.min_price) == ("budget", 110)


def test_stretch_request_has_no_lowest_cost_comparison():
    original, extracted, material = inputs()
    built = build_squad_request(
        original, extracted, **material, extra_checks=True, budget_stretch=10
    )
    assert (built.engine.status, built.tie) == ("optimal", None)
    assert built.snapshot.to_dict()["query"]["budget_stretch"] == 10
    plain = build_squad_request(original, extracted, **material, extra_checks=True)
    assert plain.tie.status == "same"
