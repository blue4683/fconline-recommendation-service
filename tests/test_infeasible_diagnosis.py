"""해 없음 진단을 전수 탐색·경계 예산·만료·계산 실패와 대조한다. 자료는 모두 가상이다."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from test_candidate_search import BATCHES, CLUBS
from test_schema import OBSERVED, VALID
from test_squad_adjustments import build, exhaustive, pool, random_adjustments
from test_squad_engine import data_set, solve

from FRS.core.squad_recommend import diagnosis as module
from FRS.core.squad_recommend.adjustments import Adjustments
from FRS.core.squad_recommend.diagnosis import Diagnosis, diagnose
from FRS.core.squad_recommend.objective import OvrValueObjective
from FRS.core.squad_recommend.snapshot import SnapshotQuery


def query(price_cap, salary_cap=100, adjustments=None):
    return SnapshotQuery(
        formation="4-2-2-2",
        team_color=CLUBS[0],
        salary_cap=salary_cap,
        price_cap=price_cap,
        allowed_reinforcements=(5,),
        batches=BATCHES,
        t0=OBSERVED,
        adjustments=adjustments,
    )


def run(data, price_cap, *, clock=lambda: OBSERVED, objective=None, **changes):
    return diagnose(
        query(price_cap, **changes),
        objective=objective,
        clock=clock,
        **data,
        supported_clubs=CLUBS,
    )


# 급여 55 이하는 11명이 모두 5여야 해서 조합 사유가 자주 나온다.
SALARIES = (100, 57, 55, 50)


@pytest.mark.parametrize("seed", range(32))
def test_minimum_budget_matches_exhaustive_search(seed):
    data, added = pool(seed)
    adjustments = random_adjustments(seed, added) if seed % 3 else None
    salary_cap = SALARIES[seed % len(SALARIES)]
    applied = adjustments or Adjustments(exclude=[dict(scope="card", id=999999999999)])
    feasible = exhaustive(build(data, price_cap=10**9), applied, 10**9, salary_cap)
    changes = dict(salary_cap=salary_cap, adjustments=adjustments)
    if not feasible:
        found = run(data, 10, **changes)
        assert (found.reason, found.min_price, found.slots) == ("combination", None, ())
        return
    cheapest = min(paid for _, paid in feasible)
    if cheapest == 0:
        return
    found = run(data, cheapest - 1, **changes)
    assert (found.reason, found.min_price) == ("budget", cheapest)
    assert found.payload() == dict(reason="budget", min_price=str(cheapest))
    # 1 BP 아래는 해가 없고 그 금액에서는 해가 있다.
    for price_cap, status in ((cheapest - 1, "infeasible"), (cheapest, "optimal")):
        snap = build(data, adjustments, price_cap=price_cap, salary_cap=salary_cap)
        assert solve(snap).status == status
    assert run(data, cheapest - 1, objective=OvrValueObjective(), **changes) == found


def test_slot_without_any_card_is_a_position_reason():
    data = data_set()
    data["team_colors"] = data["team_colors"][1:]
    found = run(data, 10)
    assert (found.reason, found.slots) == ("position", ("GK",))
    assert found.payload() == dict(reason="position", slots=["GK"])


def test_salary_that_no_squad_meets_is_a_combination_reason():
    found = run(data_set(), 10, salary_cap=54)
    assert found.payload() == dict(reason="combination")


@pytest.mark.parametrize("cost", [10**20 + 7, 10**32 + 3])
def test_minimum_budget_beyond_int64_keeps_every_bp(cost):
    found = run(data_set(cost=cost), 11 * cost - 1)
    assert found.payload() == dict(reason="budget", min_price=str(11 * cost))


def test_expired_observation_gives_no_amount():
    later = VALID + timedelta(days=400)
    assert run(data_set(), 10, clock=lambda: later) is None


def test_diagnosis_keeps_the_earliest_deadline_of_the_released_candidates():
    found = run(data_set(), 10)
    assert found.valid_until is not None and OBSERVED < found.valid_until


@pytest.mark.parametrize(
    "name, value",
    [
        ("_minimize_price", lambda *a: (None, False)),
        ("_solve_stage", lambda *a, **k: (None, None)),
    ],
)
def test_unproven_search_omits_the_diagnosis(name, value):
    with patch.object(module, name, value):
        assert run(data_set(), 10) is None


def test_calculation_failure_is_swallowed_but_request_abort_is_not():
    with patch.object(module, "build_snapshot", side_effect=MemoryError):
        assert run(data_set(), 10) is None

    class Stopped(RuntimeError):
        pass

    def stopped():
        raise Stopped

    with pytest.raises(Stopped):
        run(data_set(), 10, clock=stopped)


def test_payload_of_each_reason():
    assert Diagnosis("combination", None).payload() == dict(reason="combination")
