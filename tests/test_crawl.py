"""수집기, 작업 대기열, 중단 장치를 합성 응답과 메모리 DB 대역으로 검증한다.

네트워크를 쓰지 않으며 전송 간격은 가짜 단조 시계로 잰다.
"""

import copy
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from test_ability_parser import ability_html
from test_load_live import Collection, Database

from FRS.agent.live_material import LiveMaterial
from FRS.core.data_needs import list_deadline
from FRS.core.freshness import UNTIL_CHANGED, load_season_policy
from FRS.crawl import store as states
from FRS.crawl.__main__ import run as cli
from FRS.crawl.settings import CrawlSettings
from FRS.crawl.worker import Crawler
from FRS.schema.live import PlayerCardDoc, TeamColorDoc
from FRS.utils.crawling.player_list_parser import STAT_NAMES
from FRS.utils.crawling.realdata_catalog import LIST_STAT_NAMES, STAT_ROUNDS
from FRS.utils.crawling.request_timing import SECOND_NS, SendStartPacer

TEAM = "affiliation:1001"
KEY, MEMBERS = f"price:{TEAM}", f"members:{TEAM}"
START = datetime(2027, 1, 2, tzinfo=timezone.utc)
EMPTY = '<div class="tr empty">\n<span class="txt">검색 결과가 없습니다.</span></div>'
# 카드 번호 → (급여, OVR). 앞의 둘은 같은 선수다.
CARDS = {100_000_001: (22, 100), 101_000_001: (30, 110), 300_000_002: (40, 120)}


# --- 메모리 DB 대역 ---------------------------------------------------------


def _get(document, path):
    for part in path.split("."):
        if not isinstance(document, dict) or part not in document:
            return False, None
        document = document[part]
    return True, document


def _set(document, path, value):
    *parents, last = path.split(".")
    for part in parents:
        document = document.setdefault(part, {})
    document[last] = value


def _matches(document, selector):
    for key, wanted in selector.items():
        if key == "$or":
            if not any(_matches(document, item) for item in wanted):
                return False
            continue
        found, value = _get(document, key)
        if isinstance(wanted, dict) and any(k.startswith("$") for k in wanted):
            for operator, operand in wanted.items():
                if operator == "$in":
                    ok = value in operand
                elif operator == "$lt":
                    ok = found and value is not None and value < operand
                elif operator == "$exists":
                    ok = found is operand
                else:
                    raise NotImplementedError(operator)
                if not ok:
                    return False
        elif value != wanted:
            return False
    return True


class FakeCollection(Collection):
    def find(self, selector):
        return [copy.deepcopy(d) for d in self.documents if _matches(d, selector)]

    def find_one(self, selector):
        found = self.find(selector)
        return found[0] if found else None

    def insert_one(self, document):
        self.insert_many([dict(document)])

    def _stored(self, selector):
        return [d for d in self.documents if _matches(d, selector)]

    def _apply(self, document, update, *, inserting):
        for operator, values in update.items():
            for path, value in values.items():
                if operator == "$set" or (operator == "$setOnInsert" and inserting):
                    _set(document, path, copy.deepcopy(value))
                elif operator == "$inc":
                    _set(document, path, (_get(document, path)[1] or 0) + value)
                elif operator == "$push":
                    _set(document, path, [*(_get(document, path)[1] or []), value])

    def update_one(self, selector, update, upsert=False):
        with self.database.lock:
            found = self._stored(selector)
            if found:
                self._apply(found[0], update, inserting=False)
            elif upsert:
                document = {
                    k: v for k, v in selector.items() if not isinstance(v, dict)
                }
                self._apply(document, update, inserting=True)
                self.insert_one(document)

    def find_one_and_update(self, selector, update, sort=None, return_document=None):
        with self.database.lock:
            found = self._stored(selector)
            for key, _ in reversed(sort or ()):
                found.sort(key=lambda d: d[key])
            if not found:
                return None
            self._apply(found[0], update, inserting=False)
            return copy.deepcopy(found[0])

    def replace_one(self, selector, document, upsert=False):
        with self.database.lock:
            found = self._stored(selector)
            if found:
                kept = found[0].get("_id")
                found[0].clear()
                found[0].update(copy.deepcopy(document))
                found[0].setdefault("_id", kept)
            elif upsert:
                self.insert_one(document)

    def delete_one(self, selector):
        found = self._stored(selector)
        if found:
            self.documents.remove(found[0])


