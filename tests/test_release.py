"""공개 묶음(FP-5)과 클럽·카드 범위 읽기를 합성 자료로 검증한다. 네트워크·DB 없음."""

import hashlib
import json
import pickle
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import pytest
from test_load_observed import FakeDatabase
from test_mongo_material import Connection

from FRS.agent.material import (
    SyntheticLeagueSpec,
    generate_synthetic_material,
    load_scope,
)
from FRS.agent.mongo_material import MongoObservedMaterial
from FRS.agent.real_material import ObservedMaterial, RealMaterialError
from FRS.api.agent_runtime import AgentSettings, build_service
from FRS.core.squad_recommend.snapshot import SnapshotQuery, build_snapshot
from FRS.schema.scope import PRIORITY_CLUBS
from FRS.utils.crawling.merge_realdata import (
    MergeRefused,
    merge_memberships,
    verify_memberships,
)
from FRS.utils.db.load_observed import LoadRefused, load_observed_run
from FRS.utils.release import ReleaseRefused, build_release, main, write_release

OBSERVED = datetime(2026, 12, 28, tzinfo=timezone.utc)
RELEASE = "release-synthetic-a"
A, B, C = "real-data-cards", "real-data-prices", "real-data-clubs"
NAMES = {
    "cards": "player_card",
    "salaries": "card_salary",
    "prices": "card_price",
    "reinforcements": "reinforce_stats",
    "team_colors": "team_color",
}


@lru_cache(maxsize=1)
def _records():
    material = generate_synthetic_material(
        SyntheticLeagueSpec(
            run_id="synthetic-release",
            observed_at=OBSERVED,
            seed=123,
            members_per_family=3,
        )
    )
    return pickle.dumps(material.to_dict()["records"])


def records():
    return pickle.loads(_records())


def write_run(processed, run_id, *, change=None, **report):
    """합성 행을 관측 형식의 완료 실행으로 쓴다."""
    path = processed / run_id
    path.mkdir(parents=True)
    rows = records()
    if change:
        change(rows)
    hashes = {}
    for key, name in NAMES.items():
        text = "".join(
            json.dumps(
                {**row, "source": "nexon_web", "batch_id": run_id}, ensure_ascii=False
            )
            + "\n"
            for row in rows[key]
        )
        data = text.encode()
        (path / f"{name}.jsonl").write_bytes(data)
        hashes[f"{name}.jsonl"] = hashlib.sha256(data).hexdigest()
    value = dict(
        run_id=run_id,
        status="completed",
        auto_activation=False,
        eligibility_basis="club_career_search",
        processed_hashes=hashes,
        **report,
    )
    (path / "report.json").write_text(
        json.dumps(value, ensure_ascii=False), encoding="utf-8", newline="\n"
    )


@pytest.fixture
def processed(tmp_path):
    root = tmp_path / "data/processed"
    for run_id in (A, B, C):
        write_run(root, run_id)
    return root


def build(processed, **options):
    return build_release(
        processed,
        options.pop("release_id", RELEASE),
        **{
            "cards": A,
            "prices": B,
            "team_colors": C,
            "baseline_run": A,
            **options,
        },
    )


def released(processed, **options):
    release = build(processed, **options)
    write_release(processed, release)
    return release


def snapshot(rows, batches, club, **adjustments):
    query = SnapshotQuery(
        formation="4-2-3-1",
        team_color=club,
        salary_cap=300,
        price_cap=10**15,
        allowed_reinforcements=(5, 8),
        batches=batches,
        t0=OBSERVED + timedelta(hours=1),
        adjustments=adjustments or None,
    )
    return build_snapshot(query, **rows)


def test_release_serves_each_resource_from_its_named_run(processed):
    release = released(processed)
    assert {k: v["run_id"] for k, v in release["resources"].items()} == dict(
        player_card=A, card_salary=A, reinforce_stats=A, card_price=B, team_color=C
    )
    assert release["previous"] is None and release["reference"] == A
    material = ObservedMaterial(processed, RELEASE)
    assert material.batches.card_price == B and material.batches.team_color == C
    data = material.load(material.batches)
    assert {r.batch_id for r in data["prices"]} == {B}
    assert snapshot(data, material.batches, PRIORITY_CLUBS[0]).to_dict()["candidates"]
    # 다음 묶음은 이전 묶음을 기준으로 삼고 되돌릴 대상을 남긴다.
    second = released(
        processed, release_id="release-synthetic-b", baseline_run=None, previous=RELEASE
    )
    assert second["previous"] == RELEASE and second["reference"] == RELEASE
    with pytest.raises(ReleaseRefused, match="덮어쓰지"):
        write_release(processed, release)


