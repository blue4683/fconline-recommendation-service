"""같은 OVR 합의 최저 비용을 전수 탐색과 대조한다. 자료는 모두 가상이다."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_schema import OBSERVED, VALID
from test_squad_adjustments import build, exhaustive, pool, random_adjustments
from test_squad_engine import clone_card, data_set, snapshot, solve
from test_team_color_objective import exhaustive as colored_exhaustive
from test_team_color_objective import problem

from FRS.core.squad_recommend import lowest_cost as module
from FRS.core.squad_recommend.adjustments import Adjustments
from FRS.core.squad_recommend.lowest_cost import lowest_cost, paid_price


def run(snap, result=None, clock=lambda: OBSERVED):
    return lowest_cost(snap, result or solve(snap), clock=clock)


CAPS = [(1000, 100), (140, 100), (1000, 57), (120, 55)]


@pytest.mark.parametrize("seed", range(32))
def test_lowest_cost_matches_exhaustive_search(seed):
    data, added = pool(seed)
    adjustments = random_adjustments(seed, added) if seed % 2 else None
    price_cap, salary_cap = CAPS[seed % len(CAPS)]
    applied = adjustments or Adjustments(exclude=[dict(scope="card", id=999999999999)])
    feasible = exhaustive(build(data, price_cap=10**9), applied, price_cap, salary_cap)
    if not feasible:
        return
    snap = build(data, adjustments, price_cap=price_cap, salary_cap=salary_cap)
    result = solve(snap)
    top = max(o for o, _ in feasible)
    cheapest = min(p for o, p in feasible if o == top)
    tie = run(snap, result)
    if cheapest == paid_price(result.validation):
        assert (tie.status, tie.validation) == ("same", None)
        return
    assert tie.status == "found"
    assert (tie.validation.total_ovr, paid_price(tie.validation)) == (top, cheapest)
    assert tie.validation.valid


@pytest.mark.parametrize("seed", range(32))
def test_team_color_lowest_cost_matches_exhaustive_search(seed):
    price_cap, salary_cap = [(400, 100), (220, 100), (400, 57), (200, 60)][seed % 4]
    snap = problem(seed, price_cap=price_cap, salary_cap=salary_cap)
    found = colored_exhaustive(snap)
    if not found:
        return
    result = solve(snap)
    top = max(total for total, _ in found)
    cheapest = min(price for total, price in found if total == top)
    tie = run(snap, result)
    if cheapest == result.validation.total_price:
        assert tie.status == "same"
        return
    assert tie.status == "found"
    assert (tie.validation.team_color_ovr, tie.validation.total_price) == (
        top,
        cheapest,
    )


@pytest.mark.parametrize("base", [10**20 + 7, 10**32 + 3])
def test_one_bp_below_the_base_cost_is_found_beyond_int64(base):
    data = data_set(cost=base)
    # 같은 OVR의 1 BP 싼 GK. 기본 스쿼드는 더 비싼 원본을 쓴다.
    clone_card(data, 123000001, 20, cost=base - 1, ovr={"GK": 100})
    snap = snapshot(data, price_cap=11 * base)
    result = solve(snap)
    assert result.validation.total_price == 11 * base
    tie = run(snap, result)
    assert (tie.status, tie.validation.total_price) == ("found", 11 * base - 1)


def two_keepers():
    data = data_set()
    clone_card(data, 123000001, 20, cost=9, ovr={"GK": 100})
    return snapshot(data)


@pytest.mark.parametrize(
    "name, patched",
    [
        ("_minimize_price", dict(return_value=((), False))),
        ("_base_model", dict(side_effect=MemoryError)),
    ],
)
def test_unproven_or_failed_search_is_unchecked(name, patched):
    snap = two_keepers()
    result = solve(snap)
    assert run(snap, result).status == "found"
    with patch.object(module, name, **patched):
        assert run(snap, result).status == "unchecked"


def test_expired_data_is_unchecked_and_request_abort_still_aborts():
    snap = two_keepers()
    result = solve(snap)
    later = VALID + timedelta(days=400)
    assert run(snap, result, clock=lambda: later).status == "unchecked"

    class Stopped(RuntimeError):
        pass

    def stopped():
        raise Stopped

    with pytest.raises(Stopped):
        run(snap, result, clock=stopped)
