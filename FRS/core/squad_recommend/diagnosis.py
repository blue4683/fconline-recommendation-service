"""해 없음 진단. 예산 상한만 풀고 사유와 최소 필요 예산을 확인한다.

계약: docs/budget-options-contract.md §2 A. 다른 조건(방식, 고정·제외·보유, 선수 조건,
급여, 강화)은 풀지 않는다. 증명하지 못하면 진단 전체를 생략하고 원래 답을 그대로 둔다.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from time import monotonic
from typing import Literal

from ortools.sat.python import cp_model

from FRS.core.squad_recommend.objective import OvrValueObjective
from FRS.core.squad_recommend.snapshot import (
    SnapshotQuery,
    build_snapshot,
    spend_cap,
)
from FRS.core.squad_recommend.solver import (
    SolverConfig,
    _base_model,
    _costs,
    _coverage,
    _finish,
    _initial,
    _minimize_price,
    _solve_stage,
    _without_dominated,
)
from FRS.core.squad_recommend.validator import SquadPick

# SnapshotQuery.price_cap이 받는 가장 큰 값. 예산 때문에 빠졌던 카드가 돌아온다.
PRICE_CAP_MAX = 10**34 - 1
DIAGNOSIS_SECONDS = 20.0


@dataclass(frozen=True)
class Diagnosis:
    reason: Literal["position", "combination", "budget"]
    # 진단에 쓴 관측의 가장 이른 기한. 지나면 진단을 싣지 않는다.
    valid_until: datetime | None
    min_price: int | None = None
    slots: tuple[str, ...] = ()

    def payload(self):
        if self.reason == "budget":
            return dict(reason=self.reason, min_price=str(self.min_price))
        if self.reason == "position":
            return dict(reason=self.reason, slots=list(self.slots))
        return dict(reason=self.reason)


def diagnose(query: SnapshotQuery, *, objective, clock, **material):
    """infeasible로 끝난 요청의 사유를 돌려주고, 증명하지 못하면 None이다.

    계산 실패는 삼키고 None을 돌려준다. 호출자의 시계가 낸 예외(요청 중단)는
    그대로 올린다.
    """
    interrupted = []

    def watched():
        try:
            return clock()
        except BaseException as error:
            interrupted.append(error)
            raise

    try:
        return _diagnose(query, objective=objective, clock=watched, material=material)
    except Exception:
        if interrupted:
            raise
        return None


def _diagnose(query, *, objective, clock, material):
    # 확장 요청도 예산 자체를 풀고 확인한다.
    relaxed = query.model_copy(
        update={"price_cap": PRICE_CAP_MAX, "budget_stretch": None}
    )
    snapshot = build_snapshot(relaxed, objective=objective, **material)
    prepared, invalid = _initial(snapshot, "cp_sat", clock())
    if invalid is not None:
        return None
    empty = tuple(slot for slot, count in _coverage(prepared) if count == 0)
    if empty:
        # 점수 방식에서 능력치가 없어 빈 자리면 "카드가 없다"고 말하지 않는다.
        scored = objective is not None and not isinstance(objective, OvrValueObjective)
        if scored and any(
            row["slot"] in empty and row["reason"] == "missing_feature"
            for row in snapshot.to_dict()["exclusions"]
        ):
            return None
        return Diagnosis("position", prepared.valid_until, slots=empty)

    config = SolverConfig(max_time_seconds=DIAGNOSIS_SECONDS)
    deadline = monotonic() + DIAGNOSIS_SECONDS
    # 지배 후보로 바꾸면 가격과 급여가 늘지 않고 인물 중복 금지가 유지된다. 따라서
    # 해가 있는지와 최소 비용은 후보 축소 전후가 같다(작은 문제의 전수 탐색과 대조).
    searched = _without_dominated(prepared)
    model, variables, _ = _base_model(searched)
    raw, chosen = _solve_stage(model, variables, None, config, deadline)
    if chosen is None:
        if raw == cp_model.INFEASIBLE:
            return Diagnosis("combination", prepared.valid_until)
        return None

    # 첫 해보다 비싼 카드는 더 싼 해에 들 수 없다. 상한을 낮춰 금액 자리를 줄인다.
    prices = _costs(searched.query, searched.candidates)
    bound = sum(price * x for price, x in zip(prices, chosen, strict=True))
    keep = [index for index, price in enumerate(prices) if price <= bound]
    narrowed = replace(
        searched,
        query=searched.query.model_copy(update={"price_cap": bound}),
        candidates=tuple(searched.candidates[index] for index in keep),
    )
    model, variables, digits = _base_model(narrowed)
    chosen, proven = _minimize_price(
        model,
        variables,
        [prices[index] for index in keep],
        digits,
        bound,
        tuple(chosen[index] for index in keep),
        config,
        deadline,
    )
    if not proven:
        return None
    picks = tuple(
        SquadPick(spid=c.spid, slot=c.slot, reinforce_level=c.reinforce_level)
        for c, x in zip(narrowed.candidates, chosen, strict=True)
        if x
    )
    # 예산을 푼 스냅샷으로 독립 검증기를 통과하고 응답 직전 기한 안인지 확인한다.
    checked = _finish(
        snapshot,
        prepared,
        config=config,
        method="cp_sat",
        status="optimal",
        clock=clock,
        picks=picks,
    )
    if checked.status != "optimal":
        return None
    report = checked.validation
    paid = (
        report.total_price if report.purchase_price is None else report.purchase_price
    )
    if paid <= spend_cap(query):
        return None
    return Diagnosis("budget", prepared.valid_until, min_price=paid)
