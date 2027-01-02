"""같은 스냅샷으로 CP-SAT와 탐욕 비교를 실행하고 독립 검증 후에만 해를 반환한다."""

import hashlib
import json
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timezone
from itertools import zip_longest
from time import monotonic
from typing import Annotated, Callable, Literal

import ortools
from ortools.sat.python import cp_model
from pydantic import BaseModel, ConfigDict, Field, model_serializer

from FRS.core.squad_recommend.adjustments import cost_of
from FRS.core.squad_recommend.objective import (
    DEFAULT_SECONDS,
    GK_EXCHANGE,
    GK_PRIORITY,
    GK_SLOT,
    GK_TOLERANCE,
    OUTFIELD_TOLERANCE,
    OVR_CONCESSION,
    OVR_VALUE,
    PROBING_LEVEL,
    STAGES,
)
from FRS.core.squad_recommend.player_conditions import (
    ATTACK_CONCESSION_UNITS,
    GROUP_SLOTS,
)
from FRS.core.squad_recommend.snapshot import (
    BUDGET_STRETCH,
    RequestSnapshot,
    spend_cap,
)
from FRS.core.squad_recommend.stat_score import (
    DOMINATING_PEOPLE,
    GK_CONCESSION_UNITS,
    STAT_SCORE,
    Contender,
    DetailNeeded,
    detail_pending,
    undominated,
)
from FRS.core.squad_recommend.validator import (
    SnapshotError,
    SnapshotExpired,
    SquadPick,
    SquadSelection,
    ValidationReport,
    prepare_snapshot,
    validate_squad,
)
from FRS.core.team_color import (
    active_enhancements,
    card_enhancement,
    club_color,
    enhancement_cases,
    rules_version,
)
from FRS.schema.scope import FORMATION_SLOTS

# 상세를 받을 때 자리마다 함께 요청하는 다음 후보 수
DETAIL_ALTERNATIVES = 2


class SolverConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    max_time_seconds: Annotated[
        float, Field(strict=True, gt=0, allow_inf_nan=False)
    ] = 90.0
    workers: Annotated[int, Field(strict=True, ge=1, le=1)] = 1
    seed: Annotated[int, Field(strict=True, ge=0, le=2**31 - 1)] = 123


def engine_spec():
    spec = dict(
        version=1,
        slots="exactly_one_per_formation_slot",
        uniqueness="at_most_one_spid_and_person_id",
        club="all_11_positive_membership_without_bonus",
        objective="sum_absolute_position_ovr",
        secondary_objective="maximum_total_price_at_proven_optimal_ovr",
        secondary_precision="exact_safe_integer_objective_or_price_slack_digits",
        search_time_budget="shared_across_primary_and_secondary_solves",
        optimal_status="primary_ovr_proven_price_status_separate",
        budget="exact_base_1000000_digits_with_nonnegative_slack",
        return_solution="independent_validator_and_response_expiry_pass",
        greedy_order="formation_order_then_cost_or_negative_ovr_then_spid_then_grade",
        greedy_backtracking=False,
        greedy_failure="not_infeasibility_proof",
        ovr_candidate_pruning=dict(
            scope="solver_model_only_same_slot",
            dominates="strictly_higher_ovr_and_no_greater_price_and_salary",
            remove_when="dominated_by_same_person_or_distinct_people",
            distinct_people=DOMINATING_PEOPLE,
        ),
    )
    encoded = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    return {**spec, "engine_version": hashlib.sha256(encoded).hexdigest()}


def _objective_base_spec():
    """명시 목적 엔진이 공유하는 항목. 기본 OVR 전용 항목은 넣지 않는다."""
    omitted = ("engine_version", "ovr_candidate_pruning")
    return {k: v for k, v in engine_spec().items() if k not in omitted}


def gk_priority_engine_spec():
    """명시 다요소 목적의 엔진 사양. 기존 OVR 사양과 해시를 공유하지 않는다."""
    base = _objective_base_spec()
    spec = dict(
        base,
        objective=GK_PRIORITY,
        secondary_objective="lexicographic_stages",
        stages=list(STAGES),
        gk_stage="max_16_gk_plus_outfield_within_outfield_exchange",
        gk_exchange=GK_EXCHANGE,
        outfield_tolerance=OUTFIELD_TOLERANCE,
        gk_tolerance=GK_TOLERANCE,
        default_time_seconds=DEFAULT_SECONDS,
        cp_model_probing_level=PROBING_LEVEL,
        search_time_budget="shared_across_all_stages",
        optimal_status="outfield_gk_and_multi_factor_stages_proven_price_separate",
        unfinished_stage="keep_best_valid_solution_later_stages_not_run",
        bound="not_reported",
        greedy_order="unchanged_ovr_or_cost_baseline",
    )
    encoded = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    return {**spec, "engine_version": hashlib.sha256(encoded).hexdigest()}


def stat_score_engine_spec():
    """명시 능력치 점수 목적의 엔진 사양."""
    base = _objective_base_spec()
    spec = dict(
        base,
        objective=STAT_SCORE,
        secondary_objective="outfield_first_then_goalkeeper_then_total_price",
        gk_stage="max_gk_score_plus_outfield_within_outfield_concession",
        gk_concession_units=GK_CONCESSION_UNITS,
        default_time_seconds=DEFAULT_SECONDS,
        cp_model_probing_level=PROBING_LEVEL,
        search_time_budget="shared_across_all_stages",
        optimal_status="outfield_and_gk_stages_proven_price_status_separate",
        unfinished_stage="keep_best_valid_solution_later_stages_not_run",
        bound="not_reported",
        greedy_order="unchanged_ovr_or_cost_baseline",
    )
    encoded = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    return {**spec, "engine_version": hashlib.sha256(encoded).hexdigest()}


def stat_score_focus_engine_spec():
    """공격 점수 우선을 켠 능력치 점수 탐색의 별도 사양."""
    base = stat_score_engine_spec()
    spec = dict(
        {k: v for k, v in base.items() if k != "engine_version"},
        secondary_objective="outfield_concession_attack_then_goalkeeper_then_price",
        attack_concession_units=ATTACK_CONCESSION_UNITS,
        attack_stage="max_attack_score_then_outfield_within_outfield_concession",
        gk_stage="max_gk_score_within_gk_concession_keeping_attack",
        optimal_status="outfield_attack_and_gk_stages_proven_price_status_separate",
    )
    encoded = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    return {**spec, "engine_version": hashlib.sha256(encoded).hexdigest()}


def ovr_value_engine_spec():
    """명시 가성비 목적의 엔진 사양. 후보 축소는 기본 OVR과 같다."""
    base = _objective_base_spec()
    spec = dict(
        base,
        objective=OVR_VALUE,
        secondary_objective="minimum_total_price_within_ovr_concession_then_ovr",
        ovr_concession=OVR_CONCESSION,
        ovr_candidate_pruning=engine_spec()["ovr_candidate_pruning"],
        default_time_seconds=DEFAULT_SECONDS,
        cp_model_probing_level=PROBING_LEVEL,
        search_time_budget="shared_across_all_stages",
        optimal_status="ovr_price_and_ovr_tiebreak_stages_all_proven",
        unfinished_stage="keep_best_valid_solution_later_stages_not_run",
        bound="not_reported",
        greedy_order="unchanged_ovr_or_cost_baseline",
    )
    encoded = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    return {**spec, "engine_version": hashlib.sha256(encoded).hexdigest()}


