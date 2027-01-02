"""`live` 공급기: 추천 전에 없는 값을 받고 요청마다 `frs_live` 스냅샷을 만든다.

수집은 `Gate` 밖에서 수집 스레드가 한다. 여기서는 필요한 작업을 넣고 기다린다.
"""

import hashlib
from dataclasses import dataclass
from datetime import timedelta, timezone

from FRS.agent.live_material import LiveMaterial, LiveMaterialError
from FRS.core.candidate_search.search import BatchSelection
from FRS.crawl import store as states

# 추천 도중 만료될 가격이 섞이지 않게 남은 유효시간이 이보다 짧으면 만료로 본다.
PRICE_MARGIN = timedelta(minutes=10)
# 요청마다 스냅샷이 다르므로 상태 조회에는 고정 ID를 쓴다.
LIVE_BATCH = "live"
LIVE_ID = hashlib.sha256(b"frs_live").hexdigest()
# 상태 조회의 기한은 자료의 기한이 아니라 서버가 요청을 받는 창이다.
READY_WINDOW = timedelta(hours=24)
KST = timezone(timedelta(hours=9))


class LiveRuntime:
    """서비스가 쓰는 `frs_live` 읽기와 수집기. 수집기가 없으면 DB 값만 쓴다."""

    data_mode = "observed"
    material_id = LIVE_ID

    def __init__(self, source, crawler, *, clock, client=None):
        if not isinstance(source, LiveMaterial):
            raise TypeError("LiveMaterial이 필요합니다.")
        self.source, self.crawler, self.client = source, crawler, client
        self.clock = clock
        self.started_at = clock()

    @property
    def batches(self):
        return BatchSelection(
            **{name: LIVE_BATCH for name in BatchSelection.model_fields}
        )

    def start(self):
        if self.crawler is not None:
            self.crawler.start()

    def close(self):
        if self.crawler is not None:
            self.crawler.stop(timeout=5)
        if self.client is not None:
            self.client.close()

    def snapshot(self, t0, *, teams=(), spids=()):
        """DB에 없는 클럽은 빼고 읽는다. 그 클럽은 판정이 거절한다."""
        known = self.known_teams(teams)
        return self.source.snapshot(
            t0,
            teams=tuple(name for name in teams if name in known),
            spids=spids,
            drop_stale=PRICE_MARGIN,
        )

    # 카드 조회 API가 쓰는 범위 읽기. 요청마다 지금의 값을 읽는다.

    def load_teams(self, batches, names):
        known = self.known_teams(names)
        names = tuple(name for name in names if name in known)
        snapshot = self.source.snapshot(self.clock(), teams=names)
        return snapshot.load_teams(snapshot.batches, names)

    def load_cards(self, batches, spids):
        snapshot = self.source.snapshot(self.clock(), spids=tuple(spids))
        return snapshot.load_cards(snapshot.batches, spids)

    def season_labels(self):
        return {
            row["_id"]: row["code"]
            for row in self.source.database["season"].find({})
            if row.get("code")
        }

    # 수집

    @property
    def wait_seconds(self):
        return 0 if self.crawler is None else self.crawler.settings.wait_seconds

    def known_teams(self, names):
        """DB에 클럽 팀컬러가 있는 이름. 없는 팀은 스냅샷에서 읽지 않는다."""
        found = set()
        for name in names:
            try:
                self.source.club(name)
            except LiveMaterialError:
                continue
            found.add(name)
        return found

    def needs(self, teams, at):
        found = []
        for name in teams:
            try:
                team = self.source.club(name)
            except LiveMaterialError:
                continue
            if self.crawler is not None:
                self.crawler.store.note_requested((team.id,), at)
            found += self.source.needs(team.id, at, price_margin=PRICE_MARGIN)
        return tuple(found)

    def blocked_reason(self):
        """수집할 수 없는 이유. 수집기가 없으면 `disabled`다."""
        return "disabled" if self.crawler is None else self.crawler.blocked_reason()

    def submit(self, needs):
        """작업 키들. 명단이 필요한 팀은 명단 작업만 넣는다(가격까지 받는다)."""
        members = {n.team_color_id for n in needs if n.kind == "members"}
        keys = []
        for need in needs:
            if need.kind == "price" and need.team_color_id in members:
                continue
            scope = None
            if need.kind == "price":
                scope = dict(
                    season_ids=None
                    if need.season_ids is None
                    else list(need.season_ids),
                    salary=None if need.salary is None else list(need.salary),
                )
            self.crawler.submit(need.key, reason=need.reason, scope=scope)
            keys.append(need.key)
        return tuple(keys)

    @property
    def detail_limit(self):
        return 0 if self.crawler is None else self.crawler.settings.detail_limit

    def submit_details(self, spids):
        """뽑힌 선수의 상세 작업 키들."""
        keys = []
        for spid in spids:
            key = f"detail:{spid}"
            self.crawler.submit(key, reason="missing")
            keys.append(key)
        return tuple(keys)

    def unfetched_details(self, keys):
        """상세를 받지 못한 카드 번호. 실패했거나 아직 끝나지 않은 작업이다."""
        return frozenset(
            int(key.partition(":")[2])
            for key in keys
            if self.crawler.store.job(key)["state"] != states.DONE
        )

    def detail_progress(self, keys):
        """(끝난 카드 수, 받을 카드 수, 모두 끝났는가)."""
        states_now = [self.crawler.store.job(key)["state"] for key in keys]
        done = sum(state not in states.ACTIVE for state in states_now)
        finished = done == len(keys)
        if not finished and self.blocked_reason() is not None:
            finished = states.RUNNING not in states_now
        return done, len(keys), finished

    def progress(self, keys):
        """(끝난 요청 수, 예상 요청 수, 모두 끝났는가)."""
        jobs = [self.crawler.store.job(key) for key in keys]
        finished = all(job["state"] not in states.ACTIVE for job in jobs)
        if not finished and self.blocked_reason() is not None:
            # 막혀서 대기만 하는 작업은 기다리지 않는다. 실행 중이면 저장까지 기다린다.
            finished = all(job["state"] != states.RUNNING for job in jobs)
        return (
            sum(job["requests"]["done"] for job in jobs),
            sum(job["requests"]["expected"] for job in jobs),
            finished,
        )

    def verdict(self, snapshot, teams, *, timed_out=False):
        """(추천할 수 없으면 오류 코드, 마지막 가격 확인 시각, 뺀 카드 수)."""
        if not teams:
            return Verdict()
        if set(teams) - self.known_teams(teams):
            return Verdict("price_unavailable")
        remaining = self.needs(teams, snapshot.t0)
        checked = snapshot.price_checked_at
        if timed_out and remaining:
            return Verdict("crawl_timeout")
        # 소속을 모르거나 만료됐거나, 쓸 수 있는 가격이 하나도 없으면 추천하지 않는다.
        if any(need.kind == "members" for need in remaining) or not snapshot.priced:
            if self.blocked_reason() == "limit":
                return Verdict("crawl_limit_reached")
            return Verdict("price_unavailable", checked)
        return Verdict(unpriced=len(snapshot.unpriced))


