"""준비/선택 문제를 구분하고 정상 근거만 기존 요청별 그래프로 전달한다.

인용 추출기를 명시하면 규칙이 읽지 못한 문장만 모델에 보낸다. 없으면 모델 경로가 없다.
"""

import hashlib
from dataclasses import dataclass
from typing import Literal

from langsmith import tracing_context

from FRS.agent.candidate_selection import (
    CandidateSelectionError,
    CandidateSelector,
    decode_selection,
    selection_spec,
)
from FRS.agent.candidates import (
    CandidatePreparation,
    canonical,
    canonical_request,
    prepare_candidates,
)
from FRS.agent.deps import AgentDependencies
from FRS.agent.extraction import ExtractionError
from FRS.agent.graph import AgentRunResult, SquadAgent, agent_spec
from FRS.agent.quote_extraction import (
    QuoteExtractor,
    decode_quotes,
    needs_free_text,
    quote_spec,
)
from FRS.agent.rule_phrasing import decide, rule_phrasing_spec
from FRS.core.request_normalization import ExtractedConditions


def candidate_agent_spec(*, fixed_salary_cap=None):
    spec = dict(
        version=1,
        selection_version=selection_spec()["selection_version"],
        graph_version=agent_spec(fixed_salary_cap=fixed_salary_cap)["graph_version"],
        preparation_issues="stop_before_selector_context_material_clock_engine",
        provider_error="safe_error_no_retry_or_fallback",
        valid_selection="fixed_evidence_into_existing_squad_agent",
        interpretation="canonical_request_after_validated_selection",
        state="single_request_without_mutable_binding_history",
        http_contract=False,
        builtin_model_transport=False,
        free_text="quotes_only_for_unreadable_input_with_explicit_extractor",
        quote_version=quote_spec()["quote_version"],
        rule_phrasing="explicit_opt_in_for_unreadable_input_before_quote_extractor",
        rule_version=rule_phrasing_spec()["rule_version"],
        tracing="disabled_around_selector_and_graph",
    )
    return {**spec, "adapter_version": hashlib.sha256(canonical(spec)).hexdigest()}


@dataclass(frozen=True)
class CandidateRunResult:
    adapter_version: str
    outcome: Literal[
        "input_issues",
        "rule_issues",
        "free_text_unavailable",
        "quote_issues",
        "provider_error",
        "agent_result",
    ]
    preparation: CandidatePreparation
    agent_result: AgentRunResult | None = None
    error: str | None = None
    stages: tuple[str, ...] = ()
    quoted: str | None = None  # 모델의 인용 응답. 투영이 원문과 다시 대조한다.
    ruled: bool = False  # 규칙 경로의 결과. 투영이 원문에서 다시 계산한다.


@dataclass(frozen=True)
class _FixedExtractor:
    original: str
    extracted: ExtractedConditions

    def extract(self, original):
        if original != self.original:
            raise ExtractionError("요청 원문이 달라졌습니다.")
        return ExtractedConditions.model_validate(self.extracted.model_dump())


