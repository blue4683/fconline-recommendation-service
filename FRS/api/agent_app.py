"""별도 Agent HTTP 앱(합성/명시 관측 자료). 서버를 실행하기 전까지 모델/자료를 준비하지 않는다."""

import asyncio
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, StreamingResponse

from FRS.agent.candidate_graph import CandidateSquadAgent
from FRS.agent.candidates import prepare_candidates
from FRS.agent.extraction import ExtractionError
from FRS.agent.material import load_scope
from FRS.agent.rule_phrasing import club_names, needs_names
from FRS.api.agent_cards import (
    CardUnavailable,
    card_detail,
    card_team_color,
    search_cards,
    season_labels,
)
from FRS.api.agent_contract import WEB_CONTRACT_V2
from FRS.api.agent_events import (
    ALLOWED_ORIGINS,
    MAX_BODY_BYTES,
    REQUEST_DEADLINE_SECONDS,
    EventSequence,
    RequestError,
    parse_request,
)
from FRS.api.agent_projection import error_outcome, project_result
from FRS.api.agent_runtime import (
    HEALTH_SCHEMA_V3,
    AgentService,
    AgentSettings,
    build_service,
    objectives_listing,
    utc_now,
)
from FRS.api.log import log_event, log_failure
from FRS.schema.scope import SERVICE_CLUBS


class RunStopped(RuntimeError):
    pass


class Lease:
    def __init__(self, owner, deadline, monotonic):
        self.owner, self.deadline, self.monotonic = owner, deadline, monotonic
        self.stopped = threading.Event()
        self.rendering = threading.Event()
        self.closed, self.future = False, None

    def check(self):
        if self.stopped.is_set() or self.monotonic() >= self.deadline:
            raise RunStopped("요청 작업 중단")

    def close(self):
        self.stopped.set()
        with self.owner.lock:
            self.closed = True
            if self.future is None or self.future.done():
                if self.owner.active is self:
                    self.owner.active = None

    def completed(self, future):
        with self.owner.lock:
            if self.closed and self.owner.active is self:
                self.owner.active = None


class Gate:
    def __init__(self):
        self.lock, self.active = threading.Lock(), None

    def acquire(self, deadline, monotonic):
        with self.lock:
            if self.active is not None:
                return None
            self.active = Lease(self, deadline, monotonic)
            return self.active


class GuardedSelector:
    def __init__(self, selector, lease):
        self.selector, self.lease = selector, lease

    def select(self, registry):
        self.lease.check()
        raw = self.selector.select(registry)
        self.lease.check()
        return raw


class GuardedExtractor:
    def __init__(self, extractor, lease):
        self.extractor, self.lease = extractor, lease
        self.failure = "invalid_quote_response"

    def extract_quotes(self, original):
        self.lease.check()
        try:
            raw = self.extractor.extract_quotes(original)
        except ExtractionError as exc:
            self.failure = getattr(exc, "code", type(exc).__name__)
            raise
        self.lease.check()
        return raw


class GuardedMaterial:
    def __init__(self, material, lease):
        self.material, self.lease = material, lease

    def load(self, batches):
        self.lease.check()
        rows = self.material.load(batches)
        self.lease.check()
        return rows

    def load_teams(self, batches, names):
        self.lease.check()
        rows = load_scope(self.material, batches, teams=names)
        self.lease.check()
        return rows


def requested_objective(service, body):
    """v2가 점수 방식을 고른 경우에만 서비스가 고정한 목적을 쓴다. v1은 항상 OVR이다."""
    return service.objective_for(getattr(body, "objective", "ovr"))[0]


SETTING_VARIABLES = {
    "data_mode": "AGENT_DATA_MODE",
    "material_source": "AGENT_MATERIAL_SOURCE",
    "run_id": "AGENT_RUN_ID",
    "observed_at": "AGENT_OBSERVED_AT",
    "model_digest": "AGENT_MODEL_DIGEST",
}
MODE_FIELDS = ("data_mode", "material_source", "run_id", "observed_at")


