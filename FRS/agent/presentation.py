"""검증된 스쿼드만 정확한 문자열 수치와 코드 템플릿으로 출력한다.

자료 모드(합성/관측)는 실행 서비스가 명시하며 후보 관측의 출처와 일치해야 한다.
"""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from FRS.agent.graph import AgentRunResult
from FRS.core.request_normalization import ConditionNormalizationResult
from FRS.core.squad_recommend.adjustments import text_form
from FRS.core.squad_recommend.objective import (
    GK_PRIORITY,
    OVR_CONCESSION,
    OVR_VALUE,
)
from FRS.core.squad_recommend.performance import PerformanceQuery
from FRS.core.squad_recommend.player_conditions import weak_foot
from FRS.core.squad_recommend.snapshot import RequestSnapshot, over_budget
from FRS.core.squad_recommend.solver import EngineResult
from FRS.core.squad_recommend.stat_score import (
    STAT_SCORE,
    StatScoreObjective,
    assumed_trait,
    stat_score_spec,
)
from FRS.core.squad_recommend.validator import (
    SnapshotError,
    SnapshotExpired,
    SquadPick,
    SquadSelection,
    prepare_snapshot,
    validate_squad,
)
from FRS.schema.models import SourceKind
from FRS.schema.scope import FORMATION_SLOTS

_MESSAGES = {
    "needs_clarification": "필수 조건과 안내된 사유를 확인하고 완전한 요청을 다시 입력해 주세요.",
    "optimal": "합성 자료 기준으로 조건을 만족하는 11명을 검증했고 최적성을 확인했습니다.",
    "feasible": "합성 자료 기준으로 조건을 만족하는 11명을 검증했습니다. 최적성은 미확인입니다.",
    "infeasible": "보유 합성 자료 기준으로 조건을 만족하는 스쿼드가 없습니다.",
    "unknown": "시간 안에 해의 존재 여부를 확정하지 못했습니다.",
    "data_expired": "자료가 만료되어 추천을 반환하지 않습니다.",
    "internal_error": "처리 또는 검증 중 오류가 발생해 추천을 반환하지 않습니다.",
}
# 관측 자료 모드에서 자료 기준을 말하는 문구만 바꾼다. 나머지 상태 문구는 같다.
_OBSERVED_MESSAGES = {
    **_MESSAGES,
    "optimal": "넥슨 데이터센터 관측 자료 기준으로 조건을 만족하는 11명을 검증했고 최적성을 확인했습니다. 가격은 참고가격입니다.",
    "feasible": "넥슨 데이터센터 관측 자료 기준으로 조건을 만족하는 11명을 검증했습니다. 최적성은 미확인입니다. 가격은 참고가격입니다.",
    "infeasible": "보유 관측 자료 기준으로 조건을 만족하는 스쿼드가 없습니다.",
}
_PRICE_INCOMPLETE = " 동일 OVR 내 최대 예산 활용은 시간 내 확인하지 못했습니다."
_MODES = {
    "synthetic": (SourceKind.SYNTHETIC, _MESSAGES),
    "observed": (SourceKind.WEB, _OBSERVED_MESSAGES),
}
# 다요소 목적(web-agent.v2)의 성공 문구. 방식과 실험 정책임을 밝힌다.
_MF_BASIS = {
    "synthetic": "합성 자료 기준으로",
    "observed": "넥슨 데이터센터 관측 자료 기준으로",
}
_MF_SUCCESS = {
    "optimal": "{basis} 필드 우선·GK 단계와 실험 다요소 점수({policy})로 11명을 검증했고 "
    "단계별 최적성을 확인했습니다.",
    "feasible": "{basis} 필드 우선·GK 단계와 실험 다요소 점수({policy})로 11명을 검증했습니다. "
    "일부 단계의 최적성은 미확인입니다.",
}
_MF_PRICE_INCOMPLETE = (
    " 동일 다요소 점수 내 최대 예산 활용은 시간 내 확인하지 못했습니다."
)
_OBSERVED_PRICE_NOTE = " 가격은 참고가격입니다."
# 능력치 점수 목적(web-agent.v2). 단계가 없고 정책 파일 대신 고정 사양을 쓴다.
STAT_POLICY_ID = "stat-score"
_STAT_SUCCESS = {
    "optimal": "{basis} 실험 능력치 점수로 필드를 먼저 채우고 남은 급여로 골키퍼를 고른 "
    "11명을 검증했고 최적성을 확인했습니다.",
    "feasible": "{basis} 실험 능력치 점수로 필드를 먼저 채우고 남은 급여로 골키퍼를 고른 "
    "11명을 검증했습니다. 최적성은 미확인입니다.",
}
_STAT_PRICE_INCOMPLETE = (
    " 같은 필드·GK 점수 안의 최대 예산 활용은 시간 내 확인하지 못했습니다."
)


