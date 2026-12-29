"""자유 문장 인용 경로를 대역 모델로 검증한다. 실제 모델·Ollama 요청은 없다."""

import json
from unittest.mock import Mock

import httpx2
import pytest
from fastapi.testclient import TestClient
from test_schema import OBSERVED
from test_synthetic_agent_api import parsed

from FRS.agent.candidate_graph import CandidateSquadAgent
from FRS.agent.candidates import prepare_candidates
from FRS.agent.ollama_transport import OllamaExtractionError
from FRS.agent.quote_extraction import (
    OllamaQuoteExtractor,
    QuoteResponseError,
    decode_quotes,
    needs_free_text,
    quote_spec,
)
from FRS.agent.rule_selection import RuleIDSelector
from FRS.api.agent_app import create_agent_app
from FRS.api.agent_runtime import AgentSettings, ModelVerification, build_service
from FRS.core.request_normalization import normalize_conditions

# 규칙 경로는 단독 '까지'를 받지 않으므로 모델 인용 경로로 간다.
FREE = "리버풀로 4231 짜줘, 예산은 6조까지 8강 이상"
QUOTES = dict(
    team_color=["리버풀"],
    formation=["4231"],
    price_cap=["6조"],
    allowed_reinforcements=["8강 이상"],
)


def response(**quotes):
    body = dict.fromkeys(
        (
            "price_cap",
            "salary_cap",
            "team_color",
            "formation",
            "allowed_reinforcements",
            "unsupported",
        ),
        [],
    )
    return json.dumps({**body, **quotes}, ensure_ascii=False)


def decode(original, **quotes):
    return decode_quotes(original, response(**quotes))


def conditions(decoded):
    assert not decoded.issues, decoded.issues
    result = normalize_conditions(
        decoded.request, decoded.evidence, fixed_salary_cap=315
    )
    return result.conditions, result.issues


def test_quotes_become_values_through_the_existing_parsers():
    value, issues = conditions(decode(FREE, **QUOTES))
    assert not issues
    assert value.model_dump() == dict(
        price_cap=6 * 10**12,
        salary_cap=315,
        team_color="리버풀",
        formation="4-2-3-1",
        allowed_reinforcements=(8, 9, 10, 11),
    )


@pytest.mark.parametrize(
    "tail,shown",
    [
        (" 살라 빼고", "살라 빼고"),
        (" 그리고 살라는 제외해줘", "살라는 제외해줘"),
        (" 반 다이크 꼭 넣어줘", "반 다이크 꼭 넣어줘"),
        (" 수비 빠른 선수로", "수비 빠른 선수로"),
        (" 안 짜줘", "안"),
        (" 말고 첼시", "말고 첼시"),
        (" 2조", "2조"),
    ],
)
def test_text_the_model_omits_is_never_dropped(tail, shown):
    decoded = decode(FREE + tail, **QUOTES)
    assert [issue.code for issue in decoded.issues] == ["leftover"]
    assert shown in decoded.issues[0].message


@pytest.mark.parametrize(
    "original,quotes,shown",
    [
        ("리버풀 제외 4231 6조 이하 8강", {}, "제외"),
        ("리버풀 4231 약 6조 8강", {}, "약"),
        ("리버풀 4231 6조 정도 8강", {}, "정도"),
        ("리버풀 4231 6조 이상 8강", {}, "이상"),
        ("리버풀 4231 6조 8강 이상", {"allowed_reinforcements": ["8강"]}, "이상"),
        ("리버풀 4231 6조 8강까지", {}, "까지"),
        ("리버풀 4231 급여 6조 8강", {}, "급여"),
        ("맨리버풀 4231 6조 8강", {}, "맨"),
        ("리버풀 4231 16조 8강", {}, "1"),
        ("리버풀 4231 6조~7조 8강", {"price_cap": ["6조", "7조"]}, "~"),
    ],
)
def test_words_that_change_the_meaning_are_asked_back(original, quotes, shown):
    base = dict(
        team_color=["리버풀"],
        formation=["4231"],
        price_cap=["6조"],
        allowed_reinforcements=["8강"],
    )
    decoded = decode(original, **{**base, **quotes})
    assert any(shown in issue.message for issue in decoded.issues)


def test_invented_and_flagged_quotes_are_asked_back():
    decoded = decode(FREE, **{**QUOTES, "price_cap": ["7조"]})
    assert "quote_not_found" in [issue.code for issue in decoded.issues]
    flagged = decode(FREE + " 살라 빼고", **QUOTES, unsupported=["살라 빼고"])
    assert [issue.code for issue in flagged.issues] == ["unsupported"]
    invented = decode(FREE, **QUOTES, unsupported=["없는 말"])
    assert [issue.code for issue in invented.issues] == ["unsupported"]
    assert "없는 말" not in invented.issues[0].message


def test_missing_or_unparseable_values_are_reported_by_the_parsers():
    value, issues = conditions(
        decode(
            "리버풀 4231 8강 짜줘",
            **{**QUOTES, "price_cap": [], "allowed_reinforcements": ["8강"]},
        )
    )
    assert value is None
    assert [(i.field, i.code) for i in issues] == [("price_cap", "missing_condition")]
    original = "리버풀 4-3-3 6조 8강"
    value, issues = conditions(
        decode(
            original,
            **{**QUOTES, "formation": ["4-3-3"], "allowed_reinforcements": ["8강"]},
        )
    )
    assert value is None and issues[0].code == "unsupported_formation"
    value, issues = conditions(decode("스쿼드 짜줘"))
    assert value is None and len(issues) == 4


@pytest.mark.parametrize("raw", ["", "{}", "[]", '{"price_cap": "6조"}', None])
def test_malformed_response_is_rejected(raw):
    with pytest.raises(QuoteResponseError):
        decode_quotes(FREE, raw)


