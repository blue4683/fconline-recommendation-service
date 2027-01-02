"""능력치 목록 수집(`--list-stats`)을 합성 응답으로 검증한다. 네트워크 없음."""

import hashlib
import json
from datetime import datetime, timedelta
from itertools import count

import pytest
from test_realdata_catalog import (
    CLUB,
    EMPTY_LIST_HTML,
    NATION,
    OBSERVED,
    template,
)
from test_verify_realdata import rewrite

from FRS.agent.real_material import ObservedMaterial
from FRS.core.squad_recommend.performance import PerformanceQuery, score_performance
from FRS.core.squad_recommend.stat_score import StatScoreObjective
from FRS.utils.crawling.realdata_catalog import (
    LIST_CAP,
    LIST_STAT_NAMES,
    PRICES_COLLECTED,
    STAT_ROUNDS,
    CatalogStopped,
    RealDataRun,
    main,
    plan,
)
from FRS.utils.crawling.refresh_prices import refresh, verify_refreshed
from FRS.utils.crawling.verify_pilot import VerificationError
from FRS.utils.crawling.verify_realdata import (
    check_independently,
    check_records,
    verify,
)

pytestmark = pytest.mark.usefixtures("reuse_parsed_lists")

RUN_ID = "real-data-synthetic"
PRICES_ID = "real-data-synthetic-prices"
FIRST, SECOND, THIRD = 123000001, 123000002, 123000003
CARDS = {FIRST: 22, SECOND: 24, THIRD: 40}


def row_html(card, level):
    spid = card["spid"]
    prices = "".join(
        f'<span class="span_bp{grade}" title="{card["price"]}" '
        f'alt="{card["price"]}">축약</span>'
        for grade in range(5, 12)
    )
    positions = "".join(
        f'<span class="position"><span class="txt">{name}</span>'
        f'<span class="skillData_{spid}">{ovr}</span></span>'
        for name, ovr in card["positions"]
    )
    stats = "".join(
        f'<div class="td td_ar"><span class="skillData_{spid}" '
        f'data-type="{column}">{value}</span></div>'
        for column, value in card["stats"]
    )
    foot = card["foot"]
    foot = "" if foot is None else f'<div class="foot">{foot}</div>'
    return f'''<div id="area_playerunit_{spid}"><div class="tr">
      <div class="td default">
        <div class="info_top"><div class="name">가상선수{spid}</div>
          <input name="Strong{spid}" value="{level}/9"></div>
        <div class="info_middle">{positions}{foot}</div>
        <div class="info_bottom"><div class="en_wrap">
          <a class="ability en_level{level}">{level}</a></div></div>
      </div>
      <div class="td td_ar"><span class="pay">{card["salary"]}</span></div>
      <div class="td td_ar"><span class="skillData_{spid}">{
        card["positions"][0][1]
    }</span></div>
      {stats}<div class="td td_ar_bp bp_{spid}">{prices}</div>
    </div></div>'''


class StatServer:
    """급여로 카드를 거르고 요청한 네 열을 돌려주는 합성 서버."""

    def __init__(self, cards=CARDS, change=None):
        self.cards = dict(cards)
        self.change = change
        self.calls = []

    def __call__(self, url, form, resource):
        self.calls.append((resource, form))
        assert resource == "player_list"
        columns = tuple(form[f"strSkill{i}"] for i in range(1, 5))
        number = STAT_ROUNDS.index(columns) + 1
        level = int(form["n1Strong"])
        low, high = int(form["n4SalaryMin"]), int(form["n4SalaryMax"])
        cards = [
            dict(
                spid=spid,
                salary=salary,
                price=1000 + spid % 1000,
                positions=[("CM", 100), ("CDM", 98)],
                foot="L4 - <strong>R5</strong>",
                stats=[
                    (c, 60 + len(c) + spid % 7) for c in columns
                ],  # 열·카드마다 고정
            )
            for spid, salary in sorted(self.cards.items())
            if low <= salary <= high
        ]
        if self.change:
            cards = self.change(number, level, cards)
        if not cards:
            return EMPTY_LIST_HTML
        return "".join(row_html(card, level) for card in cards).encode()


def collect(root, server=None, *, run_id=RUN_ID, start=OBSERVED, **options):
    ticks = count(0, 2)
    options.setdefault("list_stats", True)
    run = RealDataRun(
        root / "data/raw" / run_id,
        root / "data/processed" / run_id,
        server or StatServer(),
        run_id=run_id,
        clubs=[CLUB],
        template=template(),
        clock=lambda: start + timedelta(seconds=next(ticks)),
        **{"max_attempts": 400, **options},
    )
    report = run.execute()
    return root / "data/raw" / run_id, root / "data/processed" / run_id, report


def lines(processed, name):
    path = processed / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def load(processed):
    material = ObservedMaterial(processed.parent, processed.name)
    return material.load(material.batches)


