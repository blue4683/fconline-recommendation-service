"""별도 Agent HTTP 앱(합성/명시 관측 자료). 서버를 실행하기 전까지 모델/자료를 준비하지 않는다."""

import asyncio
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass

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
from FRS.api.agent_live import (
    MemoExtractor,
    MemoSelector,
    Probe,
    TeamNeeded,
)
from FRS.api.agent_projection import collection_outcome, error_outcome, project_result
from FRS.api.agent_runtime import (
    HEALTH_SCHEMA_V3,
    AgentService,
    AgentSettings,
    build_service,
    objectives_listing,
    utc_now,
)
from FRS.api.log import log_event, log_failure
from FRS.core.squad_recommend.stat_score import DetailNeeded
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


def wants_names(service, body):
    """v2의 제외 문장이면 클럽 카드 이름표가 필요하다."""
    if body.contract_version != WEB_CONTRACT_V2:
        return False
    preparation = prepare_candidates(
        body.message, fixed_salary_cap=service.fixed_salary_cap
    )
    return needs_names(body.message, preparation)


def requested_names(service, body, material, batches=None):
    """제외 문장을 읽을 클럽 카드 이름표. v2의 해당 문장에만 자료를 읽는다."""
    if not wants_names(service, body):
        return None
    batches = service.batches if batches is None else batches
    records = load_scope(material, batches, teams=SERVICE_CLUBS)
    return club_names(records["cards"], records["team_colors"], batches)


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


def squad_agent(
    service, body, *, selector, extractor, material, batches, clock, names, objective
):
    """조건을 먼저 읽을 때와 계산할 때가 같은 설정을 쓰게 한다."""
    return CandidateSquadAgent(
        selector,
        material=material,
        batches=batches,
        clock=clock,
        fixed_salary_cap=service.fixed_salary_cap,
        objective=objective,
        quote_extractor=extractor,
        free_rules=True,
        player_data_mode=service.data_mode
        if body.contract_version == WEB_CONTRACT_V2
        else None,
        adjustments=requested_adjustments(body),
        names=names,
        team_color_basis=body.contract_version == WEB_CONTRACT_V2,
        extra_checks=body.contract_version == WEB_CONTRACT_V2,
        budget_stretch=getattr(body, "budget_stretch", None),
    )


@dataclass
class LivePlan:
    """계산 전에 정한 팀과, 계산에서 다시 쓰는 선택기."""

    teams: tuple[str, ...]
    selector: object
    extractor: object | None


def live_plan(service, body, clock, t0):
    """조건만 읽어 어느 팀의 자료가 필요한지 알아낸다. 수집과 계산은 하지 않는다."""
    runtime = service.material
    selector = MemoSelector(service.selector)
    extractor = (
        None
        if service.quote_extractor is None
        else MemoExtractor(service.quote_extractor)
    )
    names = None
    if wants_names(service, body):
        # 이름표에는 가격이 필요 없으므로 수집 전의 DB 값으로 만든다.
        snapshot = runtime.snapshot(t0, teams=SERVICE_CLUBS)
        names = requested_names(service, body, snapshot, snapshot.batches)
    probe = Probe()
    teams = ()
    try:
        squad_agent(
            service,
            body,
            selector=selector,
            extractor=extractor,
            material=probe,
            batches=probe.batches,
            clock=clock,
            names=names,
            objective=requested_objective(service, body),
        ).run(body.message, t0=t0)
    except TeamNeeded as found:
        teams = found.names
    return LivePlan(teams, selector, extractor)


def live_snapshot(service, body, plan, clock):
    """수집 뒤의 DB를 읽는다. 스냅샷의 기준 시각이 이 요청의 t0가 된다."""
    runtime = service.material
    teams = SERVICE_CLUBS if wants_names(service, body) else plan.teams
    return runtime.snapshot(clock(), teams=teams)


def runtime_verdict(service, snapshot, plan, timed_out):
    return service.material.verdict(snapshot, plan.teams, timed_out=timed_out)


