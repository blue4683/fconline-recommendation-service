"""모델 없는 선택기, 넓힌 표현(C2)과 agent-health.v3를 합성 입력으로 검증한다."""

import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_schema import OBSERVED
from test_synthetic_agent_api import parsed

from FRS.agent.candidate_selection import decode_selection
from FRS.agent.candidates import canonical_request, prepare_candidates
from FRS.agent.ollama_selection import OllamaIDSelector
from FRS.agent.rule_phrasing import decide
from FRS.agent.rule_selection import RuleIDSelector
from FRS.api.agent_app import create_agent_app
from FRS.api.agent_runtime import (
    HEALTH_SCHEMA,
    HEALTH_SCHEMA_V3,
    AgentService,
    AgentSettings,
    ModelVerification,
    build_service,
)
from FRS.core.request_normalization import normalize_conditions
from FRS.evaluation.corpus import EvaluationCase, load_cases
from FRS.schema.scope import ROOT

BASE = dict(
    price_cap="예산 1조",
    team_color="리버풀",
    formation="4-2-3-1",
    allowed_reinforcements="8강",
)
EXPECTED = dict(
    price_cap=10**12,
    salary_cap=315,
    team_color="리버풀",
    formation="4-2-3-1",
    allowed_reinforcements=(8,),
)


def sentence(separator=", ", tail="", **changes):
    return separator.join({**BASE, **changes}.values()) + tail


def interpret(message):
    preparation = prepare_candidates(message, fixed_salary_cap=315)
    decision = decide(message, preparation, data_mode=None)
    if decision is not None and decision.kind == "run":
        # 정형 경로가 읽지 못한 문장은 모델 없는 규칙 경로가 읽는다(계약 §6).
        result = normalize_conditions(
            decision.request, decision.evidence, fixed_salary_cap=315
        )
        return result.conditions, result.issues
    if preparation.issues:
        return None, preparation.issues
    request, evidence = canonical_request(preparation.registry)
    # 규칙 선택 결과도 모델 응답과 같은 검증을 통과해야 한다.
    decode_selection(
        message, preparation.registry, RuleIDSelector().select(preparation.registry)
    )
    result = normalize_conditions(request, evidence, fixed_salary_cap=315)
    return result.conditions, result.issues


@pytest.mark.parametrize(
    "message,changes",
    [
        (sentence(team_color="뮌헨"), dict(team_color="바이에른 뮌헨")),
        (sentence(team_color="바이에른"), dict(team_color="바이에른 뮌헨")),
        (sentence(formation="4231"), {}),
        (sentence(formation="4123"), dict(formation="4-1-2-3")),
        (sentence(formation="4222"), dict(formation="4-2-2-2")),
        (
            sentence(allowed_reinforcements="8강 이상"),
            dict(allowed_reinforcements=(8, 9, 10, 11)),
        ),
        (
            sentence(allowed_reinforcements="8강 이하"),
            dict(allowed_reinforcements=(5, 6, 7, 8)),
        ),
        (
            sentence(allowed_reinforcements="8강부터 10강"),
            dict(allowed_reinforcements=(8, 9, 10)),
        ),
        (sentence(price_cap="예산은 1조"), {}),
        (sentence(price_cap="1조 이하"), {}),
        (sentence(price_cap="예산 1조 이하"), {}),
        # 2026-12-29 계약 §6부터 받는 표현이다. 이전에는 되물었다.
        (sentence(price_cap="1조"), {}),
        (sentence(price_cap="예산을 1조"), {}),
        (sentence(tail=" 짜줘"), {}),
        (sentence(tail=" 부탁해"), {}),
        (sentence(tail="로 짜줘"), {}),
        (sentence(tail="으로 짜줘."), {}),
        (sentence(tail=" 스쿼드 추천해줘"), {}),
        (sentence(tail=", 스쿼드 추천해줘."), {}),
        (sentence(formation="4231", tail="로 스쿼드 추천해줘", separator="/"), {}),
        (sentence(" "), {}),
        (sentence("/"), {}),
        (sentence("\n"), {}),
        (
            "예산은 1,000억 뮌헨 4231 5강, 7강 급여 315",
            dict(
                price_cap=10**11,
                team_color="바이에른 뮌헨",
                allowed_reinforcements=(5, 7),
            ),
        ),
        (
            "예산 1조 5천억 바이에른 뮌헨 4-2-3-1 8강으로 구성해줘",
            dict(price_cap=15 * 10**11, team_color="바이에른 뮌헨"),
        ),
    ],
)
def test_accepted_expressions_appear_as_canonical_conditions(message, changes):
    conditions, issues = interpret(message)
    assert not issues
    assert conditions.model_dump() == {**EXPECTED, **changes}