def team_color_engine_spec(value):
    """팀컬러를 적용한 OVR로 고르는 탐색의 별도 사양. value면 가성비다."""
    return _with_team_color(ovr_value_engine_spec() if value else engine_spec())


def budget_stretch_engine_spec(team_color=False):
    """예산 확장의 별도 사양. OVR 합 최대 뒤 비용을 최소로 한다."""
    spec = dict(
        _objective_base_spec(),
        secondary_objective="minimum_total_price_at_maximum_ovr",
        budget_stretch_percent=BUDGET_STRETCH,
        ovr_candidate_pruning=engine_spec()["ovr_candidate_pruning"],
        default_time_seconds=DEFAULT_SECONDS,
        cp_model_probing_level=PROBING_LEVEL,
        search_time_budget="shared_across_all_stages",
        optimal_status="ovr_and_price_stages_all_proven",
        unfinished_stage="keep_best_valid_solution_later_stages_not_run",
        bound="not_reported",
        greedy_order="unchanged_ovr_or_cost_baseline",
    )
    encoded = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    spec = {**spec, "engine_version": hashlib.sha256(encoded).hexdigest()}
    return _with_team_color(spec) if team_color else spec


def _with_team_color(base):
    spec = dict(
        {k: v for k, v in base.items() if k != "engine_version"},
        team_color_rules=rules_version(),
        ovr_basis="position_ovr_plus_team_color_all_stats",
        cases="one_model_per_enhancement_case_all_proven",
        ovr_candidate_pruning=dict(
            base["ovr_candidate_pruning"],
            reinforce_level="dominator_same_or_higher",
        ),
    )
    encoded = json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    return {**spec, "engine_version": hashlib.sha256(encoded).hexdigest()}


class ObjectiveStage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: Literal["outfield_ovr", "gk_ovr", "multi_factor"]
    status: Literal["optimal", "incomplete", "not_run"]
    value: int | None = None


class EngineResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    method: Literal["cp_sat", "cheapest", "performance"]
    status: Literal[
        "optimal",
        "feasible",
        "infeasible",
        "unknown",
        "internal_error",
        "data_expired",
        "greedy_failed",
    ]
    snapshot_id: str
    engine_version: str = Field(default_factory=lambda: engine_spec()["engine_version"])
    ortools_version: str = ortools.__version__
    config: SolverConfig | None = None
    solver_status: str | None = None
    price_optimization_status: Literal["not_run", "optimal", "incomplete"] | None = None
    validation: ValidationReport | None = None
    coverage: tuple[tuple[str, int], ...] = ()
    reasons: tuple[str, ...] = ()
    best_bound: float | None = None
    absolute_gap: float | None = None
    objective: Literal["ovr", "gk_priority_multi_factor", "stat_score", "ovr_value"] = (
        "ovr"
    )
    objective_stages: tuple[ObjectiveStage, ...] = ()
    # 가성비에서만 싣는 1단계 OVR 합. 양보 폭의 기준이다.
    max_ovr: int | None = None

    @model_serializer(mode="wrap")
    def _omit_default_objective(self, handler):
        # OVR 목적 결과의 직렬화를 다요소 도입 전과 같게 유지한다.
        data = handler(self)
        if self.objective == "ovr" and not self.objective_stages:
            data.pop("objective", None)
            data.pop("objective_stages", None)
        if self.max_ovr is None:
            data.pop("max_ovr", None)
        return data


def _utc_now():
    return datetime.now(timezone.utc)


def _label(objective, focus=False, team_color=False, stretch=False):
    """목적 객체 또는 스냅샷 메타데이터의 목적 사양을 받는다."""
    if objective is None:
        if stretch:
            spec = budget_stretch_engine_spec(team_color)
            return dict(engine_version=spec["engine_version"])
        if team_color:
            spec = team_color_engine_spec(False)
            return dict(engine_version=spec["engine_version"])
        return {}
    name = (
        objective.get("objective")
        if isinstance(objective, dict)
        else getattr(objective, "name", GK_PRIORITY)
    )
    if name == STAT_SCORE:
        spec = stat_score_focus_engine_spec if focus else stat_score_engine_spec
        return dict(objective=STAT_SCORE, engine_version=spec()["engine_version"])
    if name == OVR_VALUE:
        spec = team_color_engine_spec(True) if team_color else ovr_value_engine_spec()
        return dict(objective=OVR_VALUE, engine_version=spec["engine_version"])
    return dict(
        objective=GK_PRIORITY,
        engine_version=gk_priority_engine_spec()["engine_version"],
    )


def _focus(query):
    return query.player.focus if query.player else None


def _initial(snapshot, method, when):
    try:
        prepared = prepare_snapshot(snapshot, when=when)
    except SnapshotExpired:
        # 만료 판정은 메타데이터 검증을 마친 뒤이므로 목적 표시를 그대로 읽는다.
        content = snapshot.to_dict()
        objective = content["metadata"].get("objective")
        focus = bool((content["query"].get("player") or {}).get("focus"))
        return None, EngineResult(
            method=method,
            status="data_expired",
            snapshot_id=snapshot.snapshot_id,
            **_label(
                objective,
                focus,
                "team_color_basis" in content["metadata"],
                content["query"].get("budget_stretch") is not None,
            ),
        )
    except SnapshotError as error:
        return None, EngineResult(
            method=method,
            status="internal_error",
            snapshot_id=getattr(snapshot, "snapshot_id", ""),
            reasons=(str(error),),
        )
    return prepared, None


def _coverage(prepared):
    return tuple(
        (slot, sum(c.slot == slot for c in prepared.candidates))
        for slot in FORMATION_SLOTS[prepared.query.formation]
    )


def _finish(
    snapshot,
    prepared,
    *,
    method,
    status,
    clock,
    picks=(),
    solver_status=None,
    reasons=(),
    bound=None,
    config=None,
    price_optimization_status=None,
    stages=(),
    max_ovr=None,
):
    report = None
    if status in ("optimal", "feasible"):
        selection = SquadSelection(snapshot_id=prepared.snapshot_id, picks=tuple(picks))
        report = validate_squad(snapshot, selection, when=prepared.query.t0)
        if not report.valid:
            status = (
                "data_expired" if "data_expired" in report.errors else "internal_error"
            )
            reasons = report.errors
            report = None
    # 비용이 큰 독립 검증을 마친 뒤 응답 직전의 시각으로 최저 기한을 확인한다.
    when = clock()
    if (
        not isinstance(when, datetime)
        or when.tzinfo is None
        or when.utcoffset() is None
    ):
        raise ValueError("응답 확인 시각에는 시간대가 필요합니다.")
    if when < prepared.query.t0:
        status, reasons, report = "internal_error", ("time_before_snapshot",), None
    elif prepared.valid_until is not None and when >= prepared.valid_until:
        status, reasons, report = "data_expired", ("data_expired",), None
    if report is None:
        bound = None
    return EngineResult(
        method=method,
        config=config,
        status=status,
        snapshot_id=prepared.snapshot_id,
        solver_status=solver_status,
        price_optimization_status=price_optimization_status if report else None,
        validation=report,
        coverage=_coverage(prepared),
        reasons=tuple(reasons),
        best_bound=bound / 2 if bound is not None else None,
        absolute_gap=max(0.0, (bound - report.total_ovr) / 2)
        if bound is not None
        else None,
        objective_stages=tuple(stages) if report else (),
        max_ovr=max_ovr if report else None,
        **_label(
            prepared.objective,
            _focus(prepared.query) is not None,
            prepared.team_color,
            prepared.query.budget_stretch is not None,
        ),
    )


