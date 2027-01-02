"""web-agent.v2의 stat_score 실험 방식(계약 §10)을 합성 리그의 관측 실행 형식으로 검증한다.

실제 관측 자료·네트워크·모델을 쓰지 않는다. 100점을 넘는 점수와 타 포지션 배치가 나오도록
가상 능력치를 올리고, ST 등록 카드의 능력치만 낮춘다.
"""

import json
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_candidate_selection import selection
from test_observed_agent_api import SOURCE, write_run
from test_schema import OBSERVED
from test_synthetic_agent_api import material, parsed  # noqa: F401
from test_synthetic_agent_api import service as synthetic_service
from test_synthetic_material import config
from test_web_agent_v2 import CONFIGURED, POLICY_PATH, body, make_service, post

import FRS.api.agent_projection as projection
from FRS.agent.candidate_graph import CandidateSquadAgent
from FRS.agent.material import generate_synthetic_material
from FRS.api.agent_app import create_agent_app
from FRS.api.agent_contract import WebFinalV2
from FRS.api.agent_projection import project_result
from FRS.api.agent_runtime import ObjectiveSettings, objectives_listing
from FRS.core.squad_recommend.objective import GK_PRIORITY
from FRS.core.squad_recommend.stat_score import StatScoreObjective, stat_score_spec
from FRS.schema.models import Position

STAT = "stat_score"
STAT_POLICY = dict(
    policy_id="stat-score",
    version=stat_score_spec()["objective_version"],
    status="experimental",
)
MISMATCH = ObjectiveSettings(POLICY_PATH, "0" * 64)


@pytest.fixture(scope="module")
def processed(tmp_path_factory):
    records = generate_synthetic_material(config()).to_dict()["records"]
    for index, row in enumerate(records["cards"]):
        registered = row["positions"][0]
        base = 10 if registered == "ST" else 140 + index % 7
        row.update(
            stats={name: base for name in row["stats"]},
            left_foot=1 + index % 5,
            right_foot=5,
            height=180,
            weight=75,
            physical="가상체형_A",
        )
        # 타 포지션 배치는 그 자리의 OVR 관측이 있어야 한다. GK와 필드는 섞지 않는다.
        if registered != "GK":
            ovr = row["position_ovr"][registered]
            row["position_ovr"] = {
                position.value: ovr
                for position in Position
                if position is not Position.GK
            }
    return write_run(tmp_path_factory.mktemp("processed"), records)


@pytest.fixture(scope="module")
def service(processed):
    return make_service(processed)


def final(response):
    return parsed(response)[-1]["payload"]


@pytest.fixture(scope="module")
def shown(service):
    return final(post(service, body(STAT)))


def listing(service):
    with TestClient(
        create_agent_app(service_factory=lambda: service, clock=lambda: OBSERVED)
    ) as client:
        response = client.get("/objectives")
    assert response.status_code == 200
    return {item["id"]: item for item in response.json()["objectives"]}


@pytest.mark.parametrize(
    "objective_settings", [CONFIGURED, ObjectiveSettings(), MISMATCH]
)
def test_observed_listing_offers_stat_score_without_policy_files(
    processed, objective_settings
):
    items = listing(make_service(processed, objective_settings))
    assert list(items) == ["ovr", GK_PRIORITY, STAT, "ovr_value"]
    assert items[STAT] == dict(
        id=STAT, available=True, reason=None, policy=STAT_POLICY, parameters=None
    )
    assert items[GK_PRIORITY]["available"] == (objective_settings == CONFIGURED)


def test_synthetic_mode_lists_and_rejects_stat_score(material):  # noqa: F811
    fresh = synthetic_service.__wrapped__(material)
    assert listing(fresh)[STAT] == dict(
        id=STAT,
        available=False,
        reason="synthetic_material",
        policy=None,
        parameters=None,
    )
    response = post(fresh, body(STAT))
    assert response.status_code == 409
    assert response.json() == {"detail": {"code": "objective_unavailable"}}


def test_unready_server_marks_every_objective():
    items = objectives_listing(None, "agent_unavailable")["objectives"]
    assert [(i["available"], i["reason"], i["policy"]) for i in items] == [
        (False, "agent_unavailable", None)
    ] * 4


def test_stat_score_final_keeps_engine_scores_and_off_position(service):
    events = parsed(post(service, body(STAT)))
    assert {e["contract_version"] for e in events} == {"web-agent.v2"}
    shown = events[-1]["payload"]
    assert shown["status"] == "optimal"
    assert shown["objective"] == dict(id=STAT, policy=STAT_POLICY, stages=[])
    squad = shown["squad"]
    units = [row["score_units"] for row in squad["rows"]]
    assert max(units) > 10000 and squad["total_score_units"] == sum(units) > 110000
    assert squad["total_score"] == f"{sum(units) // 100}.{sum(units) % 100:02d}"
    assert "off_position" in {row["placement_type"] for row in squad["rows"]}
    answer = shown["answer"]
    assert "실험 능력치 점수" in answer and "참고가격" in answer
    assert "단계" not in answer and "다요소" not in answer