def startup_settings(exc, config):
    """시작 실패와 관련된 환경 변수 이름. 값과 예외 메시지는 읽어 내보내지 않는다."""
    if config is None:
        if isinstance(exc, ValidationError):
            names = set()
            for item in exc.errors(include_url=False, include_input=False):
                if item["type"] == "model_digest_required":
                    names.add("AGENT_MODEL_DIGEST")
                    continue
                # 모드 조합 검사는 위치가 없으므로 관련 변수를 모두 적는다.
                for name in item["loc"][:1] or MODE_FIELDS:
                    if name in SETTING_VARIABLES:
                        names.add(SETTING_VARIABLES[name])
            return sorted(names)
        # 설정을 읽는 중의 다른 값 오류는 관측 시각 해석뿐이다.
        return ["AGENT_OBSERVED_AT"] if isinstance(exc, ValueError) else []
    if config.data_mode == "synthetic":
        return ["AGENT_OBSERVED_AT", "AGENT_RUN_ID"]
    names = ["AGENT_MATERIAL_SOURCE", "AGENT_RUN_ID"]
    if config.material_source == "mongodb":
        names += ["MONGO_HOST", "MONGO_PASSWORD", "MONGO_PORT", "MONGO_USERNAME"]
    return names


def log_readiness(service, clock):
    """시작은 됐지만 요청을 받을 수 없거나 방식이 꺼진 이유를 남긴다."""
    reason = service.health(clock())["reason"]
    if reason is not None:
        if reason == "model_unverified":
            names = ["AGENT_MODEL_DIGEST"]
        elif service.data_mode == "synthetic":
            names = ["AGENT_OBSERVED_AT"]
        else:
            names = ["AGENT_RUN_ID"]
        log_event(
            "startup_unready",
            level=logging.WARNING,
            app="agent",
            reason=reason,
            settings=names,
        )
    if service.objective_reason in ("policy_mismatch", "missing_abilities"):
        detail = (
            {"abilities": list(service.missing_abilities)}
            if service.missing_abilities
            else {}
        )
        log_event(
            "objective_unavailable",
            level=logging.WARNING,
            app="agent",
            reason=service.objective_reason,
            settings=["AGENT_SCORING_POLICY_PATH", "AGENT_SCORING_POLICY_VERSION"],
            **detail,
        )


def log_request(record, started, monotonic):
    log_event(
        "request",
        app="agent",
        **record,
        duration_ms=round((monotonic() - started) * 1000),
    )


def sent_status(event):
    """실제로 보낸 종료 이벤트의 상태나 오류 코드만 꺼낸다."""
    data = json.loads(event.split(b"\ndata: ", 1)[1])
    return data["payload"]["status" if data["type"] == "final" else "code"]


def used_model(service, result):
    """인용 추출기가 있으면 인용 응답을 받은 요청만 모델 출처를 표시한다."""
    if service.quote_extractor is not None:
        return result.quoted is not None
    return result.outcome != "input_issues"


def requested_adjustments(body):
    """v2 요청의 지정. v1 요청에는 항목이 없다."""
    found = getattr(body, "adjustments", None)
    return None if found is None else found.to_core()


def requested_names(service, body, material):
    """제외 문장을 읽을 클럽 카드 이름표. v2의 해당 문장에만 자료를 읽는다."""
    if body.contract_version != WEB_CONTRACT_V2:
        return None
    preparation = prepare_candidates(
        body.message, fixed_salary_cap=service.fixed_salary_cap
    )
    if not needs_names(body.message, preparation):
        return None
    records = load_scope(material, service.batches, teams=SERVICE_CLUBS)
    return club_names(records["cards"], records["team_colors"], service.batches)


def log_extras(result, request_id):
    """추가 계산의 종류만 남긴다. 금액, 자리, 카드 ID는 남기지 않는다."""
    build = None if result.agent_result is None else result.agent_result.build
    if build is None:
        return
    if build.diagnosis is not None:
        log_event(
            "diagnosis",
            app="agent",
            request_id=request_id,
            reason=build.diagnosis.reason,
        )
    if build.tie is not None:
        log_event("tie", app="agent", request_id=request_id, status=build.tie.status)


