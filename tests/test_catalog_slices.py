"""조각 계획과 병합(FP-4)을 합성 응답으로 검증한다. 네트워크 없음."""

import json
import shutil

import pytest
from test_season_collector import SeasonServer, collect, index, season_cards

from FRS.agent.real_material import ObservedMaterial
from FRS.utils.crawling.merge_realdata import (
    MergeRefused,
    main,
    merge_slices,
    verify_slices,
)
from FRS.utils.crawling.realdata_catalog import SeasonSpec
from FRS.utils.crawling.realdata_catalog import main as collector_main
from FRS.utils.crawling.slice_plan import (
    PlanError,
    build_plan,
    estimate,
    group_small,
)
from FRS.utils.crawling.slice_plan import main as plan_main

pytestmark = pytest.mark.usefixtures("reuse_parsed_lists")

BIG, SMALL = SeasonSpec("300", 300), SeasonSpec("813", 813)
MERGED = "real-data-synthetic-catalog"


def cards():
    big = {spid: 4 + spid % 30 for spid in season_cards(300, 260)}
    return {**big, **season_cards(813, 34)}


def slice_run(root, name, teams, everything, **options):
    catalog = index(everything)
    run_id = f"real-data-synthetic-{name}"
    _, _, report = collect(
        root,
        SeasonServer(everything),
        teams,
        catalog,
        run_id=run_id,
        list_stats=True,
        **options,
    )
    assert report["status"] == "completed", report
    return run_id


def build_three_slices(root):
    everything = cards()
    return [
        slice_run(root, "s01", [BIG], everything, salary_range=(4, 15)),
        slice_run(root, "s02", [BIG], everything, salary_range=(16, 99)),
        slice_run(root, "s03", [SMALL], everything),
    ]


@pytest.fixture(scope="module")
def prepared_slices(tmp_path_factory, reuse_parsed_lists):
    root = tmp_path_factory.mktemp("slices")
    return root, build_three_slices(root)


@pytest.fixture
def runs(prepared_slices, tmp_path):
    """검증된 세 조각을 복사한다. 각 테스트가 파일을 바꿔도 원본은 남는다."""
    root, run_ids = prepared_slices
    shutil.copytree(root, tmp_path, dirs_exist_ok=True)
    return list(run_ids)


def merge(root, run_ids, *, planned=(300, 813), **options):
    return merge_slices(
        root / "data/processed",
        root / "data/raw",
        set(planned),
        run_ids,
        MERGED,
        **options,
    )


def contents(processed_root, run_id):
    material = ObservedMaterial(processed_root, run_id)
    data = material.load(material.batches)
    return (
        {c.spid: (c.name, c.stats, c.position_ovr) for c in data["cards"]},
        {(s.spid, s.reinforce_level): s.salary for s in data["salaries"]},
        {(p.spid, p.reinforce_level): p.price for p in data["prices"]},
    )


def test_slices_merge_into_the_same_cards_and_prices_as_one_run(tmp_path, runs):
    report = merge(tmp_path, runs)
    assert report["catalog_cards"] == 294 and report["coverage"] == "full"
    assert {k: v["missing"] for k, v in report["seasons"].items()} == {
        "300": [],
        "813": [],
    }
    whole = slice_run(tmp_path, "whole", [BIG, SMALL], cards())
    processed = tmp_path / "data/processed"
    assert contents(processed, MERGED) == contents(processed, whole)
    assert verify_slices(processed, tmp_path / "data/raw", MERGED)["verified"]


@pytest.mark.parametrize(
    "pick,message",
    [
        ((0, 2), "조각이 없습니다"),
        ((1, 2), "비거나 겹칩니다"),
        ((0, 1), "시즌이 다릅니다"),
    ],
)
def test_a_missing_slice_is_refused(tmp_path, runs, pick, message):
    with pytest.raises(MergeRefused, match=message):
        merge(tmp_path, [runs[i] for i in pick])
    assert not (tmp_path / "data/processed" / MERGED).exists()