class FakeMongo(Database):
    def __init__(self):
        super().__init__()
        self.lock = threading.RLock()

    def __missing__(self, name):
        self[name] = FakeCollection(self, name)
        return self[name]


# --- 합성 목록 서버 ----------------------------------------------------------


def row_html(spid, card, level, columns):
    salary, ovr = card["salary"], card["ovr"]
    prices = "".join(
        f'<span class="span_bp{grade}" title="{card["price"]}" '
        f'alt="{card["price"]}">축약</span>'
        for grade in range(5, 12)
    )
    stats = "".join(
        f'<div class="td td_ar"><span class="skillData_{spid}" '
        f'data-type="{column}">{card["stats"][STAT_NAMES[column]]}</span></div>'
        for column in columns
    )
    return f'''<div id="area_playerunit_{spid}"><div class="tr">
      <div class="td default">
        <div class="info_top"><div class="name">{card["name"]}</div>
          <input name="Strong{spid}" value="{level}/9"></div>
        <div class="info_middle"><span class="position"><span class="txt">ST</span>
          <span class="skillData_{spid}">{ovr}</span></span>
          <div class="foot">L4 - R5</div></div>
        <div class="info_bottom"><div class="en_wrap">
          <a class="ability en_level{level}">{level}</a></div></div>
      </div>
      <div class="td td_ar"><span class="pay">{salary}</span></div>
      <div class="td td_ar"><span class="skillData_{spid}">{ovr}</span></div>
      {stats}<div class="td td_ar_bp bp_{spid}">{prices}</div>
    </div></div>'''


def new_card(salary, ovr, spid):
    return dict(
        salary=salary,
        ovr=ovr,
        price=1000 + spid % 1000,
        name=f"가상선수{spid % 1_000_000}",
        stats={name: 105 for name in LIST_STAT_NAMES},
    )


class Response:
    def __init__(self, status, body):
        self.status_code, self.content = status, body.encode()

    def close(self):
        pass