def _add_exact_cap(model, variables, values, cap, name):
    """선택액+비음수 잔액=상한을 자리올림으로 표현해 금액을 반올림하지 않는다."""
    base = 1_000_000
    count = max(1, (len(str(cap)) + 5) // 6)
    carry = 0
    digits = []
    for digit in range(count):
        power = base**digit
        slack = model.new_int_var(0, base - 1, f"{name}_slack_{digit}")
        digits.append(slack)
        next_carry = (
            model.new_int_var(0, 11, f"{name}_carry_{digit}")
            if digit + 1 < count
            else 0
        )
        amount = sum(
            ((value // power) % base) * variable
            for value, variable in zip(values, variables, strict=True)
        )
        model.add(amount + slack + carry == (cap // power) % base + base * next_carry)
        carry = next_carry
    return tuple(digits)


def _costs(query, candidates):
    """계산에 쓰는 가격. 보유 카드는 0이다."""
    return [
        cost_of(query, c.spid, c.reinforce_level, c.observations.card_price.price)
        for c in candidates
    ]


def _maximize_price(
    model,
    variables,
    candidates,
    slack_digits,
    chosen,
    query,
    config,
    deadline,
    probing_level=None,
):
    """호출자가 앞 목적을 고정한 모델에서 사용액을 최대화한다.

    큰 BP는 잔액의 높은 자리부터 비교한다.
    """
    prices = _costs(query, candidates)
    price_cap = spend_cap(query)
    best = tuple(chosen)
    best_price = sum(price * x for price, x in zip(prices, best, strict=True))
    by_slot = defaultdict(list)
    for c, price in zip(candidates, prices, strict=True):
        by_slot[c.slot].append(price)
    # 자리별 최대액은 중복/급여를 무시한 상한이다. 이미 도달했다면 추가 탐색 불필요.
    ceiling = min(price_cap, sum(max(values) for values in by_slot.values()))
    if sum(prices) <= 2**53 - 1:
        # 목적값/경계의 double 운반도 정수 정밀도를 잃지 않는 작은 금액만 사용한다.
        objectives = [
            (sum(p * x for p, x in zip(prices, variables, strict=True)), None)
        ]
    else:
        floor = sum(min(values) for values in by_slot.values())
        objectives = []
        for index in reversed(range(len(slack_digits))):
            digit = slack_digits[index]
            power = 1_000_000**index
            lo, hi = (price_cap - ceiling) // power, (price_cap - floor) // power
            if lo == hi:
                # 상한/하한으로 이미 고정된 잔액 자리는 다시 탐색하지 않는다.
                model.add(digit == lo % 1_000_000)
            else:
                objectives.append((digit, digit))
    for objective, digit in objectives:
        if best_price == ceiling:
            return best, "optimal"
        if digit is None:
            model.maximize(objective)
        else:
            model.minimize(objective)
        model.clear_hints()
        for variable, value in zip(variables, best, strict=True):
            model.add_hint(variable, value)
        remaining = deadline - monotonic()
        if remaining <= 0:
            return best, "incomplete"
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = remaining
        solver.parameters.num_search_workers = config.workers
        solver.parameters.random_seed = config.seed
        if probing_level is not None:
            solver.parameters.cp_model_probing_level = probing_level
        raw = solver.solve(model)
        if raw == cp_model.UNKNOWN:
            return best, "incomplete"
        if raw not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise RuntimeError("가격 보조 탐색이 이미 확인한 유효해와 모순됩니다.")
        values = tuple(solver.value(x) for x in variables)
        price = sum(p * x for p, x in zip(prices, values, strict=True))
        # 시간 내 찾은 동점 해가 더 저렴하면 기존 유효해를 유지한다.
        if price >= best_price:
            best, best_price = values, price
        if raw != cp_model.OPTIMAL:
            return best, "incomplete"
        if digit is not None:
            model.add(digit == solver.value(digit))
    return best, "optimal"


def _without_dominated(prepared, *, graded=False):
    """기본 OVR 탐색 모델에서만 최적해에 들어갈 수 없는 후보를 뺀다.

    같은 자리에서 OVR이 엄격히 높고 가격·급여가 크지 않은 후보가 같은 인물이거나
    서로 다른 11명 이상이면 그 후보를 쓴 해는 언제나 더 좋게 바꿀 수 있다. 11명,
    인물 중복 금지, 가격·급여 합 상한만 있을 때 성립하며 조합에 의존하는 제약이나
    점수를 넣으면 다시 증명해야 한다. 스냅샷·독립 검증·coverage는 전체 후보를 쓴다.

    graded는 강화 팀컬러 탐색이다. 강화가 같거나 높은 후보만 지배하므로 바꿔도
    "강화 m 이상" 인원이 줄지 않고 바꾼 카드의 보너스는 같거나 크다.
    """
    kept = undominated(
        [
            Contender(
                slot=c.slot,
                score_units=c.raw_ovr,
                price=price,
                salary=c.observations.card_salary.salary,
                person_id=c.observations.player_card.person_id,
                level=c.reinforce_level if graded else 0,
            )
            for c, price in zip(
                prepared.candidates,
                _costs(prepared.query, prepared.candidates),
                strict=True,
            )
        ]
    )
    return replace(
        prepared,
        candidates=tuple(c for i, c in enumerate(prepared.candidates) if i in kept),
    )


def _base_model(prepared):
    """목적과 무관한 11명·중복·정확 금액 제약만 담은 모델을 만든다."""
    model = cp_model.CpModel()
    variables = [
        model.new_bool_var(f"pick_{i}") for i in range(len(prepared.candidates))
    ]
    slots, cards, people = defaultdict(list), defaultdict(list), defaultdict(list)
    for candidate, variable in zip(prepared.candidates, variables, strict=True):
        slots[candidate.slot].append(variable)
        cards[candidate.spid].append(variable)
        people[candidate.observations.player_card.person_id].append(variable)
    for slot in FORMATION_SLOTS[prepared.query.formation]:
        model.add_exactly_one(slots[slot])
    for group in (*cards.values(), *people.values()):
        model.add(sum(group) <= 1)
    price_digits = _add_exact_cap(
        model,
        variables,
        _costs(prepared.query, prepared.candidates),
        spend_cap(prepared.query),
        "price",
    )
    _add_exact_cap(
        model,
        variables,
        [c.observations.card_salary.salary for c in prepared.candidates],
        prepared.query.salary_cap,
        "salary",
    )
    return model, variables, price_digits


def _solve_stage(model, variables, hint, config, deadline):
    """공유 기한의 남은 시간으로 한 단계를 푼다. 시간이 없으면 실행하지 않는다."""
    model.clear_hints()
    if hint is not None:
        for variable, value in zip(variables, hint, strict=True):
            model.add_hint(variable, value)
    remaining = deadline - monotonic()
    if remaining <= 0:
        return None, None
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = remaining
    solver.parameters.num_search_workers = config.workers
    solver.parameters.random_seed = config.seed
    # 단계마다 presolve를 다시 하므로 probing을 끈다. 실데이터에서 단계 증명 시간이
    # 크게 줄었고 결과 값은 같았다. OVR 모드의 탐색 설정은 바꾸지 않는다.
    solver.parameters.cp_model_probing_level = PROBING_LEVEL
    raw = solver.solve(model)
    values = (
        tuple(solver.value(x) for x in variables)
        if raw in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        else None
    )
    return raw, values


def _solve_gk_priority(snapshot, prepared, *, config, clock):
    """필드 OVR → 필드 고정 GK OVR → 허용폭 안 다요소 합 → 같은 점수 안 사용액."""
    candidates = prepared.candidates
    outfield = [0 if c.slot == GK_SLOT else c.raw_ovr for c in candidates]
    goalkeeper = [c.raw_ovr if c.slot == GK_SLOT else 0 for c in candidates]
    scores = [c.score_units for c in candidates]

    def total(weights, values):
        return sum(w * x for w, x in zip(weights, values, strict=True))

    def constrained(*bounds):
        """새 모델에 (계수, 연산, 값) 제약을 더한다. 앞 단계 고정을 풀 수 있게 한다."""
        model, variables, digits = _base_model(prepared)
        for weights, operator, value in bounds:
            term = sum(w * x for w, x in zip(weights, variables, strict=True))
            model.add(term == value if operator == "==" else term >= value)
        return model, variables, digits

    def maximize(model, variables, weights, hint):
        """단계 목적을 풀고 시작 해보다 나빠지지 않는 해만 채택한다."""
        model.maximize(sum(w * x for w, x in zip(weights, variables, strict=True)))
        raw, values = _solve_stage(model, variables, hint, config, deadline)
        if raw not in (None, cp_model.OPTIMAL, cp_model.FEASIBLE, cp_model.UNKNOWN):
            raise RuntimeError("단계 탐색이 이미 확인한 유효해와 모순됩니다.")
        if values is not None and total(weights, values) >= total(weights, hint):
            hint = values
        return raw == cp_model.OPTIMAL, hint

    def finish(status, *, chosen=(), raw=None, stages=(), price_status=None):
        picks = tuple(
            SquadPick(spid=c.spid, slot=c.slot, reinforce_level=c.reinforce_level)
            for c, x in zip(candidates if chosen else (), chosen, strict=True)
            if x
        )
        ran = {s.name for s in stages}
        stages = (
            *stages,
            *(
                ObjectiveStage(name=name, status="not_run")
                for name in STAGES[:3]
                if name not in ran
            ),
        )
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status=status,
            clock=clock,
            picks=picks,
            solver_status=raw,
            price_optimization_status=price_status,
            stages=stages,
        )

    def stage(name, proven, values, weights):
        return ObjectiveStage(
            name=name,
            status="optimal" if proven else "incomplete",
            value=total(weights, values),
        )

    deadline = monotonic() + config.max_time_seconds
    try:
        model, variables, _ = constrained()
        model.maximize(sum(w * x for w, x in zip(outfield, variables, strict=True)))
        if model.validate():
            return _finish(
                snapshot,
                prepared,
                config=config,
                method="cp_sat",
                status="internal_error",
                clock=clock,
                solver_status="MODEL_INVALID",
                reasons=("model_invalid",),
            )
        raw, chosen = _solve_stage(model, variables, None, config, deadline)
        name = "UNKNOWN" if raw is None else cp_model.CpSolver().status_name(raw)
        if chosen is None:
            status = "infeasible" if raw == cp_model.INFEASIBLE else "unknown"
            if raw not in (None, cp_model.INFEASIBLE, cp_model.UNKNOWN):
                status = "internal_error"
            return finish(status, raw=name)
        done = [stage("outfield_ovr", raw == cp_model.OPTIMAL, chosen, outfield)]
        if raw != cp_model.OPTIMAL:
            return finish(
                "feasible", chosen=chosen, raw=name, stages=done, price_status="not_run"
            )
        best_outfield = total(outfield, chosen)

        # S2: 필드를 최대 GK_EXCHANGE까지 양보해 GK를 최대화하고, 같은 GK면 필드를
        # 최대화한다. 필드 변동폭이 GK_EXCHANGE 이하라 계수 GK_EXCHANGE+1이 정확하다.
        model, variables, _ = constrained((outfield, ">=", best_outfield - GK_EXCHANGE))
        weights = [
            (GK_EXCHANGE + 1) * g + f for g, f in zip(goalkeeper, outfield, strict=True)
        ]
        proven, chosen = maximize(model, variables, weights, chosen)
        done.append(stage("gk_ovr", proven, chosen, goalkeeper))
        if not proven:
            return finish(
                "feasible", chosen=chosen, raw=name, stages=done, price_status="not_run"
            )

        # S3: 필드·GK 허용폭 안에서 다요소 점수 합을 최대화한다.
        bounds = (
            (outfield, ">=", total(outfield, chosen) - OUTFIELD_TOLERANCE),
            (goalkeeper, ">=", total(goalkeeper, chosen) - GK_TOLERANCE),
        )
        model, variables, _ = constrained(*bounds)
        proven, chosen = maximize(model, variables, scores, chosen)
        done.append(stage("multi_factor", proven, chosen, scores))
        if not proven:
            return finish(
                "feasible", chosen=chosen, raw=name, stages=done, price_status="not_run"
            )

        # S4: 같은 다요소 합 안에서 기존 정확 BP 방식으로 사용액을 최대화한다.
        model, variables, digits = constrained(
            *bounds, (scores, "==", total(scores, chosen))
        )
        chosen, price_status = _maximize_price(
            model,
            variables,
            candidates,
            digits,
            chosen,
            prepared.query,
            config,
            deadline,
            probing_level=PROBING_LEVEL,
        )
    except (ValueError, RuntimeError, OverflowError):
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status="internal_error",
            clock=clock,
            reasons=("solver_failure",),
        )
    return finish(
        "optimal", chosen=chosen, raw=name, stages=done, price_status=price_status
    )


def _next_in_line(query, candidates, pending, picked):
    """고른 카드 대신 같은 자리에 같은 값 이하로 뽑힐 수 있는 미확인 카드.

    자리마다 점수 상한이 높은 순으로 몇 장을 고르고, 상한에서 잘라도 한 자리에
    몰리지 않게 자리를 번갈아 담는다.
    """
    prices = _costs(query, candidates)
    salaries = [c.observations.card_salary.salary for c in candidates]
    taken = {candidates[i].spid for i in picked}
    groups = []
    for i in picked:
        rivals = sorted(
            (
                (-other.score_units, other.spid)
                for j, (other, waiting) in enumerate(
                    zip(candidates, pending, strict=True)
                )
                if waiting
                and other.slot == candidates[i].slot
                and other.spid not in taken
                and prices[j] <= prices[i]
                and salaries[j] <= salaries[i]
            )
        )
        spids = dict.fromkeys(spid for _, spid in rivals)
        groups.append(list(spids)[:DETAIL_ALTERNATIVES])
    return tuple(
        dict.fromkeys(
            spid for turn in zip_longest(*groups) for spid in turn if spid is not None
        )
    )


def _solve_stat_score(snapshot, prepared, *, config, clock):
    """필드 점수 합 → 양보 폭 안 GK 점수 → 두 값을 고정한 사용액 순으로 푼다.

    공격 점수 우선이면 필드 합 다음에 양보 폭 안 공격 점수 합을 먼저 높이고,
    뒤 단계는 그 공격 점수를 지킨다.
    """
    candidates = prepared.candidates
    outfield = [0 if c.slot == GK_SLOT else c.score_units for c in candidates]
    goalkeeper = [c.score_units if c.slot == GK_SLOT else 0 for c in candidates]
    focus = _focus(prepared.query)
    targets = GROUP_SLOTS[focus.group] if focus else ()
    attack = [c.score_units if c.slot in targets else 0 for c in candidates]
    body_trait = getattr(prepared.objective, "body_trait", False)
    pending = [
        body_trait and detail_pending(c.observations.player_card) for c in candidates
    ]

    def require_detail(values, *, keeper=True):
        """고른 카드의 상세가 없으면 받아야 그 점수를 확정할 수 있다."""
        wanted = [
            i
            for i, (c, x, waiting) in enumerate(
                zip(candidates, values, pending, strict=True)
            )
            if x and waiting and (keeper or c.slot != GK_SLOT)
        ]
        if wanted:
            raise DetailNeeded(
                [candidates[i].spid for i in wanted],
                _next_in_line(prepared.query, candidates, pending, wanted),
            )

    def total(weights, values):
        return sum(w * x for w, x in zip(weights, values, strict=True))

    def finish(status, *, chosen=(), raw=None, price_status=None, reasons=()):
        picks = tuple(
            SquadPick(spid=c.spid, slot=c.slot, reinforce_level=c.reinforce_level)
            for c, x in zip(candidates if chosen else (), chosen, strict=True)
            if x
        )
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status=status,
            clock=clock,
            picks=picks,
            solver_status=raw,
            price_optimization_status=price_status,
            reasons=reasons,
        )

    deadline = monotonic() + config.max_time_seconds
    try:
        model, variables, _ = _base_model(prepared)
        model.maximize(sum(w * x for w, x in zip(outfield, variables, strict=True)))
        if model.validate():
            return finish(
                "internal_error", raw="MODEL_INVALID", reasons=("model_invalid",)
            )
        raw, chosen = _solve_stage(model, variables, None, config, deadline)
        name = "UNKNOWN" if raw is None else cp_model.CpSolver().status_name(raw)
        if chosen is None:
            status = "infeasible" if raw == cp_model.INFEASIBLE else "unknown"
            if raw not in (None, cp_model.INFEASIBLE, cp_model.UNKNOWN):
                status = "internal_error"
            return finish(status, raw=name)
        if raw != cp_model.OPTIMAL:
            require_detail(chosen)
            return finish("feasible", chosen=chosen, raw=name, price_status="not_run")
        # 필드 최댓값은 뽑힌 필드 선수의 상세가 있어야 확정된다. GK는 아직 고르지 않았다.
        require_detail(chosen, keeper=False)

        def improve(bounds, major, scale, chosen):
            """하한 제약 안에서 'scale×major + 필드'를 높이고 증명 여부를 돌려준다."""
            weights = [scale * m + f for m, f in zip(major, outfield, strict=True)]
            model, variables, _ = _base_model(prepared)
            for fixed, floor in bounds:
                model.add(
                    sum(w * x for w, x in zip(fixed, variables, strict=True)) >= floor
                )
            model.maximize(sum(w * x for w, x in zip(weights, variables, strict=True)))
            raw, values = _solve_stage(model, variables, chosen, config, deadline)
            if raw not in (
                None,
                cp_model.OPTIMAL,
                cp_model.FEASIBLE,
                cp_model.UNKNOWN,
            ):
                raise RuntimeError("단계 탐색이 이미 확인한 유효해와 모순됩니다.")
            if values is not None and total(weights, values) >= total(weights, chosen):
                chosen = values
            return raw == cp_model.OPTIMAL, chosen

        kept = []
        if focus:
            # 필드 변동폭이 양보 폭 이하라 계수 '폭+1'이면 공격 우선 순서가 정확하다.
            floor = total(outfield, chosen) - ATTACK_CONCESSION_UNITS
            proven, chosen = improve(
                [(outfield, floor)], attack, ATTACK_CONCESSION_UNITS + 1, chosen
            )
            if not proven:
                require_detail(chosen)
                return finish(
                    "feasible", chosen=chosen, raw=name, price_status="not_run"
                )
            require_detail(chosen, keeper=False)
            kept = [(attack, total(attack, chosen))]

        # 필드를 GK_CONCESSION_UNITS까지 양보해 GK를 최대화하고, 같은 GK면 필드를
        # 최대화한다. 필드 변동폭이 양보 폭 이하라 계수 '폭+1'이면 순서가 정확하다.
        floor = total(outfield, chosen) - GK_CONCESSION_UNITS
        proven, chosen = improve(
            [(outfield, floor), *kept], goalkeeper, GK_CONCESSION_UNITS + 1, chosen
        )
        require_detail(chosen)
        if not proven:
            return finish("feasible", chosen=chosen, raw=name, price_status="not_run")

        model, variables, digits = _base_model(prepared)
        for fixed in (outfield, goalkeeper):
            model.add(
                sum(w * x for w, x in zip(fixed, variables, strict=True))
                == total(fixed, chosen)
            )
        for fixed, floor in kept:
            model.add(
                sum(w * x for w, x in zip(fixed, variables, strict=True)) >= floor
            )
        # 상세가 없는 카드는 점수가 확정되지 않아 동점인지 알 수 없다.
        for variable, waiting in zip(variables, pending, strict=True):
            if waiting:
                model.add(variable == 0)
        chosen, price_status = _maximize_price(
            model,
            variables,
            candidates,
            digits,
            chosen,
            prepared.query,
            config,
            deadline,
            probing_level=PROBING_LEVEL,
        )
    except (ValueError, RuntimeError, OverflowError):
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status="internal_error",
            clock=clock,
            reasons=("solver_failure",),
        )
    return finish("optimal", chosen=chosen, raw=name, price_status=price_status)


def _minimize_price(
    model, variables, prices, slack_digits, price_cap, chosen, config, deadline
):
    """모델 제약 안에서 총비용을 최소화하고 (해, 증명 여부)를 돌려준다.

    큰 BP는 잔액의 높은 자리부터 키운다. 비용 최소는 예산 잔액 최대와 같다.
    """

    def total(values):
        return sum(p * x for p, x in zip(prices, values, strict=True))

    best = tuple(chosen)
    small = sum(prices) <= 2**53 - 1
    for digit in (None,) if small else reversed(slack_digits):
        if digit is None:
            model.minimize(sum(p * x for p, x in zip(prices, variables, strict=True)))
        else:
            model.maximize(digit)
        raw, values = _solve_stage(model, variables, best, config, deadline)
        if raw not in (None, cp_model.OPTIMAL, cp_model.FEASIBLE, cp_model.UNKNOWN):
            raise RuntimeError("비용 단계가 이미 확인한 유효해와 모순됩니다.")
        if values is not None and total(values) <= total(best):
            best = values
        if raw != cp_model.OPTIMAL:
            return best, False
        if digit is not None:
            # 증명한 자리를 고정하고 다음 자리를 비교한다.
            index = slack_digits.index(digit)
            slack = price_cap - total(best)
            model.add(digit == slack // 1_000_000**index % 1_000_000)
    return best, True


def _solve_ovr_value(snapshot, prepared, *, config, clock, concession=OVR_CONCESSION):
    """OVR 합 최대 → 양보 폭 안 총비용 최소 → 같은 비용의 OVR 합 최대.

    양보 폭이 0이면(예산 확장) OVR 합이 이미 고정이라 마지막 단계가 없다.
    """
    searched = _without_dominated(prepared)
    candidates = searched.candidates
    ovr = [c.raw_ovr for c in candidates]
    prices = _costs(prepared.query, candidates)

    def total(weights, values):
        return sum(w * x for w, x in zip(weights, values, strict=True))

    def term(weights, variables):
        return sum(w * x for w, x in zip(weights, variables, strict=True))

    def finish(status, *, chosen=(), raw=None, reasons=(), max_ovr=None):
        picks = tuple(
            SquadPick(spid=c.spid, slot=c.slot, reinforce_level=c.reinforce_level)
            for c, x in zip(candidates if chosen else (), chosen, strict=True)
            if x
        )
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status=status,
            clock=clock,
            picks=picks,
            solver_status=raw,
            reasons=reasons,
            max_ovr=max_ovr,
        )

    deadline = monotonic() + config.max_time_seconds
    try:
        model, variables, _ = _base_model(searched)
        model.maximize(term(ovr, variables))
        if model.validate():
            return finish(
                "internal_error", raw="MODEL_INVALID", reasons=("model_invalid",)
            )
        raw, chosen = _solve_stage(model, variables, None, config, deadline)
        name = "UNKNOWN" if raw is None else cp_model.CpSolver().status_name(raw)
        if chosen is None:
            status = "infeasible" if raw == cp_model.INFEASIBLE else "unknown"
            if raw not in (None, cp_model.INFEASIBLE, cp_model.UNKNOWN):
                status = "internal_error"
            return finish(status, raw=name)
        best = total(ovr, chosen)
        # 1단계 OVR 합은 양보 폭이 있는 가성비 결과에만 싣는다.
        top = dict(max_ovr=best) if concession else {}
        if raw != cp_model.OPTIMAL:
            return finish("feasible", chosen=chosen, raw=name, **top)

        model, variables, digits = _base_model(searched)
        model.add(term(ovr, variables) >= best - concession)
        chosen, proven = _minimize_price(
            model,
            variables,
            prices,
            digits,
            spend_cap(prepared.query),
            chosen,
            config,
            deadline,
        )
        if not proven:
            return finish("feasible", chosen=chosen, raw=name, **top)
        if not concession:
            return finish("optimal", chosen=chosen, raw=name)

        cost = total(prices, chosen)
        model, variables, _ = _base_model(searched)
        model.add(term(ovr, variables) >= best - concession)
        # 잔액 자리 계산은 상한보다 비싼 카드의 윗자리를 보지 못하므로 먼저 뺀다.
        for price, variable in zip(prices, variables, strict=True):
            if price > cost:
                model.add(variable == 0)
        _add_exact_cap(model, variables, prices, cost, "value_price")
        model.maximize(term(ovr, variables))
        final, values = _solve_stage(model, variables, chosen, config, deadline)
        if final not in (None, cp_model.OPTIMAL, cp_model.FEASIBLE, cp_model.UNKNOWN):
            raise RuntimeError("단계 탐색이 이미 확인한 유효해와 모순됩니다.")
        if values is not None and total(ovr, values) >= total(ovr, chosen):
            chosen = values
    except (ValueError, RuntimeError, OverflowError):
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status="internal_error",
            clock=clock,
            reasons=("solver_failure",),
        )
    status = "optimal" if final == cp_model.OPTIMAL else "feasible"
    return finish(status, chosen=chosen, raw=name, **top)


