"""스쿼드 선호 평가를 합성 자료와 명시한 가상 판단으로 처음부터 끝까지 검증한다."""

import hashlib
import json

import pytest
from test_multi_factor import EXAMPLE

from FRS.core.squad_recommend.multi_factor_policy import ScoringPolicy, content_hash
from FRS.evaluation.gk_priority_benchmark import CLUB, WHEN, build_case, case_plan
from FRS.evaluation.squad_preference import (
    SquadSheet,
    SquadSpec,
    aggregate,
    decide,
    extract_pairs,
    judgment_template,
    main,
    render_form,
    wilson_interval,
)

pytestmark = pytest.mark.full

FILES = dict(
    cards="player_card",
    salaries="card_salary",
    prices="card_price",
    reinforcements="reinforce_stats",
    team_colors="team_color",
)


@pytest.fixture(scope="module")
def case():
    plan = next(c for c in case_plan() if c.kind == "feasible" and c.levels == (5,))
    query, material, *_ = build_case(plan)
    return query, material


@pytest.fixture(scope="module")
def policy():
    return ScoringPolicy.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))


def spec_data(query, **changes):
    condition = dict(
        formation=query.formation,
        team_color=CLUB,
        price_cap=query.price_cap * 10,
        salary_cap=310,
        allowed_reinforcements=[5],
    )
    return {
        "schema_version": "squad-preference-spec.v1",
        "set_id": "synthetic-squads",
        "source": "synthetic",
        "batches": query.batches.model_dump(),
        "reference_time": WHEN.isoformat(),
        "challengers": ["gk_priority_multi_factor", "stat_score"],
        "seed": 123,
        "conditions": [
            dict(condition, condition_id="c01"),
            dict(condition, condition_id="c02", salary_cap=1),
        ],
        **changes,
    }


@pytest.fixture(scope="module")
def pset(case, policy):
    query, material = case
    return extract_pairs(
        SquadSpec.model_validate(spec_data(query)), material=material, policy=policy
    )


def sheet(pset, judge, choose, *, kind="synthetic"):
    """choose(row)가 돌려준 방식을 고른 것으로 기록한 가상 판단."""
    data = judgment_template(pset)
    data.update(judge_id=judge, judge_kind=kind, play_style="가상 성향")
    rows = {r["pair_id"]: r for r in pset["comparisons"]}
    for entry in data["entries"]:
        row = rows[entry["pair_id"]]
        wanted = choose(row)
        if wanted is None:
            continue
        verdict = {
            row["a"]["method"]: "prefer_a",
            row["b"]["method"]: "prefer_b",
        }.get(wanted, wanted)
        entry.update(verdict=verdict, rationale="가상 근거", judged_at=WHEN.isoformat())
    return SquadSheet.model_validate(data)


def test_extraction_is_deterministic_and_keeps_failures(case, policy, pset):
    query, material = case
    again = extract_pairs(
        SquadSpec.model_validate(spec_data(query)), material=material, policy=policy
    )
    assert content_hash(again) == content_hash(pset)
    assert len(pset["comparisons"]) == 4
    for row in pset["comparisons"]:
        assert {row["a"]["method"], row["b"]["method"]} == {"ovr", row["challenger"]}
        if row["condition"]["condition_id"] == "c02":
            assert row["state"] == "failed"
            assert row["a"]["status"] == "infeasible"
        else:
            assert row["state"] in ("comparable", "identical")
    assert any(r["state"] == "comparable" for r in pset["comparisons"])


def test_extraction_requires_policy_and_matching_material(case):
    query, material = case
    spec = SquadSpec.model_validate(spec_data(query))
    with pytest.raises(ValueError, match="정책"):
        extract_pairs(spec, material=material)
    other = SquadSpec.model_validate(spec_data(query, source="nexon_web"))
    with pytest.raises(ValueError, match="배치·출처"):
        extract_pairs(other, material=material)


def test_form_hides_method_score_and_ovr(pset):
    form = render_form(pset)
    lowered = form.lower()
    for hidden in (
        "ovr",
        "score",
        "stat_score",
        "multi_factor",
        "gk_priority",
        "challenger",
        "snapshot",
        "engine",
        "seed",
    ):
        assert hidden not in lowered, hidden
    shown = [r for r in pset["comparisons"] if r["state"] == "comparable"]
    assert form.count("<section data-pair=") == len(shown)
    player = shown[0]["a"]["players"][0]
    assert player["name"] in form and f"가격 {player['price']:,}" in form
    assert f"급여 {player['salary']}" in form and "몸싸움" in form


