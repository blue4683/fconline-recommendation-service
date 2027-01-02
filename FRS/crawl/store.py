"""중단 상태, 하루 요청 수, 작업 대기열. 모두 `frs_live`에 있어 재시작해도 남는다.

요청 수는 보내기 전에 올린다. 결과를 모르는 요청도 상한에 든다.
"""

from datetime import timedelta

from pymongo import ReturnDocument

from FRS.core.freshness import KST, utc

STATE_ID = "global"
USER, PRICE_ALL, BACKGROUND = 0, 1, 2
QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"
ACTIVE = (QUEUED, RUNNING)


class CrawlHalted(RuntimeError):
    pass


class DailyLimitReached(RuntimeError):
    pass


def kst_day(at):
    return utc(at).astimezone(KST).date().isoformat()


def _merge_scope(first, second):
    """두 요청을 모두 덮는 검색 범위. None은 팀 전체다."""
    seasons = salary = None
    if first["season_ids"] is not None and second["season_ids"] is not None:
        seasons = sorted({*first["season_ids"], *second["season_ids"]})
    if first["salary"] is not None and second["salary"] is not None:
        pairs = (first["salary"], second["salary"])
        salary = [min(p[0] for p in pairs), max(p[1] for p in pairs)]
    return dict(season_ids=seasons, salary=salary)


