"""시즌 분할 수집(FP-3)을 합성 응답으로 검증한다. 네트워크 없음."""

import hashlib
import json
import pickle
from datetime import timedelta
from itertools import count

import pytest
from test_list_stats import row_html
from test_realdata_catalog import (
    CLUB,
    EMPTY_LIST_HTML,
    OBSERVED,
    site_position,
    template,
)

from FRS.agent.real_material import ObservedMaterial
from FRS.utils.crawling import verify_realdata
from FRS.utils.crawling.realdata_catalog import (
    CATALOG_INDEX_FILE,
    LIST_CAP,
    SEASON_ELIGIBILITY_BASIS,
    STAT_ROUNDS,
    RealDataRun,
    SeasonSpec,
    catalog_index,
    initial_cells,
    main,
)
from FRS.utils.crawling.refresh_prices import RefreshRefused, refresh
from FRS.utils.crawling.verify_pilot import VerificationError
from FRS.utils.crawling.verify_realdata import verify

pytestmark = pytest.mark.usefixtures("reuse_parsed_lists")

RUN_ID = "real-data-synthetic"
SMALL = SeasonSpec("작은시즌", 813)


def season_template(**changes):
    return template(**{"strSeason": "", "strTrait1": "", **changes})


def season_cards(season_id, size, start=1):
    """급여가 4~40에 고르게 퍼진 합성 카드."""
    return {season_id * 1_000_000 + n: 4 + n % 37 for n in range(start, start + size)}


class SeasonServer:
    """시즌·급여·포지션으로 거르고 200장에서 자르는 합성 서버."""

    def __init__(self, cards, change=None):
        self.cards = dict(cards)
        self.change = change
        self.calls = []

    def __call__(self, url, form, resource):
        self.calls.append(form)
        columns = tuple(form[f"strSkill{i}"] for i in range(1, 5))
        assert columns in STAT_ROUNDS
        wanted = {int(i) for i in form["strSeason"].strip(",").split(",")}
        parity = {"ST": 0, "GK": 1, "?": -1}.get(site_position(form))
        low, high = int(form["n4SalaryMin"]), int(form["n4SalaryMax"])
        chosen = [
            dict(
                spid=spid,
                salary=salary,
                price=1000 + spid % 1000,
                positions=[("CM", 100), ("CDM", 98)],
                foot="L4 - <strong>R5</strong>",
                stats=[(c, 60 + len(c) + spid % 7) for c in columns],
            )
            for spid, salary in sorted(self.cards.items())
            if spid // 1_000_000 in wanted
            and low <= salary <= high
            and (parity is None or spid % 2 == parity)
        ][:LIST_CAP]
        if self.change:
            chosen = self.change(form, chosen)
        if not chosen:
            return EMPTY_LIST_HTML
        level = int(form["n1Strong"])
        return "".join(row_html(card, level) for card in chosen).encode()


def index(*cards):
    return catalog_index([{"id": spid} for group in cards for spid in group])


def collect(root, server, teams, catalog, *, run_id=RUN_ID, **options):
    ticks = count(0, 2)
    run = RealDataRun(
        root / "data/raw" / run_id,
        root / "data/processed" / run_id,
        server,
        run_id=run_id,
        clubs=teams,
        catalog=catalog,
        clock=lambda: OBSERVED + timedelta(seconds=next(ticks)),
        **{"template": season_template(), "max_attempts": 400, **options},
    )
    report = run.execute()
    return root / "data/raw" / run_id, root / "data/processed" / run_id, report


def test_a_small_season_takes_one_list_request_and_one_parity_check(tmp_path):
    cards = season_cards(813, 34)
    server = SeasonServer(cards)
    raw, processed, report = collect(
        tmp_path, server, [SMALL], index(cards), list_stats=True
    )
    assert report["status"] == "completed", report
    first = [f for f in server.calls if f["strSkill1"] == STAT_ROUNDS[0][0]]
    assert [(f["n4SalaryMin"], f["n4SalaryMax"], f["n1Strong"]) for f in first] == [
        ("4", "99", "5"),
        ("4", "99", "11"),
    ]
    assert first[0]["strSeason"] == ",813,"
    assert (first[0]["n4LeagueId"], first[0]["n4TeamId"]) == ("0", "0")
    assert len(server.calls) == 6
    assert report["eligibility_basis"] == SEASON_ELIGIBILITY_BASIS
    assert report["coverage"] == "full"
    assert report["seasons"]["813"] == dict(
        official=34, collected=34, missing=[], unlisted=[]
    )
    assert report["cards_by_club"] == {}
    assert (processed / "team_color.jsonl").read_text(encoding="utf-8") == ""
    assert verify(raw, processed)["verified"]
    loaded = ObservedMaterial(processed.parent, processed.name)
    assert len(loaded.load(loaded.batches)["cards"]) == 34