def test_a_release_opens_only_with_matching_files_and_passed_checks(processed):
    released(processed)
    path = processed.parent / "releases" / f"{RELEASE}.json"
    original = path.read_text(encoding="utf-8")
    value = json.loads(original)
    value["checks"]["price_change"]["passed"] = False
    path.write_text(json.dumps(value), encoding="utf-8", newline="\n")
    with pytest.raises(RealMaterialError, match="통과하지 못한"):
        ObservedMaterial(processed, RELEASE)
    path.write_text(original, encoding="utf-8", newline="\n")
    target = processed / B / "card_price.jsonl"
    target.write_bytes(target.read_bytes() + b"\n")
    with pytest.raises(RealMaterialError):
        ObservedMaterial(processed, RELEASE)


def drop_cards(rows):
    gone = {row["spid"] for row in rows["cards"][:2]}
    for key in rows:
        rows[key] = [row for row in rows[key] if row["spid"] not in gone]


def triple_prices(rows):
    for row in rows["prices"]:
        row["price"] *= 3


@pytest.mark.parametrize(
    "role,change,report,failed",
    [
        ("cards", drop_cards, {}, "missing_cards"),
        ("prices", triple_prices, {}, "price_change"),
        ("team_colors", drop_cards, {}, "team_color_cards"),
        ("cards", None, dict(truncated_cells=[{"low": 5}]), "truncated_cells"),
        (
            "cards",
            None,
            dict(seasons={"950": {"official": 50, "missing": [1], "collected": 49}}),
            "missing_cards",
        ),
    ],
)
def test_a_release_that_fails_a_check_is_not_written(
    processed, role, change, report, failed
):
    write_run(processed, "real-data-bad", change=change, **report)
    release = build(processed, **{role: "real-data-bad"})
    assert [k for k, v in release["checks"].items() if not v["passed"]] == [failed]
    with pytest.raises(ReleaseRefused, match=failed):
        write_release(processed, release)
    assert not (processed.parent / "releases").exists()


def test_release_inputs_are_explicit(processed):
    with pytest.raises(ReleaseRefused, match="비교 기준"):
        build(processed, baseline_run=None)
    with pytest.raises(ReleaseRefused):
        build(processed, release_id="latest")
    released(processed)
    with pytest.raises(ReleaseRefused, match="완료 실행"):
        build(processed, release_id="release-b", cards=RELEASE)
    with pytest.raises(LoadRefused):
        load_observed_run(FakeDatabase(), processed, RELEASE)


def test_cli_prints_checks_and_writes_only_with_write(processed, capsys):
    argv = ["--release-id", RELEASE, "--cards", A, "--prices", B, "--team-colors", C]
    argv += ["--baseline-run", A, "--root", str(processed.parent.parent)]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["written"] is False
    assert not (processed.parent / "releases").exists()
    assert main([*argv, "--write"]) == 0
    assert json.loads(capsys.readouterr().out)["written"] is True
    assert main([*argv, "--write"]) == 1


@pytest.mark.parametrize("club", PRIORITY_CLUBS)
def test_club_scope_gives_the_same_snapshot_as_all_rows(processed, club):
    material = ObservedMaterial(processed, A)
    full = material.load(material.batches)
    scoped = material.load_teams(material.batches, (club,))
    assert 0 < len(scoped["cards"]) < len(full["cards"])
    card = scoped["cards"][0]
    for adjustments in ({}, dict(exclude=[dict(scope="card", id=card.spid)])):
        expected = snapshot(full, material.batches, club, **adjustments)
        assert (
            snapshot(scoped, material.batches, club, **adjustments).snapshot_id
            == expected.snapshot_id
        )
    one = material.load_cards(material.batches, (card.spid,))
    assert {r.spid for rows in one.values() for r in rows} == {card.spid}


