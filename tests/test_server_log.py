"""서버 로그: 사건별 한 줄 JSON, 원문·비밀값 미기록, uvicorn 설정에서의 실제 출력."""

import asyncio
import json
import logging
import subprocess
import sys
import threading
from unittest.mock import Mock

import pytest
import test_synthetic_agent_api as agent
from fastapi.testclient import TestClient
from pymongo.errors import OperationFailure
from test_api import ReadDatabase
from test_schema import OBSERVED
from test_synthetic_agent_api import asgi_request, parsed, request_body

from FRS.api.agent_app import create_agent_app
from FRS.api.app import create_app
from FRS.api.log import LOGGER_NAME
from FRS.api.settings import ApiSettings
from FRS.schema.scope import ROOT
from FRS.utils.db.client import DatabaseConfig

SECRET = "private-secret C:\\Users\\someone\\vault"
material, service = agent.material, agent.service


@pytest.fixture
def lines():
    captured = []

    class Capture(logging.Handler):
        def emit(self, record):
            captured.append(record.getMessage())

    logger = logging.getLogger(LOGGER_NAME)
    handler = Capture()
    logger.addHandler(handler)
    yield captured
    logger.removeHandler(handler)


def events(lines, name=None):
    rows = []
    for line in lines:
        assert "\n" not in line
        assert "private" not in line and "리버풀" not in line
        assert str(ROOT) not in line and ROOT.as_posix() not in line
        rows.append(json.loads(line))
    return [r for r in rows if name is None or r["event"] == name]


def client_for(service):
    return TestClient(
        create_agent_app(service_factory=lambda: service, clock=lambda: OBSERVED)
    )


def test_success_logs_one_request_line_without_source_or_players(service, lines):
    with client_for(service) as client:
        shown = parsed(client.post("/recommend/squad/stream", json=request_body()))
    (row,) = events(lines)
    assert row.pop("duration_ms") >= 0
    assert row == dict(
        event="request",
        app="agent",
        request_id="request-1",
        objective="ovr",
        status="optimal",
        http_status=200,
    )
    for player in shown[-1]["payload"]["squad"]["rows"]:
        assert str(player["spid"]) not in lines[0]


def test_execution_failure_records_type_and_location_only(service, lines):
    service.selector.select = Mock(side_effect=RuntimeError(SECRET))
    with client_for(service) as client:
        client.post("/recommend/squad/stream", json=request_body())
    (failure,) = events(lines, "request_failed")
    assert failure["error_type"] == "RuntimeError"
    assert failure["request_id"] == "request-1"
    path, line = failure["location"].rsplit(":", 1)
    assert path.startswith("FRS/") and int(line) > 0
    assert events(lines, "request")[0]["status"] == "internal_error"


@pytest.mark.parametrize(
    "factory_error,names",
    [(ValueError(SECRET), []), (OSError(SECRET), [])],
)
def test_startup_failure_line(lines, factory_error, names):
    app = create_agent_app(service_factory=Mock(side_effect=factory_error))
    with TestClient(app) as client:
        assert client.post("/recommend/squad/stream", json=request_body()).status_code
    (row,) = events(lines, "startup_failed")
    assert row["error_type"] == type(factory_error).__name__
    assert row["settings"] == names
    (request,) = events(lines, "request")
    assert request["http_status"] == 503 and request["reason"] == "not_configured"


