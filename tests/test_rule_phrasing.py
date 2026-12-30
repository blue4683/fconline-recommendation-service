"""정형 경로 밖 문장의 규칙 읽기, 선수 조건의 되묻기, 응답 투영을 가상 자료로 검증한다."""

import json
from dataclasses import replace
from unittest.mock import Mock

import pytest
from test_schema import OBSERVED
from test_synthetic_agent_api import (
    material,  # noqa: F401
    parsed,
)
from test_synthetic_agent_api import service as synthetic_service  # noqa: F401
from test_synthetic_material import config
from test_web_agent_v2 import body, make_service, post
from test_web_agent_v2_stat_score import processed  # noqa: F401

import FRS.api.agent_projection as projection
from FRS.agent.candidate_graph import CandidateSquadAgent
from FRS.agent.candidates import prepare_candidates
from FRS.agent.quote_extraction import OllamaQuoteExtractor, QuoteResponse
from FRS.agent.rule_phrasing import decide
from FRS.core.request_normalization import normalize_conditions
from FRS.core.squad_recommend.stat_score import StatScoreObjective
from FRS.mcp.service import MCPService

GOAL = (
    "50억으로 리버풀 4-1-2-3 8강 이하로 짜줘. 공격수는 약발 4이상만, "
    "공격수에 급여와 비용을 더 많이 사용할 것"
)
BASE = "50억 리버풀 4231 8강"
RULE = dict(group="attackers", attribute="weak_foot", min=4)


def decision(message, data_mode="observed", objective=StatScoreObjective()):
    preparation = prepare_candidates(message, fixed_salary_cap=315)
    return decide(message, preparation, data_mode=data_mode, objective=objective)


def read(message):
    found = decision(message)
    assert found.kind == "run", found.issues
    result = normalize_conditions(found.request, found.evidence, fixed_salary_cap=315)
    player = None if found.player is None else found.player.model_dump(mode="json")
    return result, player


@pytest.mark.parametrize(
    "message,formation,levels",
    [
        ("50억 리버풀 4-2-3-1 8강", "4-2-3-1", (8,)),
        ("예산: 50억 / 클럽: 리버풀 / 포메이션: 4-2-3-1 / 강화: 8강", "4-2-3-1", (8,)),
        ("리버풀 50억 4-2-3-1 5-8강", "4-2-3-1", (5, 6, 7, 8)),
        ("50억 리버풀 4231 5강부터 8강까지", "4-2-3-1", (5, 6, 7, 8)),
        ("50억 리버풀FC 4231 8카", "4-2-3-1", (8,)),
        ("50억 liverpool 4123 +8", "4-1-2-3", (8,)),
        (
            "50억인데 리버풀로 4231 8강 이하로 짜고 싶은데 가능해?",
            "4-2-3-1",
            (5, 6, 7, 8),
        ),
        ("50억이면 리버풀 4222 8강으로 맞춰줘", "4-2-2-2", (8,)),
        ("50억 리버풀 4231 8강 이면 좋겠어", "4-2-3-1", (8,)),
        ("50억 안에서 리버풀 선수들 4231 8강짜리 부탁해요", "4-2-3-1", (8,)),
    ],
)
def test_free_phrasing_is_read_without_a_model(message, formation, levels):
    result, player = read(message)
    conditions = result.conditions
    assert player is None
    assert (conditions.price_cap, conditions.team_color) == (5 * 10**9, "리버풀")
    assert (conditions.formation, conditions.allowed_reinforcements) == (
        formation,
        levels,
    )


def test_club_alias_for_bayern():
    result, _ = read("50억 바이언 4231 8강")
    assert result.conditions.team_color == "바이에른 뮌헨"


@pytest.mark.parametrize(
    "message,player",
    [
        (GOAL, dict(rules=[RULE], focus=dict(group="attackers"))),
        (f"{BASE} 공격수 약발 4 이상", dict(rules=[RULE])),
        (f"{BASE}, 공격수 약발 4만", dict(rules=[RULE])),
        (
            f"{BASE}, 공격수(2선 포함) 약발 5",
            dict(rules=[dict(RULE, group="attackers_and_second_line", min=5)]),
        ),
        (f"{BASE} 공격에 더 투자해줘", dict(focus=dict(group="attackers"))),
        (f"{BASE} 공격수에 돈을 더 써줘", dict(focus=dict(group="attackers"))),
    ],
)
def test_player_conditions_are_read_from_the_sentence(message, player):
    result, found = read(message)
    assert not result.issues and found == player


