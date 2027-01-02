"""추천 요청에 수집을 연결한 `live` 서비스를 앱 전체로 검증한다.

DB는 메모리 대역, 공식 사이트는 합성 응답이며 네트워크를 쓰지 않는다.
"""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError
from test_crawl import (
    START,
    FakeMongo,
    Response,
    Site,
    Time,
    form_template,
    row_html,
)
from test_synthetic_material import config

from FRS.agent.live_material import LiveMaterial
from FRS.agent.material import generate_synthetic_material
from FRS.agent.presentation import stat_score_policy
from FRS.api import agent_app, agent_runtime
from FRS.api.agent_app import create_agent_app
from FRS.api.agent_events import EventSequence
from FRS.api.agent_live import LiveRuntime
from FRS.api.agent_projection import WebOutcome, collection_outcome
from FRS.api.agent_runtime import AgentSettings, build_service
from FRS.crawl.settings import CrawlSettings
from FRS.crawl.worker import Crawler
from FRS.schema.live import (
    CardPriceDoc,
    PlayerCardDoc,
    SeasonDoc,
    TeamColorDoc,
    TeamColorMember,
)
from FRS.utils.crawling.ability_parser import keyword_map
from FRS.utils.crawling.realdata_catalog import LIST_STAT_NAMES

CHELSEA, LIVERPOOL = "affiliation:1001", "affiliation:1002"
CLUBS = {"첼시": (CHELSEA, "5"), "리버풀": (LIVERPOOL, "9")}
SEASON = 100
NOW = START + timedelta(hours=1)
# 가격을 받은 시각. 앞의 것은 유효하고 뒤의 것은 만료다.
FRESH, STALE = START, START - timedelta(hours=30)
SHA = "a" * 64


def message(club="첼시"):
    return f"예산 1조 5천억, 급여 315, {club}, 4-2-3-1, 5강,11강으로 구성해줘."


def synthetic_cards(club):
    """합성 자료에서 이 클럽의 (카드, 5강 급여, 강화별 가격)."""
    records = generate_synthetic_material(config()).to_dict()["records"]
    members = {r["spid"] for r in records["team_colors"] if r["name"] == club}
    salaries = {
        r["spid"]: r["salary"] for r in records["salaries"] if r["reinforce_level"] == 5
    }
    prices = {}
    for row in records["prices"]:
        prices.setdefault(row["spid"], {})[str(row["reinforce_level"])] = row["price"]
    return [
        (card, salaries[card["spid"]], prices[card["spid"]])
        for card in records["cards"]
        if card["spid"] in members
    ]


def fill(database, observed):
    """클럽 → 시각. 카드, 가격, 소속을 `frs_live` 문서로 넣는다."""
    database["season"].insert_one(
        SeasonDoc(id=SEASON, code="TT", volatile=False, usable=True).to_document()
    )
    site_cards, person = {}, 0
    for club, when in observed.items():
        team_color, filter_id = CLUBS[club]
        database["team_color"].insert_one(
            TeamColorDoc(
                id=team_color,
                kind="affiliation",
                type="club",
                name=club,
                search_filter={"n4LeagueId": "13", "n4TeamId": filter_id},
                members_observed_at=FRESH,
                members_valid_until=FRESH + timedelta(days=30),
            ).to_document()
        )
        for card, salary, prices in synthetic_cards(club):
            person += 1
            spid = SEASON * 1_000_000 + person
            stats = {name: card["stats"].get(name, 105) for name in LIST_STAT_NAMES}
            database["player_card"].insert_one(
                PlayerCardDoc(
                    id=spid,
                    person_id=person,
                    season_id=SEASON,
                    name=f"가상선수{person}",
                    positions=card["positions"],
                    position_ovr=card["position_ovr"],
                    salary=salary,
                    stats=stats,
                    left_foot=3,
                    right_foot=5,
                    list_observation=dict(
                        observed_at=FRESH,
                        valid_until=FRESH + timedelta(days=30),
                        source_sha256=SHA,
                    ),
                ).to_document()
            )
            database["card_price"].insert_one(
                CardPriceDoc(
                    id=spid,
                    prices=prices,
                    observed_at=when,
                    valid_until=when + timedelta(hours=24),
                    source_sha256=SHA,
                ).to_document()
            )
            database["team_color_member"].insert_one(
                TeamColorMember(
                    team_color_id=team_color,
                    basis="card",
                    ref_id=spid,
                    effect="include",
                    observed_at=FRESH,
                    source_sha256=SHA,
                ).to_document()
            )
            position = card["positions"][0]
            site_cards[spid] = dict(
                salary=salary,
                ovr=card["position_ovr"][position],
                position=position,
                price=1000 + person,
                name=f"가상선수{person}",
                stats=stats,
            )
    return site_cards


