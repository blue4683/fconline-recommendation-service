"""web-agent.v2의 동점 비교 응답을 합성 리그의 관측 실행 형식으로 검증한다.

모든 카드에 1 BP 싼 같은 능력치의 다른 시즌 카드를 더해 최저 비용 조합이 생기게 한다.
"""

import copy
from datetime import timedelta
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from test_observed_agent_api import SOURCE, write_run
from test_schema import OBSERVED
from test_synthetic_material import config
from test_web_agent_v2 import body, final, make_service, post

from FRS.agent.material import generate_synthetic_material
from FRS.api import agent_app
from FRS.api.agent_contract import WebFinalV2
from FRS.core.squad_recommend import build as builder

SINGLE = SOURCE.replace("5강,11강", "5강")


def with_cheaper_twins(feet=True):
    records = generate_synthetic_material(config()).to_dict()["records"]
    for index, row in enumerate(records["cards"]):
        row.update(
            left_foot=1 + index % 5,
            right_foot=5,
            height=170 + index % 20,
            weight=65 + index % 15,
            physical="가상체형_A",
        )
    for name, rows in records.items():
        twins = copy.deepcopy(rows)
        for row in twins:
            row["spid"] += 1_000_000
            if name == "cards":
                row["season_id"] += 1
                if not feet:
                    row["left_foot"] = None
            elif name == "prices":
                row["price"] -= 1
        rows.extend(twins)
    return records


def served(tmp_path_factory, feet=True):
    root = write_run(tmp_path_factory.mktemp("twins"), with_cheaper_twins(feet))
    return make_service(root)


@pytest.fixture(scope="module")
def service(tmp_path_factory):
    return served(tmp_path_factory)


def answered(service, message=SINGLE, objective="ovr", contract="web-agent.v2"):
    data = body(objective, contract, message)
    if contract == "web-agent.v1":
        data.pop("objective", None)
    return final(post(service, data))[1]


@pytest.fixture(scope="module")
def found(service):
    return answered(service)


@pytest.mark.parametrize("message", [SINGLE, SOURCE])
def test_cheaper_squad_with_the_same_ovr_is_shown_beside_the_base(service, message):
    result = answered(service, message)
    assert result["status"] == "optimal"
    tie, squad = result["tie"], result["squad"]
    assert tie["status"] == "found"
    other = tie["squad"]
    if "ovr_basis" in result["objective"]:
        assert other["team_color"]["total_ovr"] == squad["team_color"]["total_ovr"]
    else:
        assert other["total_ovr"] == squad["total_ovr"]
    assert int(other["total_price"]) < int(squad["total_price"])
    assert [r["slot"] for r in other["rows"]] == [r["slot"] for r in squad["rows"]]
    scores = tie["stat_scores"]
    assert scores["policy"]["status"] == "experimental"
    assert [r["slot"] for r in scores["slots"]] == [r["slot"] for r in squad["rows"]]
    # 같은 능력치의 카드이므로 점수도 같다.
    assert scores["base"] == scores["lowest_cost"]


def test_stat_scores_are_left_out_when_a_card_cannot_be_scored(tmp_path_factory):
    result = answered(served(tmp_path_factory, feet=False))
    assert result["tie"]["status"] == "found"
    assert set(result["tie"]) == {"status", "squad"}


def test_only_the_ovr_objective_and_v2_carry_a_comparison(service):
    for objective in ("ovr_value", "gk_priority_multi_factor"):
        result = answered(service, objective=objective)
        assert result["status"] == "optimal" and "tie" not in result
    result = answered(service, contract="web-agent.v1")
    assert result["status"] == "optimal" and "tie" not in result


@pytest.mark.parametrize(
    "name, patched",
    [
        # 추천 계산에 이미 60초를 넘게 썼다.
        ("monotonic", dict(side_effect=[0.0, 61.0])),
    ],
)
def test_original_answer_survives_a_skipped_comparison(service, found, name, patched):
    with patch.object(builder, name, **patched):
        result = answered(service)
    assert result["tie"] == dict(status="unchecked")
    assert result["squad"] == found["squad"] and result["answer"] == found["answer"]


def test_server_log_names_only_the_status(service):
    with patch.object(agent_app, "log_event") as logged:
        answered(service)
    entries = [c for c in logged.call_args_list if c.args == ("tie",)]
    assert [sorted(c.kwargs) for c in entries] == [["app", "request_id", "status"]]
    assert entries[0].kwargs["status"] == "found"


def test_expired_data_drops_the_comparison(service):
    captured = []
    project = agent_app.project_result

    def keep(*args, **kwargs):
        captured.append(project(*args, **kwargs))
        return captured[-1]

    with patch.object(agent_app, "project_result", keep):
        answered(service)
    gone = captured[0].to_dict(clock=lambda: OBSERVED + timedelta(days=400))
    assert gone["status"] == "data_expired" and gone["squad"] is None
    assert "tie" not in gone


def test_contract_rejects_a_forged_comparison(found):
    WebFinalV2.model_validate(found)

    def rejected(change):
        forged = copy.deepcopy(found)
        change(forged)
        with pytest.raises(ValidationError):
            WebFinalV2.model_validate(forged)

    rejected(lambda f: f.pop("tie"))
    rejected(lambda f: f["tie"].update(status="same"))
    rejected(lambda f: f["tie"].pop("squad"))
    rejected(lambda f: f["tie"]["squad"].update(total_ovr=1))
    rejected(lambda f: f["tie"]["squad"].update(total_price="1"))
    # 기본 스쿼드와 같은 비용이면 비교가 아니다.
    rejected(lambda f: f["tie"].update(squad=f["squad"]))
    rejected(lambda f: f["tie"]["stat_scores"].update(lowest_cost="0.00"))
    rejected(lambda f: f["tie"]["stat_scores"]["slots"].reverse())
    # 비교 스쿼드도 기본 스쿼드와 같은 검사를 받는다.
    rejected(lambda f: f["tie"]["squad"]["rows"].reverse())
