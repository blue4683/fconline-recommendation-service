"""가상 선수로 필드 우선·GK 양보 폭·사용액 순서와 미완료 단계의 상태를 검증한다."""

from unittest.mock import patch

import pytest
from ortools.sat.python import cp_model
from test_gk_priority_objective import stats
from test_squad_engine import SLOTS, forge, solve
from test_stat_score_objective import add, base, scored

from FRS.core.squad_recommend import solver
from FRS.core.squad_recommend.stat_score import (
    GK_CONCESSION_UNITS,
    stat_score_spec,
)

STAGE = "FRS.core.squad_recommend.solver._solve_stage"


def card_id(slot):
    """data_set은 슬롯 순서대로 자리마다 한 명씩 만든다."""
    return 123_000_000 + SLOTS.index(slot) + 1


def extra(data, position, person, values, *, salary=5, price=10):
    return add(
        data,
        position,
        person,
        stats=values,
        salary=salary,
        price=price,
        left_foot=1,
        right_foot=5,
    )


def picked(result):
    return {player.slot: player.spid for player in result.validation.players}


def trade(field_values):
    """급여 15를 GK(+30점)와 필드 1명 중 한쪽에만 쓸 수 있는 가상 구성."""
    data = base()
    keeper = extra(data, "GK", 40, stats(130), salary=20)
    striker = extra(data, "ST", 41, field_values, salary=20)
    return solve(scored(data, salary_cap=70)), keeper, striker


@pytest.mark.parametrize("speed,keeper_wins", [(110, True), (111, False)])
def test_field_is_conceded_only_up_to_the_limit(speed, keeper_wins):
    # 모든 능력치 110이면 필드 +10.00점, 속력 111이면 +10.18점이다.
    result, keeper, striker = trade({**stats(110), "speed": speed})
    assert result.status == "optimal"
    assert (keeper in picked(result).values()) is keeper_wins
    assert (striker in picked(result).values()) is not keeper_wins


def test_goalkeeper_gets_leftover_salary_without_costing_the_field():
    data = base()
    keeper = extra(data, "GK", 40, stats(130), salary=10)
    result = solve(scored(data, salary_cap=60))
    assert picked(result)["GK"] == keeper


def test_same_scores_spend_more():
    data = base()
    expensive = extra(data, "ST", 40, stats(100), price=20)
    result = solve(scored(data))
    assert result.price_optimization_status == "optimal"
    assert expensive in picked(result).values()
    assert result.validation.total_price == 120


def test_concession_is_part_of_the_scoring_specification():
    spec = stat_score_spec()
    assert spec["version"] == 3
    assert spec["gk_concession_units"] == GK_CONCESSION_UNITS == 1000
    assert solver.stat_score_engine_spec()["gk_concession_units"] == GK_CONCESSION_UNITS

    def old(content):
        content["metadata"]["objective"]["gk_concession_units"] = 0

    result = solve(forge(scored(base()), old))
    assert result.reasons == ("objective_mismatch",)


@pytest.mark.parametrize("unfinished", [1, 2])
def test_unproven_stage_is_not_reported_as_optimal(unfinished):
    real, calls = solver._solve_stage, []

    def limited(*args):
        raw, values = real(*args)
        calls.append(raw)
        return (cp_model.FEASIBLE if len(calls) == unfinished else raw), values

    with patch(STAGE, limited):
        result = solve(scored(base()))
    assert result.status == "feasible"
    assert result.price_optimization_status == "not_run"
    assert len(calls) == unfinished


def test_timeout_in_the_goalkeeper_stage_keeps_the_field_solution():
    real, calls = solver._solve_stage, []

    def limited(*args):
        calls.append(1)
        return real(*args) if len(calls) == 1 else (cp_model.UNKNOWN, None)

    with patch(STAGE, limited):
        result = solve(scored(base()))
    assert result.status == "feasible"
    assert result.validation.valid
    assert card_id("GK") == picked(result)["GK"]