@pytest.mark.parametrize(
    "message,code,shown",
    [
        # 클럽·포메이션: 표에 없는 별칭은 추측하지 않는다.
        (sentence(team_color="뮌헨 제외"), "unrecognized_context", "뮌헨 제외"),
        (sentence(team_color="바뮌"), "unrecognized_context", "바뮌"),
        (sentence(formation="4330"), "unrecognized_context", "4330"),
        (sentence(formation="4-3-3"), "unsupported_formation", None),
        (sentence(formation="42310"), "unrecognized_context", "42310"),
        # 강화
        (
            sentence(allowed_reinforcements="4강 이상"),
            "unsupported_reinforcement",
            None,
        ),
        (
            sentence(allowed_reinforcements="12강 이하"),
            "unsupported_reinforcement",
            None,
        ),
        (sentence(allowed_reinforcements="10강부터 8강"), "reversed_range", None),
        (
            sentence(allowed_reinforcements="8강부터"),
            "unrecognized_context",
            "8강부터",
        ),
        (
            sentence(allowed_reinforcements="8강 이상부터"),
            "unrecognized_context",
            "8강 이상부터",
        ),
        (sentence(allowed_reinforcements="8강 정도"), "unrecognized_context", "정도"),
        (sentence(allowed_reinforcements="8 이상"), "unrecognized_context", "8 이상"),
        # 예산
        (sentence(price_cap="1조 이상"), "unrecognized_context", "1조 이상"),
        (sentence(price_cap="300 이하"), "unrecognized_context", "300 이하"),
        (sentence(price_cap="예산은 약 1조"), "ambiguous_amount", None),
        (sentence(price_cap="예산 1조 내외"), "ambiguous_amount", None),
        (sentence(" ", price_cap="예산 1조 내외"), "unrecognized_context", "내외"),
        (sentence(" ", price_cap="예산 1조 5000"), "unrecognized_context", "5000"),
        # 어미
        (sentence(tail="로 짜줘 빨리"), "unrecognized_context", "빨리"),
        (sentence(tail=", 로 짜줘"), "unrecognized_context", "로 짜줘"),
        ("스쿼드 추천해줘", "unrecognized_context", "스쿼드 추천해줘"),
        # 남는 글자와 구분자
        (sentence(" ", tail=" 살라 빼고"), "unrecognized_context", "살라 빼고"),
        (sentence(tail=", 살라 빼고"), "unrecognized_context", "살라 빼고"),
        (
            sentence(" ", team_color="리버풀 말고 첼시"),
            "unrecognized_context",
            "말고",
        ),
        (sentence("|"), "ambiguous_amount", None),
        (sentence(" ", tail=" | 빨리"), "unrecognized_context", "| 빨리"),
        (sentence(" // "), "empty_context", None),
    ],
)
def test_ambiguous_or_leftover_text_is_asked_back(message, code, shown):
    conditions, issues = interpret(message)
    assert conditions is None
    assert code in [issue.code for issue in issues]
    if shown is not None:
        assert any(shown in issue.message for issue in issues)


def test_repeated_values_in_one_sentence_still_conflict():
    conditions, issues = interpret(sentence(" ", tail=" 10강"))
    assert conditions is None
    assert [issue.code for issue in issues] == ["conflicting_values"]


def rule_settings(**changes):
    return AgentSettings(
        run_id="synthetic-test",
        observed_at=OBSERVED,
        model="qwen3:8b",
        seed=123,
        members_per_family=3,
        selector="rule",
        **changes,
    )


@pytest.fixture(scope="module")
def rule_service():
    return build_service(
        rule_settings(),
        clock=lambda: OBSERVED,
        verifier=Mock(side_effect=AssertionError("모델 상태 요청 금지")),
    )


@pytest.fixture
def no_model(monkeypatch):
    calls = Mock(side_effect=AssertionError("모델 호출 금지"))
    monkeypatch.setattr(OllamaIDSelector, "sample", calls)
    monkeypatch.setattr("FRS.agent.ollama_selection.local_chat", calls)
    return calls


def request_body(message, contract="web-agent.v1"):
    body = dict(contract_version=contract, request_id="rule-1", message=message)
    if contract == "web-agent.v2":
        body["objective"] = "ovr"
    return body


@pytest.mark.parametrize("contract", ["web-agent.v1", "web-agent.v2"])
@pytest.mark.parametrize(
    "message",
    [
        "예산 6조, 리버풀, 4-2-3-1, 5강으로 구성해줘",
        "예산은 6조 리버풀 4231 8강 이상 스쿼드 추천해줘",
        "6조 이하/뮌헨/4222/8강부터 10강 로 짜줘",
    ],
)
def test_formulaic_sentences_reach_a_squad_with_zero_model_calls(
    rule_service, no_model, contract, message
):
    with TestClient(
        create_agent_app(service_factory=lambda: rule_service, clock=lambda: OBSERVED)
    ) as client:
        response = client.post(
            "/recommend/squad/stream", json=request_body(message, contract)
        )
    final = parsed(response)[-1]["payload"]
    assert final["status"] == "optimal" and len(final["squad"]["rows"]) == 11
    for key in ("model", "model_digest", "selector"):
        assert final["versions"][key] == "unused"
    assert final["versions"]["web_contract"] == contract
    no_model.assert_not_called()