class _TeamColorModels:
    """팀컬러 조합별 모델. 적용 합 최대와 최저 비용 탐색이 같은 모델을 쓴다."""

    def __init__(self, searched, config, deadline):
        self.config, self.deadline = config, deadline
        self.query = searched.query
        self.candidates = searched.candidates
        self.prices = _costs(self.query, self.candidates)
        self.levels = [c.reinforce_level for c in self.candidates]
        self.cases = enhancement_cases(self.query.allowed_reinforcements)
        club = club_color(self.query.team_color)
        self.constant = club["all_stats"] * club["members"]
        self.shared = _base_model(searched)

    def weights_of(self, bonus):
        return [c.raw_ovr + bonus[c.reinforce_level] for c in self.candidates]

    def applied(self, values):
        """고른 11명이 실제로 받는 적용 합(소속 보너스 제외)."""
        picked = [(c, x) for c, x in zip(self.candidates, values, strict=True) if x]

        def count(minimum):
            return sum(c.reinforce_level >= minimum for c, _ in picked)

        active = active_enhancements(count)
        return sum(
            c.raw_ovr
            + (card_enhancement(active, c.reinforce_level) or {}).get("all_stats", 0)
            for c, _ in picked
        )

    def reachable(self, weights):
        """자리별 최댓값의 합. 이보다 높은 목표는 풀지 않아도 불가능하다."""
        return sum(
            max(
                w
                for c, w in zip(self.candidates, weights, strict=True)
                if c.slot == slot
            )
            for slot in FORMATION_SLOTS[self.query.formation]
        )

    def build(self, needed, weights, floor, cost_cap=None):
        # 조합이 달라도 공통 제약은 같으므로 한 번 만든 모델을 복제한다.
        base, base_variables, base_digits = self.shared
        model = base.clone()
        variables = [
            model.get_bool_var_from_proto_index(v.index) for v in base_variables
        ]
        digits = tuple(model.get_int_var_from_proto_index(d.index) for d in base_digits)
        for minimum, size in needed:
            model.add(
                sum(
                    x
                    for level, x in zip(self.levels, variables, strict=True)
                    if level >= minimum
                )
                >= size
            )
        model.add(sum(w * x for w, x in zip(weights, variables, strict=True)) >= floor)
        if cost_cap is not None:
            # 잔액 자리 계산은 상한보다 비싼 카드의 윗자리를 보지 못하므로 먼저 뺀다.
            for price, variable in zip(self.prices, variables, strict=True):
                if price > cost_cap:
                    model.add(variable == 0)
            _add_exact_cap(model, variables, self.prices, cost_cap, "value_price")
        return model, variables, digits

    def attempt(self, model, variables, hint):
        raw, values = _solve_stage(model, variables, hint, self.config, self.deadline)
        if raw not in (
            None,
            cp_model.OPTIMAL,
            cp_model.FEASIBLE,
            cp_model.INFEASIBLE,
            cp_model.UNKNOWN,
        ):
            raise RuntimeError("조합 탐색 모델이 올바르지 않습니다.")
        return raw, values

    def cheapest(self, floor, ceilings, chosen, cost):
        """적용 합 floor 이상에서 cost보다 싼 해를 찾는다. (해, 비용, 증명)."""
        proven = True
        for (needed, bonus), ceiling in zip(self.cases, ceilings, strict=True):
            weights = self.weights_of(bonus)
            if ceiling < floor:
                continue
            model, variables, digits = self.build(needed, weights, floor, cost)
            raw, values = self.attempt(model, variables, None)
            if raw == cp_model.INFEASIBLE:
                continue
            if values is None:
                proven = False
                continue
            values, cheapest = _minimize_price(
                model,
                variables,
                self.prices,
                digits,
                spend_cap(self.query),
                values,
                self.config,
                self.deadline,
            )
            proven &= cheapest
            total = sum(p * x for p, x in zip(self.prices, values, strict=True))
            if total < cost:
                chosen, cost = values, total
        return chosen, cost, proven


