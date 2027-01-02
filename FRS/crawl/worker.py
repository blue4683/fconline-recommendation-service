"""서버 하나에 수집 스레드 하나. 작업을 우선순위 순으로 하나씩 실행한다."""

import json
import logging
import threading
from datetime import datetime, timedelta, timezone

from FRS.core.freshness import load_season_policy
from FRS.crawl import backfill
from FRS.crawl import store as states
from FRS.crawl.fetch import BudgetExhausted, RequestFailed, Sender
from FRS.crawl.search import AbnormalResponse, JobFailed, TeamSearch, fetch_detail
from FRS.schema.live import TeamColorDoc

# 요청 하나(최대 30초)보다 넉넉해야 한다. 요청마다 갱신한다.
LEASE = timedelta(seconds=90)
IDLE_SECONDS = 1.0
log = logging.getLogger(__name__)


def _now():
    return datetime.now(timezone.utc)


class Paused(Exception):
    """사용자 작업에 자리를 내준다. 남은 일은 `pending`이다."""

    def __init__(self, pending):
        super().__init__("수집을 잠시 멈춥니다.")
        self.pending = pending


class Crawler:
    def __init__(
        self,
        database,
        *,
        settings,
        session=None,
        clock=_now,
        pacer=None,
        season_policy=None,
        max_requests=None,
        run_id=None,
        allow_manual=False,
    ):
        """`allow_manual`은 승인받은 일회성 실행에만 쓴다.

        `max_requests`가 상한이고, `run_id`를 주면 같은 실행을 다시 띄워도 이어서 센다.
        """
        if allow_manual and max_requests is None:
            raise ValueError("일회성 실행에는 요청 상한이 필요합니다.")
        self.run_id = run_id
        self.max_requests = max_requests
        self.database = database
        self.settings = settings
        self.clock = clock
        self.season_policy = season_policy or load_season_policy()
        self.store = states.CrawlStore(database)
        self.details = backfill.DetailQueue(database, self.season_policy)
        self.allow_manual = allow_manual
        self._sent = 0
        self._sender = Sender(
            self.store,
            raw_root=settings.raw_root,
            daily_limit=settings.daily_limit,
            session=session,
            clock=clock,
            pacer=pacer,
        )
        self._changed = threading.Condition()
        self._submit_lock = threading.Lock()
        self._stopping = threading.Event()
        self._thread = None

    # 상태

    def blocked_reason(self):
        """지금 요청을 보낼 수 없는 이유. 보낼 수 있으면 None이다."""
        if not (self.settings.auto or self.allow_manual):
            return "disabled"
        if self.store.halted() is not None:
            return "halted"
        if self.store.used(self.clock()) >= self.settings.daily_limit:
            return "limit"
        return None

    # 작업

    def submit(self, key, *, reason, priority=states.USER, scope=None):
        with self._submit_lock:
            job = self.store.submit(
                key, reason=reason, at=self.clock(), priority=priority, scope=scope
            )
        with self._changed:
            self._changed.notify_all()
        return job

    def wait(self, keys, timeout, *, on_progress=None):
        """작업들이 끝나거나, 보낼 수 없게 되거나, 시간이 다 될 때까지 기다린다.

        키 → 작업 문서를 돌려준다. 상태가 대기·실행이면 시간 초과나 중단이다.
        """
        deadline = self.clock() + timedelta(seconds=timeout)
        while True:
            jobs = {key: self.store.job(key) for key in keys}
            if on_progress is not None:
                on_progress(jobs)
            if all(job["state"] not in states.ACTIVE for job in jobs.values()):
                return jobs
            if self.blocked_reason() is not None or self.clock() >= deadline:
                return jobs
            with self._changed:
                self._changed.wait(0.5)

    def run_next(self, keys=None):
        """작업 하나를 실행한다. 실행했으면 True. `keys`를 주면 그 작업만 고른다."""
        if self.blocked_reason() is not None:
            return False
        left = self.settings.daily_limit - self.store.used(self.clock())
        job = self.store.claim(
            self.clock(),
            LEASE,
            background=left >= self.settings.background_reserve,
            keys=keys,
        )
        if job is None:
            return False
        key = job["_id"]
        failure, cells = None, None
        try:
            cells = self._run(job)
        except Paused as paused:
            self.store.pause(key, paused.pending)
            with self._changed:
                self._changed.notify_all()
            return True
        except JobFailed as error:
            failure = error.kind
        except RequestFailed as error:
            # 전송 실패는 Sender가 이미 전체를 중단했다.
            failure = error.kind
        except AbnormalResponse as error:
            self.store.halt(f"{key}: {error}", self.clock())
            failure = "unexpected_response"
        except states.CrawlHalted:
            failure = "halted"
        except states.DailyLimitReached:
            failure = "daily_limit"
        except BudgetExhausted:
            failure = "budget_exhausted"
        except Exception as error:
            log.exception("수집 작업이 실패했습니다: %s", key)
            failure = f"internal: {type(error).__name__}"
        self.store.finish(key, at=self.clock(), failure=failure, cells=cells)
        if failure is None:
            # 같은 키를 등록하는 중에 지우면 등록한 쪽이 작업을 잃는다.
            with self._submit_lock:
                self.store.forget_background(key)
            self._after_job(key)
        with self._changed:
            self._changed.notify_all()
        return True

    # 백그라운드

    def _after_job(self, key):
        """하루에 가격을 받은 팀이 42개를 넘으면 전체 가격을 한 번 받는다."""
        kind, _, target = key.partition(":")
        if self.allow_manual or kind not in ("price", "members"):
            return
        if key == backfill.PRICE_ALL_KEY:
            return
        now = self.clock()
        self.store.note_priced(target, now)
        # 42개 다음 팀부터다. 그 팀의 요청은 팀별로 받고 뒤에서 전체를 받는다.
        if self.store.priced_today(now) <= backfill.PRICE_ALL_TEAMS:
            return
        if self.settings.daily_limit - self.store.used(now) < (
            backfill.PRICE_ALL_ESTIMATE
        ):
            return
        found = self.store.job(backfill.PRICE_ALL_KEY)
        if found is not None and (
            found["state"] in states.ACTIVE
            or states.kst_day(found["finished_at"]) == states.kst_day(now)
        ):
            return
        self.submit(backfill.PRICE_ALL_KEY, reason="expired", priority=states.PRICE_ALL)

    def _failed_today(self, spid):
        found = self.store.job(f"detail:{spid}")
        return (
            found is not None
            and found["state"] == states.FAILED
            and states.kst_day(found["finished_at"]) == states.kst_day(self.clock())
        )

    def run_background(self):
        """대기열이 비었으면 상세를 한 장 받을 작업을 넣는다. 넣었으면 True.

        승인받은 일회성 실행에서는 하지 않고, 남은 횟수가 남겨 둘 수보다 적으면 멈춘다.
        """
        if self.allow_manual or self.blocked_reason() is not None:
            return False
        now = self.clock()
        left = self.settings.daily_limit - self.store.used(now)
        if left < self.settings.background_reserve or self.store.waiting():
            return False
        spid = self.details.next(now, self.store.requested(), skip=self._failed_today)
        if spid is None:
            return False
        self.submit(f"detail:{spid}", reason="background", priority=states.BACKGROUND)
        return True

    def _take(self):
        if self.max_requests is None:
            return True
        if self.run_id is not None:
            return self.store.take_run(self.run_id, self.max_requests)
        self._sent += 1
        return self._sent <= self.max_requests

    def send(self, url, form, resource, **options):
        """실행 상한, 하루 상한, 중단 상태를 확인하고 보낸다."""
        if not self._take():
            raise BudgetExhausted("이 실행의 요청 상한에 도달했습니다.")
        return self._sender(url, form, resource, **options)

    def _run(self, job):
        key = job["_id"]
        kind, _, target = key.partition(":")
        if kind == "detail":
            self.store.progress(key, 0, 1, at=self.clock(), lease=LEASE)
            fetch_detail(
                self.database,
                self.send,
                int(target),
                season_policy=self.season_policy,
                now=self.clock(),
            )
            self.store.progress(key, 1, 1, at=self.clock(), lease=LEASE)
            return None
        if kind not in ("price", "members"):
            raise JobFailed("unsupported_job", key)
        if key == backfill.PRICE_ALL_KEY:
            return self._run_price_all(job)
        found = self.database["team_color"].find_one({"_id": target})
        if found is None:
            raise JobFailed("unknown_team_color", target)
        search = self._search(key)
        try:
            return search.run(
                TeamColorDoc.from_document(found),
                members=kind == "members",
                scope=job["scope"],
                cells=job.get("cells"),
            )
        finally:
            if search.unknown_cards:
                self.store.note_unknown_cards(self.clock())

    def _search(self, key):
        return TeamSearch(
            self.database,
            self.send,
            template=json.loads(
                self.settings.template_path.read_text(encoding="utf-8")
            ),
            season_policy=self.season_policy,
            progress=lambda done, expected: self.store.progress(
                key, done, expected, at=self.clock(), lease=LEASE
            ),
        )

    def _run_price_all(self, job):
        pending = job.get("pending")
        if pending is None:
            pending = backfill.price_cells(self.database)
        search = self._search(job["_id"])
        try:
            left = search.price_cells(
                pending, lambda: self.store.waiting(priority=states.USER)
            )
        finally:
            if search.unknown_cards:
                self.store.note_unknown_cards(self.clock())
        if left:
            raise Paused(left)
        return None

    # 스레드

    def start(self):
        if self._thread is not None:
            return
        self._stopping.clear()
        self._thread = threading.Thread(
            target=self._loop, name="frs-crawler", daemon=True
        )
        self._thread.start()

    def stop(self, timeout=60):
        """진행 중인 작업을 마친 뒤 멈춘다."""
        self._stopping.set()
        with self._changed:
            self._changed.notify_all()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def _loop(self):
        while not self._stopping.is_set():
            try:
                ran = self.run_next() or self.run_background()
            except Exception:
                log.exception("수집 스레드의 DB 접근이 실패했습니다.")
                ran = False
            if not ran:
                with self._changed:
                    self._changed.wait(IDLE_SECONDS)