def test_left_right_is_randomized(case):
    query, material = case
    conditions = [
        dict(spec_data(query)["conditions"][1], condition_id=f"c{i:02d}")
        for i in range(20)
    ]
    spec = SquadSpec.model_validate(
        spec_data(query, challengers=["stat_score"], conditions=conditions)
    )
    rows = extract_pairs(spec, material=material)["comparisons"]
    assert {r["a"]["method"] for r in rows} == {"ovr", "stat_score"}


def test_aggregation_maps_sides_and_reports_every_outcome(pset):
    sheets = [
        sheet(pset, "j1", lambda row: row["challenger"]),
        sheet(pset, "j2", lambda row: "ovr"),
        sheet(pset, "j3", lambda row: "equal"),
        sheet(pset, "j4", lambda row: None),
    ]
    report = aggregate(pset, sheets)
    assert report["raters"] == 4
    for name, result in report["methods"].items():
        n = result["comparable"]
        assert result["conditions"] == 2
        assert result["comparable"] + result["identical"] == 1
        assert [f["condition_id"] for f in result["failed"]] == ["c02"]
        assert result["per_rater"]["j1"]["challenger"] == n
        assert result["per_rater"]["j2"]["baseline"] == n
        assert result["pooled"]["equal"] == result["pooled"]["pending"] == n
        assert result["pooled"]["decisive"] == 2 * n
        assert result["decision"] == "not_evaluated", name


def test_import_rejects_other_versions_mixed_kinds_and_duplicates(pset):
    one = sheet(pset, "j1", lambda row: "ovr")
    with pytest.raises(ValueError, match="중복"):
        aggregate(pset, [one, one])
    with pytest.raises(ValueError, match="섞을 수"):
        aggregate(pset, [one, sheet(pset, "j2", lambda row: "ovr", kind="human")])
    with pytest.raises(ValueError, match="세트 버전"):
        aggregate(pset, [one.model_copy(update={"set_version": "0" * 64})])
    with pytest.raises(ValueError, match="판정 규칙"):
        aggregate(dict(pset, decision_rule_version="0" * 64), [one])


def test_interval_and_decision_rule():
    low, high = wilson_interval(60, 80)
    assert (round(low, 2), round(high, 2)) == (0.65, 0.83)
    low, high = wilson_interval(6, 8)
    assert (round(low, 2), round(high, 2)) == (0.41, 0.93)
    assert wilson_interval(0, 0) is None
    passing = dict(pending=0, interval95=[0.51, 0.9])
    assert decide(passing, raters=3, conditions=20) == "default_candidate"
    assert decide(passing, raters=2, conditions=20) == "insufficient"
    assert decide(passing, raters=3, conditions=19) == "insufficient"
    assert decide(dict(passing, pending=1), raters=3, conditions=20) == "insufficient"
    for interval in ([0.5, 0.9], None):
        tally = dict(pending=0, interval95=interval)
        assert decide(tally, raters=3, conditions=20) == "keep_ovr"


def test_cli_runs_end_to_end_without_overwriting(case, tmp_path, capsys):
    query, material = case
    folder = tmp_path / "material"
    folder.mkdir()
    for key, name in FILES.items():
        rows = (json.dumps(r.model_dump(mode="json")) for r in material[key])
        (folder / f"{name}.jsonl").write_text("\n".join(rows), encoding="utf-8")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(spec_data(query)), encoding="utf-8")
    out = tmp_path / "out"
    command = [
        "prepare",
        "--material-dir",
        str(folder),
        "--spec",
        str(spec),
        "--policy",
        str(EXAMPLE),
        "--output-dir",
        str(out),
    ]
    assert main(command) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["failed"] == 2 and summary["comparisons"] == 4
    with pytest.raises(SystemExit):
        main(command)
    pset = json.loads((out / "squad-set.json").read_text(encoding="utf-8"))
    judged = tmp_path / "j1.json"
    judged.write_text(
        sheet(pset, "j1", lambda row: "ovr").model_dump_json(), encoding="utf-8"
    )
    report_path = tmp_path / "report.json"
    assert (
        main(
            [
                "aggregate",
                "--set",
                str(out / "squad-set.json"),
                "--judgments",
                str(judged),
                "--output",
                str(report_path),
            ]
        )
        == 0
    )
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["set_version"] == summary["set_version"]
    assert report["judgments_sha256"] == {
        "j1": hashlib.sha256(judged.read_bytes()).hexdigest()
    }