def execute(
    service,
    body,
    lease,
    clock,
    t0,
    *,
    snapshot=None,
    plan=None,
    unpriced_cards=0,
    detail=None,
):
    objective = requested_objective(service, body)
    if detail is not None and getattr(objective, "body_trait", False):
        # 상세를 더 받을 수 있는지와 받지 못한 카드
        objective = objective.model_copy(update=detail)
    adjustments = requested_adjustments(body)
    budget_stretch = getattr(body, "budget_stretch", None)

    def guarded_clock():
        lease.check()
        return clock()

    try:
        lease.check()
        selector, source, batches = service.selector, service.material, None
        raw_extractor = service.quote_extractor
        if plan is not None:
            selector, raw_extractor = plan.selector, plan.extractor
            source, batches = snapshot, snapshot.batches
        extractor = None
        if raw_extractor is not None:
            extractor = GuardedExtractor(raw_extractor, lease)
        material = GuardedMaterial(source, lease)
        names = requested_names(service, body, material, batches)
        result = squad_agent(
            service,
            body,
            selector=GuardedSelector(selector, lease),
            extractor=extractor,
            material=material,
            batches=service.batches if batches is None else batches,
            clock=guarded_clock,
            names=names,
            objective=objective,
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
            material_id=service.material_id
            if snapshot is None
            else snapshot.material_id,
            data_mode=service.data_mode,
            fixed_salary_cap=service.fixed_salary_cap,
            contract=body.contract_version,
            objective=objective,
            free_rules=True,
            adjustments=adjustments,
            names=names,
            budget_stretch=budget_stretch,
            unpriced_cards=unpriced_cards,
        )
    except DetailNeeded as need:
        # 계산 자리를 놓고 상세를 받은 뒤 다시 계산한다.
        return need
    except RunStopped:
        return error_outcome("request_deadline")
    except Exception as exc:
        # 외부 응답에는 구현 예외/원문/경로를 내보내지 않는다.
        log_failure("request_failed", exc, app="agent", request_id=body.request_id)
        return error_outcome()