def test_five_rounds_build_cards_without_ability_requests(tmp_path):
    server = StatServer()
    raw, processed, report = collect(tmp_path, server)
    assert report["status"] == "completed", report
    # 1회차 5칸 + 급여 대조 1 + 2~5회차 × 최종 5칸
    assert report["attempts"] == len(server.calls) == 26
    assert {resource for resource, _ in server.calls} == {"player_list"}
    assert report["mode"] == "list_stats" and report["profile_cards"] == 3
    assert sorted(report["list_stat_names"]) == sorted(LIST_STAT_NAMES)
    assert len(LIST_STAT_NAMES) == 18
    data = load(processed)
    card = data["cards"][0]
    assert card.spid == FIRST and set(card.stats) == set(LIST_STAT_NAMES)
    assert card.positions == ("CM", "CDM")
    assert card.position_ovr == {"CM": 100, "CDM": 98}
    assert (card.left_foot, card.right_foot) == (4, 5)
    assert (card.height, card.weight, card.physical) == (None, None, None)
    assert (card.dribble_skill, card.skills) == (None, None)
    assert (len(data["salaries"]), len(data["reinforcements"])) == (21, 18)
    result = verify(raw, processed)
    assert result["verified"] and result["mode"] == "list_stats"
    assert result["ability_requests"] == 0 and result["list_requests"] == 26


def test_later_rounds_reuse_only_final_cells_after_a_split(tmp_path):
    cards = {123000000 + i: 4 + i % 2 * 12 for i in range(1, LIST_CAP + 1)}
    server = StatServer(cards)
    raw, processed, report = collect(tmp_path, server)
    assert report["status"] == "completed", report
    # 4~20을 둘로 나눠 1회차 7회·최종 6칸, 대조 1, 추가 4×6
    assert report["split_cells"] == 1 and report["attempts"] == 7 + 1 + 24
    later = [f for _, f in server.calls if f["strSkill1"] != "sprintspeed"]
    assert len(later) == 24
    assert not any((f["n4SalaryMin"], f["n4SalaryMax"]) == ("4", "20") for f in later)
    assert verify(raw, processed)["verified"]


def test_observation_is_the_earliest_round_and_expires_after_seven_days(tmp_path):
    raw, processed, _ = collect(tmp_path)
    state = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
    used = [
        e
        for e in state["responses"]
        if e["form"]["n4SalaryMin"] == "21" and e["form"]["n1Strong"] == "5"
    ]
    assert len(used) == 5
    card = load(processed)["cards"][0]
    first = datetime.fromisoformat(used[0]["observed_at"])
    assert card.observed_at == first
    assert card.valid_until == first + timedelta(days=7)
    assert card.is_usable_at(first + timedelta(days=7, seconds=-1))
    assert not card.is_usable_at(first + timedelta(days=7))
    assert (
        card.version
        == hashlib.sha256("\n".join(e["sha256"] for e in used).encode()).hexdigest()
    )


def test_later_price_changes_are_counted_and_the_first_price_is_kept(tmp_path):
    def change(number, level, cards):
        if number > 1:
            for card in cards:
                if card["spid"] == FIRST:
                    card["price"] += number
        return cards

    raw, processed, report = collect(tmp_path, StatServer(change=change))
    assert report["status"] == "completed"
    assert report["later_price_changes"] == 7 and report["price_conflicts"] == 0
    assert {
        p["price"] for p in lines(processed, "card_price") if p["spid"] == FIRST
    } == {1000 + FIRST % 1000}
    assert verify(raw, processed)["verified"]


def in_round(wanted, edit):
    def change(number, level, cards):
        if number == wanted and level == 5 and cards:
            edit(cards)
        return cards

    return change


def set_key(key, value):
    return lambda cards: cards[0].update({key: value})


def change_stat(column):
    def edit(cards):
        cards[0]["stats"] = [
            (c, v + 1 if c == column else v) for c, v in cards[0]["stats"]
        ]

    return edit


def rename_column(cards):
    cards[0]["stats"][0] = ("balance", 1)


def two_hundred(cards):
    base = cards[0]
    cards[:] = [dict(base, spid=124000000 + i) for i in range(LIST_CAP)]


@pytest.mark.parametrize(
    "wanted, edit, kind",
    [
        (2, rename_column, "parsing"),
        (2, lambda cards: cards.pop(), "round_mismatch"),
        (3, set_key("salary", 23), "round_mismatch"),
        (4, set_key("positions", [("CM", 101), ("CDM", 98)]), "round_mismatch"),
        (4, set_key("positions", [("CM", 100)]), "round_mismatch"),
        (2, set_key("foot", "L3 - <strong>R5</strong>"), "round_mismatch"),
        (2, set_key("foot", None), "foot"),
        (5, change_stat("sprintspeed"), "stat_mismatch"),
        (5, change_stat("stamina"), "stat_mismatch"),
        (2, two_hundred, "over_cap"),
    ],
)
def test_any_disagreement_between_rounds_stops(tmp_path, wanted, edit, kind):
    # 지정한 회차에서 카드가 있는 첫 칸 응답부터 어긋난다.
    server = StatServer(change=in_round(wanted, edit))
    _, processed, report = collect(tmp_path, server)
    assert report["status"] == "stopped", report
    assert report["stop_reason"]["kind"] == kind, report["stop_reason"]
    assert not list(processed.glob("*.jsonl"))
    columns = tuple(server.calls[-1][1][f"strSkill{i}"] for i in range(1, 5))
    assert columns == STAT_ROUNDS[wanted - 1]  # 어긋난 응답 뒤에는 요청하지 않는다.


