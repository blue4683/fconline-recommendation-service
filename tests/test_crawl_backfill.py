"""백그라운드 상세 수집과 전체 가격 갱신. 합성 응답과 메모리 DB 대역만 쓴다."""

from dataclasses import replace
from datetime import timedelta

from test_crawl import (
    CARDS,
    KEY,
    MEMBERS,
    START,
    TEAM,
    Harness,
    Site,
    database,
    settings,
)

from FRS.core.freshness import UNTIL_CHANGED
from FRS.crawl import backfill
from FRS.crawl import store as states
from FRS.schema.live import PlayerCardDoc, TeamColorMember
from FRS.utils.crawling.realdata_catalog import LIST_STAT_NAMES

__all__ = ["database", "settings"]
SPIDS = (100_000_001, 200_000_002, 300_000_003)


def listed(database, spid, salary=20):
    """목록 값만 있는 카드. 상세 대역(급여 20, 능력치 105)과 값이 같다."""
    database["player_card"].insert_one(
        PlayerCardDoc(
            id=spid,
            person_id=spid % 1_000_000,
            season_id=spid // 1_000_000,
            name=f"가상선수_{spid % 1_000_000:04d}",
            positions=("ST",),
            position_ovr={"ST": 105},
            salary=salary,
            stats={name: 105 for name in LIST_STAT_NAMES},
            left_foot=4,
            right_foot=5,
            list_observation=dict(
                observed_at=START, valid_until=UNTIL_CHANGED, source_sha256="a" * 64
            ),
        ).to_document()
    )


def member(database, spid):
    database["team_color_member"].insert_one(
        TeamColorMember(
            team_color_id=TEAM,
            basis="card",
            ref_id=spid,
            effect="include",
            observed_at=START,
            source_sha256="a" * 64,
        ).to_document()
    )


def drain(harness):
    """백그라운드가 더 할 일이 없을 때까지 돌리고 상세를 받은 순서를 돌려준다."""
    while harness.crawler.run_background():
        assert harness.crawler.run_next()
    return [int(call[2]["spid"]) for call in harness.site.calls]


def test_details_of_requested_teams_come_first(database, settings):
    for spid in SPIDS:
        listed(database, spid)
    member(database, SPIDS[2])
    harness = Harness(database, settings)
    harness.crawler.store.note_requested((TEAM,), harness.time.now())

    assert drain(harness) == [SPIDS[2], SPIDS[0], SPIDS[1]]
    assert all(harness.card(spid).detail_observation for spid in SPIDS)
    # 성공한 백그라운드 작업은 남기지 않는다.
    assert harness.crawler.store.job(f"detail:{SPIDS[0]}") is None


def test_background_stops_below_the_reserve(database, settings):
    for spid in SPIDS:
        listed(database, spid)
    harness = Harness(database, replace(settings, daily_limit=10, background_reserve=9))

    assert len(drain(harness)) == 2


def test_background_waits_for_queued_jobs_and_needs_auto(database, settings):
    listed(database, SPIDS[0])
    harness = Harness(database, settings)
    off = harness.new_crawler(settings=replace(settings, auto=False))
    manual = harness.new_crawler(allow_manual=True, max_requests=5)
    assert not off.run_background() and not manual.run_background()

    harness.crawler.submit(KEY, reason="missing")
    assert not harness.crawler.run_background()


def test_a_detail_that_failed_today_is_not_tried_again(database, settings):
    listed(database, SPIDS[0])
    harness = Harness(database, settings)
    harness.crawler.submit(f"detail:{SPIDS[0]}", reason="missing")
    harness.crawler.store.finish(
        f"detail:{SPIDS[0]}", at=harness.time.now(), failure="internal: ValueError"
    )

    assert not harness.crawler.run_background()


def test_small_seasons_share_a_cell_and_large_ones_split(database, monkeypatch):
    monkeypatch.setattr(backfill, "SEASON_BIN", 3)
    for number, season in enumerate((100, 101, 102, 103, 103, 103, 110), 1):
        listed(database, season * 1_000_000 + number)

    cells = backfill.price_cells(database)

    assert [c["seasons"] for c in cells if (c["low"], c["high"]) == (4, 99)] == [
        [100, 101, 102]
    ]
    assert [c["seasons"] for c in cells].count([103]) == 5
    assert all(110 not in c["seasons"] for c in cells)


def test_all_prices_are_refreshed_once_after_enough_teams(
    database, settings, monkeypatch
):
    monkeypatch.setattr(backfill, "PRICE_ALL_TEAMS", 1)
    harness = Harness(database, settings)
    # 기준 수까지는 팀별로만 받는다.
    harness.run(MEMBERS)
    assert harness.crawler.store.job(backfill.PRICE_ALL_KEY) is None
    monkeypatch.setattr(backfill, "PRICE_ALL_TEAMS", 0)
    harness.crawler._after_job(MEMBERS)
    job = harness.crawler.store.job(backfill.PRICE_ALL_KEY)
    assert (job["state"], job["priority"]) == ("queued", states.PRICE_ALL)
    before = len(harness.site.calls)

    harness.later(hours=1)
    assert harness.crawler.run_next()

    job = harness.crawler.store.job(backfill.PRICE_ALL_KEY)
    assert (job["state"], job["failure"]) == ("done", None)
    # 작은 시즌 셋은 한 칸이다.
    assert len(harness.site.calls) == before + 1
    observed = {d["observed_at"] for d in database["card_price"].find({})}
    # 전체 갱신의 관측 시각으로 모두 바뀐다.
    assert len(observed) == 1 and min(observed) > START + timedelta(hours=1)
    harness.run(KEY)
    assert harness.crawler.store.job(backfill.PRICE_ALL_KEY)["state"] == "done"


def test_all_prices_wait_when_too_few_requests_remain(database, settings, monkeypatch):
    monkeypatch.setattr(backfill, "PRICE_ALL_TEAMS", 0)
    harness = Harness(database, replace(settings, daily_limit=1000))

    harness.run(MEMBERS)

    assert harness.crawler.store.job(backfill.PRICE_ALL_KEY) is None


class Interrupting(Site):
    """첫 요청을 받는 동안 사용자 작업이 들어온다."""

    crawler = None

    def request(self, method, url, data=None, **options):
        response = super().request(method, url, data, **options)
        if self.crawler is not None:
            crawler, self.crawler = self.crawler, None
            crawler.submit(KEY, reason="expired")
        return response


def test_all_prices_give_way_to_a_user_job_and_resume(database, settings, monkeypatch):
    for spid, (salary, _) in CARDS.items():
        listed(database, spid, salary)
    monkeypatch.setattr(backfill, "SEASON_BIN", 1)
    site = Interrupting()
    harness = Harness(database, settings, site)
    site.crawler = harness.crawler
    crawler = harness.crawler
    crawler.submit(backfill.PRICE_ALL_KEY, reason="expired", priority=states.PRICE_ALL)
    cells = len(backfill.price_cells(database))

    assert crawler.run_next()
    job = crawler.store.job(backfill.PRICE_ALL_KEY)
    assert (job["state"], len(job["pending"])) == ("queued", cells - 1)

    assert crawler.run_next()
    assert crawler.store.job(KEY)["state"] == "done"
    assert crawler.store.job(backfill.PRICE_ALL_KEY)["state"] == "queued"
    used = len(site.calls)

    assert crawler.run_next()
    assert crawler.store.job(backfill.PRICE_ALL_KEY)["state"] == "done"
    assert len(site.calls) == used + cells - 1
    assert not crawler.run_next()