# 가성비(web-agent.v2). 점수가 없고 OVR 합을 양보 폭 안에서 비용과 바꾼다.
_VALUE_SUCCESS = {
    "optimal": "{basis} OVR 합을 최댓값보다 3점까지 양보해 총비용을 최소로 한 11명을 "
    "검증했고 단계별 최적성을 확인했습니다.",
    "feasible": "{basis} OVR 합을 양보 폭 안에서 비용과 바꾼 11명을 검증했습니다. "
    "OVR 최댓값이나 최소 비용의 일부는 확인하지 못했습니다.",
}


# 선수 조건이 있는 요청에만 덧붙인다. 조건이 없으면 문구와 사양 해시가 그대로다.
_RULE_NOTE = " 대상 자리는 약발(양발 중 낮은 값) 조건을 확인했습니다."
_FOCUS_NOTE = (
    " 공격 점수를 우선해 필드 점수는 최댓값보다 최대 15점 낮을 수 있으며, 공격 급여·"
    "비용이 늘어난다고 보장하지 않습니다."
)


# 점수 방식의 빈 자리가 능력치 부재 때문이면 "스쿼드가 없다"고 말하지 않는다.
_MISSING_DATA = "능력치 자료가 부족해 이 방식으로는 확인하지 못했습니다."