def test_a_season_of_200_or_more_starts_with_salary_bands_and_splits(tmp_path):
    big = SeasonSpec("큰시즌", 300)
    # 250장이 모두 첫 급여 칸(4~20)에 있어 그 칸만 나눠야 한다.
    cards = {spid: 4 + spid % 12 for spid in season_cards(300, 250)}
    catalog = index(cards)
    assert len(initial_cells([big], official=catalog)) == 5
    raw, processed, report = collect(
        tmp_path, SeasonServer(cards), [big], catalog, prices_only=True
    )
    assert report["status"] == "prices_collected", report
    assert report["split_cells"] == 1 and not report["truncated_cells"]
    assert report["seasons"]["300"]["missing"] == []
    assert verify(raw, processed)["verified"]


def test_parity_uses_a_position_cell_when_every_cell_was_split(tmp_path):
    big = SeasonSpec("큰시즌", 300)
    cards = {spid: 10 for spid in season_cards(300, 300)}
    server = SeasonServer(cards)
    _, _, report = collect(
        tmp_path,
        server,
        [big],
        index(cards),
        catalog_only=True,
        salary_range=(10, 10),
        positions=("ST", "GK"),
        position_field="strPosition",
    )
    assert report["status"] == "catalog_measured", report
    assert report["salary_parity"] == "confirmed_per_club"
    assert server.calls[-1]["n1Strong"] == "11" and server.calls[-1]["strPosition"]
    assert report["catalog_cards"] == 300


def position_run(root, change=None, **mode):
    big = SeasonSpec("큰시즌", 300)
    cards = {spid: 10 for spid in season_cards(300, 300)}
    return collect(
        root,
        SeasonServer(cards, change),
        [big],
        index(cards),
        salary_range=(10, 10),
        positions=("ST", "GK"),
        position_field="strPosition",
        **(mode or dict(catalog_only=True)),
    )


def drop_goalkeepers(form, chosen):
    return [] if form["strPosition"] == ",GK," else chosen


def test_a_position_split_that_loses_cards_stops_the_run(tmp_path):
    _, _, report = position_run(tmp_path, drop_goalkeepers)
    assert report["status"] == "stopped"
    assert report["stop_reason"]["kind"] == "position_filter"


def test_the_verifier_rejects_a_position_split_that_lost_cards(tmp_path, monkeypatch):
    monkeypatch.setattr(RealDataRun, "check_position_coverage", lambda self: None)
    raw, processed, report = position_run(tmp_path, drop_goalkeepers, list_stats=True)
    assert report["status"] == "completed", report
    with pytest.raises(VerificationError, match="포지션 칸"):
        verify(raw, processed, positions=("ST", "GK"), position_field="strPosition")


def test_missing_and_unlisted_cards_are_reported(tmp_path):
    cards = season_cards(813, 5)
    official = season_cards(813, 6, start=2)
    raw, processed, report = collect(
        tmp_path, SeasonServer(cards), [SMALL], index(official), prices_only=True
    )
    assert report["status"] == "prices_collected", report
    ids = sorted(cards)
    assert report["seasons"]["813"] == dict(
        official=6, collected=5, missing=sorted(official)[4:], unlisted=ids[:1]
    )
    assert verify(raw, processed)["verified"]


def test_a_card_from_another_season_stops_the_run(tmp_path):
    cards = season_cards(813, 3)

    def mix(form, chosen):
        return [*chosen, {**chosen[0], "spid": 236_000_001}]

    _, _, report = collect(tmp_path, SeasonServer(cards, mix), [SMALL], index(cards))
    assert report["status"] == "stopped"
    assert report["stop_reason"]["kind"] == "season_filter"


def test_two_seasons_can_be_searched_at_once(tmp_path):
    first, second = season_cards(813, 34), season_cards(236, 7)
    server = SeasonServer({**first, **second})
    _, _, report = collect(
        tmp_path,
        server,
        [SeasonSpec("묶음", 813, (236,))],
        index(first, second),
        catalog_only=True,
    )
    assert report["status"] == "catalog_measured", report
    assert server.calls[0]["strSeason"] == ",813,236,"
    assert report["catalog_cards"] == 41
    assert {k: v["missing"] for k, v in report["seasons"].items()} == {
        "236": [],
        "813": [],
    }


def test_trait_and_salary_runs_are_partial(tmp_path):
    cards = season_cards(813, 34)
    server = SeasonServer(cards)
    _, _, report = collect(
        tmp_path,
        server,
        [SMALL],
        index(cards),
        catalog_only=True,
        trait="스피드스터",
    )
    assert server.calls[0]["strTrait1"] == "스피드스터"
    assert report["coverage"] == "partial"
    assert report["trait_spids"] == sorted(cards)
    assert "missing" not in report["seasons"]["813"]

    other = tmp_path / "salary"
    server = SeasonServer(cards)
    _, _, report = collect(
        other, server, [SMALL], index(cards), catalog_only=True, salary_range=(4, 5)
    )
    assert {(f["n4SalaryMin"], f["n4SalaryMax"]) for f in server.calls} == {("4", "5")}
    assert report["coverage"] == "partial"

    with pytest.raises(ValueError):
        collect(tmp_path / "bad", server, [SMALL], index(cards), trait="스피드스터")