def test_overlapping_slices_are_refused(tmp_path, runs):
    extra = slice_run(tmp_path, "s04", [BIG], cards(), salary_range=(10, 20))
    with pytest.raises(MergeRefused, match="겹칩니다"):
        merge(tmp_path, [*runs, extra])


def test_a_card_that_moved_between_slices_is_refused(tmp_path):
    everything = cards()
    first = slice_run(tmp_path, "s01", [BIG], everything, salary_range=(4, 15))
    moved = next(spid for spid, salary in everything.items() if salary == 10)
    later = {**everything, moved: 20}
    second = slice_run(tmp_path, "s02", [BIG], later, salary_range=(16, 99))
    third = slice_run(tmp_path, "s03", [SMALL], everything)
    with pytest.raises(MergeRefused, match="두 조각"):
        merge(tmp_path, [first, second, third])


def test_an_unverified_slice_is_refused(tmp_path, runs):
    body = next((tmp_path / "data/raw" / runs[0]).glob("*.body"))
    body.write_bytes(body.read_bytes() + b" ")
    with pytest.raises(MergeRefused, match="원본 해시"):
        merge(tmp_path, runs)


def test_checking_without_run_writes_nothing(tmp_path, runs, capsys):
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(
        json.dumps(
            build_plan(
                index(cards()),
                run_prefix="real-data-synthetic",
                weights={300: {10: 1, 20: 1}},
            )
        ),
        encoding="utf-8",
    )
    argv = ["--root", str(tmp_path), "--merged-id", MERGED]
    argv += ["--slice-plan", str(plan_path)]
    for run_id in runs:
        argv += ["--source", run_id]
    assert main(argv) == 0
    assert not (tmp_path / "data/processed" / MERGED).exists()
    assert main([*argv, "--run"]) == 0
    assert main(["--root", str(tmp_path), "--merged-id", MERGED, "--verify"]) == 0
    capsys.readouterr()


def official(**sizes):
    return index(*(season_cards(int(k[1:]), n) for k, n in sizes.items()))


def test_small_seasons_are_packed_under_the_limit():
    seasons = official(**{f"s{100 + n}": 30 for n in range(50)})
    plan = build_plan(seasons, run_prefix="real-data-synthetic", limit=100)
    assert plan["network_requests"] == 0 and not plan["execution_authorized"]
    assert estimate(30) == 6
    assert all(s["estimated_requests"] <= 100 for s in plan["slices"])
    assert sorted(int(i) for s in plan["slices"] for i in s["seasons"]) == list(
        range(100, 150)
    )
    assert plan["slices"][0]["run_id"] == "real-data-synthetic-s01"
    assert plan["slices"][0]["arguments"][:2] == ["--list-stats", "--season"]


def test_small_seasons_share_a_search_below_the_list_cap():
    counts = {100 + n: 5 for n in range(20)} | {200: 150, 201: 60, 202: 49, 203: 200}
    groups = group_small({k: v for k, v in counts.items() if v < 200})
    assert sorted(i for g in groups for i in g) == sorted(set(counts) - {203})
    assert all(len(g) <= 8 and sum(g.values()) < 200 for g in groups)
    plan = build_plan(
        official(**{f"s{i}": n for i, n in counts.items()}),
        run_prefix="real-data-synthetic",
    )
    searches = [a for s in plan["slices"] for a in s["arguments"] if ":" in a]
    assert len(searches) == len(groups) + 1
    assert "203:203" in searches and "200-202:200,202" in searches
    assert plan["estimated_requests"] < 24 * estimate(5)


def test_grouped_seasons_collect_and_merge_into_the_official_cards(tmp_path, capsys):
    everything = {**season_cards(813, 34), **season_cards(236, 7)}
    path = tmp_path / "spid.json"
    path.write_text(json.dumps([{"id": spid} for spid in everything]), encoding="utf-8")
    plan = build_plan(index(everything), run_prefix="real-data-synthetic")
    (item,) = plan["slices"]
    assert item["arguments"][-2:] == ["--season", "236-813:236,813"]
    assert item["estimated_requests"] == estimate(41)
    run_id = slice_run(
        tmp_path, "s01", [SeasonSpec("236-813", 236, (813,))], everything
    )
    report = merge(tmp_path, [run_id], planned={236, 813})
    assert report["catalog_cards"] == 41
    assert all(not s["missing"] for s in report["seasons"].values())