def _solve_team_color(snapshot, prepared, *, config, clock, concession):
    """달성 조합마다 모델을 나눠 팀컬러 적용 OVR 합을 최대화한다.

    concession이 None이면 같은 합에서 사용액을 최대화하고(OVR), 값이 있으면 그 폭
    안에서 비용을 최소로 한다(가성비는 3, 예산 확장은 0).

    "n명 이상"은 하한이라 조합의 계산값은 실제 적용값을 넘지 않고, 실제 달성
    조합에서는 같다. 소속 보너스는 11명 모두 같아 탐색에서 빼고 결과에만 더한다.
    """
    searched = _without_dominated(prepared, graded=True)
    candidates = searched.candidates
    query = prepared.query
    prices = _costs(query, candidates)
    levels = [c.reinforce_level for c in candidates]

    def total(weights, values):
        return sum(w * x for w, x in zip(weights, values, strict=True))

    def term(weights, variables):
        return sum(w * x for w, x in zip(weights, variables, strict=True))

    def finish(status, *, chosen=(), raw=None, reasons=(), **extra):
        picks = tuple(
            SquadPick(spid=c.spid, slot=c.slot, reinforce_level=c.reinforce_level)
            for c, x in zip(candidates if chosen else (), chosen, strict=True)
            if x
        )
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status=status,
            clock=clock,
            picks=picks,
            solver_status=raw,
            reasons=reasons,
            **extra,
        )

    # 비용을 최대화하는 OVR 방식만 사용액 단계의 상태를 싣는다.
    spending = concession is None

    def not_run():
        return dict(price_optimization_status="not_run") if spending else {}

    def satisfies(values, needed, weights, floor):
        return total(weights, values) >= floor and all(
            total([level >= minimum for level in levels], values) >= size
            for minimum, size in needed
        )

    deadline = monotonic() + config.max_time_seconds
    try:
        models = _TeamColorModels(searched, config, deadline)
        cases, constant = models.cases, models.constant
        weights_of, applied = models.weights_of, models.applied
        reachable, build, attempt = models.reachable, models.build, models.attempt
        # 1. 적용 합 최대. 뒤 조합은 지금까지의 최댓값보다 높은 해만 찾는다.
        chosen, best, proven = None, -1, True
        # 조합별로 확인한 계산 합의 상한. 뒤 단계에서 해가 없는 조합을 다시 풀지 않는다.
        ceilings = []
        for needed, bonus in cases:
            weights = weights_of(bonus)
            ceiling = reachable(weights)
            ceilings.append(ceiling)
            if ceiling <= best:
                continue
            model, variables, _ = build(needed, weights, best + 1)
            model.maximize(term(weights, variables))
            raw, values = attempt(model, variables, None)
            if raw == cp_model.OPTIMAL:
                ceilings[-1] = total(weights, values)
            elif raw == cp_model.INFEASIBLE:
                ceilings[-1] = best
            if values is not None and applied(values) > best:
                chosen, best = values, applied(values)
            proven &= raw in (cp_model.OPTIMAL, cp_model.INFEASIBLE)
        if chosen is None:
            status, name = (
                ("infeasible", "INFEASIBLE") if proven else ("unknown", "UNKNOWN")
            )
            return finish(status, raw=name)
        top = dict(max_ovr=best + constant) if concession else {}
        if not proven:
            return finish("feasible", chosen=chosen, raw="FEASIBLE", **top, **not_run())

        if spending:
            # 2. 최대 적용 합을 지키며 사용액을 최대화한다.
            spent, price_status = total(prices, chosen), "optimal"
            for (needed, bonus), ceiling in zip(cases, ceilings, strict=True):
                weights = weights_of(bonus)
                if spent >= spend_cap(query) or ceiling < best:
                    continue
                model, variables, digits = build(needed, weights, best)
                if satisfies(chosen, needed, weights, best):
                    # 이미 가진 해가 이 조합의 제약을 지키면 시작 해를 다시 찾지 않는다.
                    values = chosen
                else:
                    raw, values = attempt(model, variables, None)
                    if raw == cp_model.INFEASIBLE:
                        continue
                if values is None:
                    price_status = "incomplete"
                    continue
                values, status = _maximize_price(
                    model,
                    variables,
                    candidates,
                    digits,
                    values,
                    query,
                    config,
                    deadline,
                    probing_level=PROBING_LEVEL,
                )
                if status != "optimal":
                    price_status = "incomplete"
                if total(prices, values) > spent:
                    chosen, spent = values, total(prices, values)
            return finish(
                "optimal",
                chosen=chosen,
                raw="OPTIMAL",
                price_optimization_status=price_status,
            )

        # 2. 양보 폭 안에서 비용 최소.
        chosen, cost, cheapest = models.cheapest(
            best - concession, ceilings, chosen, total(prices, chosen)
        )
        proven &= cheapest
        if not proven:
            return finish("feasible", chosen=chosen, raw="FEASIBLE", **top)
        if not concession:
            return finish("optimal", chosen=chosen, raw="OPTIMAL")

        # 3. 같은 비용에서 적용 합 최대.
        reached = applied(chosen)
        for (needed, bonus), ceiling in zip(cases, ceilings, strict=True):
            weights = weights_of(bonus)
            if ceiling <= reached:
                continue
            model, variables, _ = build(needed, weights, reached + 1, cost)
            model.maximize(term(weights, variables))
            raw, values = attempt(model, variables, None)
            if values is not None and applied(values) > reached:
                chosen, reached = values, applied(values)
            proven &= raw in (cp_model.OPTIMAL, cp_model.INFEASIBLE)
    except (ValueError, RuntimeError, OverflowError):
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status="internal_error",
            clock=clock,
            reasons=("solver_failure",),
        )
    status = "optimal" if proven else "feasible"
    return finish(status, chosen=chosen, raw=status.upper(), **top)


