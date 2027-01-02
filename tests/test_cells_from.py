"""지난 실행의 마지막 칸을 다시 쓰는 가격 실행을 합성 응답으로 확인한다. 네트워크 없음."""

import json
from datetime import timedelta
from itertools import count

import pytest
from test_realdata_catalog import OBSERVED, OvrServer, ovr_template
from test_season_collector import SeasonServer, collect, index, season_cards

from FRS.utils.crawling.realdata_catalog import (
    PRICES_COLLECTED,
    STAT_ROUNDS,
    ClubSpec,
    RealDataRun,
    SeasonSpec,
    bonus_delta,
    main,
    previous_cells,
)
from FRS.utils.crawling.verify_realdata import verify

pytestmark = pytest.mark.usefixtures("reuse_parsed_lists")

CLUB = ClubSpec("가상클럽", 13, 9)
POSITIONS = ("ST", "GK")
LIVE = SeasonSpec("라이브", 300)


def run(root, run_id, server, **options):
    ticks = count(0, 2)
    defaults = dict(
        run_id=run_id,
        clubs=[CLUB],
        template=ovr_template(),
        max_attempts=500,
        positions=POSITIONS,
        position_field="strPosition",
        split_ovr=True,
        clock=lambda: OBSERVED + timedelta(seconds=next(ticks)),
    )
    defaults.update(options)
    return RealDataRun(
        root / "data/raw" / run_id,
        root / "data/processed" / run_id,
        server,
        **defaults,
    ).execute()


def manifest(root, run_id):
    path = root / "data/raw" / run_id / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def crowded_server():
    """급여 7·OVR 90에 ST 150장과 GK 150장. 포지션까지 나눠야 200장 아래가 된다."""
    server = OvrServer()
    server.cards = (
        [(123100000 + i, 7, "ST", 90) for i in range(150)]
        + [(123200000 + i, 7, "GK", 90) for i in range(150)]
        + [(123300000 + i, 22, "GK", 70) for i in range(5)]
    )
    return server


def base_run(root, server, run_id="real-data-synthetic-base"):
    report = run(root, run_id, server, catalog_only=False, prices_only=True)
    assert report["status"] == PRICES_COLLECTED, report
    return report


def reuse(root, server, sources, run_id="real-data-synthetic-prices", **options):
    cells = previous_cells([manifest(root, i) for i in sources], "strPosition")
    return run(
        root,
        run_id,
        server,
        clubs=list(dict.fromkeys(c.club for c in cells)),
        cells=cells,
        cells_from=sources,
        prices_only=True,
        **options,
    )


def verified(root, run_id, **options):
    return verify(
        root / "data/raw" / run_id,
        root / "data/processed" / run_id,
        positions=POSITIONS,
        position_field="strPosition",
        **options,
    )


def test_reused_cells_skip_salary_and_ovr_splits_and_verify(tmp_path):
    first = base_run(tmp_path, OvrServer())
    server = OvrServer()
    report = reuse(tmp_path, server, ["real-data-synthetic-base"])
    assert report["status"] == PRICES_COLLECTED, report
    assert report["split_cells"] == 0
    assert report["catalog_cards"] == first["catalog_cards"] == 325
    assert report["cells_from"] == ["real-data-synthetic-base"]
    # 마지막 칸(빈 칸 포함)과 11강 대조 1회만 보낸다.
    leaves = len(manifest(tmp_path, "real-data-synthetic-prices")["seed_cells"])
    assert report["attempts"] == leaves + 1 < first["attempts"]
    assert report["empty_cells"] == first["empty_cells"] > 0
    assert verified(tmp_path, "real-data-synthetic-prices")["leaf_cells"] == leaves


def test_position_cells_return_to_the_parent_and_split_again(tmp_path):
    first = base_run(tmp_path, crowded_server())
    recorded = manifest(tmp_path, "real-data-synthetic-base")
    assert any(e["form"]["strPosition"] for e in recorded["responses"]), (
        "포지션 분할이 있어야 하는 합성 조건이다"
    )
    report = reuse(tmp_path, crowded_server(), ["real-data-synthetic-base"])
    assert report["status"] == PRICES_COLLECTED, report
    assert report["catalog_cards"] == first["catalog_cards"] == 305
    assert report["split_cells"] == 1  # 포지션 분할만 다시 한다
    seeds = manifest(tmp_path, "real-data-synthetic-prices")["seed_cells"]
    assert all(seed["position"] is None for seed in seeds)
    assert verified(tmp_path, "real-data-synthetic-prices")["catalog_cards"] == 305


class GradedOvrServer(OvrServer):
    """실제 사이트처럼 OVR 필터가 선택한 강화의 OVR에 걸린다."""

    def __call__(self, url, form, resource):
        bonus = bonus_delta(int(form["n1Strong"]))
        low, high = int(form["n4OvrMin"]), int(form["n4OvrMax"])
        if bonus and (low, high) != (0, 200):
            form = form | dict(n4OvrMin=str(low - bonus), n4OvrMax=str(high - bonus))
        return super().__call__(url, form, resource)