class Held:
    """응답이 끝나면 놓을 계산 자리. 수집을 기다린 요청은 나중에 얻는다."""

    def __init__(self, lease=None):
        self.lease = lease

    def close(self):
        if self.lease is not None:
            self.lease.close()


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
        runtime = None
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
                if service.live:
                    runtime = service.material
                    runtime.start()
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
            if runtime is not None:
                # 진행 중인 수집은 다음 시작 때 lease가 끝난 뒤 이어받는다.
                runtime.close()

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
        plan, needs, keys = None, (), ()
        if service.live:
            try:
                async with asyncio.timeout(REQUEST_DEADLINE_SECONDS):
                    plan = await asyncio.to_thread(live_plan, service, body, clock, t0)
                    runtime = service.material
                    needs = await asyncio.to_thread(runtime.needs, plan.teams, t0)
                    # v1은 수집을 시작하지 않는다.
                    if (
                        needs
                        and body.contract_version == WEB_CONTRACT_V2
                        and await asyncio.to_thread(runtime.blocked_reason) is None
                    ):
                        keys = await asyncio.to_thread(runtime.submit, needs)
            except TimeoutError:
                return reject("request_deadline", 408)
            except Exception as exc:
                log_failure(
                    "request_failed", exc, app="agent", request_id=body.request_id
                )
                return reject("internal_error", 500)
        held = Held()
        if not keys:
            held.lease = app.state.gate.acquire(deadline, monotonic)
            if held.lease is None:
                return reject("agent_busy", 409)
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
                runtime = None if plan is None else service.material
                # 요청 하나가 수집을 기다리는 기한. 가격과 상세가 함께 쓴다.
                waited, timed_out = None, False
                wanted, detailing = keys, False
                requested, skipped, fetch = set(), set(), True
                if runtime is not None:
                    fetch = await asyncio.to_thread(runtime.blocked_reason) is None
                while True:
                    if wanted:
                        if waited is None:
                            waited = monotonic() + runtime.wait_seconds
                        measure = (
                            runtime.detail_progress if detailing else runtime.progress
                        )
                        shown, late = None, False
                        while True:
                            if await request.is_disconnected():
                                # 넣은 작업은 수집 스레드가 끝까지 받아 저장한다.
                                return
                            done, expected, finished = await asyncio.to_thread(
                                measure, wanted
                            )
                            if expected and (done, expected) != shown:
                                shown = (done, expected)
                                yield sequence.progress(
                                    "collect", done, expected, detail=detailing
                                )
                            if finished:
                                break
                            if monotonic() >= waited:
                                late = True
                                break
                            await asyncio.sleep(0.2)
                        if detailing:
                            skipped |= await asyncio.to_thread(
                                runtime.unfetched_details, wanted
                            )
                            fetch = fetch and not late
                        else:
                            timed_out = late
                        wanted = ()
                    # 계산의 제한 시간은 계산 자리를 얻은 때부터 센다.
                    queued = monotonic() + REQUEST_DEADLINE_SECONDS
                    while held.lease is None:
                        held.lease = app.state.gate.acquire(
                            monotonic() + REQUEST_DEADLINE_SECONDS, monotonic
                        )
                        if held.lease is not None:
                            break
                        if await request.is_disconnected():
                            return
                        if monotonic() >= queued:
                            yield terminal(error_outcome("request_deadline"))
                            return
                        await asyncio.sleep(0.05)
                    lease = held.lease
                    lease.check()
                    start, extra = t0, {}
                    if plan is not None:
                        snapshot = await asyncio.to_thread(
                            live_snapshot, service, body, plan, clock
                        )
                        verdict = await asyncio.to_thread(
                            runtime_verdict, service, snapshot, plan, timed_out
                        )
                        if verdict.error is not None:
                            record["reason"] = runtime.blocked_reason()
                            yield terminal(
                                collection_outcome(
                                    verdict.error, verdict.last_checked()
                                )
                            )
                            return
                        start = snapshot.t0
                        extra = dict(
                            snapshot=snapshot,
                            plan=plan,
                            unpriced_cards=verdict.unpriced,
                            detail=dict(
                                fetch_detail=fetch,
                                skipped_detail=frozenset(skipped),
                            ),
                        )
                    future = app.state.executor.submit(
                        execute, service, body, lease, clock, start, **extra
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
                            break
                        await asyncio.sleep(
                            min(0.025, max(0, lease.deadline - monotonic()))
                        )
                    if not isinstance(outcome, DetailNeeded):
                        yield terminal(outcome)
                        return
                    # 상세를 받는 동안에는 계산 자리를 놓는다.
                    held.close()
                    held.lease = None
                    new = [
                        spid
                        for spid in outcome.spids
                        if spid not in requested and spid not in skipped
                    ]
                    if not new:
                        # 이미 받았는데도 상세가 없는 카드는 뺀다.
                        skipped.update(outcome.spids)
                        continue
                    late = waited is not None and monotonic() >= waited
                    if (
                        late
                        or len(requested) + len(new) > runtime.detail_limit
                        or await asyncio.to_thread(runtime.blocked_reason) is not None
                    ):
                        fetch = False
                        continue
                    # 남은 상한 안에서 다음 후보도 함께 받아 반복을 줄인다.
                    spare = runtime.detail_limit - len(requested) - len(new)
                    new += [
                        spid
                        for spid in outcome.alternatives
                        if spid not in requested and spid not in skipped
                    ][:spare]
                    wanted = await asyncio.to_thread(runtime.submit_details, new)
                    requested.update(new)
                    detailing = True
            except RunStopped:
                yield terminal(error_outcome("request_deadline"))
            except Exception as exc:
                record["status"] = "internal_error"
                log_failure(
                    "request_failed", exc, app="agent", request_id=body.request_id
                )
                raise
            finally:
                held.close()

        return LeaseResponse(
            events(), held, lambda: log_request(record, started, monotonic)
        )

    return app


app = create_agent_app()