def test_misconfigured_policy_keeps_stat_score_and_ovr(processed):
    broken = make_service(processed, MISMATCH)
    assert final(post(broken, body(STAT)))["status"] == "optimal"
    assert final(post(broken, body("ovr")))["status"] == "optimal"
    assert post(broken, body(GK_PRIORITY)).status_code == 409


def run(service, objective):
    return CandidateSquadAgent(
        service.selector,
        material=service.material,
        batches=service.batches,
        clock=lambda: OBSERVED,
        fixed_salary_cap=service.fixed_salary_cap,
        objective=objective,
    ).run(SOURCE, t0=OBSERVED)


def project(service, result, objective, contract="web-agent.v2"):
    return project_result(
        SOURCE,
        result,
        clock=lambda: OBSERVED,
        provenance=service.provenance,
        material_id=service.material_id,
        data_mode="observed",
        fixed_salary_cap=service.fixed_salary_cap,
        contract=contract,
        objective=objective,
    )


def test_expired_stat_score_result_drops_the_squad(service):
    objective = StatScoreObjective()
    outcome = project(service, run(service, objective), objective)
    shown = outcome.to_dict(clock=lambda: OBSERVED + timedelta(hours=24))
    assert shown["status"] == "data_expired" and shown["squad"] is None
    assert shown["objective"] == dict(id=STAT, policy=STAT_POLICY, stages=[])


@pytest.mark.parametrize(
    "ran, requested",
    [
        (StatScoreObjective(), None),
        (None, StatScoreObjective()),
    ],
)
def test_requested_objective_must_match_the_engine_result(service, ran, requested):
    outcome = project(service, run(service, ran), requested)
    shown = None if outcome.kind == "error" else outcome.to_dict(clock=lambda: OBSERVED)
    assert shown is None or (
        shown["status"] == "internal_error" and shown["squad"] is None
    )


def test_v1_projection_never_carries_stat_score(service):
    objective = StatScoreObjective()
    outcome = project(service, run(service, objective), objective, "web-agent.v1")
    assert outcome.kind == "error"


def test_forged_engine_score_is_not_shown(service):
    objective = StatScoreObjective()
    result = run(service, objective)
    agent = result.agent_result
    engine = agent.build.engine
    players = engine.validation.players
    forged = players[0].model_copy(update={"score_units": players[0].score_units + 1})
    validation = engine.validation.model_copy(
        update={"players": (forged, *players[1:])}
    )
    build = replace(
        agent.build, engine=engine.model_copy(update={"validation": validation})
    )
    result = replace(result, agent_result=replace(agent, build=build))
    shown = project(service, result, objective).to_dict(clock=lambda: OBSERVED)
    assert shown["status"] == "internal_error" and shown["squad"] is None


def test_policy_version_must_match_the_snapshot(service, monkeypatch):
    objective = StatScoreObjective()
    result = run(service, objective)
    monkeypatch.setattr(
        projection,
        "stat_score_policy",
        lambda: {**STAT_POLICY, "version": "0" * 64},
    )
    assert project(service, result, objective).kind == "error"


def rescore(data, units, extra=0):
    """모든 행의 점수를 바꾸고 표기와 합계를 맞춘다. 첫 행에만 extra를 더한다."""
    squad = data["squad"]
    for index, row in enumerate(squad["rows"]):
        value = units + (extra if index == 0 else 0)
        row.update(score_units=value, score=f"{value // 100}.{value % 100:02d}")
    total = units * 11 + extra
    squad.update(
        total_score_units=total, total_score=f"{total // 100}.{total % 100:02d}"
    )


def test_stat_score_limits_are_per_player_and_total(shown):
    data = json.loads(json.dumps(shown))
    # 능력치 200점 + 약발 3점 + 신체 3점 + 특성 4.5점
    rescore(data, 21050)
    WebFinalV2.model_validate(data)
    rescore(data, 21050, 1)
    with pytest.raises(ValidationError):
        WebFinalV2.model_validate(data)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["objective"].update(
            stages=[dict(name="multi_factor", status="optimal", value=1)]
        ),
        lambda d: d["objective"].update(policy=None),
        lambda d: d["squad"]["rows"][0].update(score="0.00"),
        lambda d: d["objective"].update(id="ovr", policy=None),
        # 다요소 상한(10000)은 그대로다.
        lambda d: d["objective"].update(id=GK_PRIORITY),
    ],
)
def test_v2_dto_rejects_inconsistent_stat_score(shown, change):
    data = json.loads(json.dumps(shown))
    WebFinalV2.model_validate(data)
    change(data)
    with pytest.raises(ValidationError):
        WebFinalV2.model_validate(data)


def test_stat_score_is_not_selected_from_the_request_text(service):
    service.selector.select = Mock(
        side_effect=lambda registry: json.dumps(selection(registry))
    )
    shown = final(post(service, body("ovr", message=SOURCE)))
    assert shown["objective"] == dict(
        id="ovr", policy=None, stages=[], ovr_basis="team_color"
    )