class CandidateSquadAgent:
    def __init__(
        self,
        selector: CandidateSelector,
        *,
        material,
        batches,
        clock,
        fixed_salary_cap=None,
        objective=None,
        quote_extractor: QuoteExtractor | None = None,
        free_rules: bool = False,
        player_data_mode: str | None = None,
        adjustments=None,
        names=None,
        team_color_basis: bool = False,
        extra_checks: bool = False,
        budget_stretch: int | None = None,
    ):
        if quote_extractor is not None and not callable(
            getattr(quote_extractor, "extract_quotes", None)
        ):
            raise TypeError("인용 추출기 계약이 필요합니다.")
        self._quote_extractor = quote_extractor
        self._free_rules = free_rules
        self._player_data_mode = player_data_mode
        self._adjustments = adjustments
        self._names = names
        self._team_color_basis = team_color_basis
        self._extra_checks = extra_checks
        self._budget_stretch = budget_stretch
        if not callable(getattr(selector, "select", None)):
            raise TypeError("후보 ID selector를 명시해야 합니다.")
        self._selector, self._material = selector, material
        self._batches, self._clock = batches, clock
        self._fixed_salary_cap = fixed_salary_cap
        self._objective = objective

    def run(self, original, *, t0):
        with tracing_context(enabled=False):
            return self._run(original, t0=t0)

    def _run(self, original, *, t0):
        version = candidate_agent_spec(fixed_salary_cap=self._fixed_salary_cap)[
            "adapter_version"
        ]
        preparation = prepare_candidates(
            original, fixed_salary_cap=self._fixed_salary_cap
        )
        decision = (
            decide(
                original,
                preparation,
                data_mode=self._player_data_mode,
                objective=self._objective,
                names=self._names,
                adjustments=self._adjustments,
            )
            if self._free_rules
            else None
        )
        if decision is not None:
            if decision.kind == "run":
                result = self._graph(
                    decision.request,
                    decision.evidence,
                    t0,
                    decision.player,
                    decision.adjustments,
                )
                return CandidateRunResult(
                    version,
                    "agent_result",
                    preparation,
                    agent_result=result,
                    stages=("prepare", "rule") + result.stages,
                    ruled=True,
                )
            if decision.kind == "ask" or self._quote_extractor is None:
                return CandidateRunResult(
                    version,
                    "rule_issues",
                    preparation,
                    stages=("prepare", "rule"),
                    ruled=True,
                )
        if self._quote_extractor is not None and needs_free_text(preparation):
            return self._run_free_text(original, version, preparation, t0)
        if preparation.issues:
            return CandidateRunResult(
                version, "input_issues", preparation, stages=("prepare",)
            )
        try:
            raw = self._selector.select(preparation.registry)
        except ExtractionError:
            return CandidateRunResult(
                version,
                "provider_error",
                preparation,
                error="selection_provider_error",
                stages=("prepare", "select"),
            )
        try:
            decode_selection(original, preparation.registry, raw)
        except CandidateSelectionError as exc:
            return CandidateRunResult(
                version,
                "provider_error",
                preparation,
                error=exc.code,
                stages=("prepare", "select", "validate"),
            )
        # 선택이 전체 후보를 덮었음을 확인한 뒤 줄임 표현만 정식 표기로 바꾼다.
        request, extracted = canonical_request(preparation.registry)
        result = self._graph(request, extracted, t0, None, self._adjustments)
        return CandidateRunResult(
            version,
            "agent_result",
            preparation,
            agent_result=result,
            stages=("prepare", "select", "validate") + result.stages,
        )

    def _run_free_text(self, original, version, preparation, t0):
        try:
            raw = self._quote_extractor.extract_quotes(original)
            decoded = decode_quotes(original, raw)
        except ExtractionError:
            # 재시도·추측 없이 정형 입력을 안내한다.
            return CandidateRunResult(
                version,
                "free_text_unavailable",
                preparation,
                stages=("prepare", "quote"),
            )
        if decoded.issues:
            return CandidateRunResult(
                version,
                "quote_issues",
                preparation,
                stages=("prepare", "quote", "validate"),
                quoted=raw,
            )
        result = self._graph(
            decoded.request, decoded.evidence, t0, None, self._adjustments
        )
        return CandidateRunResult(
            version,
            "agent_result",
            preparation,
            agent_result=result,
            stages=("prepare", "quote", "validate") + result.stages,
            quoted=raw,
        )

    def _graph(self, request, extracted, t0, player, adjustments):
        graph = SquadAgent(
            AgentDependencies(
                _FixedExtractor(request, extracted),
                self._material,
                self._batches,
                self._clock,
                self._fixed_salary_cap,
                self._objective,
                player,
                adjustments,
                self._team_color_basis,
                self._extra_checks,
                self._budget_stretch,
            )
        )
        return graph.run(request, t0=t0)