def detail_html(spid, card):
    """목록 값(급여, 능력치 18개, 양발)이 같은 합성 상세 화면."""
    stats = "".join(
        f'<li class="ab"><span class="txt">{label}</span>'
        f'<span class="value">{card["stats"].get(name, 100)}</span></li>'
        for label, name in keyword_map().items()
    )
    position, ovr = card["position"], card["ovr"]
    return f"""
    <div class="info_name"><span class="name">{card["name"]}</span></div>
    <div class="info_ab"><div class="position"><span class="txt">{position}</span>
    <span class="txt">+0</span><span class="skillData_{spid} value">{ovr}</span></div></div>
    <a class="ability en_level5"></a>
    <div class="info_etc"><span class="height">180cm</span>
    <span class="weight">75kg</span><span class="physical">보통</span>
    <span class="skill">★★★★</span><span class="foot">L3 – <strong>R5</strong></span></div>
    <span class="etc nation"><span class="txt">가상국가</span></span>
    <div class="skill_wrap"></div>
    <div class="pay"><span>{card["salary"]}</span></div>
    <div class="pay_side"><span>{card["salary"]}</span></div>
    <div class="ovr_set"><span class="position value {position.lower()}">{ovr}</span></div>
    <div class="content_bottom"><ul class="data_wrap_playerinfo">{stats}</ul></div>
    """


class ClubSite(Site):
    """자료에 넣은 카드를 돌려주는 합성 검색. `gate`를 닫으면 응답을 미룬다."""

    def __init__(self, cards, *, unpriced=()):
        super().__init__({})
        self.cards = cards
        self.unpriced = set(unpriced)
        self.gate, self.entered = threading.Event(), threading.Event()
        self.gate.set()

    def detail(self, spid):
        return detail_html(spid, self.cards[spid])

    def details(self):
        return [call for call in self.calls if "PlayerAbility" in call[1]]

    def request(self, method, url, data=None, **options):
        self.entered.set()
        assert self.gate.wait(30)
        self.calls.append((method, url, data))
        if self.status.get(len(self.calls), 200) != 200:
            return Response(self.status[len(self.calls)], "차단")
        if "PlayerAbility" in url:
            return Response(200, self.detail(int(data["spid"])))
        low, high = int(data["n4SalaryMin"]), int(data["n4SalaryMax"])
        columns = tuple(data[f"strSkill{i}"] for i in range(1, 5))
        level = int(data["n1Strong"])
        found = [
            row_html(spid, card, level, columns).replace(
                '<span class="txt">ST</span>',
                f'<span class="txt">{card["position"]}</span>',
            )
            for spid, card in sorted(self.cards.items())
            if low <= card["salary"] <= high
        ][:200]
        if not found:
            return Response(200, '<div class="tr empty"></div>')
        return Response(200, "".join(found))