def missing_data_presentation_spec():
    spec = dict(
        base=presentation_spec()["presentation_version"],
        condition="score_objective_infeasible_with_empty_slot_missing_feature",
        status="unchanged",
        message=_MISSING_DATA,
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


# 상세를 확인하지 못한 카드를 빼고는 해를 확정하지 못한 경우다.
_MISSING_DETAIL = (
    "상세를 확인하지 못한 카드를 빼면 조건을 만족하는 11명을 확인하지 못했습니다."
)


def missing_detail_presentation_spec():
    spec = dict(
        base=presentation_spec()["presentation_version"],
        condition="score_objective_unknown_after_skipping_cards_without_detail",
        status="unchanged",
        message=_MISSING_DETAIL,
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


def player_presentation_spec():
    spec = dict(
        base=presentation_spec()["presentation_version"],
        conditions="player_rules_and_focus_from_snapshot_query",
        rows="weak_foot_on_every_row_when_rules_exist",
        notes=dict(rules=_RULE_NOTE, focus=_FOCUS_NOTE),
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


def stat_score_policy(body_trait=False):
    """응답에 싣는 능력치 점수 정책 출처. 버전은 엔진 사양의 objective_version이다."""
    spec = stat_score_spec(body_trait)
    return dict(
        policy_id=STAT_POLICY_ID,
        version=spec["objective_version"],
        status=spec["status"],
    )


def stat_score_presentation_spec():
    """능력치 점수 목적 출력 사양. 다른 목적의 출력 사양 해시는 바꾸지 않는다."""
    spec = dict(
        base=presentation_spec()["presentation_version"],
        objective=STAT_SCORE,
        rows="ovr_rows_plus_score_units_and_two_decimal_score",
        squad="totals_plus_score_units_outfield_and_gk_ovr",
        stages="none",
        policy=stat_score_policy(),
        basis=dict(_MF_BASIS),
        success=dict(_STAT_SUCCESS),
        price_optimization_incomplete=_STAT_PRICE_INCOMPLETE,
        observed_price_note=_OBSERVED_PRICE_NOTE,
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


def multi_factor_presentation_spec():
    """다요소 목적 출력 사양. OVR 출력 사양(presentation_spec)과 해시를 공유하지 않는다."""
    spec = dict(
        base=presentation_spec()["presentation_version"],
        objective=GK_PRIORITY,
        rows="ovr_rows_plus_score_units_and_two_decimal_score",
        squad="totals_plus_score_units_outfield_and_gk_ovr",
        stages="engine_objective_stages_after_revalidation",
        policy="snapshot_metadata_policy_id_and_version_experimental",
        basis=dict(_MF_BASIS),
        success=dict(_MF_SUCCESS),
        price_optimization_incomplete=_MF_PRICE_INCOMPLETE,
        observed_price_note=_OBSERVED_PRICE_NOTE,
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


def ovr_value_presentation_spec():
    """가성비 출력 사양. 다른 목적의 출력 사양 해시는 바꾸지 않는다."""
    spec = dict(
        base=presentation_spec()["presentation_version"],
        objective=OVR_VALUE,
        rows="ovr_rows_only",
        concession=OVR_CONCESSION,
        value="max_ovr_and_concession_on_success_only",
        basis=dict(_MF_BASIS),
        success=dict(_VALUE_SUCCESS),
        observed_price_note=_OBSERVED_PRICE_NOTE,
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


_ADJUSTMENT_NOTE = " 고정·제외를 줄이거나 예산을 늘려 보세요."
# 해 없음 진단(web-agent.v2). docs/budget-options-contract.md §2 A.
_DIAGNOSIS_NOTES = {
    "budget": " 이 조건의 11명을 맞추려면 최소 {price} BP가 필요합니다. "
    "참고가격 기준입니다.",
    "position": " 예산과 관계없이 {slots}에 넣을 수 있는 카드가 없습니다. "
    "포메이션이나 선수 조건을 바꿔 보세요.",
    "combination": " 예산을 늘려도 급여 {salary}와 선수 중복 조건을 함께 "
    "만족하는 11명이 없습니다.",
}


def diagnosis_presentation_spec(base):
    """해 없음 진단을 붙인 응답의 출력 사양. 진단이 없으면 base를 그대로 쓴다."""
    spec = dict(
        base=base,
        diagnosis="budget_released_reason_and_proven_minimum_paid_price",
        notes=dict(_DIAGNOSIS_NOTES),
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


def _diagnosis_note(diagnosis, salary_cap):
    return _DIAGNOSIS_NOTES[diagnosis.reason].format(
        price=f"{diagnosis.min_price:,}" if diagnosis.min_price is not None else "",
        slots=", ".join(diagnosis.slots),
        salary=salary_cap,
    )


def adjustments_presentation_spec(base):
    """지정이 있는 요청의 출력 사양. 지정이 없으면 base를 그대로 쓴다."""
    spec = dict(
        base=base,
        conditions="adjustments_from_snapshot_query_as_text_identifiers",
        rows="owned_flag_on_owned_rows_only",
        squad="purchase_price_when_owned_cards_exist",
        infeasible_note=_ADJUSTMENT_NOTE,
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


_TEAM_COLOR_NOTE = " 강화 팀컬러의 전체 능력치 보너스를 더한 OVR 합으로 골랐습니다."


def team_color_presentation_spec(base):
    """팀컬러를 적용한 OVR로 고른 요청의 출력 사양."""
    spec = dict(
        base=base,
        basis="team_color_applied_ovr_from_independent_revalidation",
        note=_TEAM_COLOR_NOTE,
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


# 예산 확장 요청(web-agent.v2 ovr). docs/budget-options-contract.md §2 C.
_STRETCH_SUCCESS = {
    "optimal": "{basis} 예산의 110% 안에서 OVR 합이 가장 높고 그중 비용이 가장 적은 "
    "11명을 검증했고 최적성을 확인했습니다.",
    "feasible": "{basis} 예산의 110% 안에서 조건을 만족하는 11명을 검증했습니다. "
    "OVR 합 최댓값이나 최소 비용의 일부는 확인하지 못했습니다.",
}
_STRETCH_OVER = " 입력한 예산을 {amount} BP({percent}%) 넘습니다."
_STRETCH_WITHIN = " 입력한 예산을 넘지 않습니다."
_STRETCH_INFEASIBLE = " 예산의 110%까지 넓혀 확인한 결과입니다."


def budget_stretch_presentation_spec(base):
    """확장 요청의 출력 사양. 확장이 아닌 요청은 base를 그대로 쓴다."""
    spec = dict(
        base=base,
        conditions="budget_stretch_with_price_cap_as_entered",
        success=dict(_STRETCH_SUCCESS),
        over=_STRETCH_OVER,
        within=_STRETCH_WITHIN,
        infeasible_note=_STRETCH_INFEASIBLE,
        over_budget="amount_and_percent_ceiled_to_tenths_only_when_paid_exceeds_cap",
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


def score_text(units):
    return f"{units // 100}.{units % 100:02d}"


def _squad_payload(report, formation, prepared, *, rules, scored):
    """독립 재검증한 11명을 포메이션 순서의 표로 만든다."""
    by_slot = {player.slot: player for player in report.players}
    squad = dict(
        rows=[
            {
                **by_slot[slot].model_dump(mode="json"),
                "spid": str(by_slot[slot].spid),
                "person_id": str(by_slot[slot].person_id),
                "price": str(by_slot[slot].price),
                "salary": str(by_slot[slot].salary),
            }
            for slot in FORMATION_SLOTS[formation]
        ],
        total_price=str(report.total_price),
        total_salary=str(report.total_salary),
        total_ovr=report.total_ovr,
        performance=report.performance,
    )
    if report.purchase_price is not None:
        squad["purchase_price"] = str(report.purchase_price)
    if rules:
        feet = {
            (c.slot, c.spid): weak_foot(c.observations.player_card)
            for c in prepared.candidates
        }
        for row in squad["rows"]:
            row["weak_foot"] = feet[(row["slot"], int(row["spid"]))]
    if scored:
        # 신체·특성 점수를 쓴 결과에는 8강에서 고른 것으로 계산한 특성을 알린다.
        if getattr(prepared.objective, "body_trait", False):
            cards = {
                (c.slot, c.spid): c.observations.player_card
                for c in prepared.candidates
            }
            for row in squad["rows"]:
                name = assumed_trait(
                    cards[(row["slot"], int(row["spid"]))],
                    row["slot"],
                    row["reinforce_level"],
                )
                if name is not None:
                    row["assumed_trait"] = name
        for row in squad["rows"]:
            row["score"] = score_text(row["score_units"])
        squad.update(
            total_score_units=report.total_score_units,
            total_score=score_text(report.total_score_units),
        )
    return squad


def _tie_stat_scores(prepared, formation, base, other):
    """두 스쿼드의 능력치 점수. 한 명이라도 계산할 수 없으면 None이다.

    관측한 카드·강화 능력치만 쓰고 팀컬러 보너스는 더하지 않는다.
    """
    objective = StatScoreObjective()
    candidates = {(c.slot, c.spid, c.reinforce_level): c for c in prepared.candidates}
    squads = []
    for report in (base, other):
        units = {}
        for player in report.players:
            candidate = candidates[(player.slot, player.spid, player.reinforce_level)]
            scored = objective.units(
                PerformanceQuery(
                    spid=player.spid,
                    slot=player.slot,
                    reinforce_level=player.reinforce_level,
                    when=prepared.query.t0,
                ),
                card=candidate.observations.player_card,
                reinforcement=candidate.observations.reinforce_stats,
                # OVR 방식은 등록 포지션 계열에만 배치한다.
                off_position=False,
            )
            if scored.exclusion is not None:
                return None
            units[player.slot] = scored.score_units
        squads.append(units)
    first, second = squads
    return dict(
        policy=stat_score_policy(),
        base=score_text(sum(first.values())),
        lowest_cost=score_text(sum(second.values())),
        slots=[
            dict(
                slot=slot,
                base=score_text(first[slot]),
                lowest_cost=score_text(second[slot]),
            )
            for slot in FORMATION_SLOTS[formation]
        ],
    )


def _tie_payload(tie, snapshot, prepared, formation, *, t0, rules):
    if tie.status != "found":
        return dict(status=tie.status)
    selection = SquadSelection(
        snapshot_id=snapshot.snapshot_id,
        picks=tuple(
            SquadPick(spid=p.spid, slot=p.slot, reinforce_level=p.reinforce_level)
            for p in tie.validation.players
        ),
    )
    report = validate_squad(snapshot, selection, when=t0)
    if not report.valid or report != tie.validation:
        raise ValueError
    return dict(
        status="found",
        squad=_squad_payload(report, formation, prepared, rules=rules, scored=False),
    )


def _canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def presentation_spec():
    spec = dict(
        version=1,
        scope="internal_presentation_not_http_contract",
        data_modes={mode: source.value for mode, (source, _) in _MODES.items()},
        numeric_values="BP_salary_and_identifiers_as_exact_decimal_strings",
        successful_rows="11_in_formation_order_after_independent_revalidation",
        conditions="same_normalized_conditions_and_snapshot",
        narrative="code_templates_only_no_llm_prose",
        expiry="response_clock_after_validation_and_table_construction",
        model_metadata="not_provided_by_this_internal_layer",
        messages=dict(_MESSAGES),
        observed_messages=dict(_OBSERVED_MESSAGES),
        price_optimization_incomplete=_PRICE_INCOMPLETE,
    )
    return {
        **spec,
        "presentation_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


@dataclass(frozen=True)
class CodePresentation:
    _payload: bytes

    def __post_init__(self):
        if type(self._payload) is not bytes:
            raise TypeError("출력 자료는 불변 bytes로 고정해야 합니다.")

    def to_dict(self):
        return json.loads(self._payload)


def present_agent_result(
    result: AgentRunResult,
    *,
    clock,
    data_mode="synthetic",
    objective="ovr",
    budget_stretch=None,
) -> CodePresentation:
    """objective와 budget_stretch는 실행 서비스가 요청에서 받은 값이며 엔진 결과와
    일치해야 한다."""
    if not isinstance(result, AgentRunResult):
        raise TypeError("내부 AgentRunResult가 필요합니다.")
    if data_mode not in _MODES:
        raise ValueError("명시한 자료 모드가 필요합니다.")
    specs = {
        "ovr": presentation_spec,
        GK_PRIORITY: multi_factor_presentation_spec,
        STAT_SCORE: stat_score_presentation_spec,
        OVR_VALUE: ovr_value_presentation_spec,
    }
    if objective not in specs:
        raise ValueError("지원하는 추천 방식이 필요합니다.")
    if budget_stretch is not None and objective != "ovr":
        raise ValueError("예산 확장은 OVR 방식에서만 지원합니다.")
    multi_factor = objective == GK_PRIORITY
    stat_mode = objective == STAT_SCORE
    value_mode = objective == OVR_VALUE
    source, messages = _MODES[data_mode]
    price_status = None
    policy_id = None
    player = {}
    adjusted = False
    missing_data = False
    missing_detail = False
    team_color = False
    diagnosis = None
    tie = None
    payload = dict(
        kind="code_presentation",
        data_mode=data_mode,
        presentation_version=specs[objective]()["presentation_version"],
        graph_version=result.graph_version,
        normalizer_version=None,
        engine_version=None,
        conditions=None,
        issues=[],
        supported=None,
        squad=None,
        snapshot=None,
        evaluated_at=None,
        narration_source="template",
        model_metadata="not_provided",
    )

    def finish(status, code=None):
        answer = messages[status]
        if multi_factor and status in _MF_SUCCESS:
            answer = _MF_SUCCESS[status].format(
                basis=_MF_BASIS[data_mode], policy=policy_id
            )
            if data_mode == "observed":
                answer += _OBSERVED_PRICE_NOTE
            if status == "optimal" and price_status == "incomplete":
                answer += _MF_PRICE_INCOMPLETE
        elif stat_mode and status in _STAT_SUCCESS:
            answer = _STAT_SUCCESS[status].format(basis=_MF_BASIS[data_mode])
            if data_mode == "observed":
                answer += _OBSERVED_PRICE_NOTE
            # 점수가 가능해에 그치면 사용액 단계도 실행하지 않는다.
            if price_status != "optimal":
                answer += _STAT_PRICE_INCOMPLETE
        elif budget_stretch is not None and status in _STRETCH_SUCCESS:
            answer = _STRETCH_SUCCESS[status].format(basis=_MF_BASIS[data_mode])
            over = payload["squad"].get("over_budget")
            answer += (
                _STRETCH_WITHIN
                if over is None
                else _STRETCH_OVER.format(
                    amount=f"{int(over['amount']):,}", percent=over["percent"]
                )
            )
            if data_mode == "observed":
                answer += _OBSERVED_PRICE_NOTE
        elif value_mode and status in _VALUE_SUCCESS:
            answer = _VALUE_SUCCESS[status].format(basis=_MF_BASIS[data_mode])
            if data_mode == "observed":
                answer += _OBSERVED_PRICE_NOTE
        elif status == "optimal" and price_status == "incomplete":
            answer += _PRICE_INCOMPLETE
        if missing_data and status == "infeasible":
            answer = _MISSING_DATA
        if missing_detail and status == "unknown":
            answer = _MISSING_DETAIL
        if budget_stretch is not None and status == "infeasible":
            answer += _STRETCH_INFEASIBLE
        if status in ("optimal", "feasible"):
            if player.get("rules"):
                answer += _RULE_NOTE
            if player.get("focus"):
                answer += _FOCUS_NOTE
            if team_color:
                answer += _TEAM_COLOR_NOTE
        body = {**payload, "status": status, "code": code, "answer": answer}
        if status == "infeasible" and adjusted:
            body["answer"] += _ADJUSTMENT_NOTE
        if status == "infeasible" and diagnosis is not None:
            # 진단 기한이 먼저 지나면 투영이 쓸 원래 답을 함께 넘긴다.
            deadline = diagnosis.valid_until
            body["diagnosis"] = diagnosis.payload()
            body["diagnosis_fallback"] = dict(
                answer=body["answer"],
                presentation_version=payload["presentation_version"],
                valid_until=None if deadline is None else deadline.isoformat(),
            )
            note = _diagnosis_note(diagnosis, payload["conditions"]["salary_cap"])
            body["answer"] = answer + note + (_ADJUSTMENT_NOTE if adjusted else "")
            body["presentation_version"] = diagnosis_presentation_spec(
                payload["presentation_version"]
            )["presentation_version"]
        if status == "optimal" and tie is not None:
            body["tie"] = tie
        if status not in ("optimal", "feasible"):
            body["squad"] = None
        return CodePresentation(_canonical(body))

    if result.error:
        return finish("internal_error", "extraction_error")
    try:
        if not isinstance(result.normalization, ConditionNormalizationResult):
            raise ValueError
        normalized = ConditionNormalizationResult.model_validate(
            result.normalization.model_dump()
        )
    except ValueError:
        return finish("internal_error", "invalid_normalization")
    payload["issues"] = [issue.model_dump(mode="json") for issue in normalized.issues]
    payload["normalizer_version"] = normalized.normalizer_version
    payload["supported"] = normalized.supported.model_dump(mode="json")
    if normalized.issues:
        if (
            normalized.status != "needs_clarification"
            or normalized.conditions is not None
        ):
            return finish("internal_error", "invalid_normalization")
        return finish("needs_clarification")
    if normalized.status != "ready" or normalized.conditions is None:
        return finish("internal_error", "invalid_normalization")
    values = normalized.conditions.model_dump(mode="json")
    payload["conditions"] = {
        **values,
        "price_cap": str(values["price_cap"]),
        "salary_cap": str(values["salary_cap"]),
    }
    if budget_stretch is not None:
        payload["conditions"]["budget_stretch"] = budget_stretch
    build = result.build
    if build is None or build.normalization != normalized or build.engine is None:
        return finish("internal_error", "inconsistent_build")
    try:
        engine = EngineResult.model_validate(build.engine.model_dump())
        price_status = engine.price_optimization_status
        payload["engine_version"] = engine.engine_version
        snapshot = build.snapshot
        if (
            not isinstance(snapshot, RequestSnapshot)
            or engine.snapshot_id != snapshot.snapshot_id
            or engine.method != "cp_sat"
            # 요청 방식과 엔진 목적이 같아야 한다. v1 출력은 OVR 전용이다.
            or engine.objective != objective
            or engine.status == "greedy_failed"
        ):
            raise ValueError
        contents = snapshot.to_dict()
        if contents["query"].get("budget_stretch") != budget_stretch:
            raise ValueError
        player = contents["query"].get("player") or {}
        if player:
            payload["presentation_version"] = player_presentation_spec()[
                "presentation_version"
            ]
        if player.get("rules"):
            payload["conditions"]["player_rules"] = player["rules"]
        if player.get("focus"):
            payload["conditions"]["focus"] = player["focus"]
        adjustments = contents["query"].get("adjustments")
        if adjustments:
            adjusted = True
            payload["conditions"]["adjustments"] = text_form(adjustments)
            payload["presentation_version"] = adjustments_presentation_spec(
                payload["presentation_version"]
            )["presentation_version"]
        team_color = "team_color_basis" in contents["metadata"]
        if team_color:
            payload["presentation_version"] = team_color_presentation_spec(
                payload["presentation_version"]
            )["presentation_version"]
        if budget_stretch is not None:
            payload["presentation_version"] = budget_stretch_presentation_spec(
                payload["presentation_version"]
            )["presentation_version"]
        if engine.status in ("internal_error", "data_expired"):
            return finish(engine.status)
        if multi_factor:
            pinned = contents["metadata"]["objective"]
            policy_id = pinned["policy"]["policy_id"]
            payload["objective"] = dict(
                id=GK_PRIORITY,
                policy=dict(
                    policy_id=policy_id,
                    version=pinned["policy_version"],
                    status=pinned["policy"]["status"],
                ),
                stages=[],
            )
        elif stat_mode:
            pinned = contents["metadata"]["objective"]
            payload["objective"] = dict(
                id=STAT_SCORE,
                policy=dict(
                    policy_id=STAT_POLICY_ID,
                    version=pinned["objective_version"],
                    status=pinned["status"],
                ),
                stages=[],
            )
        t0 = datetime.fromisoformat(contents["query"]["t0"])
        prepared = prepare_snapshot(snapshot, when=t0)
        query = prepared.query.model_dump(mode="json")
        if any(query[key] != value for key, value in values.items()):
            raise ValueError
        if any(
            row.source != source
            for candidate in prepared.candidates
            for row in (
                candidate.observations.player_card,
                candidate.observations.card_salary,
                candidate.observations.card_price,
                candidate.observations.team_color,
                *(
                    (candidate.observations.reinforce_stats,)
                    if candidate.observations.reinforce_stats is not None
                    else ()
                ),
            )
        ):
            raise ValueError
        payload["snapshot"] = {
            "id": snapshot.snapshot_id,
            "t0": query["t0"],
            "valid_until": contents["metadata"]["valid_until"],
        }
        counts = Counter(candidate.slot for candidate in prepared.candidates)
        if stat_mode and engine.status == "unknown":
            missing_detail = any(
                row["reason"] == "missing_detail" for row in contents["exclusions"]
            )
            if missing_detail:
                payload["presentation_version"] = missing_detail_presentation_spec()[
                    "presentation_version"
                ]
        if (multi_factor or stat_mode) and engine.status == "infeasible":
            empty = {s for s in FORMATION_SLOTS[query["formation"]] if not counts[s]}
            missing_data = any(
                row["slot"] in empty and row["reason"] == "missing_feature"
                for row in contents["exclusions"]
            )
            if missing_data:
                payload["presentation_version"] = missing_data_presentation_spec()[
                    "presentation_version"
                ]
        payload["coverage"] = [
            {"slot": slot, "count": counts[slot]}
            for slot in FORMATION_SLOTS[prepared.query.formation]
        ]
        if engine.status in ("optimal", "feasible"):
            if engine.validation is None or not engine.validation.valid:
                raise ValueError
            selection = SquadSelection(
                snapshot_id=snapshot.snapshot_id,
                picks=tuple(
                    SquadPick(
                        spid=p.spid, slot=p.slot, reinforce_level=p.reinforce_level
                    )
                    for p in engine.validation.players
                ),
            )
            report = validate_squad(snapshot, selection, when=t0)
            if not report.valid or report != engine.validation:
                raise ValueError
            payload["squad"] = _squad_payload(
                report,
                prepared.query.formation,
                prepared,
                rules=player.get("rules"),
                scored=multi_factor or stat_mode,
            )
            if budget_stretch is not None:
                over = over_budget(
                    report.total_price
                    if report.purchase_price is None
                    else report.purchase_price,
                    prepared.query.price_cap,
                )
                if over is not None:
                    payload["squad"]["over_budget"] = over
            if build.tie is not None:
                if (
                    engine.status != "optimal"
                    or objective != "ovr"
                    or budget_stretch is not None
                ):
                    raise ValueError
                tie = _tie_payload(
                    build.tie,
                    snapshot,
                    prepared,
                    prepared.query.formation,
                    t0=t0,
                    rules=player.get("rules"),
                )
                if build.tie.status == "found":
                    stat_scores = _tie_stat_scores(
                        prepared,
                        prepared.query.formation,
                        report,
                        build.tie.validation,
                    )
                    if stat_scores is not None:
                        tie["stat_scores"] = stat_scores
            reached = report.total_ovr
            if team_color:
                reached = report.team_color_ovr
                payload["ovr_basis"] = "team_color"
            if value_mode:
                top = engine.max_ovr
                if top is None or not top - OVR_CONCESSION <= reached <= top:
                    raise ValueError
                payload["objective"] = dict(
                    id=OVR_VALUE,
                    policy=None,
                    stages=[],
                    value=dict(max_ovr=top, concession=OVR_CONCESSION),
                )
            if multi_factor:
                payload["objective"]["stages"] = [
                    stage.model_dump(mode="json") for stage in engine.objective_stages
                ]
        elif engine.validation is not None:
            raise ValueError
    except SnapshotExpired:
        return finish("data_expired")
    except (ValueError, TypeError, KeyError, SnapshotError):
        payload["snapshot"] = None
        return finish("internal_error", "inconsistent_snapshot_or_validation")
    if not callable(clock):
        raise TypeError("출력 직전 응답 시계를 명시해야 합니다.")
    # 자료 재검증·합계 대조·표 구성을 마친 뒤에만 최종 기한을 확인한다.
    checked = snapshot.check_response(clock())
    payload["evaluated_at"] = checked["evaluated_at"]
    if checked["status"] == "data_expired":
        return finish("data_expired")
    diagnosis = build.diagnosis
    if diagnosis is not None:
        if engine.status != "infeasible":
            return finish("internal_error", "inconsistent_diagnosis")
        deadline = diagnosis.valid_until
        if deadline is not None and (
            datetime.fromisoformat(checked["evaluated_at"]) >= deadline
        ):
            diagnosis = None
    return finish(engine.status)