def _without_unchecked(snapshot, result):
    """상세를 확인하지 못한 카드를 뺀 결과는 전체 카드의 최적이나 해 없음이 아니다."""
    status = {"optimal": "feasible", "infeasible": "unknown"}.get(result.status)
    if status is None or not any(
        row["reason"] == "missing_detail" for row in snapshot.to_dict()["exclusions"]
    ):
        return result
    return result.model_copy(update={"status": status})


def solve_squad(
    snapshot: RequestSnapshot,
    *,
    config: SolverConfig | None = None,
    clock: Callable[[], datetime] = _utc_now,
):
    explicit = config is not None
    config = (
        SolverConfig.model_validate(config.model_dump()) if explicit else SolverConfig()
    )
    prepared, invalid = _initial(snapshot, "cp_sat", clock())
    if not explicit and (
        (prepared is not None and prepared.objective is not None)
        or (invalid is not None and invalid.objective != "ovr")
    ):
        # 명시 목적은 모든 단계가 기본 90초를 공유한다. OVR 모드도 90초다.
        config = SolverConfig(max_time_seconds=DEFAULT_SECONDS)
    if invalid is not None:
        return invalid.model_copy(update={"config": config})
    missing = tuple(slot for slot, count in _coverage(prepared) if count == 0)
    if missing:
        result = _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status="infeasible",
            clock=clock,
            reasons=tuple(f"empty_slot:{slot}" for slot in missing),
        )
        return _without_unchecked(snapshot, result)
    named = _label(prepared.objective).get("objective")
    stretch = prepared.query.budget_stretch is not None
    if prepared.team_color:
        concession = OVR_CONCESSION if named == OVR_VALUE else None
        return _solve_team_color(
            snapshot,
            prepared,
            config=config,
            clock=clock,
            concession=0 if stretch else concession,
        )
    if stretch:
        # 스냅샷과 검증기가 예산 확장을 OVR 목적에만 허용한다.
        return _solve_ovr_value(
            snapshot, prepared, config=config, clock=clock, concession=0
        )
    if named == OVR_VALUE:
        return _solve_ovr_value(snapshot, prepared, config=config, clock=clock)
    if named == STAT_SCORE:
        # 점수 목적은 스냅샷에서 이미 축소했다.
        result = _solve_stat_score(snapshot, prepared, config=config, clock=clock)
        return _without_unchecked(snapshot, result)
    if prepared.objective is not None:
        return _solve_gk_priority(snapshot, prepared, config=config, clock=clock)
    searched = _without_dominated(prepared)
    model, variables, price_digits = _base_model(searched)
    weights = [c.raw_ovr for c in searched.candidates]
    model.maximize(sum(w * x for w, x in zip(weights, variables, strict=True)))
    if model.validate():
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status="internal_error",
            clock=clock,
            solver_status="MODEL_INVALID",
            reasons=("model_invalid",),
        )
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = config.max_time_seconds
    solver.parameters.num_search_workers = config.workers
    solver.parameters.random_seed = config.seed
    deadline = monotonic() + config.max_time_seconds
    try:
        raw = solver.solve(model)
    except (ValueError, RuntimeError, OverflowError):
        return _finish(
            snapshot,
            prepared,
            config=config,
            method="cp_sat",
            status="internal_error",
            clock=clock,
            reasons=("solver_failure",),
        )
    statuses = {
        cp_model.OPTIMAL: "optimal",
        cp_model.FEASIBLE: "feasible",
        cp_model.INFEASIBLE: "infeasible",
        cp_model.UNKNOWN: "unknown",
        cp_model.MODEL_INVALID: "internal_error",
    }
    status = statuses.get(raw, "internal_error")
    picks, bound = (), None
    price_status = None
    if status in ("optimal", "feasible"):
        chosen = tuple(solver.value(x) for x in variables)
        bound = solver.best_objective_bound
        price_status = "not_run"
        if status == "optimal":
            try:
                best = sum(w * x for w, x in zip(weights, chosen, strict=True))
                model.add(
                    sum(w * x for w, x in zip(weights, variables, strict=True)) == best
                )
                chosen, price_status = _maximize_price(
                    model,
                    variables,
                    searched.candidates,
                    price_digits,
                    chosen,
                    prepared.query,
                    config,
                    deadline,
                )
            except (ValueError, RuntimeError, OverflowError):
                return _finish(
                    snapshot,
                    prepared,
                    config=config,
                    method="cp_sat",
                    status="internal_error",
                    clock=clock,
                    reasons=("solver_failure",),
                )
        picks = tuple(
            SquadPick(spid=c.spid, slot=c.slot, reinforce_level=c.reinforce_level)
            for c, x in zip(searched.candidates, chosen, strict=True)
            if x
        )
    return _finish(
        snapshot,
        prepared,
        config=config,
        method="cp_sat",
        status=status,
        clock=clock,
        picks=picks,
        solver_status=solver.status_name(raw),
        bound=bound,
        price_optimization_status=price_status,
    )


