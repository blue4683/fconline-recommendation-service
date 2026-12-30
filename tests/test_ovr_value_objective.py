"""가성비(ovr_value) 탐색을 전수 탐색과 대조한다. 자료는 모두 가상이다."""

import itertools
import random

import pytest
from ortools.sat.python import cp_model
from test_candidate_search import BATCHES, CLUBS
from test_schema import OBSERVED
from test_squad_engine import SLOTS, clone_card, data_set, forge, snapshot, solve

from FRS.core.squad_recommend import solver as engine
from FRS.core.squad_recommend.objective import OvrValueObjective, ovr_value_spec
from FRS.core.squad_recommend.snapshot import SnapshotQuery, build_snapshot
from FRS.core.squad_recommend.validator import SnapshotError, prepare_snapshot

# data_set의 4-2-2-2 자리 순서에서 GK·RB·LB의 원본 spid. 나머지 자리는 후보가 하나다.
VARIED = {"GK": 123000001, "RB": 123000004, "LB": 123000005}
# 원본 8명은 OVR 100·가격 10·급여 5다.


def value_snapshot(data, **changes):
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
        objective=OvrValueObjective(),
    )


def problem(seed, *, price_cap, salary_cap, unit=1):
    """OVR 폭을 좁혀 동점과 3점·4점 차이가 자주 나오게 한다."""
    random_ = random.Random(seed)
    data = data_set(cost=10 * unit)
    season = 200
    for slot, original in VARIED.items():
        for index in range(12):
            season += 1
            clone_card(
                data,
                original,
                random_.randint(20, 40),
                cost=random_.randint(1, 30) * unit + random_.randint(0, unit - 1),
                ovr={slot: random_.randint(97, 106)},
                season=season,
            )
            data["salaries"][-1] = data["salaries"][-1].model_copy(
                update=dict(salary=random_.randint(3, 7))
            )
    return value_snapshot(data, price_cap=price_cap, salary_cap=salary_cap)


def exhaustive(snap):
    """모든 조합에서 (최대 OVR 합, 3점 안의 최소 비용, 그 비용의 최대 OVR 합)."""
    content = snap.to_dict()
    query = content["query"]
    pools = [
        [
            (
                r["spid"],
                r["observations"]["player_card"]["person_id"],
                r["observations"]["card_price"]["price"],
                r["observations"]["card_salary"]["salary"],
                r["raw_ovr"],
            )
            for r in content["candidates"]
            if r["slot"] == slot
        ]
        for slot in SLOTS
    ]
    feasible = []
    for picked in itertools.product(*pools):
        spids, people, prices, salaries, ovrs = zip(*picked)
        if len(set(spids)) != 11 or len(set(people)) != 11:
            continue
        if sum(prices) <= query["price_cap"] and sum(salaries) <= query["salary_cap"]:
            feasible.append((sum(ovrs), sum(prices)))
    if not feasible:
        return None
    top = max(ovr for ovr, _ in feasible)
    cost = min(price for ovr, price in feasible if ovr >= top - 3)
    return top, cost, max(ovr for ovr, price in feasible if price == cost)


def values(result):
    report = result.validation
    return result.max_ovr, report.total_price, report.total_ovr


CAPS = [(1000, 100), (130, 100), (1000, 55), (140, 57), (110, 52), (95, 100)]


@pytest.mark.parametrize("seed", range(36))
def test_value_objective_matches_exhaustive_search(seed):
    price_cap, salary_cap = CAPS[seed % len(CAPS)]
    snap = problem(seed, price_cap=price_cap, salary_cap=salary_cap)
    result = solve(snap)
    expected = exhaustive(snap)
    if expected is None:
        assert result.status == "infeasible" and result.max_ovr is None
        return
    assert result.status == "optimal"
    assert result.objective == "ovr_value"
    assert result.engine_version == engine.ovr_value_engine_spec()["engine_version"]
    assert values(result) == expected


@pytest.mark.parametrize("seed", [3, 7, 11])
def test_candidate_pruning_does_not_change_the_result(seed, monkeypatch):
    snap = problem(seed, price_cap=1000, salary_cap=60)
    prepared = prepare_snapshot(snap, when=OBSERVED)
    assert len(engine._without_dominated(prepared).candidates) < len(
        prepared.candidates
    )
    pruned = values(solve(snap))
    monkeypatch.setattr(engine, "_without_dominated", lambda value: value)
    assert values(solve(snap)) == pruned


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_costs_above_the_safe_integer_range_are_compared_exactly(seed):
    unit = 10**20
    snap = problem(seed, price_cap=1000 * unit, salary_cap=100, unit=unit)
    result = solve(snap)
    assert result.status == "optimal"
    assert values(result) == exhaustive(snap)


def test_three_points_are_given_up_but_not_four():
    data = data_set()
    # GK 후보: 최댓값 110, 3점 낮은 107은 싸고, 4점 낮은 106은 더 싸다.
    clone_card(data, VARIED["GK"], 21, cost=100, ovr={"GK": 110}, season=201)
    clone_card(data, VARIED["GK"], 22, cost=50, ovr={"GK": 107}, season=202)
    clone_card(data, VARIED["GK"], 23, cost=1, ovr={"GK": 106}, season=203)
    result = solve(value_snapshot(data))
    assert result.status == "optimal"
    assert values(result) == (1110, 150, 1107)


def test_equal_cost_prefers_the_higher_ovr():
    data = data_set()
    clone_card(data, VARIED["GK"], 21, cost=100, ovr={"GK": 110}, season=201)
    clone_card(data, VARIED["GK"], 22, cost=50, ovr={"GK": 107}, season=202)
    clone_card(data, VARIED["GK"], 23, cost=50, ovr={"GK": 109}, season=203)
    assert values(solve(value_snapshot(data))) == (1110, 150, 1109)


@pytest.mark.parametrize("failing_call, proven_stages", [(2, 1), (3, 2)])
def test_running_out_of_time_in_a_later_stage_keeps_a_valid_solution(
    failing_call, proven_stages, monkeypatch
):
    snap = problem(5, price_cap=1000, salary_cap=100)
    original, calls = engine._solve_stage, []

    def limited(*args):
        calls.append(None)
        if len(calls) == failing_call:
            return cp_model.UNKNOWN, None
        return original(*args)

    monkeypatch.setattr(engine, "_solve_stage", limited)
    result = solve(snap)
    assert result.status == "feasible" and result.validation.valid
    assert len(calls) == failing_call
    top, cost, reached = exhaustive(snap)
    assert result.max_ovr == top
    assert result.validation.total_ovr >= top - 3
    if proven_stages == 2:
        assert result.validation.total_price == cost


def test_snapshot_matches_the_default_except_for_the_objective_metadata():
    data = data_set()
    plain = snapshot(data).to_dict()
    marked = value_snapshot(data).to_dict()
    assert marked["metadata"].pop("objective") == ovr_value_spec()
    for content in (plain, marked):
        content.pop("snapshot_id")
    assert plain == marked


def test_a_changed_objective_spec_is_rejected():
    snap = value_snapshot(data_set())

    def widen(content):
        content["metadata"]["objective"]["ovr_concession"] = 30

    with pytest.raises(SnapshotError, match="objective_mismatch"):
        prepare_snapshot(forge(snap, widen), when=OBSERVED)


def test_existing_engine_versions_are_distinct_from_the_value_engine():
    versions = {
        spec()["engine_version"]
        for spec in (
            engine.engine_spec,
            engine.gk_priority_engine_spec,
            engine.stat_score_engine_spec,
            engine.ovr_value_engine_spec,
        )
    }
    assert len(versions) == 4
