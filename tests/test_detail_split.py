"""OVR 한 값까지 200장인 칸의 출생 연도·키 분할을 합성 응답으로 검증한다. 네트워크 없음."""

import json

import pytest
from test_list_stats import row_html
from test_realdata_catalog import EMPTY_LIST_HTML, site_position
from test_season_collector import collect, index, season_template

from FRS.utils.crawling.realdata_catalog import (
    LIST_CAP,
    Cell,
    SeasonSpec,
    bonus_delta,
    main,
    split_cell,
)
from FRS.utils.crawling.verify_pilot import VerificationError
from FRS.utils.crawling.verify_realdata import verify

pytestmark = pytest.mark.usefixtures("reuse_parsed_lists")

LIVE = SeasonSpec("라이브", 300)
POSITIONS = ("24,25,26", "0")
OPTIONS = dict(
    positions=POSITIONS,
    position_field="strPosition",
    split_ovr=True,
    split_detail=True,
    salary_range=(5, 5),
)


def detail_template(**changes):
    return season_template(
        **{
            "strPosition": "",
            "n4OvrMin": "0",
            "n4OvrMax": "200",
            "n4BirthYearMin": "1900",
            "n4BirthYearMax": "2010",
            "n4HeightMin": "140",
            "n4HeightMax": "250",
            **changes,
        }
    )


def live_cards():
    """급여 5·OVR 64에 몰린 카드. 2000년생만 200장이 넘어 키까지 나눠야 한다."""
    rows = [(1985 + n % 20, 180) for n in range(300) if 1985 + n % 20 != 2000]
    rows += [(2000, 170 + n % 25) for n in range(250)]
    cards = {
        300_000_001 + n: ("24,25,26", 64, birth, height)
        for n, (birth, height) in enumerate(rows)
    }
    cards.update({300_900_000 + n: ("0", 60, 1990, 190) for n in range(7)})
    return cards


class DetailServer:
    """급여 5 카드를 포지션·OVR·출생 연도·키로 거르고 200장에서 자르는 합성 서버."""

    def __init__(self, cards, ignore=None, drop=False):
        self.cards, self.ignore, self.drop = cards, ignore, drop
        self.calls = []

    def __call__(self, url, form, resource):
        self.calls.append(form)

        # 실제 사이트처럼 OVR 값과 OVR 필터는 선택한 강화를 따른다.
        bonus = bonus_delta(int(form["n1Strong"]))

        def within(name, value):
            keys = {
                "ovr": ("n4OvrMin", "n4OvrMax"),
                "birth": ("n4BirthYearMin", "n4BirthYearMax"),
                "height": ("n4HeightMin", "n4HeightMax"),
            }[name]
            return self.ignore == name or int(form[keys[0]]) <= value <= int(
                form[keys[1]]
            )

        columns = tuple(form[f"strSkill{i}"] for i in range(1, 5))
        years = (form["n4BirthYearMin"], form["n4BirthYearMax"])
        narrowed = years != ("1900", "2010")
        found = [
            dict(
                spid=spid,
                salary=5,
                price=1000,
                positions=[("ST", ovr + bonus)],
                foot="L4 - <strong>R5</strong>",
                stats=[(c, 60 + len(c) + spid % 7) for c in columns],
            )
            for spid, (position, ovr, birth, height) in sorted(self.cards.items())
            if int(form["n4SalaryMin"]) <= 5 <= int(form["n4SalaryMax"])
            and site_position(form) in ("", position)
            and within("ovr", ovr + bonus)
            and within("birth", birth)
            and within("height", height)
            # 나눈 칸에서만 사라지는 카드. 나누기 전 칸에는 보인다.
            and not (self.drop and narrowed and spid == 300_000_001)
        ][:LIST_CAP]
        if not found:
            return EMPTY_LIST_HTML
        return "".join(row_html(c, int(form["n1Strong"])) for c in found).encode()


def run(root, server, cards, **options):
    return collect(
        root,
        server,
        [LIVE],
        index(cards),
        **{"template": detail_template(), "max_attempts": 500, **OPTIONS, **options},
    )


