"""합성 시연 실행기: 합성 모드에서만 시작 시각을 넣고 관측 설정은 거부한다."""

import os
from datetime import datetime, timedelta, timezone

import pytest

from FRS.api.agent_runtime import AgentSettings, build_service
from scripts import demo_agent

NOW = datetime(2030, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


@pytest.fixture
def launched(monkeypatch):
    """저장소 .env와 셸 설정을 배제하고 서버 시작만 기록한다."""
    for name in list(os.environ):
        if name.startswith("AGENT_"):
            monkeypatch.delenv(name)
    monkeypatch.setattr(demo_agent, "load_dotenv", lambda *a, **k: None)
    calls = []
    monkeypatch.setattr(demo_agent.uvicorn, "run", lambda *a, **k: calls.append((a, k)))
    saved = dict(os.environ)
    yield calls
    os.environ.clear()
    os.environ.update(saved)


def test_synthetic_demo_injects_start_time_and_is_ready(launched, monkeypatch):
    monkeypatch.setattr("FRS.api.agent_runtime.load_dotenv", lambda *a, **k: None)
    before = datetime.now(timezone.utc)
    demo_agent.main([])
    observed = datetime.fromisoformat(os.environ["AGENT_OBSERVED_AT"])
    assert before <= observed <= datetime.now(timezone.utc)
    assert launched == [
        (("FRS.api.agent_app:app",), {"host": "127.0.0.1", "port": 8001})
    ]
    service = build_service(AgentSettings.from_env())
    state = service.health(observed + timedelta(seconds=1))
    assert (state["status"], state["data_mode"], state["selector"]) == (
        "ready",
        "synthetic",
        "rule",
    )


def test_old_synthetic_time_is_replaced():
    settings = demo_agent.demo_environment(
        {
            "AGENT_DATA_MODE": "synthetic",
            "AGENT_OBSERVED_AT": "2020-01-01T00:00:00+00:00",
            "AGENT_SELECTOR": "ollama",
        },
        NOW,
    )
    assert settings["AGENT_OBSERVED_AT"] == NOW.isoformat()
    assert settings["AGENT_SELECTOR"] == "rule"


@pytest.mark.parametrize(
    "configured",
    [
        {"AGENT_DATA_MODE": "observed", "AGENT_RUN_ID": "real-data-20300101-a"},
        {"AGENT_MATERIAL_SOURCE": "mongodb"},
        {"AGENT_DATA_MODE": "OBSERVED"},
    ],
)
def test_observed_configuration_is_refused(launched, monkeypatch, capsys, configured):
    for name, value in configured.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as stopped:
        demo_agent.main([])
    assert stopped.value.code == 2
    assert "관측 모드" in capsys.readouterr().err
    assert launched == []
    assert "AGENT_OBSERVED_AT" not in os.environ


def test_observed_mode_in_dotenv_is_refused(launched, monkeypatch, tmp_path):
    from dotenv import load_dotenv

    path = tmp_path / ".env"
    path.write_text("AGENT_DATA_MODE=observed\n", encoding="utf-8", newline="\n")
    monkeypatch.setattr(
        demo_agent, "load_dotenv", lambda _, **k: load_dotenv(path, **k)
    )
    with pytest.raises(SystemExit):
        demo_agent.main([])
    assert launched == []