class Site:
    """급여와 시즌으로 카드를 거르고 요청한 네 열을 돌려준다."""

    def __init__(self, cards=CARDS):
        self.cards = {spid: new_card(*value, spid) for spid, value in cards.items()}
        self.calls = []
        # 몇 번째 요청(1부터)에 어떤 상태 코드를 낼지
        self.status = {}
        self.broken = False

    def request(self, method, url, data=None, **options):
        assert options["allow_redirects"] is False
        self.calls.append((method, url, data))
        status = self.status.get(len(self.calls), 200)
        if status != 200:
            return Response(status, "차단")
        if "PlayerAbility" in url:
            return Response(200, ability_html(spid=data["spid"]))
        low, high = int(data["n4SalaryMin"]), int(data["n4SalaryMax"])
        seasons = [int(v) for v in data["strSeason"].split(",") if v]
        columns = tuple(data[f"strSkill{i}"] for i in range(1, 5))
        found = [
            (spid, card)
            for spid, card in sorted(self.cards.items())
            if (self.broken or low <= card["salary"] <= high)
            and (not seasons or spid // 1_000_000 in seasons)
        ][:200]
        if not found:
            return Response(200, EMPTY)
        level = int(data["n1Strong"])
        return Response(200, "".join(row_html(s, c, level, columns) for s, c in found))


class Time:
    """전송 간격을 재는 가짜 시계. sleep은 시각만 옮긴다."""

    def __init__(self):
        self.ns = 0
        self.started = []
        self.lock = threading.Lock()

    def now(self):
        return START + timedelta(seconds=self.ns / SECOND_NS)

    def monotonic_ns(self):
        with self.lock:
            self.ns += 1000
            return self.ns

    def sleep(self, seconds):
        with self.lock:
            self.ns += int(seconds * SECOND_NS) + 1

    def pacer(self):
        timer = self

        class Recording(SendStartPacer):
            def mark_started(self):
                stamp = super().mark_started()
                timer.started.append(stamp.started_ns)
                return stamp

        return Recording(
            monotonic_ns=self.monotonic_ns, sleep=self.sleep, clock=self.now
        )


def form_template():
    return {
        "n4LeagueId": "0",
        "n4TeamId": "",
        "n1History": "0",
        "teamcolorid": "0",
        "n4SalaryMin": "4",
        "n4SalaryMax": "99",
        "n4PageNo": "1",
        "n1Strong": "1",
        "strSeason": "",
        "n4OvrMin": "0",
        "n4OvrMax": "200",
        "n4BirthYearMin": "1900",
        "n4BirthYearMax": "2010",
        "n4HeightMin": "140",
        "n4HeightMax": "250",
        **{f"strSkill{i}": s for i, s in enumerate(STAT_ROUNDS[0], 1)},
    }


@pytest.fixture
def settings(tmp_path):
    path = tmp_path / "form.json"
    path.write_text(json.dumps(form_template()), encoding="utf-8")
    return CrawlSettings(auto=True, template_path=path, raw_root=tmp_path / "raw/live")


@pytest.fixture
def database():
    database = FakeMongo()
    database["team_color"].insert_one(
        TeamColorDoc(
            id=TEAM,
            kind="affiliation",
            type="club",
            name="가팀",
            search_filter={"n4LeagueId": "13", "n4TeamId": "9"},
        ).to_document()
    )
    return database


class Harness:
    def __init__(self, database, settings, site=None):
        self.database, self.settings = database, settings
        self.site = site or Site()
        self.time = Time()
        self.crawler = self.new_crawler()

    def new_crawler(self, **options):
        return Crawler(
            self.database,
            settings=options.pop("settings", self.settings),
            session=self.site,
            clock=self.time.now,
            pacer=self.time.pacer(),
            **options,
        )

    def run(self, key, **options):
        self.crawler.submit(key, reason="missing", **options)
        assert self.crawler.run_next()
        return self.crawler.store.job(key)

    def card(self, spid):
        return PlayerCardDoc.from_document(
            self.database["player_card"].find_one({"_id": spid})
        )

    def later(self, **delta):
        self.time.sleep(timedelta(**delta).total_seconds())

    def needs(self):
        live = LiveMaterial(self.database)
        return live.needs(TEAM, self.time.now())


@pytest.fixture
def harness(database, settings):
    return Harness(database, settings)


# --- 수집 -------------------------------------------------------------------


def test_members_are_collected_with_full_values(harness):
    job = harness.run(MEMBERS)

    assert (job["state"], job["failure"]) == ("done", None)
    # 급여 5칸 + 카드가 있는 3칸의 능력치 4회차
    assert len(harness.site.calls) == 5 + 3 * 4
    assert job["requests"] == {"done": 17, "expected": 17}
    card = harness.card(101_000_001)
    assert (card.salary, card.position_ovr, card.left_foot) == (30, {"ST": 110}, 4)
    assert set(card.stats) == set(LIST_STAT_NAMES)
    assert card.detail_observation is None
    assert card.list_observation.valid_until == UNTIL_CHANGED
    live = harness.card(300_000_002).list_observation
    assert live.valid_until == live.observed_at + timedelta(days=35)
    members = harness.database["team_color_member"].find({})
    assert {(m["basis"], m["ref_id"], m["effect"]) for m in members} == {
        ("person", 1, "include"),
        ("person", 2, "include"),
    }
    team = harness.database["team_color"].find_one({"_id": TEAM})
    assert team["members_valid_until"] - team["members_observed_at"] == timedelta(
        days=35
    )
    # 받은 값으로 만든 DB는 더 받을 것이 없다.
    assert harness.needs() == ()


def test_raw_responses_and_request_log_are_kept(harness, settings):
    harness.run(MEMBERS)

    folder = settings.raw_root / "2027-01-02"
    entries = [
        json.loads(line)
        for line in (folder / "manifest.jsonl").read_text("utf-8").splitlines()
    ]
    assert len(entries) == 17 == len(list(folder.glob("*.body")))
    assert all((folder / entry["path"]).is_file() for entry in entries)
    log = harness.database["crawl_log"].find({})
    assert len(log) == 17
    assert {row["outcome"] for row in log} == {"ok"}
    assert harness.crawler.store.used(harness.time.now()) == 17


def test_requests_are_at_least_a_second_apart(harness):
    harness.run(MEMBERS)

    gaps = [b - a for a, b in zip(harness.time.started, harness.time.started[1:])]
    assert len(gaps) == 16 and min(gaps) >= SECOND_NS


def test_unchanged_values_take_one_round(harness):
    harness.run(MEMBERS)
    harness.later(hours=25)
    (need,) = harness.needs()
    assert need.key == KEY
    before = len(harness.site.calls)

    job = harness.run(KEY)

    assert job["state"] == "done"
    assert len(harness.site.calls) - before == 5
    assert harness.needs() == ()


def test_a_changed_value_refetches_that_cell_and_expires_the_detail(harness):
    harness.run(MEMBERS)
    spid = 101_000_001
    stored = harness.card(spid)
    detailed = stored.model_copy(
        update=dict(
            height=180,
            detail_observation=stored.list_observation.model_copy(
                update={"valid_until": UNTIL_CHANGED}
            ),
        )
    )
    harness.database["player_card"].replace_one({"_id": spid}, detailed.to_document())
    harness.site.cards[spid]["ovr"] = 111
    before = len(harness.site.calls)

    harness.run(KEY)

    assert len(harness.site.calls) - before == 5 + 4
    card = harness.card(spid)
    assert card.position_ovr == {"ST": 111}
    assert list_deadline(card, load_season_policy()) == UNTIL_CHANGED
    assert card.detail_observation.valid_until is None


def test_a_narrowed_search_asks_for_the_season_and_salary_only(harness):
    harness.run(KEY, scope=dict(season_ids=[101], salary=[30, 30]))

    forms = [data for _, _, data in harness.site.calls]
    assert {form["strSeason"] for form in forms} == {",101,"}
    assert {(f["n4SalaryMin"], f["n4SalaryMax"]) for f in forms} == {("30", "30")}
    assert len(forms) == 5
    # 범위를 좁힌 검색은 다음 검색의 시작 칸을 바꾸지 않는다.
    assert harness.crawler.store.job(KEY)["cells"] is None


def test_a_full_cell_is_split_until_it_fits(database, settings):
    cards = {100_000_000 + n: (22 + n % 2, 100) for n in range(1, 251)}
    harness = Harness(database, settings, Site(cards))

    job = harness.run(MEMBERS)

    assert (job["state"], job["failure"]) == ("done", None)
    assert len(database["player_card"].find({})) == 250
    leaves = harness.crawler.store.job(MEMBERS)["cells"]
    assert len(leaves) > 5
    # 다음 검색은 마지막으로 성공한 칸에서 시작해 다시 나누지 않는다.
    harness.run(KEY)
    before = len(harness.site.calls)
    harness.run(KEY)
    assert len(harness.site.calls) - before == len(
        harness.crawler.store.job(KEY)["cells"]
    )


# --- 중단 장치와 상한 ----------------------------------------------------------


@pytest.mark.parametrize("status", [403, 429, 302])
def test_a_blocked_response_halts_everything_until_resumed(harness, status):
    harness.site.status = {2: status}

    job = harness.run(MEMBERS)

    assert job["state"] == "failed"
    assert len(harness.site.calls) == 2
    assert harness.crawler.store.halted()["reason"].startswith("player_list")
    # 서버를 다시 시작해도 중단이 남는다.
    restarted = harness.new_crawler()
    restarted.submit(KEY, reason="missing")
    assert restarted.blocked_reason() == "halted"
    assert not restarted.run_next()
    assert len(harness.site.calls) == 2

    cli(
        ["resume", "--reason", "확인함"],
        store=restarted.store,
        settings=harness.settings,
        at=harness.time.now(),
    )
    assert restarted.run_next()
    assert restarted.store.job(KEY)["state"] == "done"


def test_a_response_that_breaks_the_filter_changes_nothing(harness):
    harness.run(MEMBERS)
    cards = copy.deepcopy(harness.database["card_price"].documents)
    harness.site.broken = True
    harness.site.cards[100_000_001]["price"] = 5

    job = harness.run(KEY)

    assert job["failure"] == "unexpected_response"
    assert harness.crawler.store.halted()
    assert harness.database["card_price"].documents == cards


def test_the_request_limit_counts_failures_and_is_never_passed(harness, settings):
    limited = CrawlSettings(
        auto=True,
        daily_limit=3,
        template_path=settings.template_path,
        raw_root=settings.raw_root,
    )
    crawler = harness.new_crawler(settings=limited)
    crawler.submit(MEMBERS, reason="missing")
    assert crawler.run_next()

    assert crawler.store.job(MEMBERS)["failure"] == "daily_limit"
    assert len(harness.site.calls) == 3
    assert crawler.blocked_reason() == "limit"
    crawler.submit(KEY, reason="missing")
    assert not crawler.run_next()
    assert len(harness.site.calls) == 3
    # 날짜가 바뀌면(KST) 다시 보낼 수 있다.
    harness.later(hours=15)
    assert crawler.blocked_reason() is None


def test_nothing_is_sent_while_automatic_crawling_is_off(harness, settings):
    off = CrawlSettings(
        template_path=settings.template_path, raw_root=settings.raw_root
    )
    crawler = harness.new_crawler(settings=off)
    crawler.submit(KEY, reason="missing")

    assert crawler.blocked_reason() == "disabled"
    assert not crawler.run_next()
    assert crawler.wait([KEY], 100)[KEY]["state"] == "queued"
    assert harness.site.calls == []


def test_a_one_off_run_stops_at_its_own_budget(harness, settings):
    off = CrawlSettings(
        template_path=settings.template_path, raw_root=settings.raw_root
    )
    with pytest.raises(ValueError):
        harness.new_crawler(settings=off, allow_manual=True)
    crawler = harness.new_crawler(settings=off, allow_manual=True, max_requests=4)
    crawler.submit(MEMBERS, reason="missing")

    assert crawler.run_next()
    assert crawler.store.job(MEMBERS)["failure"] == "budget_exhausted"
    assert len(harness.site.calls) == 4


# --- 대기열 ------------------------------------------------------------------


def test_ten_requests_for_one_team_crawl_once(harness):
    crawler = harness.crawler
    results = []

    def request():
        crawler.submit(KEY, reason="expired")
        results.append(crawler.wait([KEY], 10**9)[KEY]["state"])

    waiters = [threading.Thread(target=request) for _ in range(10)]
    for waiter in waiters:
        waiter.start()
    # 모두 같은 작업을 기다린 뒤에 실행한다.
    while crawler.store.job(KEY) is None:
        pass
    assert len(harness.database["crawl_job"].find({})) == 1
    crawler.start()
    for waiter in waiters:
        waiter.join(timeout=30)
    crawler.stop()

    assert results == ["done"] * 10
    # 작업이 끝난 뒤의 백그라운드 상세 요청은 세지 않는다.
    first_rounds = [
        data
        for _, url, data in harness.site.calls
        if "PlayerAbility" not in url and data["strSkill1"] == "sprintspeed"
    ]
    assert len(first_rounds) == 5


def test_queue_order_and_background_reserve(harness, settings):
    low = CrawlSettings(
        auto=True,
        daily_limit=400,
        background_reserve=500,
        template_path=settings.template_path,
        raw_root=settings.raw_root,
    )
    crawler = harness.new_crawler(settings=low)
    crawler.submit("detail:1", reason="background", priority=states.BACKGROUND)
    assert not crawler.run_next()

    crawler = harness.crawler
    harness.later(seconds=1)
    crawler.submit("price:all", reason="expired", priority=states.PRICE_ALL)
    harness.later(seconds=1)
    crawler.submit(KEY, reason="expired")
    order = []
    while crawler.run_next():
        order.append(
            max(
                crawler.store.jobs.find({"state": {"$in": ["done", "failed"]}}),
                key=lambda job: (job["finished_at"], job["_id"]),
            )["_id"]
        )
        harness.later(seconds=1)
    assert order == [KEY, "price:all", "detail:1"]


def test_an_abandoned_job_is_taken_again_after_its_lease(harness):
    crawler = harness.crawler
    crawler.submit(KEY, reason="missing")
    lease = timedelta(seconds=90)
    assert crawler.store.claim(harness.time.now(), lease)["_id"] == KEY

    assert crawler.store.claim(harness.time.now(), lease) is None
    harness.later(seconds=91)
    assert crawler.store.claim(harness.time.now(), lease)["_id"] == KEY


def test_a_queued_job_widens_to_cover_a_second_request(harness):
    crawler = harness.crawler
    crawler.submit(KEY, reason="expired", scope=dict(season_ids=[300], salary=[20, 25]))
    job = crawler.submit(
        KEY, reason="expired", scope=dict(season_ids=[101], salary=[30, 31])
    )
    assert job["scope"] == dict(season_ids=[101, 300], salary=[20, 31])
    assert crawler.submit(KEY, reason="missing")["scope"] == dict(
        season_ids=None, salary=None
    )


# --- 상세 --------------------------------------------------------------------

SPID = 100_000_001


def stored_card(database, salary=20):
    database["player_card"].insert_one(
        PlayerCardDoc(
            id=SPID,
            person_id=1,
            season_id=100,
            name="가상선수_0001",
            positions=("ST",),
            position_ovr={"ST": 105},
            salary=salary,
            stats={name: 105 for name in LIST_STAT_NAMES},
            left_foot=4,
            right_foot=5,
            list_observation=dict(
                observed_at=START,
                valid_until=UNTIL_CHANGED,
                source_sha256="a" * 64,
            ),
        ).to_document()
    )


def test_a_detail_request_stores_every_ability(harness):
    stored_card(harness.database)

    job = harness.run(f"detail:{SPID}")

    assert (job["state"], job["failure"]) == ("done", None)
    card = harness.card(SPID)
    assert len(card.stats) == 34
    assert (card.height, card.weight, card.physical) == (180, 75, "보통")
    assert (card.dribble_skill, card.skills) == (6, ("가상특성",))
    assert card.detail_observation.valid_until == UNTIL_CHANGED


def test_a_detail_that_disagrees_with_the_list_expires_the_card(harness):
    stored_card(harness.database, salary=21)

    job = harness.run(f"detail:{SPID}")

    assert job["failure"] == "list_changed"
    card = harness.card(SPID)
    assert card.list_observation.valid_until is None
    assert card.detail_observation is None
    assert harness.crawler.store.halted() is None


def test_status_reports_the_halt_and_todays_count(harness, capsys):
    harness.site.status = {1: 403}
    harness.run(KEY)

    cli(
        ["status"],
        store=harness.crawler.store,
        settings=harness.settings,
        at=harness.time.now(),
    )

    printed = json.loads(capsys.readouterr().out)
    assert printed["used_today"] == 1
    assert printed["remaining_today"] == 4499
    assert "blocked" in printed["halted"]["reason"]
    assert printed["jobs"] == {"failed": 1}


def test_settings_default_to_sending_nothing():
    settings = CrawlSettings.from_env({})
    assert (settings.auto, settings.daily_limit, settings.background_reserve) == (
        False,
        4500,
        500,
    )
    assert (settings.wait_seconds, settings.detail_limit) == (240, 90)
    assert CrawlSettings.from_env({"CRAWL_AUTO": "1"}).auto
    with pytest.raises(ValueError):
        CrawlSettings.from_env({"CRAWL_AUTO": "yes"})
    assert Path(settings.raw_root).parts[-3:] == ("data", "raw", "live")