@pytest.mark.full
def test_birth_year_and_height_reach_every_card_and_verify(tmp_path):
    cards = live_cards()
    raw, processed, report = run(tmp_path, DetailServer(cards), cards, list_stats=True)
    assert report["status"] == "completed", report
    assert report["catalog_cards"] == len(cards)
    assert report["truncated_cells"] == []
    manifest = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["split_detail"] is True
    assert any("birth_low" in s for s in manifest["split_log"])
    # 출생 연도 한 값까지 200장인 칸을 키로 더 나눴다.
    assert any(
        "birth_low" in s and s["birth_low"] == s["birth_high"]
        for s in manifest["split_log"]
    )
    summary = verify(raw, processed, positions=POSITIONS, position_field="strPosition")
    assert summary["verified"] and summary["catalog_cards"] == len(cards)

    del manifest["split_detail"]
    (raw / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(VerificationError):
        verify(raw, processed, positions=POSITIONS, position_field="strPosition")


def test_parity_moves_the_ovr_range_with_the_reinforce_level(tmp_path):
    # 모든 카드가 한 포지션이면 대조할 칸이 OVR로 나눈 칸뿐이다.
    cards = {s: c for s, c in live_cards().items() if c[0] == "24,25,26"}
    server = DetailServer(cards)
    raw, processed, report = run(
        tmp_path,
        server,
        cards,
        list_stats=True,
        positions=("24,25,26",),
    )
    assert report["status"] == "completed", report
    (parity,) = [f for f in server.calls if f["n1Strong"] == "11"]
    assert (parity["n4OvrMin"], parity["n4OvrMax"]) == ("79", "79")
    assert verify(
        raw, processed, positions=("24,25,26",), position_field="strPosition"
    )["verified"]


@pytest.mark.parametrize(
    "server_options,kind",
    [
        (dict(ignore="birth"), "birth_filter"),
        (dict(ignore="height"), "height_filter"),
        (dict(drop=True), "birth_filter"),
    ],
)
def test_a_filter_the_server_does_not_apply_stops_the_run(
    tmp_path, server_options, kind
):
    cards = live_cards()
    server = DetailServer(cards, **server_options)
    _, _, report = run(tmp_path, server, cards, catalog_only=True)
    assert report["status"] == "stopped"
    assert report["stop_reason"]["kind"] == kind


def test_without_split_detail_the_single_ovr_cell_stays_truncated(tmp_path):
    cards = live_cards()
    _, _, report = run(
        tmp_path,
        DetailServer(cards),
        cards,
        catalog_only=True,
        split_detail=False,
    )
    assert report["status"] == "catalog_measured"
    assert [(c["ovr_low"], c["ovr_high"]) for c in report["truncated_cells"]] == [
        (64, 64)
    ]
    assert report["catalog_cards"] < len(cards)


def test_detail_splits_cover_the_saved_form_range_without_gaps():
    cell = Cell(LIVE, 5, 5, ovr=(64, 64))
    first = split_cell(cell, split_ovr=True, split_detail=True)
    # 카드가 몰린 1980~2010에서 잘라 1900년대 빈 반쪽을 만들지 않는다.
    assert [c.birth for c in first] == [(1900, 1995), (1996, 2010)]
    heights = split_cell(
        Cell(LIVE, 5, 5, ovr=(64, 64), birth=(2000, 2000)),
        split_ovr=True,
        split_detail=True,
    )
    assert [c.height for c in heights] == [(140, 182), (183, 250)]
    queue, leaves = [cell], []
    while queue:
        item = queue.pop()
        if item.birth and item.birth[0] == item.birth[1]:
            leaves.append(item.birth)
        else:
            queue += split_cell(item, split_ovr=True, split_detail=True)
    assert sorted(leaves) == [(year, year) for year in range(1900, 2011)]


def test_split_detail_needs_split_ovr(tmp_path, capsys):
    path = tmp_path / "spid.json"
    path.write_text(json.dumps([{"id": 300_000_001}]), encoding="utf-8")
    argv = ["--season", "300:300", "--catalog-index", str(path), "--split-detail"]
    with pytest.raises(SystemExit):
        main(argv)
    assert "--split-ovr" in capsys.readouterr().err
    assert main([*argv, "--split-ovr"]) == 0
    assert '"birth_year"' in capsys.readouterr().out