def test_only_a_cell_that_filled_up_is_split_again(tmp_path):
    base_run(tmp_path, OvrServer())
    server = GradedOvrServer()
    # 급여 22 칸에 새 카드가 들어와 200장을 채운다. OVR로 한 번 더 나눠야 한다.
    server.cards += [(123400000 + i, 22, "GK", 60 + i % 40) for i in range(260)]
    report = reuse(tmp_path, server, ["real-data-synthetic-base"])
    assert report["status"] == PRICES_COLLECTED, report
    assert report["catalog_cards"] == 585 and report["truncated_cells"] == []
    assert report["split_cells"] > 0
    assert all(
        item["low"] >= 21
        for item in manifest(tmp_path, "real-data-synthetic-prices")["split_log"]
    )
    assert verified(tmp_path, "real-data-synthetic-prices")["catalog_cards"] == 585


def salary_slices(root, cards):
    """26 LIVE처럼 한 시즌을 급여 범위로 나눠 받은 두 실행."""
    for run_id, span in (
        ("real-data-synthetic-a", (4, 20)),
        ("real-data-synthetic-b", (21, 99)),
    ):
        _, _, report = collect(
            root,
            SeasonServer(cards),
            [LIVE],
            index(cards),
            run_id=run_id,
            salary_range=span,
            list_stats=True,
        )
        assert report["status"] == "completed", report
    return ["real-data-synthetic-a", "real-data-synthetic-b"]


def test_salary_slices_of_one_season_combine_into_one_price_run(tmp_path):
    cards = season_cards(300, 120)
    sources = salary_slices(tmp_path, cards)
    cells = previous_cells([manifest(tmp_path, i) for i in sources], "strPosition")
    assert (cells[0].low, cells[-1].high) == (4, 99)
    assert list(dict.fromkeys(c.club for c in cells)) == [LIVE]
    raw, processed, report = collect(
        tmp_path,
        SeasonServer(cards),
        [LIVE],
        index(cards),
        run_id="real-data-synthetic-prices",
        cells=cells,
        cells_from=sources,
        prices_only=True,
    )
    assert report["status"] == PRICES_COLLECTED, report
    assert report["coverage"] == "full"
    assert report["seasons"]["300"]["missing"] == []
    # 능력치 열 5회차 없이 칸마다 한 번만 요청한다.
    assert report["attempts"] == len(cells) + 1
    assert len(STAT_ROUNDS) == 5
    assert verify(raw, processed)["leaf_cells"] == len(cells)


@pytest.mark.parametrize(
    "sources,message",
    [
        (["real-data-synthetic-a"], "전체 급여를 덮지 않습니다"),
        (
            ["real-data-synthetic-a", "real-data-synthetic-a", "real-data-synthetic-b"],
            "비었거나 겹칩니다",
        ),
    ],
)
def test_salary_ranges_must_cover_everything_once(tmp_path, sources, message):
    salary_slices(tmp_path, season_cards(300, 30))
    with pytest.raises(ValueError, match=message):
        previous_cells([manifest(tmp_path, i) for i in sources], "strPosition")


def test_unusable_source_runs_are_rejected(tmp_path):
    base_run(tmp_path, crowded_server())
    recorded = manifest(tmp_path, "real-data-synthetic-base")
    for change, message in (
        (dict(status="stopped"), "완료한 실행"),
        (dict(truncated_cells=[dict(club=CLUB.name)]), "잘린 칸"),
    ):
        with pytest.raises(ValueError, match=message):
            previous_cells([recorded | change], "strPosition")
    # 포지션 필드를 잘못 대면 나누기 전 칸을 잃으므로 멈춘다.
    with pytest.raises(ValueError, match="다 덮지 않습니다"):
        previous_cells([recorded], "n4PageNo")


def test_cli_plans_from_previous_runs_without_requests(tmp_path, capsys):
    cards = season_cards(300, 30)
    sources = salary_slices(tmp_path, cards)
    path = tmp_path / "spid.json"
    path.write_text(
        json.dumps([{"id": spid} for spid in [*cards, 813000001]]), encoding="utf-8"
    )
    args = ["--root", str(tmp_path), "--catalog-index", str(path)]
    args += [x for i in sources for x in ("--cells-from", i)]
    args += ["--position-field", "strPosition", "--position", "ST"]
    args += ["--prices-only", "--split-ovr"]
    # 원본 실행이 OVR 분할을 쓰지 않았어도 켜 둘 수 있다.
    assert main(args) == 0
    planned = json.loads(capsys.readouterr().out)
    assert planned["mode"] == "prices_only"
    assert planned["cells_from"] == sources
    assert planned["initial_list_requests"] == len(
        previous_cells([manifest(tmp_path, i) for i in sources], "strPosition")
    )
    assert planned["uncovered_seasons"] == [813]
    assert not (tmp_path / "data/raw/real-data-synthetic-prices").exists()


@pytest.mark.parametrize(
    "extra",
    [
        ["--club", "가상클럽:13:9", "--prices-only", "--position", "ST"],
        ["--position", "ST"],
        ["--prices-only"],
        ["--prices-only", "--position", "ST"],  # OVR 칸이 있는데 --split-ovr가 없다
    ],
)
def test_cli_rejects_mixed_or_incomplete_options(tmp_path, capsys, extra):
    base_run(tmp_path, OvrServer())
    args = ["--root", str(tmp_path), "--cells-from", "real-data-synthetic-base"]
    args += ["--position-field", "strPosition", *extra]
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code == 2
    capsys.readouterr()