@pytest.mark.parametrize(
    "message,field",
    [("50억 리버풀 8강", "formation"), ("50억 리버풀 4231", "allowed_reinforcements")],
)
def test_missing_condition_is_asked_by_the_normalizer(message, field):
    result, _ = read(message)
    assert [(i.field, i.code) for i in result.issues] == [(field, "missing_condition")]


@pytest.mark.parametrize(
    "tail,shown",
    [
        ("살라 빼고", "살라 빼고"),
        ("말고 첼시", "말고"),
        ("키 큰 선수", "키 큰 선수"),
        ("공격수에 덜 투자", "덜"),
        ("예산 60% 이상을 공격수에 써줘", "60%"),
        ("수비수에 더 투자", "수비수"),
        ("수비수 급여 25 이하", "수비수"),
        ("공격에 더 투자하지 마", "투자하지"),
        ("공격수 약발 4 이상 빼고", "빼고"),
    ],
)
def test_leftover_text_is_never_dropped(tail, shown):
    found = decision(f"{BASE} {tail}")
    assert found.kind == "fail"
    assert any(shown in issue.message for _, issue in found.issues)


@pytest.mark.parametrize(
    "message",
    [
        "50억까지 리버풀 4231 8강",
        "50억 미만 리버풀 4231 8강",
        "약 50억 리버풀 4231 8강",
    ],
)
def test_bounds_with_unclear_meaning_are_asked(message):
    assert decision(message).kind == "fail"


@pytest.mark.parametrize(
    "tail",
    [
        "약발 4",
        "약발 4이상",
        "공격수 약발 4",
        "공격수 약발 3이하",
        "수비수 약발 4이상",
        "미드필더는 약발 5",
        "공격수 약발 4이상 공격수 약발 5",
    ],
)
def test_incomplete_or_other_weak_foot_is_asked(tail):
    found = decision(f"{BASE} {tail}")
    assert found.kind == "fail" and found.player is None
    assert {prefix for prefix, _ in found.issues} == {"rule"}
    assert "player_rules" in {issue.field for _, issue in found.issues}


@pytest.mark.parametrize(
    "data_mode,objective,codes",
    [
        (None, None, ["player_conditions_unsupported"] * 2),
        ("synthetic", None, ["weak_foot_synthetic", "focus_requires_stat_score"]),
        ("observed", None, ["focus_requires_stat_score"]),
    ],
)
def test_conditions_the_request_cannot_run_are_asked(data_mode, objective, codes):
    found = decision(GOAL, data_mode, objective)
    assert found.kind == "ask" and [i.code for _, i in found.issues] == codes


@pytest.fixture(scope="module")
def observed(processed):  # noqa: F811
    return make_service(processed)


def final(service, message, objective="stat_score", contract="web-agent.v2"):
    request = body(objective, message=message)
    if contract == "web-agent.v1":
        del request["objective"]
        request["contract_version"] = contract
    return parsed(post(service, request))[-1]["payload"]


# 가상 리그의 금액 규모에 맞춘 상한이다. 문장 형태는 목표 문장과 같다.
SQUAD = GOAL.replace("50억", "100조").replace("리버풀", "뮌헨")


def test_goal_shaped_sentence_returns_a_squad_with_weak_feet(observed):
    result = final(observed, SQUAD)
    assert result["status"] == "optimal", result["issues"]
    conditions = result["conditions"]
    assert conditions["player_rules"] == [RULE]
    assert conditions["focus"] == {"group": "attackers"}
    rows = result["squad"]["rows"]
    assert all(1 <= row["weak_foot"] <= 5 for row in rows)
    attackers = [r for r in rows if r["slot"] in ("ST", "LS", "RS", "LW", "RW")]
    assert attackers and all(row["weak_foot"] >= 4 for row in attackers)
    assert "15점" in result["answer"] and "약발" in result["answer"]
    for key in ("selection", "model", "model_digest", "selector"):
        assert result["versions"][key] == "unused"