@dataclass(frozen=True)
class Verdict:
    error: str | None = None
    checked_at: object = None
    unpriced: int = 0

    def last_checked(self):
        """화면에 보일 마지막 가격 확인 시각. 확인한 적이 없으면 None이다."""
        if self.checked_at is None:
            return None
        return f"{self.checked_at.astimezone(KST):%Y-%m-%d %H:%M}(KST)"


class Memo:
    """조건을 먼저 읽을 때의 선택기·인용 응답을 계산에서 다시 쓴다."""

    def __init__(self, inner, method):
        self.inner, self.method, self.answers = inner, method, []

    def _once(self, argument):
        for seen, answer in self.answers:
            if seen == argument:
                return answer
        answer = getattr(self.inner, self.method)(argument)
        self.answers.append((argument, answer))
        return answer


class MemoSelector(Memo):
    def __init__(self, inner):
        super().__init__(inner, "select")

    def select(self, registry):
        return self._once(registry)


class MemoExtractor(Memo):
    def __init__(self, inner):
        super().__init__(inner, "extract_quotes")

    def extract_quotes(self, original):
        return self._once(original)


class TeamNeeded(Exception):
    def __init__(self, names):
        super().__init__("팀을 정했습니다.")
        self.names = tuple(names)


class Probe:
    """조건에서 팀만 알아내는 공급기. 자료를 읽으려는 순간 팀 이름을 알린다."""

    data_mode = "observed"

    @property
    def batches(self):
        return BatchSelection(
            **{name: LIVE_BATCH for name in BatchSelection.model_fields}
        )

    def load_teams(self, batches, names):
        raise TeamNeeded(names)

    def load(self, batches):
        raise TeamNeeded(())