def test_only_unreadable_sentences_are_model_targets():
    def target(message):
        return needs_free_text(prepare_candidates(message, fixed_salary_cap=315))

    assert target(FREE)
    for message in (
        "예산 6조, 리버풀, 4-2-3-1, 8강",
        "예산 6조, 리버풀, 4-3-3, 8강",
        "예산 6조, 리버풀, 4-2-3-1",
        "예산 6조, 리버풀, 4-2-3-1, 12강",
        "",
    ):
        assert not target(message), message


def test_ollama_extractor_sends_one_local_request_and_returns_content():
    calls = []

    def handle(request):
        calls.append((request.url.path, json.loads(request.content)))
        return httpx2.Response(
            200,
            json=dict(
                model="qwen3:8b",
                done=True,
                done_reason="stop",
                message=dict(role="assistant", content=response(**QUOTES)),
            ),
        )

    extractor = OllamaQuoteExtractor("qwen3:8b", transport=httpx2.MockTransport(handle))
    assert extractor.extract_quotes(FREE) == response(**QUOTES)
    ((path, body),) = calls
    assert path == "/api/chat"
    assert json.loads(body["messages"][1]["content"]) == {"original": FREE}


def settings(selector):
    return AgentSettings(
        run_id="synthetic-test",
        observed_at=OBSERVED,
        model="qwen3:8b",
        model_digest="a" * 64 if selector == "ollama" else None,
        selector=selector,
        seed=123,
        members_per_family=3,
    )


def build(selector):
    return build_service(
        settings(selector),
        clock=lambda: OBSERVED,
        verifier=lambda cfg, clock: ModelVerification(
            cfg.model, cfg.model_digest, clock(), "synthetic-test"
        ),
    )


@pytest.fixture(scope="module")
def built():
    return build("ollama")


@pytest.fixture
def calls(monkeypatch):
    """대역 모델. 전송 지점을 막고 인용 응답만 돌려준다."""
    calls = Mock(return_value=response(**QUOTES))
    monkeypatch.setattr(
        OllamaQuoteExtractor, "extract_quotes", lambda self, o: calls(o)
    )
    monkeypatch.setattr(
        "FRS.agent.ollama_selection.local_chat",
        Mock(side_effect=AssertionError("실제 모델 호출 금지")),
    )
    return calls


def post(service, message, contract="web-agent.v1"):
    body = dict(contract_version=contract, request_id="free-1", message=message)
    if contract == "web-agent.v2":
        body["objective"] = "ovr"
    with TestClient(
        create_agent_app(service_factory=lambda: service, clock=lambda: OBSERVED)
    ) as client:
        return parsed(client.post("/recommend/squad/stream", json=body))[-1]


def test_configuration_decides_whether_a_model_path_exists(built):
    assert isinstance(built.selector, RuleIDSelector)
    assert isinstance(built.quote_extractor, OllamaQuoteExtractor)
    assert build("rule").quote_extractor is None


@pytest.mark.parametrize("contract", ["web-agent.v1", "web-agent.v2"])
def test_free_text_reaches_a_squad_through_quotes(built, calls, contract):
    final = post(built, FREE, contract)["payload"]
    assert final["status"] == "optimal" and len(final["squad"]["rows"]) == 11
    assert final["conditions"]["allowed_reinforcements"] == [8, 9, 10, 11]
    assert final["versions"]["model"] == "qwen3:8b"
    assert final["versions"]["selector"] == quote_spec()["quote_version"]
    assert final["versions"]["selection"] == "unused"
    calls.assert_called_once_with(FREE)


def test_formulaic_sentences_never_reach_the_model(built, calls):
    final = post(built, "예산 6조, 리버풀, 4-2-3-1, 5강")["payload"]
    assert final["status"] == "optimal"
    assert final["versions"]["model"] == "unused"
    calls.assert_not_called()


def test_omitted_exclusion_blocks_the_recommendation(built, calls):
    final = post(built, FREE + " 살라 빼고")["payload"]
    assert final["status"] == "needs_clarification" and final["squad"] is None
    assert final["versions"]["model"] == "qwen3:8b"
    (issue,) = final["issues"]
    assert issue["code"] == "free_text.leftover" and "살라 빼고" in issue["message"]


@pytest.mark.parametrize(
    "failure",
    [
        OllamaExtractionError("connection_error", stop=True),
        OllamaExtractionError("deadline", stop=True),
        "not json",
    ],
)
def test_failing_model_shows_input_examples_without_recommending(
    built, calls, failure, capsys
):
    if isinstance(failure, str):
        calls.return_value = failure
    else:
        calls.side_effect = failure
    event = post(built, FREE)
    final = event["payload"]
    assert event["type"] == "final"
    assert final["status"] == "needs_clarification" and final["squad"] is None
    assert final["versions"]["model"] == "unused"
    assert final["issues"][-1]["code"] == "free_text.unavailable"
    assert "예: 예산" in final["issues"][-1]["message"]
    logged = capsys.readouterr().err
    reason = "invalid_quote_response" if isinstance(failure, str) else failure.code
    assert "free_text_failed" in logged and reason in logged
    assert "리버풀" not in logged
    calls.assert_called_once()


def test_model_off_shows_input_examples(calls):
    final = post(build("rule"), FREE)["payload"]
    assert final["status"] == "needs_clarification" and final["squad"] is None
    assert any("예: 예산" in issue["message"] for issue in final["issues"])
    calls.assert_not_called()


def test_graph_without_extractor_keeps_the_previous_outcome():
    result = CandidateSquadAgent(
        RuleIDSelector(), material=None, batches=None, clock=None
    ).run(FREE, t0=OBSERVED)
    assert result.outcome == "input_issues" and result.quoted is None
