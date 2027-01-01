"""web-agent.v2의 예산 10% 확장 요청을 합성 리그의 관측 실행 형식으로 검증한다."""

import copy
from datetime import timedelta
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from test_schema import OBSERVED
from test_web_agent_v2 import body, final, make_service, post, processed  # noqa: F401

from FRS.api import agent_app
from FRS.api.agent_contract import WebFinalV2

CHEAP = "예산 1만, 급여 315, 리버풀, 4-2-3-1, 5강,11강으로 구성해줘."
# 가장 비싼 11명을 사고도 남는 예산.
RICH = CHEAP.replace("1만", "1000조")


@pytest.fixture(scope="module")
def service(processed):  # noqa: F811
    return make_service(processed)


def request(message, objective="ovr", contract="web-agent.v2", **extra):
    data = body(objective, contract, message)
    if contract == "web-agent.v1":
        data.pop("objective", None)
    return {**data, **extra}


def answered(service, message, stretch=True, **extra):
    if stretch:
        extra["budget_stretch"] = 10
    return final(post(service, request(message, **extra)))[1]


def priced(price_cap):
    return CHEAP.replace("1만", f"{price_cap}BP")


@pytest.fixture(scope="module")
def minimum(service):
    """확장 없이 증명한 최소 필요 예산."""
    return int(answered(service, CHEAP, stretch=False)["diagnosis"]["min_price"])


@pytest.fixture(scope="module")
def edge(minimum):
    """110%가 최소 필요 예산에 닿는 가장 작은 예산."""
    price_cap = -(-minimum * 100 // 110)
    assert price_cap * 110 // 100 >= minimum > (price_cap - 1) * 110 // 100
    assert price_cap < minimum
    return price_cap


@pytest.fixture(scope="module")
def stretched(service, edge):
    return answered(service, priced(edge))


def test_stretch_goes_over_the_entered_budget_and_says_how_much(
    service, stretched, edge, minimum
):
    assert answered(service, priced(edge), stretch=False)["status"] == "infeasible"
    assert stretched["status"] == "optimal" and "tie" not in stretched
    conditions, squad = stretched["conditions"], stretched["squad"]
    assert conditions["budget_stretch"] == 10
    assert conditions["price_cap"] == str(edge)
    paid = int(squad["total_price"])
    assert minimum <= paid <= edge * 110 // 100
    over = squad["over_budget"]
    assert int(over["amount"]) == paid - edge
    tenths = -(-(paid - edge) * 1000 // edge)
    assert over["percent"] == f"{tenths // 10}.{tenths % 10}"
    assert f"{paid - edge:,} BP({over['percent']}%) 넘습니다" in stretched["answer"]
    assert "110%" in stretched["answer"]


def test_one_bp_below_the_stretched_minimum_is_infeasible(service, edge, minimum):
    result = answered(service, priced(edge - 1))
    assert result["status"] == "infeasible" and result["squad"] is None
    assert result["conditions"]["budget_stretch"] == 10
    assert result["diagnosis"] == dict(reason="budget", min_price=str(minimum))
    assert "110%까지 넓혀" in result["answer"]


def test_ample_budget_keeps_the_ovr_and_takes_the_cheapest_squad(service):
    base = answered(service, RICH, stretch=False)
    result = answered(service, RICH)
    assert result["status"] == "optimal"
    assert "over_budget" not in result["squad"] and "tie" not in result
    assert "넘지 않습니다" in result["answer"]
    assert result["versions"]["presentation"] != base["versions"]["presentation"]

    def reached(found, squad):
        if "ovr_basis" in found["objective"]:
            return squad["team_color"]["total_ovr"]
        return squad["total_ovr"]

    assert reached(result, result["squad"]) == reached(base, base["squad"])
    cheapest = base["tie"].get("squad", base["squad"])
    assert result["squad"]["total_price"] == cheapest["total_price"]
    # 확장이 아닌 요청에는 새 항목이 없다.
    assert "budget_stretch" not in base["conditions"]
    assert "over_budget" not in base["squad"]


def test_owned_cards_make_the_overage_a_purchase_amount(service):
    base = answered(service, RICH, stretch=False)
    cheapest = base["tie"].get("squad", base["squad"])
    mine = max(cheapest["rows"], key=lambda row: int(row["price"]))
    owned = dict(
        owned=[dict(spid=mine["spid"], reinforce_level=mine["reinforce_level"])]
    )
    plain = answered(service, CHEAP, stretch=False, adjustments=owned)
    minimum = int(plain["diagnosis"]["min_price"])
    price_cap = -(-minimum * 100 // 110)
    result = answered(service, priced(price_cap), adjustments=owned)
    assert result["status"] == "optimal"
    squad = result["squad"]
    purchase = int(squad["purchase_price"])
    assert purchase < int(squad["total_price"])
    assert int(squad["over_budget"]["amount"]) == purchase - price_cap


@pytest.mark.parametrize(
    "changes",
    [
        dict(objective="ovr_value"),
        dict(objective="stat_score"),
        dict(objective="gk_priority_multi_factor"),
        dict(contract="web-agent.v1"),
    ],
)
def test_stretch_with_another_objective_or_contract_is_rejected(service, changes):
    response = post(service, request(RICH, budget_stretch=10, **changes))
    assert response.status_code == 422


@pytest.mark.parametrize("value", [5, 11, "10", True, 10.5, None])
def test_only_the_integer_ten_is_accepted(service, value):
    response = post(service, request(RICH, budget_stretch=value))
    assert response.status_code == 422


def test_server_log_says_only_that_the_request_was_stretched(service, edge):
    def records(stretch):
        with patch.object(agent_app, "log_event") as logged:
            answered(service, priced(edge), stretch=stretch)
        return [c.kwargs for c in logged.call_args_list if c.args == ("request",)]

    (plain,), (wide,) = records(False), records(True)
    assert "budget_stretch" not in plain and wide["budget_stretch"] is True
    assert set(wide) - set(plain) == {"budget_stretch"}


def test_expired_data_shows_no_amount_or_squad(service, edge):
    captured = []
    project = agent_app.project_result

    def keep(*args, **kwargs):
        captured.append(project(*args, **kwargs))
        return captured[-1]

    with patch.object(agent_app, "project_result", keep):
        answered(service, priced(edge))
    gone = captured[0].to_dict(clock=lambda: OBSERVED + timedelta(days=400))
    assert gone["status"] == "data_expired" and gone["squad"] is None
    assert "BP" not in gone["answer"]
    assert "over_budget" not in str(gone)


def test_contract_rejects_a_forged_stretch_result(service, stretched, edge):
    WebFinalV2.model_validate(stretched)

    def forged(change):
        data = copy.deepcopy(stretched)
        change(data)
        with pytest.raises(ValidationError):
            WebFinalV2.model_validate(data)

    over = stretched["squad"]["over_budget"]
    forged(lambda d: d["squad"].pop("over_budget"))
    forged(
        lambda d: d["squad"]["over_budget"].update(amount=str(int(over["amount"]) + 1))
    )
    forged(lambda d: d["squad"]["over_budget"].update(percent="99.9"))
    forged(lambda d: d["conditions"].pop("budget_stretch"))
    forged(lambda d: d["conditions"].update(price_cap=str(edge // 2)))
    forged(lambda d: d["objective"].update(id="ovr_value"))
    forged(lambda d: d.update(tie=dict(status="same")))
    base = answered(service, RICH, stretch=False)
    data = copy.deepcopy(base)
    data["squad"]["over_budget"] = dict(amount="1", percent="0.1")
    with pytest.raises(ValidationError):
        WebFinalV2.model_validate(data)