def test_missing_budget_is_asked_without_a_model(rule_service, no_model):
    with TestClient(
        create_agent_app(service_factory=lambda: rule_service, clock=lambda: OBSERVED)
    ) as client:
        response = client.post(
            "/recommend/squad/stream", json=request_body("뮌헨 4231 8강")
        )
    final = parsed(response)[-1]["payload"]
    assert final["status"] == "needs_clarification"
    assert [issue["field"] for issue in final["issues"]] == ["price_cap"]
    no_model.assert_not_called()


def test_health_v3_in_rule_mode_has_no_model(rule_service):
    with TestClient(
        create_agent_app(service_factory=lambda: rule_service, clock=lambda: OBSERVED)
    ) as client:
        response = client.get("/health")
    body = response.json()
    assert response.status_code == 200
    assert set(body) == {
        "schema_version",
        "status",
        "reason",
        "data_mode",
        "selector",
        "model",
        "material",
        "busy",
    }
    assert body["schema_version"] == HEALTH_SCHEMA_V3 == "agent-health.v3"
    assert (body["status"], body["reason"], body["selector"], body["model"]) == (
        "ready",
        None,
        "rule",
        None,
    )
    with pytest.raises(ValueError):
        rule_service.health(OBSERVED, schema=HEALTH_SCHEMA)


def test_model_selector_defaults_to_v3_and_can_express_v2(rule_service):
    settings = AgentSettings(
        **{**rule_settings().model_dump(), "selector": "ollama"}
        | {"model_digest": "a" * 64}
    )
    service = AgentService(
        settings,
        rule_service.material,
        OllamaIDSelector("qwen3:8b"),
        ModelVerification("qwen3:8b", "a" * 64, OBSERVED, "synthetic-test"),
    )
    v2 = service.health(OBSERVED, schema=HEALTH_SCHEMA)
    v3 = service.health(OBSERVED)
    assert v2["schema_version"] == HEALTH_SCHEMA == "agent-health.v2"
    assert "selector" not in v2
    assert v3 == {**v2, "schema_version": HEALTH_SCHEMA_V3, "selector": "ollama"}


def test_rule_mode_refuses_a_model_selector_or_verification(rule_service):
    with pytest.raises(ValueError):
        AgentService(
            rule_service.settings,
            rule_service.material,
            OllamaIDSelector("qwen3:8b"),
            None,
        )
    with pytest.raises(ValueError):
        AgentService(
            rule_service.settings,
            rule_service.material,
            RuleIDSelector(),
            ModelVerification("qwen3:8b", "a" * 64, OBSERVED, "synthetic-test"),
        )


def test_selector_setting_controls_whether_a_digest_is_required(monkeypatch):
    with pytest.raises(ValidationError):
        AgentSettings(**{**rule_settings().model_dump(), "selector": "ollama"})
    monkeypatch.setattr("FRS.api.agent_runtime.load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("AGENT_DATA_MODE", "")
    monkeypatch.setenv("AGENT_MATERIAL_SOURCE", "")
    monkeypatch.setenv("AGENT_RUN_ID", "synthetic-test")
    monkeypatch.setenv("AGENT_OBSERVED_AT", OBSERVED.isoformat())
    monkeypatch.setenv("AGENT_MODEL_DIGEST", "")
    monkeypatch.setenv("AGENT_SELECTOR", "rule")
    assert AgentSettings.from_env().model_digest is None
    monkeypatch.setenv("AGENT_SELECTOR", "")
    assert AgentSettings.from_env().selector == "rule"
    for value in ("ollama", "latest"):
        monkeypatch.setenv("AGENT_SELECTOR", value)
        with pytest.raises(ValidationError):
            AgentSettings.from_env()


def cases_v2():
    path = ROOT / "FRS/evaluation/cases.v2.json"
    changed = {
        case["case_id"]: EvaluationCase.model_validate_json(json.dumps(case))
        for case in json.loads(path.read_text(encoding="utf-8"))["cases"]
    }
    return [changed.get(case.case_id, case) for case in load_cases()], set(changed)


def test_rule_selector_on_the_w6_sentences_with_the_new_version_of_changed_ones():
    cases, changed = cases_v2()
    assert changed == {"U04"} and len(cases) == 25
    called = 0
    for case in cases:
        preparation = prepare_candidates(case.original)
        if case.stage == "prepare":
            assert preparation.issues, case.case_id
            continue
        assert not preparation.issues, case.case_id
        called += 1
        decode_selection(
            case.original,
            preparation.registry,
            RuleIDSelector().select(preparation.registry),
        )
        request, evidence = canonical_request(preparation.registry)
        assert normalize_conditions(request, evidence).conditions == case.conditions, (
            case.case_id
        )
    assert called == 17