@pytest.mark.parametrize(
    "environment,names",
    [
        ({}, ["AGENT_OBSERVED_AT"]),
        ({"AGENT_OBSERVED_AT": SECRET}, ["AGENT_OBSERVED_AT"]),
        (
            {"AGENT_OBSERVED_AT": OBSERVED.isoformat(), "AGENT_RUN_ID": "synthetic"},
            ["AGENT_MODEL_DIGEST"],
        ),
    ],
)
def test_startup_failure_names_the_variable(monkeypatch, lines, environment, names):
    monkeypatch.setattr("FRS.api.agent_runtime.load_dotenv", lambda *a, **k: None)
    for name in (
        "AGENT_DATA_MODE",
        "AGENT_MATERIAL_SOURCE",
        "AGENT_RUN_ID",
        "AGENT_OBSERVED_AT",
        "AGENT_MODEL_DIGEST",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AGENT_SELECTOR", "ollama")
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    with TestClient(create_agent_app()):
        pass
    (row,) = events(lines, "startup_failed")
    assert row["settings"] == names


def test_unverified_model_is_reported_at_startup(service, lines):
    from dataclasses import replace

    with client_for(replace(service, verification=None)):
        pass
    (row,) = events(lines)
    assert row["event"] == "startup_unready" and row["reason"] == "model_unverified"
    assert row["settings"] == ["AGENT_MODEL_DIGEST"]


def test_rejected_request_line_omits_body(service, lines):
    with client_for(service) as client:
        client.post("/recommend/squad/stream", json=request_body(request_id="../x"))
    (row,) = events(lines)
    assert row["status"] == "invalid_request" and row["http_status"] == 422
    assert row["request_id"] is None


def test_deadline_and_busy_are_distinct_lines(service, lines):
    entered, released = threading.Event(), threading.Event()

    def blocking(registry):
        entered.set()
        assert released.wait(3)
        return "{}"

    service.selector.select = Mock(side_effect=blocking)
    timer = [0.0]
    app = create_agent_app(
        service_factory=lambda: service,
        clock=lambda: OBSERVED,
        monotonic=lambda: timer[0],
    )

    async def exercise():
        async with app.router.lifespan_context(app):
            first = asyncio.create_task(asgi_request(app, request_body()))
            assert await asyncio.to_thread(entered.wait, 2)
            await asgi_request(app, request_body(request_id="second"))
            timer[0] = 151.0
            await asyncio.wait_for(first, 1)

    try:
        asyncio.run(exercise())
    finally:
        released.set()
    busy, deadline = events(lines, "request")
    assert (busy["request_id"], busy["status"], busy["http_status"]) == (
        "second",
        "agent_busy",
        409,
    )
    assert (deadline["request_id"], deadline["status"]) == (
        "request-1",
        "request_deadline",
    )
    assert deadline["duration_ms"] == 151000


def test_client_gone_before_stream_is_logged_once(service, lines):
    app = create_agent_app(service_factory=lambda: service, clock=lambda: OBSERVED)

    async def fail(message):
        raise OSError("closed")

    async def exercise():
        async with app.router.lifespan_context(app):
            with pytest.raises(Exception):
                await asgi_request(app, request_body(), send_hook=fail)

    asyncio.run(exercise())
    (row,) = events(lines)
    assert row["status"] == "client_disconnected"


def api_settings(**model):
    return ApiSettings(
        DatabaseConfig("localhost", 27017, "private-user", "private-pass"), **model
    )


def test_api_database_and_model_failures(tmp_path, lines):
    database = ReadDatabase([])
    database.player_card.find = Mock(side_effect=OperationFailure(SECRET))
    connection = Mock(db=database)
    app = create_app(
        settings=api_settings(model_dir=tmp_path, model_version="a" * 64),
        connection_factory=lambda **kw: connection,
        model_loader=Mock(side_effect=OSError(SECRET)),
    )
    with TestClient(app) as client:
        assert (
            client.get(
                "/cards/123000001", params={"batch_id": "b", "version": 5}
            ).status_code
            == 503
        )
        assert client.post("/recommend/position", json={}).status_code == 422
    startup, request = events(lines)
    assert startup["event"] == "startup_failed"
    assert startup["settings"] == ["API_MODEL_DIR", "API_MODEL_VERSION"]
    assert request["reason"] == "database_unavailable"
    assert "123000001" not in "".join(lines)


def test_api_startup_configuration_names_variables_and_reraises(lines):
    app = create_app(
        connection_factory=Mock(
            side_effect=ValueError("MONGO_USERNAME과 MONGO_PASSWORD 설정 " + SECRET)
        ),
        settings=api_settings(),
    )
    with pytest.raises(ValueError):
        with TestClient(app):
            pass
    (row,) = events(lines)
    assert row["settings"] == ["MONGO_PASSWORD", "MONGO_USERNAME"]


def test_line_is_emitted_under_uvicorn_logging_configuration():
    code = (
        "import uvicorn\n"
        "uvicorn.Config('FRS.api.agent_app:app').load()\n"
        "from FRS.api.log import log_event\n"
        "log_event('probe', value=1)\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert done.returncode == 0
    assert done.stderr.splitlines() == ['{"event":"probe","value":1}']