class Live:
    def __init__(self, tmp_path, observed, *, unpriced=(), **options):
        self.database = FakeMongo()
        cards = fill(self.database, observed)
        for index in unpriced:
            spid = sorted(cards)[index]
            prices = self.database["card_price"]
            prices.documents = [d for d in prices.documents if d["_id"] != spid]
        self.site = ClubSite(cards)
        path = tmp_path / "form.json"
        path.write_text(json.dumps(form_template()), encoding="utf-8")
        settings = CrawlSettings(
            **{
                "auto": True,
                # 백그라운드 상세 수집은 tests/test_crawl_backfill.py에서 본다.
                "background_reserve": 1_000_000,
                "template_path": path,
                "raw_root": tmp_path / "raw/live",
                **options,
            }
        )
        self.time = Time()
        self.time.ns = int(timedelta(hours=1).total_seconds() * 1_000_000_000)
        self.crawler = Crawler(
            self.database,
            settings=settings,
            session=self.site,
            clock=self.time.now,
            pacer=self.time.pacer(),
        )
        runtime = LiveRuntime(
            LiveMaterial(self.database), self.crawler, clock=self.time.now
        )
        self.service = build_service(
            AgentSettings(
                data_mode="observed",
                material_source="live",
                run_id="live",
                observed_at=None,
                model="qwen3:8b",
                selector="rule",
                seed=123,
                members_per_family=3,
            ),
            clock=self.time.now,
            live_factory=lambda clock: runtime,
        )

    def app(self):
        return create_agent_app(
            service_factory=lambda: self.service, clock=self.time.now
        )


def events(response):
    assert response.status_code == 200, response.text
    return [
        json.loads(block.split("\ndata: ", 1)[1])
        for block in response.text.split("\n\n")
        if block
    ]


def recommend(
    client,
    club="첼시",
    contract="web-agent.v2",
    request_id="request-1",
    objective="ovr",
):
    body = dict(contract_version=contract, request_id=request_id, message=message(club))
    if contract == "web-agent.v2":
        body["objective"] = objective
    return events(client.post("/recommend/squad/stream", json=body))


def collected(found):
    return [
        e["payload"]["message"]
        for e in found
        if e["type"] == "progress" and e["payload"]["stage"] == "collect"
    ]


def test_valid_material_recommends_without_any_request(tmp_path):
    live = Live(tmp_path, {"첼시": FRESH})
    with TestClient(live.app()) as client:
        assert client.get("/health").json()["status"] == "ready"
        found = recommend(client)

    assert found[-1]["type"] == "final"
    payload = found[-1]["payload"]
    assert payload["status"] in ("optimal", "feasible")
    assert "data_notice" not in payload
    assert not collected(found)
    assert not live.site.calls


def test_expired_prices_are_collected_before_recommending(tmp_path):
    live = Live(tmp_path, {"첼시": STALE})
    with TestClient(live.app()) as client:
        found = recommend(client)

    assert live.site.calls
    assert found[-1]["payload"]["status"] in ("optimal", "feasible")
    assert collected(found)
    assert collected(found)[-1].startswith("가격 확인 중 ")
    # 새로 받은 가격으로 계산한다.
    assert int(found[-1]["payload"]["squad"]["total_price"]) < 11 * 2000
    assert "data_notice" not in found[-1]["payload"]


def test_v1_never_starts_a_crawl(tmp_path):
    fresh = Live(tmp_path, {"첼시": FRESH})
    with TestClient(fresh.app()) as client:
        found = recommend(client, contract="web-agent.v1")
    assert found[-1]["payload"]["status"] in ("optimal", "feasible")
    assert "data_notice" not in found[-1]["payload"]

    stale = Live(tmp_path, {"첼시": STALE})
    with TestClient(stale.app()) as client:
        found = recommend(client, contract="web-agent.v1")
    assert found[-1]["payload"]["code"] == "price_unavailable"
    assert not collected(found)
    assert not fresh.site.calls and not stale.site.calls


def test_without_auto_crawl_expired_prices_are_not_recommended(tmp_path):
    live = Live(tmp_path, {"첼시": STALE}, auto=False)
    with TestClient(live.app()) as client:
        found = recommend(client)

    assert found[-1]["type"] == "error"
    assert found[-1]["payload"] == dict(
        code="price_unavailable",
        message="지금 가격을 확인할 수 없어 추천을 만들지 못했습니다. "
        "마지막 가격 확인은 2027-01-01 03:00(KST)입니다.",
    )
    assert not live.site.calls


