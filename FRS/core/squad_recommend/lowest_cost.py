"""OVR 방식에서 기본 스쿼드와 같은 OVR 합을 가장 싸게 만드는 11명을 찾는다.

계약: docs/budget-options-contract.md §2 B. 기본 스쿼드(OVR 합 최대, 그 안에서
사용액 최대)는 바꾸지 않는다. 같은 스냅샷을 한 번 더 풀고, 최저 비용을 증명하지
못하면 unchecked다. 팀컬러 기준 결과는 적용 OVR 합을 지킨다.
"""

from dataclasses import dataclass, replace
from time import monotonic
from typing import Literal

from FRS.core.squad_recommend.solver import (
    SolverConfig,
    _base_model,
    _costs,
    _finish,
    _initial,
    _minimize_price,
    _solve_stage,
    _TeamColorModels,
    _without_dominated,
)
from FRS.core.squad_recommend.validator import SquadPick, ValidationReport

LOWEST_COST_SECONDS = 20.0


@dataclass(frozen=True)
class Tie:
    status: Literal["found", "same", "unchecked"]
    # found일 때만 있는 독립 검증 결과.
    validation: ValidationReport | None = None


def paid_price(report):
    """보유 카드가 있으면 구매 비용, 없으면 참고가격 합이다."""
    return (
        report.total_price if report.purchase_price is None else report.purchase_price
    )


def lowest_cost(snapshot, engine, *, clock) -> Tie:
    """engine은 같은 스냅샷에서 optimal로 끝난 OVR 결과다.

    계산 실패는 unchecked이고, 호출자의 시계가 낸 예외(요청 중단)는 그대로 올린다.
    """
    interrupted = []

    def watched():
        try:
            return clock()
        except BaseException as error:
            interrupted.append(error)
            raise

    try:
        return _lowest_cost(snapshot, engine.validation, watched)
    except Exception:
        if interrupted:
            raise
        return Tie("unchecked")


def _lowest_cost(snapshot, base, clock):
    prepared, invalid = _initial(snapshot, "cp_sat", clock())
    if invalid is not None:
        return Tie("unchecked")
    paid = paid_price(base)
    config = SolverConfig(max_time_seconds=LOWEST_COST_SECONDS)
    deadline = monotonic() + LOWEST_COST_SECONDS
    # 높은 OVR 후보로 바꾸면 가격이 늘지 않고, OVR 합은 이미 최대라 늘 수 없다.
    # 따라서 지배 후보 축소 뒤에도 최대 OVR 합의 최저 비용이 남는다.
    searched = _without_dominated(prepared, graded=prepared.team_color)
    # 기본 스쿼드 비용보다 비싼 카드는 더 싼 조합에 들 수 없다.
    prices = _costs(prepared.query, searched.candidates)
    keep = [index for index, price in enumerate(prices) if price <= paid]
    searched = replace(
        searched,
        query=searched.query.model_copy(update={"price_cap": paid}),
        candidates=tuple(searched.candidates[index] for index in keep),
    )
    keys = {(p.slot, p.spid, p.reinforce_level) for p in base.players}
    start = tuple(
        int((c.slot, c.spid, c.reinforce_level) in keys) for c in searched.candidates
    )
    solve = _team_color_minimum if prepared.team_color else _ovr_minimum
    chosen, cost, proven = solve(searched, base, start, paid, config, deadline)
    if not proven:
        return Tie("unchecked")
    if cost >= paid:
        return Tie("same")
    picks = tuple(
        SquadPick(spid=c.spid, slot=c.slot, reinforce_level=c.reinforce_level)
        for c, x in zip(searched.candidates, chosen, strict=True)
        if x
    )
    checked = _finish(
        snapshot,
        prepared,
        config=config,
        method="cp_sat",
        status="optimal",
        clock=clock,
        picks=picks,
    )
    report = checked.validation
    if (
        checked.status != "optimal"
        or _reference_ovr(report, prepared) < _reference_ovr(base, prepared)
        or paid_price(report) != cost
    ):
        return Tie("unchecked")
    return Tie("found", report)


def _reference_ovr(report, prepared):
    return report.team_color_ovr if prepared.team_color else report.total_ovr


def _ovr_minimum(searched, base, start, paid, config, deadline):
    """(해, 비용, 증명 여부). 증명하지 못하면 해를 쓰지 않는다."""
    prices = _costs(searched.query, searched.candidates)
    model, variables, digits = _base_model(searched)
    model.add(
        sum(c.raw_ovr * x for c, x in zip(searched.candidates, variables, strict=True))
        >= base.total_ovr
    )
    if sum(start) != 11:
        # 기본 11명 일부가 후보 축소에서 빠졌으면 시작 해를 다시 찾는다.
        _, start = _solve_stage(model, variables, None, config, deadline)
        if start is None:
            return None, paid, False
    chosen, proven = _minimize_price(
        model, variables, prices, digits, paid, start, config, deadline
    )
    cost = sum(price * x for price, x in zip(prices, chosen, strict=True))
    return chosen, cost, proven


def _team_color_minimum(searched, base, start, paid, config, deadline):
    models = _TeamColorModels(searched, config, deadline)
    # 소속 보너스는 11명 모두 같아 탐색 하한에서는 뺀다.
    floor = base.team_color_ovr - models.constant
    ceilings = [models.reachable(models.weights_of(bonus)) for _, bonus in models.cases]
    return models.cheapest(floor, ceilings, start, paid)