@pytest.mark.parametrize(
    "teams,catalog,changes",
    [
        ([SMALL, CLUB], index(season_cards(813, 1)), {}),
        ([SMALL], None, {}),
        ([SeasonSpec("없는시즌", 999)], index(season_cards(813, 1)), {}),
        ([SMALL, SeasonSpec("겹침", 813)], index(season_cards(813, 1)), {}),
        ([CLUB], index(season_cards(813, 1)), {}),
        ([SMALL], index(season_cards(813, 1)), {"template": template()}),
    ],
)
def test_bad_season_options_are_rejected_before_any_request(
    tmp_path, teams, catalog, changes
):
    server = SeasonServer({})
    with pytest.raises(ValueError):
        collect(tmp_path, server, teams, catalog, **changes)
    assert server.calls == [] and not (tmp_path / "data").exists()


def test_a_changed_catalog_record_fails_verification(tmp_path):
    cards = season_cards(813, 3)
    raw, processed, _ = collect(
        tmp_path, SeasonServer(cards), [SMALL], index(cards), prices_only=True
    )
    path = raw / CATALOG_INDEX_FILE
    path.write_text(json.dumps({"813": sorted(cards)[:2]}), encoding="utf-8")
    with pytest.raises(VerificationError, match="공식 카드 목록"):
        verify(raw, processed)


def test_season_price_runs_are_not_merged_yet(tmp_path):
    cards = season_cards(813, 3)
    catalog = index(cards)
    collect(tmp_path, SeasonServer(cards), [SMALL], catalog, list_stats=True)
    prices = "real-data-synthetic-prices"
    collect(
        tmp_path,
        SeasonServer(cards),
        [SMALL],
        catalog,
        run_id=prices,
        prices_only=True,
    )
    with pytest.raises(RefreshRefused, match="시즌"):
        refresh(tmp_path / "data/processed", RUN_ID, prices, "real-data-synthetic-new")


def test_cli_plans_season_runs_without_requests(tmp_path, capsys):
    path = tmp_path / "spid.json"
    entries = [{"id": spid, "name": "가상"} for spid in season_cards(813, 34)]
    path.write_text(json.dumps(entries), encoding="utf-8")
    base = ["--season", "작은시즌:813", "--root", str(tmp_path)]
    assert main([*base, "--catalog-index", str(path), "--list-stats"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["initial_list_requests"] == 1 and shown["season_cards"] == {"813": 34}
    for extra in (
        [],
        ["--catalog-index", str(path), "--club", "가상클럽:13:9"],
        ["--catalog-index", str(path), "--trait", "스피드스터"],
        ["--catalog-index", str(tmp_path / "none.json")],
    ):
        with pytest.raises(SystemExit):
            main([*base, *extra])
    assert not (tmp_path / "data").exists()


def stats_run(root):
    """200장 분할이 있는 능력치 목록 실행. 1회차 칸이 여러 개다."""
    cards = {spid: 4 + spid % 12 for spid in season_cards(300, 250)}
    raw, processed, report = collect(
        root,
        SeasonServer(cards),
        [SeasonSpec("큰시즌", 300)],
        index(cards),
        list_stats=True,
    )
    assert report["status"] == "completed", report
    return raw, processed


@pytest.mark.full
def test_parsing_in_other_processes_gives_the_same_verification(tmp_path, monkeypatch):
    raw, processed = stats_run(tmp_path)
    serial = verify(raw, processed, workers=1)

    def fail(*args, **kwargs):
        raise AssertionError("미리 읽은 결과를 쓰지 않았습니다")

    # 이 프로세스의 두 파서를 막아도 통과해야 작업 프로세스의 결과를 쓴 것이다.
    monkeypatch.setattr(verify_realdata, "parse_player_list", fail)
    monkeypatch.setattr(verify_realdata, "_list_rows", fail)
    assert verify(raw, processed, workers=2) == serial


@pytest.mark.full
def test_parsing_in_other_processes_still_finds_a_changed_value(tmp_path):
    raw, processed = stats_run(tmp_path)
    path = processed / "player_card.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    card = json.loads(lines[0])
    card["stats"]["speed"] += 1
    lines[0] = json.dumps(card, ensure_ascii=False)
    path.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    report = json.loads((processed / "report.json").read_text(encoding="utf-8"))
    report["processed_hashes"][path.name] = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()
    (processed / "report.json").write_text(json.dumps(report), encoding="utf-8")
    reasons = []
    for workers in (1, 2):
        with pytest.raises(VerificationError) as error:
            verify(raw, processed, workers=workers)
        reasons.append(str(error.value))
    assert reasons[0] == reasons[1]


def test_a_worker_leaves_an_unreadable_body_to_the_main_check():
    primary, rows = verify_realdata._parse_both(b"<html></html>", None, True)
    assert primary is None and pickle.loads(rows) == {}
