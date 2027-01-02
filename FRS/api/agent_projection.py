"""내부 결과를 웹 필드로 투영한다. 준비 사유의 출처/응답 기한을 보존한다."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime

from pydantic import ValidationError

from FRS.agent.candidate_graph import CandidateRunResult, candidate_agent_spec
from FRS.agent.candidate_selection import selection_spec
from FRS.agent.candidates import (
    candidate_spec,
    canonical,
    canonical_request,
    prepare_candidates,
)
from FRS.agent.graph import agent_spec
from FRS.agent.presentation import (
    adjustments_presentation_spec,
    budget_stretch_presentation_spec,
    diagnosis_presentation_spec,
    missing_data_presentation_spec,
    multi_factor_presentation_spec,
    ovr_value_presentation_spec,
    player_presentation_spec,
    present_agent_result,
    presentation_spec,
    stat_score_policy,
    stat_score_presentation_spec,
    team_color_presentation_spec,
)
from FRS.agent.quote_extraction import (
    MODEL_ISSUE_PREFIX,
    decode_quotes,
    fallback_issue,
    needs_free_text,
    quote_spec,
)
from FRS.agent.rule_phrasing import (
    VALUE_OBJECTIVE_MESSAGE,
    decide,
    exclude_phrasing_spec,
)
from FRS.api.agent_contract import WEB_CONTRACT, WEB_CONTRACT_V2, WebFinal, WebFinalV2
from FRS.core.request_normalization import (
    SupportedConditions,
    conditions_spec,
    normalize_conditions,
    supported_clubs,
)
from FRS.core.squad_recommend.adjustments import adjustments_spec
from FRS.core.squad_recommend.objective import (
    GK_PRIORITY,
    OVR_VALUE,
    MultiFactorObjective,
    OvrValueObjective,
)
from FRS.core.squad_recommend.snapshot import RequestSnapshot, budget_stretch_spec
from FRS.core.squad_recommend.stat_score import STAT_SCORE, StatScoreObjective
from FRS.core.team_color import basis_applies, rules_version, squad_team_color

ERROR_MESSAGES = {
    "selection_provider_error": "조건 추출 모델을 사용할 수 없습니다. 잠시 후 새 요청을 보내 주세요.",
    "invalid_selection": "모델의 조건 선택 응답을 검증하지 못했습니다.",
    "candidate_set_mismatch": "모델 응답의 요청 근거가 일치하지 않습니다.",
    "invalid_context_selection": "모델 응답의 문맥 선택을 검증하지 못했습니다.",
    "unknown_candidate": "모델이 알 수 없는 조건 후보를 선택했습니다.",
    "duplicate_candidate": "모델이 같은 조건 후보를 중복 선택했습니다.",
    "field_mismatch": "모델이 조건 후보를 다른 항목에 배정했습니다.",
    "incomplete_coverage": "모델 응답에서 조건 후보가 누락됐습니다.",
    "invalid_registry": "요청의 조건 근거를 검증하지 못했습니다.",
    "internal_error": "처리 중 오류가 발생해 추천을 반환하지 않습니다.",
    "request_deadline": "응답 기한을 초과해 추천을 반환하지 않습니다.",
}
# 수집 오류. v1 투영 사양(응답의 버전 값)에 넣지 않는다.
COLLECTION_MESSAGES = {
    "price_unavailable": "지금 가격을 확인할 수 없어 추천을 만들지 못했습니다.",
    "crawl_limit_reached": (
        "오늘 확인할 수 있는 횟수를 모두 썼습니다. 내일 다시 요청해 주세요."
    ),
    "crawl_timeout": (
        "가격을 확인하는 데 시간이 걸리고 있습니다. 잠시 뒤 다시 요청해 주세요."
    ),
}
_LAST_CHECKED = " 마지막 가격 확인은 {}입니다."
_CHECKED_PATTERN = (
    re.escape(COLLECTION_MESSAGES["price_unavailable"] + " 마지막 가격 확인은 ")
    + r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}\(KST\)"
    + re.escape("입니다.")
)


def _safe_error(body):
    if set(body) != {"code", "message"}:
        return False
    code, message = body["code"], body["message"]
    if code in ERROR_MESSAGES:
        return message == ERROR_MESSAGES[code]
    if message == COLLECTION_MESSAGES.get(code):
        return True
    return (
        code == "price_unavailable"
        and re.fullmatch(_CHECKED_PATTERN, message) is not None
    )


def collection_outcome(code, last_checked=None):
    message = COLLECTION_MESSAGES[code]
    if last_checked is not None and code == "price_unavailable":
        message += _LAST_CHECKED.format(last_checked)
    return WebOutcome("error", canonical(dict(code=code, message=message)))


CLARIFY = "필수 조건과 안내된 사유를 확인하고 완전한 요청을 다시 입력해 주세요."
EXPIRED = "자료가 만료되어 추천을 반환하지 않습니다."
DATA_MODES = ("synthetic", "observed")
_PREPARATION_KINDS = {
    **dict.fromkeys(
        (
            "invalid_text",
            "source_too_long",
            "invalid_unicode",
            "empty_source",
            "context_limit",
            "candidate_limit",
            "empty_context",
            "unrecognized_context",
            "amount_too_long",
            "empty_amount",
            "invalid_syntax",
            "invalid_number",
            "unit_order",
            "missing_unit",
            "missing_coefficient",
            "fractional_bp",
            "amount_out_of_range",
            "invalid_salary",
            "salary_out_of_range",
            "reversed_range",
            "invalid_reinforcement_syntax",
        ),
        "invalid",
    ),
    "unsupported_reinforcement": "unsupported",
    "unsupported_formation": "unsupported",
    "unsupported_club": "unsupported",
    "ambiguous_amount": "ambiguous",
    "fixed_salary_cap": "unsupported",
}
_RULE_KINDS = {
    "leftover": "unsupported",
    "weak_foot_form": "ambiguous",
    "repeated_condition": "ambiguous",
    "player_conditions_unsupported": "unsupported",
    "weak_foot_synthetic": "unsupported",
    "focus_requires_stat_score": "unsupported",
    "value_objective": "unsupported",
    "ambiguous_player": "ambiguous",
    "pin_button": "unsupported",
    "owned_button": "unsupported",
    "too_many_exclusions": "invalid",
}
_QUOTE_KINDS = {
    "quote_not_found": "invalid",
    "unsupported": "unsupported",
    "leftover": "unsupported",
}


def projection_spec():
    spec = dict(
        version=1,
        web_contract=WEB_CONTRACT,
        output=WebFinal.model_json_schema(),
        preparation_kinds=dict(_PREPARATION_KINDS),
        errors=dict(ERROR_MESSAGES),
        messages=dict(clarification=CLARIFY, expiry=EXPIRED),
        data_modes=list(DATA_MODES),
        quote_version=quote_spec()["quote_version"],
        presentation_version=presentation_spec()["presentation_version"],
        candidate_version=candidate_spec()["candidate_version"],
        selection_version=selection_spec()["selection_version"],
        final_expiry="after_dto_validation_and_serialization_before_returning_bytes",
        selection_provenance="explicit_execution_metadata_not_inferred_from_presentation",
    )
    return {**spec, "projection_version": hashlib.sha256(canonical(spec)).hexdigest()}


def projection_v2_spec():
    """v2 투영 사양. v1 projection_spec과 응답 bytes는 바꾸지 않는다."""
    spec = dict(
        version=1,
        base=projection_spec()["projection_version"],
        web_contract=WEB_CONTRACT_V2,
        output=WebFinalV2.model_json_schema(),
        objectives=["ovr", GK_PRIORITY, STAT_SCORE, OVR_VALUE],
        ovr_value_presentation=ovr_value_presentation_spec()["presentation_version"],
        value_objective_guide=VALUE_OBJECTIVE_MESSAGE,
        exclude_phrasing=exclude_phrasing_spec()["phrasing_version"],
        adjustments=adjustments_spec(),
        adjustments_presentation=adjustments_presentation_spec(
            presentation_spec()["presentation_version"]
        )["presentation_version"],
        multi_factor_presentation=multi_factor_presentation_spec()[
            "presentation_version"
        ],
        stat_score_presentation=stat_score_presentation_spec()["presentation_version"],
        missing_data_presentation=missing_data_presentation_spec()[
            "presentation_version"
        ],
        objective_source="service_pinned_policy_cross_checked_with_snapshot",
        team_color_rules=rules_version(),
        team_color_objective=team_color_presentation_spec(
            presentation_spec()["presentation_version"]
        )["presentation_version"],
        player_presentation=player_presentation_spec()["presentation_version"],
        rule_kinds=dict(_RULE_KINDS),
        expiry="data_expired_drops_squad_and_stage_summary",
        diagnosis_presentation=diagnosis_presentation_spec(
            presentation_spec()["presentation_version"]
        )["presentation_version"],
        diagnosis_expiry="dropped_with_original_answer_after_its_observation_deadline",
        tie="lowest_paid_price_at_the_same_reference_ovr_on_the_same_snapshot",
        tie_stat_scores=stat_score_policy(),
        budget_stretch=budget_stretch_spec(),
        budget_stretch_presentation=budget_stretch_presentation_spec(
            presentation_spec()["presentation_version"]
        )["presentation_version"],
    )
    return {**spec, "projection_version": hashlib.sha256(canonical(spec)).hexdigest()}


_OBJECTIVE_IDS = {
    type(None): "ovr",
    MultiFactorObjective: GK_PRIORITY,
    StatScoreObjective: STAT_SCORE,
    OvrValueObjective: OVR_VALUE,
}
_FINAL = {WEB_CONTRACT: WebFinal, WEB_CONTRACT_V2: WebFinalV2}


@dataclass(frozen=True)
class SelectionProvenance:
    model: str
    digest: str
    selector_version: str

    def __post_init__(self):
        if self.model != "qwen3:8b" or any(
            not isinstance(v, str) or re.fullmatch(r"[0-9a-f]{64}", v) is None
            for v in (self.digest, self.selector_version)
        ):
            raise ValueError("명시한 데모 모델 실행 출처가 필요합니다.")


@dataclass(frozen=True)
class WebOutcome:
    kind: str
    _payload: bytes
    _snapshot: RequestSnapshot | None = None
    contract: str = WEB_CONTRACT
    # 진단이 있으면 그 기한이 지난 뒤 돌려줄 원래 답.
    _fallback: dict | None = None

    def encode_payload(self, *, clock):
        if type(self._payload) is not bytes:
            raise TypeError("불변 웹 payload bytes가 필요합니다.")
        body = json.loads(self._payload)
        if self.kind == "error":
            if not _safe_error(body):
                raise ValueError("안전한 기술 오류가 필요합니다.")
            return canonical(body)
        if self.kind != "final":
            raise ValueError("알 수 없는 종료 종류입니다.")
        final = _FINAL[self.contract]
        body = final.model_validate(body).model_dump(mode="json")
        encoded = canonical(body)
        if "diagnosis" in body and (self._snapshot is None or self._fallback is None):
            raise ValueError("진단 결과의 원래 근거가 없습니다.")
        if self._snapshot is not None:
            if (
                body["snapshot"] is None
                or body["snapshot"]["id"] != self._snapshot.snapshot_id
            ):
                raise ValueError("웹 결과와 스냅샷이 일치하지 않습니다.")
            # DTO 검증/JSON 직렬화까지 끝낸 다음 응답 시계를 읽는다.
            checked = self._snapshot.check_response(clock())
            if checked["status"] == "data_expired":
                body.update(status="data_expired", squad=None, answer=EXPIRED)
                if self.contract == WEB_CONTRACT_V2:
                    body["objective"]["stages"] = []
                    body["objective"].pop("value", None)
                    body.pop("diagnosis", None)
                    body.pop("tie", None)
                return canonical(final.model_validate(body).model_dump(mode="json"))
            deadline = (self._fallback or {}).get("valid_until")
            if "diagnosis" in body and deadline is not None:
                when = datetime.fromisoformat(checked["evaluated_at"])
                if when >= datetime.fromisoformat(deadline):
                    # 예산을 푼 관측만 만료됐다. 원래 해 없음 답은 그대로 유효하다.
                    body.pop("diagnosis")
                    body["answer"] = self._fallback["answer"]
                    body["versions"]["presentation"] = self._fallback[
                        "presentation_version"
                    ]
                    return canonical(final.model_validate(body).model_dump(mode="json"))
        elif body["status"] in ("optimal", "feasible"):
            raise ValueError("성공 결과의 원래 스냅샷이 없습니다.")
        return encoded

    def to_dict(self, *, clock):
        return json.loads(self.encode_payload(clock=clock))


def error_outcome(code="internal_error"):
    if code not in ERROR_MESSAGES:
        code = "internal_error"
    return WebOutcome("error", canonical(dict(code=code, message=ERROR_MESSAGES[code])))


def project_result(
    original,
    result,
    *,
    clock,
    provenance=None,
    material_id=None,
    data_mode="synthetic",
    fixed_salary_cap=None,
    contract=WEB_CONTRACT,
    objective=None,
    free_rules=False,
    adjustments=None,
    names=None,
    budget_stretch=None,
    unpriced_cards=0,
):
    """복구/모델 호출 없이 원문-준비-도메인 결과의 결합을 검사한다.

    objective는 v2 요청이 고른 점수 목적(서비스가 고정한 정책)이며 v1과 OVR은 None이다.
    """
    try:
        if data_mode not in DATA_MODES:
            raise ValueError("명시한 자료 모드가 필요합니다.")
        if contract not in _FINAL or (
            contract == WEB_CONTRACT
            and (
                objective is not None
                or adjustments is not None
                or budget_stretch is not None
            )
        ):
            raise ValueError("요청 계약과 방식이 일치하지 않습니다.")
        if type(objective) not in _OBJECTIVE_IDS:
            raise ValueError("서비스가 고정한 점수 목적이 필요합니다.")
        return _project(
            original,
            result,
            clock=clock,
            provenance=provenance,
            material_id=material_id,
            data_mode=data_mode,
            fixed_salary_cap=fixed_salary_cap,
            contract=contract,
            objective=objective,
            free_rules=free_rules,
            adjustments=adjustments,
            names=names,
            budget_stretch=budget_stretch,
            unpriced_cards=unpriced_cards,
        )
    except (ValueError, TypeError, KeyError, ValidationError):
        return error_outcome()


def _issue(prefix, issue, kind):
    return dict(
        field=issue.field,
        kind=kind,
        code=f"{prefix}.{issue.code}",
        message=issue.message,
        occurrence=None,
    )


def _unchecked_cards(snapshot):
    """상세를 확인하지 못해 뺀 카드 수."""
    return len(
        {
            row["spid"]
            for row in snapshot.to_dict()["exclusions"]
            if row["reason"] == "missing_detail"
        }
    )


def _final(body, snapshot, *, contract, objective, presented=None):
    """v1은 기존 DTO로, v2는 방식·점수 필드를 더한 DTO로 검증한다."""
    if contract == WEB_CONTRACT:
        final = WebFinal.model_validate(body)
        return WebOutcome("final", canonical(final.model_dump(mode="json")), snapshot)
    pinned = (presented or {}).get("objective")
    objective_id = _OBJECTIVE_IDS[type(objective)]
    policy = None
    if objective_id == STAT_SCORE:
        policy = stat_score_policy(objective.body_trait)
    elif objective_id == GK_PRIORITY:
        policy = dict(
            policy_id=objective.policy.policy_id,
            version=objective.policy.version,
            status=objective.policy.status,
        )
    if objective_id == "ovr" and pinned is not None:
        raise ValueError("OVR 요청에 점수 방식 결과가 섞였습니다.")
    # 스냅샷에 고정된 정책이 서비스 정책과 다르면 결과를 쓰지 않는다.
    if pinned is not None and (pinned["id"], pinned["policy"]) != (
        objective_id,
        policy,
    ):
        raise ValueError("스냅샷 정책과 서비스 정책이 다릅니다.")
    body["versions"] = {
        **body["versions"],
        "web_contract": WEB_CONTRACT_V2,
        "projection": projection_v2_spec()["projection_version"],
    }
    body["objective"] = dict(
        id=objective_id,
        policy=policy,
        stages=[] if pinned is None else pinned["stages"],
    )
    if pinned is not None and "value" in pinned:
        body["objective"]["value"] = pinned["value"]
    if (presented or {}).get("ovr_basis"):
        body["objective"]["ovr_basis"] = presented["ovr_basis"]
    if (presented or {}).get("diagnosis"):
        body["diagnosis"] = presented["diagnosis"]
    tie = (presented or {}).get("tie")
    if tie is not None:
        scores = tie.get("stat_scores")
        if scores is not None and scores["policy"] != stat_score_policy():
            raise ValueError("비교 점수 정책이 서비스 정책과 다릅니다.")
        body["tie"] = tie
    for squad in (body["squad"], None if tie is None else tie.get("squad")):
        if squad is None:
            continue
        for row in squad["rows"]:
            row.setdefault("score_units", None)
            row.setdefault("score", None)
        squad.setdefault("total_score_units", None)
        squad.setdefault("total_score", None)
        squad["gk_ovr"] = sum(r["raw_ovr"] for r in squad["rows"] if r["slot"] == "GK")
        squad["outfield_ovr"] = squad["total_ovr"] - squad["gk_ovr"]
        colored = squad_team_color(
            body["conditions"]["team_color"],
            [(r["reinforce_level"], r["raw_ovr"]) for r in squad["rows"]],
        )
        if colored is not None:
            squad["team_color"], bonuses = colored
            for row, bonus in zip(squad["rows"], bonuses):
                row["team_color_bonus"] = bonus
                row["team_color_ovr"] = row["raw_ovr"] + bonus
    final = WebFinalV2.model_validate(body)
    return WebOutcome(
        "final",
        canonical(final.model_dump(mode="json")),
        snapshot,
        WEB_CONTRACT_V2,
        (presented or {}).get("diagnosis_fallback"),
    )


def _project(
    original,
    result,
    *,
    clock,
    provenance,
    material_id,
    data_mode,
    fixed_salary_cap,
    contract,
    objective,
    free_rules,
    adjustments,
    names,
    budget_stretch,
    unpriced_cards,
):
    if (
        type(result) is not CandidateRunResult
        or result.adapter_version
        != candidate_agent_spec(fixed_salary_cap=fixed_salary_cap)["adapter_version"]
    ):
        raise ValueError("결과 wrapper가 일치하지 않습니다.")
    preparation = prepare_candidates(original, fixed_salary_cap=fixed_salary_cap)
    if preparation != result.preparation:
        raise ValueError("원문/준비 결과가 일치하지 않습니다.")
    versions = dict(
        web_contract=WEB_CONTRACT,
        projection=projection_spec()["projection_version"],
        preparation=preparation.candidate_version,
        selection="unused",
        adapter=result.adapter_version,
        normalizer="unused",
        graph="unused",
        engine="unused",
        presentation="unused",
        material="unused",
        model="unused",
        model_digest="unused",
        selector="unused",
    )
    if provenance is not None and type(provenance) is not SelectionProvenance:
        raise ValueError("실행 출처가 올바르지 않습니다.")

    def _clarification(issues, versions):
        body = dict(
            status="needs_clarification",
            conditions=None,
            issues=issues,
            supported=SupportedConditions(
                clubs=supported_clubs(fixed_salary_cap),
                required_fields=conditions_spec(fixed_salary_cap=fixed_salary_cap)[
                    "required_fields"
                ],
            ).model_dump(mode="json"),
            squad=None,
            snapshot=None,
            versions=versions,
            answer=CLARIFY,
            narration_source="template",
            data_mode=data_mode,
        )
        return _final(body, None, contract=contract, objective=objective)

    decoded = None
    if result.quoted is not None or result.outcome == "free_text_unavailable":
        if not needs_free_text(preparation):
            raise ValueError("모델 대상이 아닌 문장의 인용 결과입니다.")
        if result.quoted is not None:
            # 원문과 인용 응답만으로 다시 계산한다.
            decoded = decode_quotes(original, result.quoted)
    if provenance is not None:
        versions_from_model = dict(
            model=provenance.model,
            model_digest=provenance.digest,
            selector=provenance.selector_version,
        )
    # 규칙 경로는 원문에서 다시 계산한다. 선수 조건은 v2 요청만 받는다.
    decision = (
        decide(
            original,
            preparation,
            data_mode=data_mode if contract == WEB_CONTRACT_V2 else None,
            objective=objective,
            names=names,
            adjustments=adjustments,
        )
        if free_rules
        else None
    )
    ruled = decision is not None and (
        decision.kind != "fail" or result.outcome == "rule_issues"
    )
    if result.ruled != ruled or (ruled and result.quoted is not None):
        raise ValueError("규칙 경로의 실행 상태가 일치하지 않습니다.")
    if result.outcome == "rule_issues":
        if (
            not ruled
            or decision.kind == "run"
            or result.agent_result is not None
            or result.error is not None
        ):
            raise ValueError("규칙 문제의 실행 상태가 일치하지 않습니다.")
        issues = [
            _issue(
                prefix,
                issue,
                (_RULE_KINDS if prefix == "rule" else _PREPARATION_KINDS)[issue.code],
            )
            for prefix, issue in decision.issues
        ]
        return _clarification(issues, versions)
    if result.outcome in ("input_issues", "free_text_unavailable", "quote_issues"):
        if (
            not preparation.issues
            or result.agent_result is not None
            or result.error is not None
            or (result.quoted is None) == (result.outcome == "quote_issues")
            or (provenance is not None and result.outcome != "quote_issues")
        ):
            raise ValueError("준비 실패의 실행 상태가 일치하지 않습니다.")
        if result.outcome == "quote_issues":
            if not decoded.issues:
                raise ValueError("인용 문제의 실행 상태가 일치하지 않습니다.")
            issues = [
                _issue(MODEL_ISSUE_PREFIX, i, _QUOTE_KINDS[i.code])
                for i in decoded.issues
            ]
            if provenance is not None:
                versions.update(versions_from_model)
        else:
            issues = [
                _issue("prepare", i, _PREPARATION_KINDS[i.code])
                for i in preparation.issues
            ]
            if result.outcome == "free_text_unavailable":
                issues.append(_issue(MODEL_ISSUE_PREFIX, fallback_issue(), "invalid"))
        return _clarification(issues, versions)
    if ruled:
        if decision.kind != "run":
            raise ValueError("되물어야 하는 규칙 결과가 실행됐습니다.")
    elif preparation.issues and (decoded is None or decoded.issues):
        raise ValueError("준비 차단 결과의 실행이 일치하지 않습니다.")
    if result.outcome == "provider_error":
        if result.agent_result is not None or result.error not in ERROR_MESSAGES:
            raise ValueError("선택 오류 결과가 일치하지 않습니다.")
        return error_outcome(result.error)
    if (
        result.outcome != "agent_result"
        or result.error is not None
        or result.agent_result is None
    ):
        raise ValueError("기존 Agent 결과가 없습니다.")
    agent = result.agent_result
    if (
        agent.graph_version
        != agent_spec(fixed_salary_cap=fixed_salary_cap)["graph_version"]
        or agent.normalization is None
    ):
        raise ValueError("그래프 출처가 일치하지 않습니다.")
    if ruled:
        request, evidence = decision.request, decision.evidence
    elif decoded is None:
        request, evidence = canonical_request(preparation.registry)
    else:
        request, evidence = decoded.request, decoded.evidence
    # 선택을 대신 수행하는 것이 아니라 이미 반환된 전체 근거의 일치만 대조한다.
    if agent.normalization != normalize_conditions(
        request, evidence, fixed_salary_cap=fixed_salary_cap
    ):
        raise ValueError("요청의 전체 출현 근거가 일치하지 않습니다.")
    player = decision.player if ruled else None
    if ruled:
        adjustments = decision.adjustments
    if agent.build is not None and agent.build.snapshot is not None:
        expected = None if player is None else player.model_dump(mode="json")
        if agent.build.snapshot.to_dict()["query"].get("player") != expected:
            raise ValueError("원문의 선수 조건과 스냅샷이 다릅니다.")
        # 지정은 원문에 없으므로 요청 값과 직접 대조한다.
        applied = None if adjustments is None else adjustments.model_dump(mode="json")
        if agent.build.snapshot.to_dict()["query"].get("adjustments") != applied:
            raise ValueError("요청의 지정과 스냅샷이 다릅니다.")
        contents = agent.build.snapshot.to_dict()
        if contents["query"].get("budget_stretch") != budget_stretch:
            raise ValueError("요청의 예산 확장과 스냅샷이 다릅니다.")
        expected = (
            contract == WEB_CONTRACT_V2
            and type(objective) in (type(None), OvrValueObjective)
            and basis_applies(
                contents["query"]["team_color"],
                contents["query"]["allowed_reinforcements"],
            )
        )
        if ("team_color_basis" in contents["metadata"]) != expected:
            raise ValueError("팀컬러 기준과 요청이 다릅니다.")
    if agent.build is not None and agent.build.adjustment_issues:
        if (
            adjustments is None
            or agent.build.snapshot is not None
            or agent.build.engine is not None
        ):
            raise ValueError("지정 문제의 실행 상태가 일치하지 않습니다.")
        issues = [
            dict(
                field="adjustments",
                kind="invalid",
                code=code,
                message=message,
                occurrence=None,
            )
            for code, message in agent.build.adjustment_issues
        ]
        return _clarification(issues, versions)
    presented = present_agent_result(
        agent,
        clock=clock,
        data_mode=data_mode,
        objective=_OBJECTIVE_IDS[type(objective)],
        budget_stretch=budget_stretch,
    ).to_dict()
    versions.update(
        selection="unused"
        if ruled or decoded is not None
        else selection_spec()["selection_version"],
        graph=agent.graph_version,
        normalizer=presented["normalizer_version"] or "unused",
        engine=presented["engine_version"] or "unused",
        presentation=presented["presentation_version"],
    )
    # 규칙 경로는 모델을 부르지 않으므로 model·selector는 unused로 남는다.
    if provenance is not None and not ruled:
        versions.update(versions_from_model)
    snapshot = None
    if agent.build is not None:
        if (
            not isinstance(material_id, str)
            or re.fullmatch(r"[0-9a-f]{64}", material_id) is None
        ):
            raise ValueError("명시 자료 ID가 필요합니다.")
        versions["material"] = material_id
        if presented["snapshot"] is not None:
            snapshot = agent.build.snapshot
    body = {
        field: presented[field]
        for field in (
            "status",
            "conditions",
            "issues",
            "supported",
            "squad",
            "snapshot",
            "answer",
            "narration_source",
            "data_mode",
        )
    }
    body["versions"] = versions
    # 일부 카드를 뺀 추천에만 알린다. v1 응답에는 싣지 않는다.
    if contract == WEB_CONTRACT_V2 and body["squad"] is not None:
        notice = dict(
            unpriced_cards=unpriced_cards,
            unchecked_cards=0 if snapshot is None else _unchecked_cards(snapshot),
        )
        notice = {name: count for name, count in notice.items() if count}
        if notice:
            body["data_notice"] = notice
    if body["supported"] is None:
        body["supported"] = SupportedConditions(
            clubs=supported_clubs(fixed_salary_cap),
            required_fields=conditions_spec(fixed_salary_cap=fixed_salary_cap)[
                "required_fields"
            ],
        ).model_dump(mode="json")
    return _final(
        body, snapshot, contract=contract, objective=objective, presented=presented
    )
