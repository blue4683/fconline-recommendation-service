"""가격 실행의 목록 값으로 바뀐 카드를 빼는 합치기를 합성 응답으로 확인한다. 네트워크 없음."""

import hashlib
import json

import pytest
from test_realdata_catalog import Server
from test_refresh_prices import BASE as CLUB_BASE
from test_refresh_prices import DAY1
from test_refresh_prices import collect as club_collect
from test_season_collector import SeasonServer, collect, index, season_cards

from FRS.agent.real_material import ObservedMaterial
from FRS.api.agent_cards import SEASON_LABEL_FILE, season_labels
from FRS.utils.crawling import verify_realdata
from FRS.utils.crawling.realdata_catalog import (
    PRICES_COLLECTED,
    SeasonSpec,
    previous_cells,
)
from FRS.utils.crawling.refresh_prices import (
    CHANGED_FILE,
    RefreshRefused,
    plan,
    refresh,
    verify_refreshed,
)
from FRS.utils.crawling.verify_pilot import VerificationError
from FRS.utils.crawling.verify_realdata import verify

BASE = "real-data-synthetic-base"
PRICES = "real-data-synthetic-prices"
REFRESHED = "real-data-synthetic-refreshed"
FIXED, LIVE = SeasonSpec("고정시즌", 813), SeasonSpec("라이브", 300)
CARDS = season_cards(813, 8) | season_cards(300, 3)
OVR_UP, PAY_UP, STAT_UP, FOOT, GONE, LIVE_UP = (
    813_000_001,
    813_000_002,
    813_000_003,
    813_000_004,
    813_000_005,
    300_000_001,
)
CHANGED = {OVR_UP, PAY_UP, STAT_UP, FOOT, LIVE_UP}
NEW = 813_000_099


def patched(form, chosen):
    """고정 시즌 카드 네 장과 LIVE 카드 한 장의 값이 바뀐 사이트."""
    for card in chosen:
        spid = card["spid"]
        if spid in (OVR_UP, LIVE_UP):
            card["positions"] = [("CM", 101), ("CDM", 98)]
        elif spid == PAY_UP:
            card["salary"] += 1
        elif spid == STAT_UP:
            column, value = card["stats"][0]
            card["stats"][0] = (column, value + 1)
        elif spid == FOOT:
            card["foot"] = "L5 - <strong>R5</strong>"
    return chosen


def base_run(root):
    *_, report = collect(
        root,
        SeasonServer(CARDS),
        [FIXED, LIVE],
        index(CARDS),
        run_id=BASE,
        list_stats=True,
    )
    assert report["status"] == "completed", report


def price_run(root, *, change=patched, list_values=True):
    manifest = json.loads(
        (root / "data/raw" / BASE / "manifest.json").read_text(encoding="utf-8")
    )
    cells = previous_cells([manifest], "strPosition")
    cards = {s: pay for s, pay in CARDS.items() if s != GONE} | {NEW: 20}
    raw, processed, report = collect(
        root,
        SeasonServer(cards, change),
        list(dict.fromkeys(c.club for c in cells)),
        index(CARDS),
        run_id=PRICES,
        cells=cells,
        cells_from=[BASE],
        prices_only=True,
        list_values=list_values,
    )
    assert report["status"] == PRICES_COLLECTED, report
    return raw, processed, report


def rows(root, run_id, name):
    path = root / "data/processed" / run_id / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_only_changed_cards_are_left_out_of_the_refreshed_batch(tmp_path):
    base_run(tmp_path)
    raw, processed, _ = price_run(tmp_path)
    assert verify(raw, processed)["verified"] is True
    root = tmp_path / "data/processed"
    planned = plan(root, BASE, PRICES, REFRESHED)
    assert planned["changed_seasons"] == {"300": 1, "813": 4}
    # LIVE(300)는 로스터 패치로 바뀌는 시즌이라 재수집 제안에서 뺀다.
    assert planned["recollect_seasons"] == [813]
    report = refresh(root, BASE, PRICES, REFRESHED, clock=lambda: DAY1)
    kept = set(CARDS) - CHANGED - {GONE}
    for name in ("player_card", "card_salary", "card_price", "reinforce_stats"):
        assert {row["spid"] for row in rows(tmp_path, REFRESHED, name)} == kept
    assert report["excluded"]["missing_price"] == [GONE]
    assert report["excluded"]["missing_profile"] == [NEW]
    assert [m["spid"] for m in report["excluded"]["salary_mismatch"]] == [PAY_UP]
    assert report["excluded"]["value_changed"] == sorted(CHANGED - {PAY_UP})
    changed = json.loads((root / REFRESHED / CHANGED_FILE).read_text(encoding="utf-8"))
    fields = {c["spid"]: c["fields"] for season in changed.values() for c in season}
    assert set(changed) == {"300", "813"} and set(fields) == CHANGED
    assert fields[OVR_UP]["position_ovr"] == [
        {"CM": 100, "CDM": 98},
        {"CM": 101, "CDM": 98},
    ]
    assert list(fields[PAY_UP]) == ["salary"]
    assert len(fields[STAT_UP]["stats"]) == 1
    assert fields[FOOT]["feet"] == [[4, 5], [5, 5]]
    # 카드 값은 기존 관측 그대로이고 가격만 새 관측이다.
    base = {row["spid"]: row for row in rows(tmp_path, BASE, "player_card")}
    for row in rows(tmp_path, REFRESHED, "player_card"):
        assert row | {"batch_id": BASE} == base[row["spid"]]
    assert ObservedMaterial(root, REFRESHED).batches.card_price == REFRESHED
    assert verify_refreshed(root, REFRESHED)["catalog_cards"] == len(kept)