def test_a_grouped_season_missing_from_the_response_stops_before_abilities(tmp_path):
    everything = {**season_cards(813, 34), **season_cards(236, 7)}
    server = SeasonServer(
        everything,
        change=lambda form, rows: [r for r in rows if r["spid"] // 1_000_000 != 236],
    )
    _, _, report = collect(
        tmp_path,
        server,
        [SeasonSpec("236-813", 236, (813,))],
        index(everything),
        run_id="real-data-synthetic-dropped",
        list_stats=True,
    )
    assert report["status"] != "completed" and len(server.calls) == 1
    assert "season_filter" in json.dumps(report, ensure_ascii=False)


def test_a_large_season_is_cut_into_contiguous_salary_ranges():
    seasons = official(s300=19000)
    weights = {300: {salary: 50 - salary for salary in range(4, 50)}}
    plan = build_plan(seasons, run_prefix="real-data-synthetic", weights=weights)
    spans = [s["salary_range"] for s in plan["slices"]]
    assert spans[0][0] == 4 and spans[-1][1] == 99
    assert all(a[1] + 1 == b[0] for a, b in zip(spans, spans[1:]))
    assert len(spans) > 2
    for item in plan["slices"]:
        low, high = item["salary_range"]
        assert not item["over_limit"] or low == high
        assert f"{low}:{high}" in item["arguments"]


def test_salaries_without_cards_do_not_become_their_own_slices():
    seasons = official(s300=19000)
    weights = {300: {5: 540, 6: 120, 7: 140, 8: 100, 9: 60, 10: 40}}
    plan = build_plan(seasons, run_prefix="real-data-synthetic", weights=weights)
    spans = [s["salary_range"] for s in plan["slices"]]
    assert spans[0][0] == 4 and spans[-1][1] == 99
    assert all(a[1] + 1 == b[0] for a, b in zip(spans, spans[1:]))
    assert len(spans) <= len(weights[300])
    assert all(any(low <= x <= high for x in weights[300]) for low, high in spans)


def test_planned_arguments_are_accepted_by_the_collector(tmp_path, capsys):
    everything = cards()
    path = tmp_path / "spid.json"
    path.write_text(json.dumps([{"id": spid} for spid in everything]), encoding="utf-8")
    plan = build_plan(
        index(everything),
        run_prefix="real-data-synthetic",
        limit=30,
        weights={300: {10: 1, 20: 1}},
        positions=("ST", "GK"),
        position_field="strPosition",
    )
    assert plan["positions"] == ["ST", "GK"]
    for item in plan["slices"]:
        assert "--split-ovr" in item["arguments"]
        argv = [*item["arguments"], "--catalog-index", str(path)]
        argv += ["--run-id", item["run_id"]]
        argv += ["--max-attempts", str(item["suggested_max_attempts"])]
        assert collector_main(argv) == 0
    capsys.readouterr()
    with pytest.raises(PlanError, match="함께"):
        build_plan(
            index(everything), run_prefix="real-data-synthetic", positions=("ST",)
        )


def test_a_large_season_needs_an_observed_salary_distribution(tmp_path, capsys):
    with pytest.raises(PlanError, match="급여"):
        build_plan(official(s300=19000), run_prefix="real-data-synthetic")
    path = tmp_path / "spid.json"
    path.write_text(
        json.dumps([{"id": spid} for spid in season_cards(813, 34)]), encoding="utf-8"
    )
    base = ["--catalog-index", str(path), "--run-prefix", "real-data-synthetic"]
    assert plan_main(base) == 0
    assert json.loads(capsys.readouterr().out)["slices"][0]["seasons"] == {"813": 34}