def test_cards_without_a_price_are_left_out_and_counted(tmp_path):
    # 4번째는 둘만 필요한 센터백 셋 가운데 하나다.
    live = Live(tmp_path, {"첼시": FRESH}, auto=False, unpriced=(3,))
    with TestClient(live.app()) as client:
        found = recommend(client)
        v1 = recommend(client, contract="web-agent.v1", request_id="request-2")

    assert found[-1]["payload"]["data_notice"] == {"unpriced_cards": 1}
    assert "data_notice" not in v1[-1]["payload"]


def test_daily_limit_is_reported(tmp_path):
    live = Live(tmp_path, {"첼시": STALE}, daily_limit=0)
    with TestClient(live.app()) as client:
        found = recommend(client)

    assert not live.site.calls
    assert found[-1]["payload"]["code"] == "crawl_limit_reached"


def test_blocked_response_stops_the_crawl_and_reports_no_price(tmp_path):
    live = Live(tmp_path, {"첼시": STALE})
    live.site.status[1] = 403
    with TestClient(live.app()) as client:
        found = recommend(client)
        again = recommend(client, request_id="request-2")

    assert len(live.site.calls) == 1
    assert found[-1]["payload"]["code"] == "price_unavailable"
    assert again[-1]["payload"]["code"] == "price_unavailable"
    assert not collected(again)


def test_waiting_too_long_is_reported(tmp_path):
    live = Live(tmp_path, {"첼시": STALE}, wait_seconds=0)
    live.site.gate.clear()
    try:
        with TestClient(live.app()) as client:
            found = recommend(client)
            live.site.gate.set()
    finally:
        live.site.gate.set()

    assert found[-1]["payload"]["code"] == "crawl_timeout"


def test_another_team_is_not_busy_while_one_waits_for_prices(tmp_path):
    live = Live(tmp_path, {"첼시": STALE, "리버풀": FRESH})
    live.site.gate.clear()
    results = {}
    try:
        with TestClient(live.app()) as client:
            waiting = threading.Thread(
                target=lambda: results.update(first=recommend(client))
            )
            waiting.start()
            assert live.site.entered.wait(30)
            results["second"] = recommend(client, "리버풀", request_id="request-2")
            assert "first" not in results
            live.site.gate.set()
            waiting.join(60)
    finally:
        live.site.gate.set()

    assert results["second"][-1]["payload"]["status"] in ("optimal", "feasible")
    assert results["first"][-1]["payload"]["status"] in ("optimal", "feasible")


def test_card_lookup_reads_the_live_database(tmp_path):
    live = Live(tmp_path, {"첼시": FRESH})
    with TestClient(live.app()) as client:
        found = client.get(f"/cards/{SEASON * 1_000_000 + 1}?level=5")

    assert found.status_code == 200, found.text
    assert found.json()["season_id"] == SEASON
    assert not live.site.calls


def test_an_unreachable_database_is_a_startup_error(monkeypatch):
    class Down:
        closed = False

        def ping(self):
            raise ServerSelectionTimeoutError("synthetic")

        def close(self):
            self.closed = True

    client = Down()
    monkeypatch.setattr(agent_runtime, "live_client", lambda: client)
    with pytest.raises(OSError):
        agent_runtime.open_live(lambda: NOW)
    assert client.closed


def test_only_the_collect_stage_takes_counts():
    sequence = EventSequence("request-1", "observed", "web-agent.v1")
    sequence.started()
    # v1의 기존 진행 이벤트 bytes는 수집 단계를 더해도 같다.
    assert (
        sequence.progress("agent")
        == (
            'event: progress\ndata: {"contract_version":"web-agent.v1",'
            '"payload":{"message":"조건 확인과 스쿼드 구성을 시작합니다.",'
            '"stage":"agent"},"request_id":"request-1","seq":1,"type":"progress"}\n\n'
        ).encode()
    )
    assert "가격 확인 중 3/9".encode() in sequence.progress("collect", 3, 9)
    with pytest.raises(ValueError):
        sequence.progress("collect")
    with pytest.raises(ValueError):
        sequence.progress("agent", 1, 2)