def test_the_refreshed_batch_gets_season_codes_for_card_lookups(tmp_path):
    base_run(tmp_path)
    price_run(tmp_path)
    root = tmp_path / "data/processed"
    # 기준 배치의 코드는 이어받고, 이번 응답에 있는 시즌은 새 코드를 쓴다.
    (root / BASE / SEASON_LABEL_FILE).write_text(
        json.dumps(dict(run_id=BASE, seasons={"300": "OLD", "813": "OLDER"})),
        encoding="utf-8",
    )
    (tmp_path / "data/raw" / PRICES / "season-icon.body").write_text(
        '<div class="season"><img src="https://x.test/season/NEW.png"></div>'
        f'<span name="Strong{OVR_UP}"></span>',
        encoding="utf-8",
    )
    report = refresh(root, BASE, PRICES, REFRESHED)
    assert report["unlabelled_seasons"] == []
    labels = season_labels(ObservedMaterial(root, REFRESHED))
    assert labels == {300: "OLD", 813: "NEW"}
    assert verify_refreshed(root, REFRESHED)["verified"] is True


def test_an_unchanged_site_keeps_every_card(tmp_path):
    base_run(tmp_path)
    price_run(tmp_path, change=None)
    report = refresh(tmp_path / "data/processed", BASE, PRICES, REFRESHED)
    assert report["excluded"]["value_changed"] == []
    # 코드를 찾지 못하면 파일 없이 합치고 남은 시즌을 알린다.
    assert report["unlabelled_seasons"] == [300, 813]
    assert not (tmp_path / "data/processed" / REFRESHED / SEASON_LABEL_FILE).exists()
    assert report["changed_seasons"] == {} and report["recollect_seasons"] == []
    assert report["catalog_cards"] == len(CARDS) - 1


def test_a_changed_record_fails_verification(tmp_path):
    base_run(tmp_path)
    price_run(tmp_path)
    root = tmp_path / "data/processed"
    refresh(root, BASE, PRICES, REFRESHED)
    (root / REFRESHED / CHANGED_FILE).write_text("{}", encoding="utf-8")
    with pytest.raises(RefreshRefused, match=CHANGED_FILE):
        verify_refreshed(root, REFRESHED)


def test_the_verifier_checks_list_values_against_the_raw_pages(tmp_path, monkeypatch):
    base_run(tmp_path)
    raw, processed, _ = price_run(tmp_path, change=None)
    path = processed / "catalog_card.jsonl"
    text = path.read_text(encoding="utf-8").replace('"CDM":98', '"CDM":99', 1)
    path.write_text(text, encoding="utf-8", newline="\n")
    report_path = processed / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["processed_hashes"][path.name] = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(VerificationError, match="processed_hashes"):
        verify(raw, processed)
    # 재생을 건너뛰어도 주 파서를 쓰지 않는 대조가 잡는다.
    monkeypatch.setattr(verify_realdata, "replay", lambda *args, **kwargs: None)
    with pytest.raises(VerificationError, match="저장한 목록 값이 원본과 다릅니다"):
        verify(raw, processed)


def test_a_season_run_without_list_values_is_not_merged(tmp_path):
    base_run(tmp_path)
    price_run(tmp_path, list_values=False)
    with pytest.raises(RefreshRefused, match="변화를 확인할 수 없습니다"):
        plan(tmp_path / "data/processed", BASE, PRICES, REFRESHED)


def test_a_season_run_never_drops_existing_team_colours(tmp_path):
    base_run(tmp_path)
    price_run(tmp_path)
    assert (
        club_collect(tmp_path, CLUB_BASE + "-club", Server({(21, 25, ""): 3}), DAY1)[
            "status"
        ]
        == "completed"
    )
    with pytest.raises(RefreshRefused, match="팀컬러 소속"):
        plan(tmp_path / "data/processed", CLUB_BASE + "-club", PRICES, REFRESHED)


def test_list_values_belong_to_price_runs_only(tmp_path):
    with pytest.raises(ValueError, match="가격 갱신"):
        collect(
            tmp_path,
            SeasonServer(CARDS),
            [FIXED],
            index(CARDS),
            list_values=True,
        )