def mongo(processed, run_id, runs):
    database = FakeDatabase()
    for run in runs:
        load_observed_run(database, processed, run)
    connection = Connection(database)
    material = MongoObservedMaterial(
        processed, run_id, client_factory=connection.factory
    )
    return database, connection, material


def same(left, right):
    return {k: sorted(r.model_dump_json() for r in v) for k, v in left.items()} == {
        k: sorted(r.model_dump_json() for r in v) for k, v in right.items()
    }


@pytest.mark.parametrize("run_id", [A, RELEASE])
def test_mongo_reads_only_the_requested_cards(processed, run_id):
    released(processed)
    database, connection, material = mongo(processed, run_id, (A, B, C))
    file = ObservedMaterial(processed, run_id)
    club = PRIORITY_CLUBS[0]
    connection.db.reads.clear()
    scoped = material.load_teams(material.batches, (club,))
    assert same(scoped, file.load_teams(file.batches, (club,)))
    assert all(
        "spid" in selector or "name" in selector
        for name, selector in connection.db.reads
        if name != "observed_load"
    )
    assert same(material.load(material.batches), file.load(file.batches))
    spid = scoped["cards"][0].spid
    assert same(
        material.load_cards(material.batches, (spid,)),
        file.load_cards(file.batches, (spid,)),
    )


def test_mongo_scope_detects_changed_documents_and_memberships(processed):
    database, _, material = mongo(processed, A, (A,))
    club, other = PRIORITY_CLUBS[:2]
    team = database["team_color"].documents
    prices = database["card_price"].documents
    member = next(d["spid"] for d in team if d["name"] == club)
    outsider = next(d for d in team if d["name"] == other)
    target = next(d for d in prices if d["spid"] == member)
    target["price"], original = 1, target["price"]
    with pytest.raises(RealMaterialError):
        material.load_teams(material.batches, (club,))
    # 요청하지 않은 클럽의 읽기는 그 문서를 읽지 않는다.
    material.load_teams(material.batches, (other,))
    target["price"] = original
    team.append({**outsider, "name": club})
    with pytest.raises(RealMaterialError, match="소속"):
        material.load_teams(material.batches, (club,))


def test_service_opens_a_release_by_its_id(processed):
    released(processed)
    settings = AgentSettings(
        data_mode="observed",
        run_id=RELEASE,
        observed_at=None,
        model="qwen3:8b",
        seed=123,
        members_per_family=3,
    )
    service = build_service(
        settings,
        processed_root=processed,
        clock=lambda: OBSERVED + timedelta(hours=1),
    )
    assert service.batches.card_price == B
    assert service.health(OBSERVED + timedelta(hours=1))["status"] == "ready"
    records_ = load_scope(service.material, service.batches, teams=PRIORITY_CLUBS[:1])
    assert records_["cards"]


def write_club_run(processed, run_id, *, change=None, **overrides):
    """클럽 검색 가격 실행. 소속·가격·목록 급여 파일만 있다."""
    write_run(processed, run_id, change=change)
    path = processed / run_id
    report = json.loads((path / "report.json").read_text(encoding="utf-8"))
    for name in ("player_card", "card_salary", "reinforce_stats"):
        (path / f"{name}.jsonl").unlink()
        del report["processed_hashes"][f"{name}.jsonl"]
    report.update(mode="prices_only", status="prices_collected", **overrides)
    (path / "report.json").write_text(json.dumps(report), encoding="utf-8")


def test_team_colours_can_come_from_a_club_only_run(processed):
    write_club_run(processed, "real-data-members")
    release = build(processed, team_colors="real-data-members")
    assert release["checks"]["team_color_cards"]["passed"]
    write_release(processed, release)

    material = ObservedMaterial(processed, RELEASE)
    rows = material.load(material.batches)
    assert {row.batch_id for row in rows["team_colors"]} == {"real-data-members"}
    assert {row.batch_id for row in rows["cards"]} == {A}
    assert material.report["eligibility_basis"] == "club_career_search"