def test_only_registered_collection_messages_are_sent():
    outcome = collection_outcome("price_unavailable", "2027-01-02 16:32(KST)")
    assert "16:32" in outcome.to_dict(clock=lambda: NOW)["message"]
    forged = WebOutcome(
        "error",
        json.dumps(dict(code="price_unavailable", message="임의 문구")).encode(),
    )
    with pytest.raises(ValueError):
        forged.to_dict(clock=lambda: NOW)


def test_stat_score_fetches_only_the_picked_details(tmp_path):
    live = Live(tmp_path, {"첼시": FRESH})
    total = len(live.site.cards)
    with TestClient(live.app()) as client:
        listed = client.get("/objectives").json()
        found = recommend(client, objective="stat_score")
        again = recommend(client, objective="stat_score", request_id="request-2")

    payload = found[-1]["payload"]
    assert payload["status"] == "optimal", payload
    assert "data_notice" not in payload
    fetched = len(live.site.details())
    assert 11 <= fetched <= total and len(live.site.calls) == fetched
    assert collected(found)[-1].startswith("선수 정보 확인 중 ")
    # 저장한 상세는 다시 받지 않는다.
    assert again[-1]["payload"]["squad"] == payload["squad"]
    assert not collected(again)
    # 특성이 없는 합성 카드라 8강 이상 선수는 고른 특성을 알린다.
    graded = [r for r in payload["squad"]["rows"] if r["reinforce_level"] >= 8]
    assert graded and all(r["assumed_trait"] for r in graded)
    assert all(
        "assumed_trait" not in r
        for r in payload["squad"]["rows"]
        if r["reinforce_level"] < 8
    )
    policy = payload["objective"]["policy"]
    assert policy == stat_score_policy(body_trait=True)
    assert policy in [entry["policy"] for entry in listed["objectives"]]


def test_the_gate_is_free_while_details_are_fetched(tmp_path):
    live = Live(tmp_path, {"첼시": FRESH})
    live.site.gate.clear()
    with TestClient(live.app()) as client, ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(recommend, client, objective="stat_score")
        assert live.site.entered.wait(30)
        busy = client.get("/health").json()["busy"]
        live.site.gate.set()
        found = waiting.result(60)

    assert busy is False
    assert found[-1]["payload"]["status"] == "optimal"


def test_details_over_the_limit_leave_cards_out(tmp_path):
    full = Live(tmp_path, {"첼시": FRESH})
    with TestClient(full.app()) as client:
        recommend(client, objective="stat_score")
    stored = [
        d for d in full.database["player_card"].documents if d.get("detail_observation")
    ]
    # 앞서 저장한 상세만 있고 더 받지 못하는 상태
    live = Live(tmp_path, {"첼시": FRESH}, auto=False)
    cards = live.database["player_card"]
    keep = {d["_id"]: d for d in stored}
    cards.documents = [keep.get(d["_id"], d) for d in cards.documents]
    with TestClient(live.app()) as client:
        found = recommend(client, objective="stat_score")

    payload = found[-1]["payload"]
    assert not live.site.calls
    assert payload["status"] == "feasible", payload
    assert payload["data_notice"]["unchecked_cards"] > 0
    assert {int(r["spid"]) for r in payload["squad"]["rows"]} <= set(keep)


def test_without_any_detail_and_no_crawl_nothing_is_decided(tmp_path):
    live = Live(tmp_path, {"첼시": FRESH}, detail_limit=0)
    with TestClient(live.app()) as client:
        found = recommend(client, objective="stat_score")

    payload = found[-1]["payload"]
    assert not live.site.calls
    assert payload["status"] == "unknown", payload
    assert payload["squad"] is None
    assert payload["answer"].startswith("상세를 확인하지 못한 카드를 빼면")


def test_time_spent_solving_is_not_counted_as_waiting(tmp_path, monkeypatch):
    original = agent_app.execute

    def slow(*args, **kwargs):
        time.sleep(3.5)
        return original(*args, **kwargs)

    monkeypatch.setattr(agent_app, "execute", slow)
    live = Live(tmp_path, {"첼시": FRESH}, wait_seconds=3)
    with TestClient(live.app()) as client:
        found = recommend(client, objective="stat_score")

    payload = found[-1]["payload"]
    assert payload["status"] == "optimal", payload
    assert "data_notice" not in payload
