"""기본 OVR 탐색의 솔버 내부 후보 축소를 전수 탐색과 대조한다. 자료는 모두 가상이다."""

import itertools
import random

import pytest
from test_schema import OBSERVED
from test_squad_engine import SLOTS, clone_card, data_set, snapshot, solve

from FRS.core.squad_recommend import solver as engine
from FRS.core.squad_recommend.validator import prepare_snapshot

# data_set의 4-2-2-2 자리 순서에서 GK·RB·LB의 원본 spid. 나머지 자리는 후보가 하나다.
VARIED = {"GK": 123000001, "RB": 123000004, "LB": 123000005}


def problem(seed, *, price_cap, salary_cap):
    """세 자리에 후보를 많이 두고 인물 일부를 자리 사이에 겹친다."""
    random_ = random.Random(seed)
    data = data_set()
    season = 200
    for slot, original in VARIED.items():
        for index in range(39):
            season += 1
            # 절반은 약하고 비싸며 급여도 높아 서로 다른 11명에게 지배되기 쉽다.
            strong = index < 20
            clone_card(
                data,
                original,
                random_.randint(20, 60),
                cost=random_.randint(5, 25) if strong else random_.randint(22, 40),
                ovr={slot: random_.randint(105, 130) if strong else 90 + index % 12},
                season=season,
            )
            data["salaries"][-1] = data["salaries"][-1].model_copy(
                update=dict(salary=random_.randint(3, 5) if strong else 6)
            )
    return snapshot(data, price_cap=price_cap, salary_cap=salary_cap)


def exhaustive(snap):
    """축소 없이 모든 조합의 (최대 OVR 합, 그 합의 최대 사용액). 해가 없으면 None."""
    content = snap.to_dict()
    query = content["query"]
    pools = [[r for r in content["candidates"] if r["slot"] == s] for s in SLOTS]
    rows = [
        [
            (
                r["spid"],
                r["observations"]["player_card"]["person_id"],
                r["observations"]["card_price"]["price"],
                r["observations"]["card_salary"]["salary"],
                r["raw_ovr"],
            )
            for r in pool
        ]
        for pool in pools
    ]
    best = None
    for picked in itertools.product(*rows):
        spids, people, prices, salaries, ovrs = zip(*picked)
        if len(set(spids)) != 11 or len(set(people)) != 11:
            continue
        price, salary = sum(prices), sum(salaries)
        if price > query["price_cap"] or salary > query["salary_cap"]:
            continue
        value = sum(ovrs), price
        best = value if best is None or value > best else best
    return best


@pytest.mark.parametrize(
    "seed, price_cap, salary_cap",
    [
        (1, 160, 60),
        (2, 130, 100),
        pytest.param(3, 1000, 55, marks=pytest.mark.full),
        pytest.param(4, 125, 52, marks=pytest.mark.full),
        pytest.param(5, 110, 100, marks=pytest.mark.full),
        pytest.param(6, 90, 100, marks=pytest.mark.full),
        pytest.param(7, 1000, 100, marks=pytest.mark.full),
        pytest.param(8, 1000, 40, marks=pytest.mark.full),
    ],
)
def test_pruned_solver_matches_exhaustive_search_when_many_candidates_drop(
    seed, price_cap, salary_cap
):
    snap = problem(seed, price_cap=price_cap, salary_cap=salary_cap)
    prepared = prepare_snapshot(snap, when=OBSERVED)
    searched = engine._without_dominated(prepared)
    assert len(prepared.candidates) >= 120
    assert len(searched.candidates) <= len(prepared.candidates) * 0.6
    result = solve(snap)
    expected = exhaustive(snap)
    # coverage와 독립 검증은 축소 전 스냅샷 기준이다.
    assert sum(count for _, count in result.coverage) == len(prepared.candidates)
    if expected is None:
        assert result.status == "infeasible"
        return
    assert result.status == "optimal"
    assert result.price_optimization_status == "optimal"
    assert (result.validation.total_ovr, result.validation.total_price) == expected


def test_explicit_objective_engine_specs_do_not_carry_the_ovr_pruning_rule():
    assert "ovr_candidate_pruning" in engine.engine_spec()
    assert "ovr_candidate_pruning" not in engine.gk_priority_engine_spec()
    assert "ovr_candidate_pruning" not in engine.stat_score_engine_spec()
