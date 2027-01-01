"""web-agent.v2의 해 없음 진단과 v1 불변을 합성 리그의 관측 실행 형식으로 검증한다."""

from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from test_schema import OBSERVED
from test_web_agent_v2 import body, final, make_service, post, processed  # noqa: F401

from FRS.api import agent_app
from FRS.api.agent_contract import WebFinalV2
from FRS.core.squad_recommend import build as builder
from FRS.core.squad_recommend import diagnosis as module
from FRS.core.squad_recommend.diagnosis import Diagnosis

CHEAP = "예산 1만, 급여 315, 리버풀, 4-2-3-1, 5강,11강으로 구성해줘."


@pytest.fixture(scope="module")
def service(processed):  # noqa: F811
    return make_service(processed)


def answered(service, message=CHEAP, objective="ovr", contract="web-agent.v2"):
    data = body(objective, contract, message)
    if contract == "web-agent.v1":
        data.pop("objective", None)
    return final(post(service, data))[1]


@pytest.fixture(scope="module")
def infeasible(service):
    return answered(service)


def test_budget_reason_reports_an_exact_amount_that_is_just_enough(service, infeasible):
    assert infeasible["status"] == "infeasible" and infeasible["squad"] is None
    found = infeasible["diagnosis"]
    assert set(found) == {"reason", "min_price"} and found["reason"] == "budget"
    amount = int(found["min_price"])
    assert amount > 10_000
    assert f"최소 {amount:,} BP가 필요합니다" in infeasible["answer"]
    for price_cap, status in ((amount - 1, "infeasible"), (amount, "optimal")):
        again = answered(service, CHEAP.replace("1만", f"{price_cap}BP"))
        assert again["status"] == status
        assert again.get("diagnosis") == (None if status == "optimal" else found), again


@pytest.mark.parametrize("objective", ["ovr_value", "gk_priority_multi_factor"])
def test_other_objectives_report_the_same_minimum(service, infeasible, objective):
    assert (
        answered(service, objective=objective)["diagnosis"] == infeasible["diagnosis"]
    )


def test_v1_has_no_diagnosis(service):
    result = answered(service, contract="web-agent.v1")
    assert result["status"] == "infeasible" and "diagnosis" not in result
    assert "BP가 필요합니다" not in result["answer"]


def test_feasible_request_has_no_diagnosis(service):
    result = answered(service, CHEAP.replace("1만", "1조 5천억"))
    assert result["status"] == "optimal" and "diagnosis" not in result


def test_server_log_names_only_the_reason(service):
    with patch.object(agent_app, "log_event") as logged:
        answered(service)
    entries = [c for c in logged.call_args_list if c.args == ("diagnosis",)]
    assert [sorted(c.kwargs) for c in entries] == [["app", "reason", "request_id"]]
    assert entries[0].kwargs["reason"] == "budget"


@pytest.mark.parametrize(
    "target, name, patched",
    [
        (module, "build_snapshot", dict(side_effect=RuntimeError("boom"))),
        (module, "_minimize_price", dict(return_value=(None, False))),
        # 추천 계산에 이미 60초를 넘게 썼다.
        (builder, "monotonic", dict(side_effect=[0.0, 61.0])),
    ],
)
def test_original_answer_survives_a_skipped_or_failed_diagnosis(
    service, infeasible, target, name, patched
):
    with patch.object(target, name, **patched):
        result = answered(service)
    assert result["status"] == "infeasible" and "diagnosis" not in result
    assert result["answer"] in infeasible["answer"]


def outcome_of(service, message=CHEAP):
    """앱이 만든 투영 결과를 그대로 붙잡는다."""
    captured = []
    project = agent_app.project_result

    def keep(*args, **kwargs):
        captured.append(project(*args, **kwargs))
        return captured[-1]

    with patch.object(agent_app, "project_result", keep):
        answered(service, message)
    return captured[0]


def test_response_time_expiry_drops_the_diagnosis_and_its_text(service):
    outcome = outcome_of(service)
    shown = outcome.to_dict(clock=lambda: OBSERVED)
    assert shown["diagnosis"]["reason"] == "budget"
    # 예산을 푼 관측의 기한이 더 이르면 원래 해 없음 답으로 돌아간다.
    earlier = replace(
        outcome,
        _fallback={
            **outcome._fallback,
            "valid_until": (OBSERVED + timedelta(hours=1)).isoformat(),
        },
    )
    late = earlier.to_dict(clock=lambda: OBSERVED + timedelta(hours=2))
    assert late["status"] == "infeasible" and "diagnosis" not in late
    assert late["answer"] == outcome._fallback["answer"] != shown["answer"]
    assert late["versions"]["presentation"] != shown["versions"]["presentation"]


def test_expired_data_shows_no_amount(service, infeasible):
    # 예산이 아주 작으면 원래 스냅샷에는 후보가 없어 기한도 없다. 진단만 만료된다.
    far = OBSERVED + timedelta(days=400)
    gone = outcome_of(service).to_dict(clock=lambda: far)
    assert gone["status"] == "infeasible" and "diagnosis" not in gone
    assert "BP가 필요합니다" not in gone["answer"]
    # 원래 스냅샷에도 후보가 있으면 만료 응답이 된다.
    amount = int(infeasible["diagnosis"]["min_price"])
    near = outcome_of(service, CHEAP.replace("1만", f"{amount - 1}BP"))
    assert near.to_dict(clock=lambda: OBSERVED)["diagnosis"]["reason"] == "budget"
    expired = near.to_dict(clock=lambda: far)
    assert expired["status"] == "data_expired" and "diagnosis" not in expired
    assert "BP" not in expired["answer"]


def test_diagnosis_that_expired_before_presentation_is_not_shown(service):
    stale = Diagnosis("budget", OBSERVED, min_price=10**9)
    with patch.object(builder, "diagnose", return_value=stale):
        result = answered(service)
    assert result["status"] == "infeasible" and "diagnosis" not in result
    assert "BP가 필요합니다" not in result["answer"]


def test_contract_rejects_a_forged_diagnosis(infeasible):
    WebFinalV2.model_validate(infeasible)
    for changed in (
        dict(reason="budget", min_price="10000"),
        dict(reason="position", slots=["CB"]),
        dict(reason="position", slots=[]),
        dict(reason="combination", min_price="20000"),
    ):
        with pytest.raises(ValidationError):
            WebFinalV2.model_validate({**infeasible, "diagnosis": changed})
    with pytest.raises(ValidationError):
        WebFinalV2.model_validate({**infeasible, "status": "unknown"})
    without = {k: v for k, v in infeasible.items() if k != "diagnosis"}
    assert "diagnosis" not in WebFinalV2.model_validate(without).model_dump(mode="json")