def test_the_attempt_cap_and_a_connection_error_stop(tmp_path):
    server = StatServer()
    _, _, report = collect(tmp_path / "cap", server, max_attempts=10)
    assert report["stop_reason"]["kind"] == "budget_exhausted"
    assert report["attempts"] == len(server.calls) == 10

    def broken(number, level, cards):
        if number == 3:
            raise CatalogStopped("connection_error")
        return cards

    server = StatServer(change=broken)
    _, _, report = collect(tmp_path / "net", server)
    assert report["status"] == "stopped"
    assert report["stop_reason"]["kind"] == "connection_error"
    assert report["attempts"] == len(server.calls)


def test_a_truncated_first_round_does_not_start_the_second(tmp_path):
    server = StatServer({123000000 + i: 5 for i in range(1, LIST_CAP + 1)})
    _, _, report = collect(tmp_path, server)
    assert report["stop_reason"]["kind"] == "truncated" and report["truncated_cells"]
    assert {f["strSkill1"] for _, f in server.calls} == {"sprintspeed"}


@pytest.mark.parametrize(
    "name, change, message",
    [
        ("player_card", lambda r: r[0]["stats"].update(jump=1), "능력치"),
        ("player_card", lambda r: r[0].update(left_foot=3), "양발"),
        ("player_card", lambda r: r[0].update(height=180), "확인하지 않은"),
        (
            "player_card",
            lambda r: r[0].update(observed_at="2026-10-21T00:00:30Z"),
            "관측 시각",
        ),
    ],
)
def test_independent_reads_reject_changed_processed_values(
    tmp_path, name, change, message
):
    raw, processed, _ = collect(tmp_path)
    rewrite(processed, name, change)
    state, report, bodies = check_records(raw, processed)
    with pytest.raises(VerificationError, match=message):
        check_independently(state, report, bodies, processed, None)
    with pytest.raises(VerificationError):
        verify(raw, processed)


def test_verifier_rejects_a_changed_raw_body_and_round_form(tmp_path):
    raw, processed, _ = collect(tmp_path)
    state, report, bodies = check_records(raw, processed)
    state["responses"][-1]["form"]["n4SalaryMax"] = "98"
    with pytest.raises(VerificationError, match="회차 요청"):
        check_independently(state, report, bodies, processed, None)
    path = sorted(raw.glob("*.body"))[-1]
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(VerificationError, match="원본 해시"):
        verify(raw, processed)


def test_off_position_slots_stay_missing_ovr(tmp_path):
    _, processed, _ = collect(tmp_path)
    card = load(processed)["cards"][0]
    query = dict(spid=card.spid, reinforce_level=5, when=card.observed_at)
    registered = PerformanceQuery(slot="LCM", **query)
    assert score_performance(registered, card=card).exclusion is None
    assert (
        StatScoreObjective()
        .units(registered, card=card, reinforcement=None, off_position=False)
        .exclusion
        is None
    )
    other = PerformanceQuery(slot="ST", **query)
    assert score_performance(other, card=card).exclusion == "missing_ovr"


def test_price_refresh_accepts_a_list_stats_base(tmp_path):
    collect(tmp_path)
    _, _, report = collect(
        tmp_path,
        run_id=PRICES_ID,
        start=OBSERVED + timedelta(days=1),
        list_stats=False,
        prices_only=True,
    )
    assert report["status"] == PRICES_COLLECTED
    root = tmp_path / "data/processed"
    merged = refresh(root, RUN_ID, PRICES_ID, "real-data-synthetic-refreshed")
    assert merged["catalog_cards"] == 3
    assert verify_refreshed(root, "real-data-synthetic-refreshed")["verified"]


def test_list_stats_cannot_mix_with_other_modes_or_nations(tmp_path, capsys):
    for mode in ("catalog_only", "prices_only"):
        with pytest.raises(ValueError):
            collect(tmp_path, **{mode: True})
    with pytest.raises(ValueError):
        RealDataRun(
            tmp_path / "raw",
            tmp_path / "out",
            StatServer(),
            run_id=RUN_ID,
            clubs=[NATION],
            template=template(n4NationId="0"),
            max_attempts=10,
            list_stats=True,
        )
    base = ["--list-stats", "--root", str(tmp_path), "--club", "가상클럽:13:9"]
    for extra in (["--catalog-only"], ["--prices-only"], ["--nation", "가상국가:27"]):
        with pytest.raises(SystemExit):
            main(base + extra)
    with pytest.raises(SystemExit):
        main(base + ["--run"])
    capsys.readouterr()
    assert main(base) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["mode"] == "list_stats" and shown["ability_requests"] == 0
    assert len(shown["stat_rounds"]) == 5 and not (tmp_path / "data").exists()
    assert "stat_rounds" not in plan([CLUB])