@pytest.mark.parametrize(
    "overrides",
    [
        dict(status="stopped"),
        dict(eligibility_basis="season_search_without_membership"),
        dict(run_id="real-data-other"),
    ],
)
def test_unfinished_or_memberless_club_runs_are_refused(processed, overrides):
    run_id = "real-data-members"
    write_run(processed, run_id)
    path = processed / run_id / "report.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report.update(mode="prices_only", status="prices_collected")
    report.update(overrides)
    path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ReleaseRefused):
        build(processed, team_colors=run_id)


def test_a_club_only_run_cannot_supply_cards_or_prices(processed):
    write_club_run(processed, "real-data-members")
    for options in (dict(cards="real-data-members"), dict(prices="real-data-members")):
        with pytest.raises(ReleaseRefused):
            build(processed, **options)


def test_new_clubs_are_counted_and_old_clubs_are_still_compared(processed):
    def add_club(rows):
        first = rows["team_colors"][0]
        rows["team_colors"].append({**first, "name": "레알 마드리드"})

    write_run(processed, "real-data-wider", change=add_club)
    check = build(processed, team_colors="real-data-wider")["checks"]
    assert check["team_color_cards"]["passed"]
    assert check["team_color_cards"]["clubs"]["레알 마드리드"] == dict(
        cards=1, reference=0
    )
    # 기준에 있던 클럽이 사라지면 여전히 실패한다.
    write_run(
        processed,
        "real-data-lost",
        change=lambda rows: rows.update(
            team_colors=[r for r in rows["team_colors"] if r["name"] != "첼시"]
        ),
    )
    lost = build(processed, team_colors="real-data-lost")
    assert not lost["checks"]["team_color_cards"]["passed"]


def rename_clubs(rows):
    rows["team_colors"] = [{**row, "name": "AS 로마"} for row in rows["team_colors"]]


def membership_runs(processed):
    write_club_run(processed, "real-data-members")
    write_club_run(processed, "real-data-minor", change=rename_clubs)
    return ["real-data-members", "real-data-minor"]


def test_membership_runs_merge_into_team_colour_material(processed):
    sources = membership_runs(processed)
    plan = merge_memberships(processed, sources, "real-data-clubs-all")
    assert plan["network_requests"] == 0
    assert not (processed / "real-data-clubs-all").exists()

    merge_memberships(processed, sources, "real-data-clubs-all", write=True)
    assert verify_memberships(processed, "real-data-clubs-all")["verified"]
    released(processed, team_colors="real-data-clubs-all")
    material = ObservedMaterial(processed, RELEASE)
    rows = material.load(material.batches)["team_colors"]
    assert {row.batch_id for row in rows} == {"real-data-clubs-all"}
    assert {"AS 로마", *PRIORITY_CLUBS} <= {row.name for row in rows}


def test_merged_memberships_are_team_colour_material_only(processed):
    sources = membership_runs(processed)
    merge_memberships(processed, sources, "real-data-clubs-all", write=True)
    for options in (
        dict(cards="real-data-clubs-all"),
        dict(prices="real-data-clubs-all"),
    ):
        with pytest.raises(ReleaseRefused):
            build(processed, **options)
    # 합친 배치를 다시 합치지 않는다.
    write_club_run(
        processed,
        "real-data-third",
        change=lambda rows: rows.update(
            team_colors=[{**r, "name": "피오렌티나"} for r in rows["team_colors"]]
        ),
    )
    with pytest.raises(MergeRefused):
        merge_memberships(
            processed, ["real-data-clubs-all", "real-data-third"], "real-data-again"
        )


def test_a_club_in_two_runs_is_not_resolved_by_order(processed):
    write_club_run(processed, "real-data-members")
    write_club_run(processed, "real-data-other")
    with pytest.raises(MergeRefused):
        merge_memberships(
            processed, ["real-data-members", "real-data-other"], "real-data-clubs-all"
        )


def test_a_changed_source_fails_verification(processed):
    sources = membership_runs(processed)
    merge_memberships(processed, sources, "real-data-clubs-all", write=True)
    report = processed / "real-data-minor" / "report.json"
    report.write_text(report.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(MergeRefused):
        verify_memberships(processed, "real-data-clubs-all")
