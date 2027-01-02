"""요청 하나를 예약하고 보내며 원본과 기록을 남긴다.

전송은 수집기의 `live_fetch`를 그대로 쓴다(기본 User-Agent, 리디렉션 금지, 재시도 0회,
초당 1회). 실패한 요청은 전체를 중단시킨다.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import requests

from FRS.crawl.store import kst_day
from FRS.schema.models import CrawlLog, FailureKind, FetchOutcome, SourceKind
from FRS.utils.crawling.realdata_catalog import CatalogStopped, live_fetch
from FRS.utils.crawling.request_timing import SendStartPacer


class RequestFailed(RuntimeError):
    def __init__(self, kind, message=""):
        self.kind = kind
        super().__init__(f"{kind}: {message}" if message else kind)


class BudgetExhausted(RuntimeError):
    """이 실행에 허용한 요청 수를 다 썼다."""


def default_session():
    session = requests.Session()
    # 환경의 프록시 설정을 따르지 않는다.
    session.trust_env = False
    return session


class _Recording:
    """실제 전송의 상태 코드를 남기는 세션 껍데기."""

    def __init__(self, session):
        self.session, self.status = session, None

    def request(self, method, url, **options):
        self.status = None
        response = self.session.request(method, url, **options)
        self.status = response.status_code
        return response


def _now():
    return datetime.now(timezone.utc)


class Sender:
    def __init__(
        self, store, *, raw_root, daily_limit, session=None, clock=_now, pacer=None
    ):
        self.store = store
        self.raw_root = Path(raw_root)
        self.daily_limit = daily_limit
        self.clock = clock
        self._session = _Recording(session or default_session())
        self._send = live_fetch(self._session, pacer=pacer or SendStartPacer())

    def __call__(self, url, form, resource, *, spid=None, level=None):
        """(본문, 기록). 상한·중단 상태면 보내지 않는다."""
        at = self.clock()
        attempt = self.store.reserve(at, self.daily_limit)
        started = self.clock()
        try:
            timed = self._send(url, form, resource)
        except CatalogStopped as error:
            kind = error.failure["kind"]
            self._log(at, resource, spid, level, attempt, started, kind)
            self.store.halt(f"{resource}: {kind}", self.clock())
            raise RequestFailed(kind, error.failure["message"]) from None
        except BaseException:
            self._log(at, resource, spid, level, attempt, started, "interrupted")
            raise
        body, observed = timed.body, timed.stamp.sent_at
        entry = self._save(body, url, form, resource, observed, attempt)
        self._log(observed, resource, spid, level, attempt, started, None)
        return body, entry

    def _save(self, body, url, form, resource, observed, attempt):
        day = kst_day(observed)
        folder = self.raw_root / day
        folder.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(body).hexdigest()
        name = f"{observed:%H%M%S%f}-{attempt:05d}-{resource}.body"
        (folder / name).write_bytes(body)
        entry = dict(
            path=name,
            attempt=attempt,
            resource=resource,
            url=url,
            method="GET" if form is None else "POST",
            form=form,
            status_code=200,
            observed_at=observed.isoformat(),
            sha256=digest,
        )
        with (folder / "manifest.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def _log(self, at, resource, spid, level, attempt, started, kind):
        status = self._session.status
        if kind is None:
            outcome, failure = FetchOutcome.OK, None
        else:
            try:
                failure = FailureKind(kind)
            except ValueError:
                failure = FailureKind.UNEXPECTED_RESPONSE
            outcome = FetchOutcome.STOPPED
        if failure == FailureKind.BLOCKED and status not in (403, 429):
            failure = FailureKind.UNEXPECTED_RESPONSE
        duration = (self.clock() - started).total_seconds()
        self.store.log.insert_one(
            CrawlLog(
                batch_id=f"live-{kst_day(at)}",
                source=SourceKind.WEB,
                observed_at=at,
                delete_after=None,
                spid=spid,
                resource=resource,
                reinforce_level=level,
                outcome=outcome,
                attempt=attempt,
                duration_ms=max(0, int(duration * 1000)),
                http_status=status,
                failure_kind=failure,
            ).to_document()
        )