def execute(service, body, lease, clock, t0):
    objective = requested_objective(service, body)
    adjustments = requested_adjustments(body)
    budget_stretch = getattr(body, "budget_stretch", None)

    def guarded_clock():
        lease.check()
        return clock()

    try:
        lease.check()
        extractor = None
        if service.quote_extractor is not None:
            extractor = GuardedExtractor(service.quote_extractor, lease)
        material = GuardedMaterial(service.material, lease)
        names = requested_names(service, body, material)
        result = CandidateSquadAgent(
            GuardedSelector(service.selector, lease),
            material=material,
            batches=service.batches,
            clock=guarded_clock,
            fixed_salary_cap=service.fixed_salary_cap,
            objective=objective,
            quote_extractor=extractor,
            free_rules=True,
            player_data_mode=service.data_mode
            if body.contract_version == WEB_CONTRACT_V2
            else None,
            adjustments=adjustments,
            names=names,
            team_color_basis=body.contract_version == WEB_CONTRACT_V2,
            extra_checks=body.contract_version == WEB_CONTRACT_V2,
            budget_stretch=budget_stretch,
        ).run(body.message, t0=t0)
        lease.check()
        log_extras(result, body.request_id)
        if result.outcome == "free_text_unavailable":
            # 사유 코드만 남긴다. 원문과 모델 응답은 기록하지 않는다.
            log_event(
                "free_text_failed",
                level=logging.WARNING,
                app="agent",
                request_id=body.request_id,
                reason=extractor.failure,
            )
        lease.rendering.set()
        return project_result(
            body.message,
            result,
            clock=guarded_clock,
            provenance=service.provenance if used_model(service, result) else None,
            material_id=service.material_id,
            data_mode=service.data_mode,
            fixed_salary_cap=service.fixed_salary_cap,
            contract=body.contract_version,
            objective=objective,
            free_rules=True,
            adjustments=adjustments,
            names=names,
            budget_stretch=budget_stretch,
        )
    except RunStopped:
        return error_outcome("request_deadline")
    except Exception as exc:
        # 외부 응답에는 구현 예외/원문/경로를 내보내지 않는다.
        log_failure("request_failed", exc, app="agent", request_id=body.request_id)
        return error_outcome()


class LeaseResponse(StreamingResponse):
    def __init__(self, content, lease, on_close):
        self.lease, self.on_close = lease, on_close
        super().__init__(
            content,
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store"},
        )

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.lease.close()
            self.on_close()