def greedy_squad(
    snapshot: RequestSnapshot,
    *,
    method: Literal["cheapest", "performance"],
    clock: Callable[[], datetime] = _utc_now,
):
    if method not in ("cheapest", "performance"):
        raise ValueError("지원하지 않는 탐욕 방식입니다.")
    prepared, invalid = _initial(snapshot, method, clock())
    if invalid is not None:
        return invalid
    picked, people, cards = [], set(), set()
    cost = salary = 0
    for slot in FORMATION_SLOTS[prepared.query.formation]:
        pool = [c for c in prepared.candidates if c.slot == slot]
        price_of = dict(zip(map(id, pool), _costs(prepared.query, pool), strict=True))
        pool.sort(
            key=lambda c: (
                price_of[id(c)] if method == "cheapest" else -c.raw_ovr,
                c.spid,
                c.reinforce_level,
            )
        )
        chosen = None
        for candidate in pool:
            observations = candidate.observations
            if candidate.spid in cards or observations.player_card.person_id in people:
                continue
            if (
                cost + price_of[id(candidate)] > spend_cap(prepared.query)
                or salary + observations.card_salary.salary > prepared.query.salary_cap
            ):
                continue
            chosen = candidate
            break
        if chosen is None:
            return _finish(
                snapshot,
                prepared,
                method=method,
                status="greedy_failed",
                clock=clock,
                reasons=(f"no_greedy_choice:{slot}",),
            )
        picked.append(
            SquadPick(
                spid=chosen.spid, slot=slot, reinforce_level=chosen.reinforce_level
            )
        )
        cards.add(chosen.spid)
        people.add(chosen.observations.player_card.person_id)
        cost += price_of[id(chosen)]
        salary += chosen.observations.card_salary.salary
    return _finish(
        snapshot, prepared, method=method, status="feasible", clock=clock, picks=picked
    )