def test_plain_sentences_carry_no_player_fields(observed):
    result = final(observed, "100조 뮌헨 4-1-2-3 8강 이하")
    assert result["status"] == "optimal", result["issues"]
    assert not {"player_rules", "focus"} & set(result["conditions"])
    assert all("weak_foot" not in row for row in result["squad"]["rows"])
    assert "15점" not in result["answer"]


@pytest.mark.parametrize(
    "objective,contract,code",
    [
        ("ovr", "web-agent.v2", "rule.focus_requires_stat_score"),
        ("stat_score", "web-agent.v1", "rule.player_conditions_unsupported"),
    ],
)
def test_unsupported_requests_ask_before_the_engine(
    observed, monkeypatch, objective, contract, code
):
    monkeypatch.setattr(
        "FRS.agent.graph.build_squad_request",
        Mock(side_effect=AssertionError("엔진 호출 금지")),
    )
    result = final(observed, SQUAD, objective, contract)
    assert result["status"] == "needs_clarification" and result["conditions"] is None
    assert code in [issue["code"] for issue in result["issues"]]


def test_synthetic_material_asks_about_weak_foot(synthetic_service):  # noqa: F811
    result = final(synthetic_service, f"{BASE} 공격수 약발 4이상", "ovr")
    assert [i["code"] for i in result["issues"]] == ["rule.weak_foot_synthetic"]


def test_rule_path_never_calls_the_model(observed, monkeypatch):
    calls = Mock(side_effect=AssertionError("모델 호출 금지"))
    monkeypatch.setattr(OllamaQuoteExtractor, "extract_quotes", calls)
    service = replace(
        observed,
        settings=observed.settings.model_copy(
            update=dict(selector="ollama", model_digest="a" * 64)
        ),
        quote_extractor=OllamaQuoteExtractor("qwen3:8b"),
    )
    for message, objective in ((SQUAD, "stat_score"), (SQUAD, "ovr")):
        result = final(service, message, objective)
        assert result["versions"]["model"] == "unused"
    calls.assert_not_called()


def test_model_response_has_no_player_fields():
    assert not {"player_rules", "focus"} & set(QuoteResponse.model_fields)


def test_mcp_keeps_asking():
    # MCP는 규칙 경로를 쓰지 않으므로 새 조건 문장은 준비 단계에서 되묻는다.
    service = MCPService(config(), clock=lambda: OBSERVED)
    try:
        assert json.loads(service.prompt(GOAL))["outcome"] == "input_issues"
    finally:
        service.close()


def run(service, message, objective, **kwargs):
    values = dict(free_rules=True, player_data_mode="observed")
    values.update(kwargs)
    return CandidateSquadAgent(
        service.selector,
        material=service.material,
        batches=service.batches,
        clock=lambda: OBSERVED,
        fixed_salary_cap=315,
        objective=objective,
        **values,
    ).run(message, t0=OBSERVED)


def project(service, message, result, objective):
    return projection.project_result(
        message,
        result,
        clock=lambda: OBSERVED,
        material_id=service.material_id,
        data_mode="observed",
        fixed_salary_cap=315,
        contract="web-agent.v2",
        objective=objective,
        free_rules=True,
    )


def test_projection_rejects_results_that_do_not_match_the_sentence(observed):
    objective = StatScoreObjective()
    good = run(observed, SQUAD, objective)
    assert project(observed, SQUAD, good, objective).kind == "final"
    # 조건 문장을 실행하지 않은 것처럼, 또는 다른 조건으로 실행한 것처럼 꾸민 결과다.
    plain = SQUAD.split(".")[0] + "."
    other = run(observed, plain, objective)
    for forged in (
        replace(good, ruled=False),
        replace(good, agent_result=other.agent_result),
        replace(good, outcome="rule_issues", agent_result=None),
    ):
        assert project(observed, SQUAD, forged, objective).kind == "error"


@pytest.mark.parametrize("message", [BASE + ", 가성비", BASE + " 가성비로 짜줘"])
def test_value_word_asks_to_choose_the_objective_on_screen(message):
    found = decision(message, objective=None)
    assert found.kind == "ask"
    ((_, issue),) = found.issues
    assert issue.code == "value_objective"
    assert "추천 방식에서 가성비를 골라" in issue.message
    # v1은 규칙 사양과 사유를 그대로 둔다.
    old = decision(message, data_mode=None, objective=None)
    assert all(i.code != "value_objective" for _, i in old.issues)