def create_agent_app(
    *, service_factory=None, settings=None, clock=utc_now, monotonic=time.monotonic
):
    @asynccontextmanager
    async def lifespan(app):
        app.state.gate = Gate()
        app.state.executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="squad"
        )
        app.state.service = None
        try:
            config = None
            try:
                if service_factory is not None:
                    service = service_factory()
                else:
                    config = settings or AgentSettings.from_env()
                    service = build_service(config, clock=clock)
                if type(service) is not AgentService:
                    raise ValueError("잘못된 Agent 서비스")
                app.state.service = service
                log_readiness(service, clock)
            except (ValueError, TypeError, KeyError, OSError) as exc:
                names = (
                    [] if service_factory is not None else startup_settings(exc, config)
                )
                log_failure("startup_failed", exc, app="agent", settings=names)
            yield
        finally:
            active = app.state.gate.active
            if active is not None:
                active.close()
            app.state.executor.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="FRS Agent", version="1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(ALLOWED_ORIGINS),
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Accept"],
    )

    def readiness():
        service = app.state.service
        if service is None:
            return dict(
                schema_version=HEALTH_SCHEMA_V3,
                status="unavailable",
                reason="not_configured",
                data_mode=None,
                selector=None,
                model=None,
                material=None,
            )
        return service.health(clock())

    @app.get("/health")
    async def health():
        state = readiness()
        state["busy"] = app.state.gate.active is not None
        return JSONResponse(
            state, status_code=200 if state["status"] == "ready" else 503
        )

    @app.get("/objectives")
    async def objectives():
        service = app.state.service
        if service is None:
            return JSONResponse(
                objectives_listing(None, "agent_unavailable"), status_code=503
            )
        return JSONResponse(service.objectives())

    def read_card(build, **scope):
        service = app.state.service
        if service is None:
            return JSONResponse(
                {"detail": {"code": "agent_unavailable"}}, status_code=503
            )
        try:
            records = load_scope(service.material, service.batches, **scope)
            return JSONResponse(build(service, records))
        except CardUnavailable as exc:
            return JSONResponse(
                {"detail": {"code": exc.code}}, status_code=exc.status_code
            )
        except (ValueError, OSError) as exc:
            log_failure("card_failed", exc, app="agent")
            return JSONResponse({"detail": {"code": "internal_error"}}, status_code=500)

    # /cards/{spid}보다 먼저 등록해야 "search"를 카드 번호로 읽지 않는다.
    @app.get("/cards/search")
    async def card_search(club: str, q: str, level: int = 5):
        return read_card(
            lambda service, records: search_cards(
                records, club, q, level, season_labels(service.material), clock()
            ),
            teams=(club,),
        )

    @app.get("/cards/{spid}")
    async def card(spid: int, level: int = 5):
        return read_card(
            lambda service, records: card_detail(
                records, spid, level, season_labels(service.material), clock()
            ),
            spids=(spid,),
        )

    @app.get("/cards/{spid}/team-color")
    async def team_color(
        spid: int, club: str, members8: int, members11: int, level: int = 5
    ):
        return read_card(
            lambda _, records: card_team_color(
                records, spid, level, club, members8, members11, clock()
            ),
            spids=(spid,),
        )

    @app.post("/recommend/squad/stream")
    async def recommend(request: Request):
        started = monotonic()
        deadline = started + REQUEST_DEADLINE_SECONDS
        record = dict(request_id=None, objective=None)

        def reject(code, status_code, reason=None):
            record.update(status=code, http_status=status_code)
            if reason is not None:
                record["reason"] = reason
            log_request(record, started, monotonic)
            return JSONResponse({"detail": {"code": code}}, status_code=status_code)

        if request.headers.get("origin") not in (None, *ALLOWED_ORIGINS):
            return reject("origin_not_allowed", 403)
        if (
            request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            != "application/json"
        ):
            return reject("json_required", 415)
        try:
            async with asyncio.timeout(REQUEST_DEADLINE_SECONDS):
                content = bytearray()
                async for chunk in request.stream():
                    if len(content) + len(chunk) > MAX_BODY_BYTES:
                        raise RequestError("body_too_large", 413)
                    content.extend(chunk)
                body = parse_request(bytes(content))
        except ClientDisconnect:
            return reject("client_disconnected", 400)
        except RequestError as exc:
            return reject(exc.code, exc.status_code)
        except TimeoutError:
            return reject("request_deadline", 408)
        record.update(
            request_id=body.request_id, objective=getattr(body, "objective", "ovr")
        )
        adjustments = requested_adjustments(body)
        if adjustments is not None:
            # 카드 ID는 남기지 않고 건수만 남긴다.
            record["adjustments"] = {
                name: len(getattr(adjustments, name))
                for name in ("exclude", "pin", "owned")
            }
        if getattr(body, "budget_stretch", None) is not None:
            # 확장 요청인지 여부만 남긴다. 예산과 초과액은 남기지 않는다.
            record["budget_stretch"] = True
        state = readiness()
        if state["status"] != "ready":
            return reject("agent_unavailable", 503, state["reason"])
        service = app.state.service
        objective_reason = service.objective_for(getattr(body, "objective", "ovr"))[1]
        if objective_reason is not None:
            return reject("objective_unavailable", 409, objective_reason)
        t0 = clock()
        lease = app.state.gate.acquire(deadline, monotonic)
        if lease is None:
            return reject("agent_busy", 409)
        service = app.state.service
        # 종료 이벤트를 만들기 전에 응답이 끝나면 연결 종료로 남는다.
        record.update(status="client_disconnected", http_status=200)

        async def events():
            sequence = EventSequence(
                body.request_id, service.data_mode, body.contract_version
            )

            def terminal(outcome):
                event = sequence.terminal(outcome, clock=clock)
                record["status"] = sent_status(event)
                return event

            try:
                yield sequence.started()
                lease.check()
                future = app.state.executor.submit(
                    execute, service, body, lease, clock, t0
                )
                lease.future = future
                future.add_done_callback(lease.completed)
                yield sequence.progress("agent")
                rendered = False
                while True:
                    if await request.is_disconnected():
                        return
                    lease.check()
                    if lease.rendering.is_set() and not rendered:
                        yield sequence.progress("render")
                        rendered = True
                    if future.done():
                        outcome = future.result()
                        lease.check()
                        yield terminal(outcome)
                        return
                    await asyncio.sleep(min(0.025, max(0, deadline - monotonic())))
            except RunStopped:
                yield terminal(error_outcome("request_deadline"))
            except Exception as exc:
                record["status"] = "internal_error"
                log_failure(
                    "request_failed", exc, app="agent", request_id=body.request_id
                )
                raise
            finally:
                lease.close()

        return LeaseResponse(
            events(), lease, lambda: log_request(record, started, monotonic)
        )

    return app


app = create_agent_app()