class CrawlStore:
    def __init__(self, database):
        self.state = database["crawl_state"]
        self.jobs = database["crawl_job"]
        self.log = database["crawl_log"]

    # 중단과 상한

    def _ensure_state(self):
        self.state.update_one(
            {"_id": STATE_ID}, {"$setOnInsert": {"halted": None}}, upsert=True
        )

    def reserve(self, at, limit):
        """요청 하나를 예약한다. 중단 상태이거나 상한이면 예약하지 않는다."""
        day = f"days.{kst_day(at)}"
        self._ensure_state()
        self.state.update_one(
            {"_id": STATE_ID, day: {"$exists": False}}, {"$set": {day: 0}}
        )
        found = self.state.find_one_and_update(
            {"_id": STATE_ID, "halted": None, day: {"$lt": limit}},
            {"$inc": {day: 1}},
            return_document=ReturnDocument.AFTER,
        )
        if found is None:
            if self.halted() is not None:
                raise CrawlHalted("수집이 중단된 상태입니다.")
            raise DailyLimitReached("하루 요청 상한에 도달했습니다.")
        return found["days"][kst_day(at)]

    def halted(self):
        found = self.state.find_one({"_id": STATE_ID})
        return None if found is None else found.get("halted")

    def halt(self, reason, at):
        """첫 사유를 남긴다. 이미 중단 상태면 덮지 않는다."""
        self._ensure_state()
        self.state.update_one(
            {"_id": STATE_ID, "halted": None},
            {"$set": {"halted": dict(reason=reason, at=utc(at))}},
        )

    def resume(self, reason, at):
        if not reason or not reason.strip():
            raise ValueError("재개 사유를 적어야 합니다.")
        halted = self.halted()
        if halted is None:
            return None
        self.state.update_one(
            {"_id": STATE_ID},
            {
                "$set": {"halted": None},
                "$push": {
                    "resumes": dict(reason=reason.strip(), at=utc(at), halted=halted)
                },
            },
        )
        return halted

    def take_run(self, run_id, limit):
        """일회성 실행의 요청 하나를 예약한다. 상한에 닿았으면 False다."""
        key = f"run:{run_id}"
        self.state.update_one({"_id": key}, {"$setOnInsert": {"used": 0}}, upsert=True)
        return (
            self.state.find_one_and_update(
                {"_id": key, "used": {"$lt": limit}},
                {"$inc": {"used": 1}},
                return_document=ReturnDocument.AFTER,
            )
            is not None
        )

    def run_used(self, run_id):
        found = self.state.find_one({"_id": f"run:{run_id}"})
        return found["used"] if found else 0

    def note_unknown_cards(self, at):
        """DB에 없는 카드를 봤다. 전체 카드 목록을 다시 받을 근거다."""
        self._ensure_state()
        self.state.update_one({"_id": STATE_ID}, {"$set": {"unknown_card_at": utc(at)}})

    def used(self, at):
        found = self.state.find_one({"_id": STATE_ID}) or {}
        return found.get("days", {}).get(kst_day(at), 0)

    # 백그라운드 수집의 근거

    def note_requested(self, team_color_ids, at):
        """추천을 요청받은 팀. 남은 상세를 이 팀들부터 받는다."""
        for team_color_id in team_color_ids:
            self.state.update_one(
                {"_id": f"requested:{team_color_id}"},
                {
                    "$set": {
                        "kind": "requested",
                        "team_color_id": team_color_id,
                        "at": utc(at),
                    }
                },
                upsert=True,
            )

    def requested(self):
        """요청받은 팀컬러 ID. 최근 것부터다."""
        found = sorted(
            self.state.find({"kind": "requested"}),
            key=lambda row: row["at"],
            reverse=True,
        )
        return tuple(row["team_color_id"] for row in found)

    def note_priced(self, team_color_id, at):
        self.state.update_one(
            {"_id": f"priced:{kst_day(at)}"},
            {"$push": {"teams": team_color_id}},
            upsert=True,
        )

    def priced_today(self, at):
        """오늘(KST) 가격을 받은 팀 수."""
        found = self.state.find_one({"_id": f"priced:{kst_day(at)}"})
        return 0 if found is None else len(set(found["teams"]))

    # 작업 대기열

    def waiting(self, priority=None):
        """대기 중인 작업이 있는가."""
        selector = {"state": QUEUED}
        if priority is not None:
            selector["priority"] = priority
        return self.jobs.find_one(selector) is not None

    def pause(self, key, pending):
        """남은 일을 적고 대기열로 돌려놓는다."""
        self.jobs.update_one(
            {"_id": key},
            {"$set": {"state": QUEUED, "lease_until": None, "pending": pending}},
        )

    def forget_background(self, key):
        """성공한 백그라운드 작업은 지운다. 요청 이력은 `crawl_log`에 남는다."""
        self.jobs.delete_one({"_id": key, "state": DONE, "priority": BACKGROUND})

    def job(self, key):
        return self.jobs.find_one({"_id": key})

    def submit(self, key, *, reason, at, priority=USER, scope=None):
        """같은 대상이 대기·실행 중이면 새로 만들지 않는다. 호출자는 직렬이어야 한다."""
        scope = scope or dict(season_ids=None, salary=None)
        found = self.job(key)
        if found is not None and found["state"] in ACTIVE:
            changes = dict(priority=min(priority, found["priority"]))
            if found["state"] == QUEUED:
                changes["scope"] = _merge_scope(found["scope"], scope)
            self.jobs.update_one({"_id": key}, {"$set": changes})
            return self.job(key)
        document = dict(
            _id=key,
            reason=reason,
            priority=priority,
            state=QUEUED,
            scope=scope,
            requests=dict(done=0, expected=0),
            created_at=utc(at),
            lease_until=None,
            finished_at=None,
            failure=None,
            # 마지막으로 성공한 검색 칸은 이어받는다.
            cells=None if found is None else found.get("cells"),
        )
        self.jobs.replace_one({"_id": key}, document, upsert=True)
        return document

    def claim(self, at, lease: timedelta, *, background=True, keys=None):
        """대기 작업이나 lease가 끝난 실행 작업 하나를 우선순위 순으로 잡는다."""
        selector = {
            "$or": [
                {"state": QUEUED},
                {"state": RUNNING, "lease_until": {"$lt": utc(at)}},
            ]
        }
        if not background:
            selector["priority"] = {"$lt": BACKGROUND}
        if keys is not None:
            selector["_id"] = {"$in": list(keys)}
        return self.jobs.find_one_and_update(
            selector,
            {"$set": {"state": RUNNING, "lease_until": utc(at) + lease}},
            sort=[("priority", 1), ("created_at", 1)],
            return_document=ReturnDocument.AFTER,
        )

    def progress(self, key, done, expected, *, at, lease: timedelta):
        self.jobs.update_one(
            {"_id": key},
            {
                "$set": {
                    "requests": dict(done=done, expected=expected),
                    "lease_until": utc(at) + lease,
                }
            },
        )

    def finish(self, key, *, at, failure=None, cells=None):
        changes = dict(
            state=DONE if failure is None else FAILED,
            finished_at=utc(at),
            lease_until=None,
            failure=failure,
        )
        if cells is not None:
            changes["cells"] = cells
        self.jobs.update_one({"_id": key}, {"$set": changes})
