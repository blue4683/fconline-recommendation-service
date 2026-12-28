"""F1 스쿼드 선호 평가. 같은 조건의 두 스쿼드를 방식 이름 없이 비교한다.

추출 → 블라인드 판단 양식 → 판단 가져오기 → 95% 구간 집계. 엔진은 공개 함수
(`build_snapshot`, `solve_squad`)만 쓴다. 사람 판단을 대신 만들지 않으며
네트워크·DB·모델을 쓰지 않는다.
"""

import argparse
import hashlib
import html
import json
import math
import random
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from FRS.core.candidate_search.search import BatchSelection
from FRS.core.squad_recommend.multi_factor_policy import (
    Frozen,
    Identifier,
    ScoringPolicy,
    content_hash,
)
from FRS.core.squad_recommend.objective import MultiFactorObjective
from FRS.core.squad_recommend.placement import placement_spec
from FRS.core.squad_recommend.snapshot import SnapshotQuery, build_snapshot
from FRS.core.squad_recommend.solver import solve_squad
from FRS.core.squad_recommend.stat_score import StatScoreObjective
from FRS.evaluation.multi_factor import Verdict
from FRS.schema.models import (
    CardPrice,
    CardSalary,
    PlayerCard,
    ReinforceStats,
    SourceKind,
    TeamColor,
    Text,
)
from FRS.schema.scope import FORMATION_SLOTS

SPEC_SCHEMA = "squad-preference-spec.v1"
SET_SCHEMA = "squad-preference-set.v1"
SHEET_SCHEMA = "squad-judgment-sheet.v1"
REPORT_SCHEMA = "squad-preference-report.v1"
BASELINE = "ovr"
Challenger = Literal["gk_priority_multi_factor", "stat_score"]
Z95 = 1.959963984540054

# IMP-10: 평가 전에 고정한 표본 수와 판정 규칙. 결과를 본 뒤 바꾸지 않는다.
# 세트에 해시를 함께 기록하고, 다른 규칙으로는 집계하지 않는다.
DECISION_RULE = dict(
    version=1,
    min_raters=3,
    rater_eligibility="people who actually play the game, including the owner",
    card_holdout_pairs=dict(groups=8, pairs_per_group=10, total=80),
    squad_conditions=20,
    baseline=BASELINE,
    share="challenger / (challenger + baseline) over all raters",
    excluded_from_share=["equal", "undecidable", "identical", "failed", "pending"],
    interval="wilson_95",
    adopt="interval lower bound > 0.5 makes the method a default candidate",
    otherwise="keep_ovr",
    incomplete="pending judgments, fewer raters or conditions: insufficient",
    per_rater="reported separately; repeated pairs are not independent samples",
)
DECISION_RULE_VERSION = content_hash(DECISION_RULE)

_FILES = dict(
    cards=(PlayerCard, "player_card"),
    salaries=(CardSalary, "card_salary"),
    prices=(CardPrice, "card_price"),
    reinforcements=(ReinforceStats, "reinforce_stats"),
    team_colors=(TeamColor, "team_color"),
)
_STAT_LABELS = {
    key: label
    for label, key in json.loads(
        (Path(__file__).parents[1] / "schema" / "keyword.json").read_text(
            encoding="utf-8"
        )
    ).items()
}
_VERDICT_LABELS = (
    ("prefer_a", "A 선호"),
    ("prefer_b", "B 선호"),
    ("equal", "동등"),
    ("undecidable", "판단 불가"),
)


class Condition(Frozen):
    condition_id: Identifier
    formation: Text
    team_color: Text
    price_cap: Annotated[int, Field(strict=True, ge=0, le=10**34 - 1)]
    salary_cap: Annotated[int, Field(strict=True, ge=0)]
    allowed_reinforcements: Annotated[
        tuple[Annotated[int, Field(strict=True, ge=5, le=11)], ...],
        Field(min_length=1),
    ]

    @model_validator(mode="after")
    def supported(self):
        if self.formation not in FORMATION_SLOTS:
            raise ValueError("지원하지 않는 포메이션입니다.")
        return self


class SquadSpec(Frozen):
    """조건·방식·배치·시드를 호출자가 모두 명시한다. 기본값은 없다."""

    schema_version: Literal["squad-preference-spec.v1"]
    set_id: Identifier
    source: SourceKind
    batches: BatchSelection
    reference_time: AwareDatetime
    challengers: Annotated[tuple[Challenger, ...], Field(min_length=1)]
    seed: Annotated[int, Field(strict=True)]
    conditions: Annotated[tuple[Condition, ...], Field(min_length=1, max_length=200)]

    @model_validator(mode="after")
    def unique(self):
        ids = [c.condition_id for c in self.conditions]
        if len(set(ids)) != len(ids):
            raise ValueError("조건 ID가 중복입니다.")
        if len(set(self.challengers)) != len(self.challengers):
            raise ValueError("비교 방식이 중복입니다.")
        return self


class SquadEntry(Frozen):
    pair_id: Identifier
    verdict: Verdict | None = None
    rationale: str = ""
    judged_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def complete(self):
        if self.verdict is not None and (
            not self.rationale.strip() or self.judged_at is None
        ):
            raise ValueError("판단에는 근거와 판단 시점이 필요합니다.")
        return self


class SquadSheet(Frozen):
    schema_version: Literal["squad-judgment-sheet.v1"]
    set_id: Identifier
    set_version: Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]
    judge_id: Identifier
    judge_kind: Literal["human", "synthetic"]
    play_style: Text
    entries: Annotated[tuple[SquadEntry, ...], Field(max_length=1000)]

    @model_validator(mode="after")
    def unique(self):
        ids = [e.pair_id for e in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("같은 쌍의 판단이 중복입니다.")
        return self


def _solve(condition, spec, method, material, objective):
    query = SnapshotQuery(
        formation=condition.formation,
        team_color=condition.team_color,
        salary_cap=condition.salary_cap,
        price_cap=condition.price_cap,
        allowed_reinforcements=condition.allowed_reinforcements,
        batches=spec.batches,
        t0=spec.reference_time,
    )
    snapshot = build_snapshot(
        query,
        **material,
        supported_clubs=tuple(sorted({c.team_color for c in spec.conditions})),
        objective=objective,
    )
    result = solve_squad(snapshot, clock=lambda: query.t0)
    outcome = dict(
        method=method,
        status=result.status,
        price_status=result.price_optimization_status,
        engine_version=result.engine_version,
        snapshot_id=snapshot.snapshot_id,
        players=None,
    )
    if result.status not in ("optimal", "feasible"):
        return outcome
    rows = {
        (r["slot"], r["spid"], r["reinforce_level"]): r
        for r in snapshot.to_dict()["candidates"]
    }
    players = []
    for pick in result.validation.players:
        key = pick.slot.value, pick.spid, pick.reinforce_level
        observed = rows[key]["observations"]
        card = observed["player_card"]
        delta = (observed.get("reinforce_stats") or {}).get("stats_delta", {})
        players.append(
            dict(
                slot=pick.slot.value,
                spid=pick.spid,
                reinforce_level=pick.reinforce_level,
                name=card["name"],
                season_id=card["season_id"],
                positions=card["positions"],
                height=card["height"],
                weight=card["weight"],
                physical=card["physical"],
                left_foot=card["left_foot"],
                right_foot=card["right_foot"],
                dribble_skill=card["dribble_skill"],
                skills=card["skills"],
                # 강화 차이가 없는 능력치는 미상으로 둔다. 기본값으로 대신하지 않는다.
                stats={
                    name: value + delta.get(name, 0)
                    if not delta or name in delta
                    else None
                    for name, value in card["stats"].items()
                },
                price=observed["card_price"]["price"],
                salary=observed["card_salary"]["salary"],
            )
        )
    order = [s.value for s in FORMATION_SLOTS[condition.formation]]
    outcome["players"] = sorted(players, key=lambda p: order.index(p["slot"]))
    return outcome


def _identity(players):
    """좌우 슬롯만 바뀐 스쿼드는 같은 스쿼드로 본다."""
    families = placement_spec()["families"]
    return sorted(
        (families.get(p["slot"], p["slot"]), p["spid"], p["reinforce_level"])
        for p in players
    )


def extract_pairs(spec, *, material, policy=None):
    """조건마다 모든 방식을 같은 자료·질의로 풀고 OVR과의 비교 쌍을 만든다."""
    spec = SquadSpec.model_validate(spec.model_dump())
    material = {key: tuple(material[key]) for key in _FILES}
    for key, (_, resource) in _FILES.items():
        batch = getattr(spec.batches, resource)
        if any(r.batch_id != batch or r.source != spec.source for r in material[key]):
            raise ValueError("관측이 명시한 배치·출처와 다릅니다.")
    objectives = dict(ovr=None)
    for method in spec.challengers:
        if method == "stat_score":
            objectives[method] = StatScoreObjective()
            continue
        if policy is None:
            raise ValueError("다요소 방식에는 정책이 필요합니다.")
        objectives[method] = MultiFactorObjective(
            policy=policy, expected_policy_version=policy.version
        )
    rng = random.Random(spec.seed)
    comparisons = []
    for condition in spec.conditions:
        solved = {
            method: _solve(condition, spec, method, material, objective)
            for method, objective in objectives.items()
        }
        for challenger in spec.challengers:
            sides = [solved[BASELINE], solved[challenger]]
            if rng.random() < 0.5:
                sides.reverse()
            if any(s["players"] is None for s in sides):
                state = "failed"
            elif _identity(sides[0]["players"]) == _identity(sides[1]["players"]):
                state = "identical"
            else:
                state = "comparable"
            comparisons.append(
                dict(
                    condition=condition.model_dump(mode="json"),
                    challenger=challenger,
                    state=state,
                    a=sides[0],
                    b=sides[1],
                )
            )
    # 쌍 ID와 제시 순서에서 방식·조건 순서를 알 수 없게 섞는다.
    rng.shuffle(comparisons)
    for index, row in enumerate(comparisons, 1):
        row["pair_id"] = f"q{index:03d}"
    return dict(
        schema_version=SET_SCHEMA,
        set_id=spec.set_id,
        spec=spec.model_dump(mode="json"),
        policy_version=None if policy is None else policy.version,
        decision_rule=DECISION_RULE,
        decision_rule_version=DECISION_RULE_VERSION,
        comparisons=comparisons,
    )


def _shown(value, suffix=""):
    return "미상" if value is None else html.escape(f"{value}{suffix}")


def _player_line(player):
    return (
        f"<strong>{html.escape(player['name'])}</strong>"
        f"<small>시즌 {player['season_id']} · {player['reinforce_level']}강 · "
        f"{html.escape(', '.join(player['positions']))}</small>"
        f"<small>가격 {player['price']:,} · 급여 {player['salary']}</small>"
    )


def _detail(slot, a, b):
    def row(label, left, right, suffix=""):
        return (
            f"<tr><th>{html.escape(label)}</th><td>{_shown(left, suffix)}</td>"
            f"<td>{_shown(right, suffix)}</td></tr>"
        )

    def skills(player):
        value = player["skills"]
        return None if value is None else ", ".join(value) or "없음"

    rows = [
        row("키", a["height"], b["height"], "cm"),
        row("몸무게", a["weight"], b["weight"], "kg"),
        row("체형", a["physical"], b["physical"]),
        row("왼발", a["left_foot"], b["left_foot"]),
        row("오른발", a["right_foot"], b["right_foot"]),
        row("개인기", a["dribble_skill"], b["dribble_skill"]),
        row("특성", skills(a), skills(b)),
    ]
    names = [n for n in _STAT_LABELS if n in a["stats"] or n in b["stats"]]
    rows += [row(_STAT_LABELS[n], a["stats"].get(n), b["stats"].get(n)) for n in names]
    return (
        f"<details><summary>{html.escape(slot)} 능력치: "
        f"{html.escape(a['name'])} / {html.escape(b['name'])}</summary>"
        "<table><thead><tr><th>항목</th><th>A</th><th>B</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></details>"
    )


def _pair_html(index, total, row):
    condition = row["condition"]
    a, b = row["a"]["players"], row["b"]["players"]
    lines = "".join(
        f"<tr><th>{html.escape(x['slot'])}</th><td>{_player_line(x)}</td>"
        f"<td>{_player_line(y)}</td></tr>"
        for x, y in zip(a, b, strict=True)
    )
    totals = "".join(
        f"<td>가격 {sum(p['price'] for p in side):,} · "
        f"급여 {sum(p['salary'] for p in side)}</td>"
        for side in (a, b)
    )
    levels = ", ".join(f"{v}강" for v in condition["allowed_reinforcements"])
    pair_id = row["pair_id"]
    radios = "".join(
        f'<label><input type="radio" name="v-{pair_id}" value="{value}"> {text}</label>'
        for value, text in _VERDICT_LABELS
    )
    return (
        f'<section data-pair="{pair_id}"><h2>비교 {index} / {total}</h2>'
        f"<p>{html.escape(condition['formation'])} · "
        f"{html.escape(condition['team_color'])} · 예산 {condition['price_cap']:,} · "
        f"급여 상한 {condition['salary_cap']} · 허용 {levels}</p>"
        "<table><thead><tr><th>자리</th><th>A</th><th>B</th></tr></thead>"
        f"<tbody>{lines}<tr><th>합계</th>{totals}</tr></tbody></table>"
        + "".join(_detail(x["slot"], x, y) for x, y in zip(a, b, strict=True))
        + f"<fieldset><legend>어느 스쿼드를 쓰겠습니까?</legend>{radios}</fieldset>"
        f'<label>판단 근거<textarea name="r-{pair_id}" rows="2"></textarea></label>'
        "</section>"
    )


def render_form(pset):
    """판단자에게 주는 유일한 파일. 방식·점수·OVR을 읽지도 넣지도 않는다."""
    rows = [r for r in pset["comparisons"] if r["state"] == "comparable"]
    meta = json.dumps(
        dict(
            schema_version=SHEET_SCHEMA,
            set_id=pset["set_id"],
            set_version=content_hash(pset),
            pairs=[r["pair_id"] for r in rows],
        )
    )
    template = Path(__file__).with_name("squad_preference_form.html").read_text("utf-8")
    body = "".join(_pair_html(i, len(rows), r) for i, r in enumerate(rows, 1))
    return template.replace("/*META*/", meta).replace("<!--PAIRS-->", body)


def judgment_template(pset):
    return dict(
        schema_version=SHEET_SCHEMA,
        set_id=pset["set_id"],
        set_version=content_hash(pset),
        judge_id="",
        judge_kind="human",
        play_style="",
        entries=[
            dict(pair_id=r["pair_id"], verdict=None, rationale="", judged_at=None)
            for r in pset["comparisons"]
            if r["state"] == "comparable"
        ],
    )


def wilson_interval(successes, total):
    """이항 비율의 Wilson 95% 구간. 표본이 없으면 None."""
    if total == 0:
        return None
    share = successes / total
    scale = 1 + Z95**2 / total
    center = (share + Z95**2 / (2 * total)) / scale
    half = Z95 * math.sqrt(share * (1 - share) / total + (Z95 / (2 * total)) ** 2)
    half /= scale
    return max(0.0, center - half), min(1.0, center + half)


def _tally(outcomes):
    counts = {
        name: outcomes.count(name)
        for name in ("challenger", "baseline", "equal", "undecidable", "pending")
    }
    decisive = counts["challenger"] + counts["baseline"]
    interval = wilson_interval(counts["challenger"], decisive)
    return dict(
        counts,
        decisive=decisive,
        challenger_share=counts["challenger"] / decisive if decisive else None,
        interval95=None if interval is None else list(interval),
    )


def decide(tally, *, raters, conditions):
    """고정한 규칙을 적용한다. 사람 판단과 관측 자료일 때만 호출한다."""
    if (
        raters < DECISION_RULE["min_raters"]
        or conditions < DECISION_RULE["squad_conditions"]
        or tally["pending"]
    ):
        return "insufficient"
    interval = tally["interval95"]
    return "default_candidate" if interval and interval[0] > 0.5 else "keep_ovr"


def aggregate(pset, sheets):
    """판단 파일을 세트에 대조해 가져와 방식별·판단자별로 집계한다."""
    if pset.get("schema_version") != SET_SCHEMA:
        raise ValueError("스쿼드 비교 세트가 아닙니다.")
    if pset.get("decision_rule_version") != DECISION_RULE_VERSION:
        raise ValueError("세트를 만들 때의 판정 규칙과 다릅니다.")
    version = content_hash(pset)
    sheets = [SquadSheet.model_validate(s.model_dump()) for s in sheets]
    shown = {r["pair_id"] for r in pset["comparisons"] if r["state"] == "comparable"}
    judges = [s.judge_id for s in sheets]
    if len(set(judges)) != len(judges):
        raise ValueError("같은 판단자의 파일이 중복입니다.")
    if len({s.judge_kind for s in sheets}) > 1:
        raise ValueError("사람 판단과 합성 판단을 섞을 수 없습니다.")
    for sheet in sheets:
        if (sheet.set_id, sheet.set_version) != (pset["set_id"], version):
            raise ValueError("판단 파일이 고정한 세트 버전과 다릅니다.")
        if not {e.pair_id for e in sheet.entries} <= shown:
            raise ValueError("세트에 없는 쌍의 판단입니다.")
    real = (
        pset["spec"]["source"] != SourceKind.SYNTHETIC.value
        and bool(sheets)
        and all(s.judge_kind == "human" for s in sheets)
    )
    methods = {}
    for challenger in pset["spec"]["challengers"]:
        rows = [r for r in pset["comparisons"] if r["challenger"] == challenger]
        per_rater, pooled = {}, []
        for sheet in sheets:
            verdicts = {e.pair_id: e.verdict for e in sheet.entries}
            outcomes = []
            for row in rows:
                if row["state"] != "comparable":
                    continue
                verdict = verdicts.get(row["pair_id"])
                if verdict in ("prefer_a", "prefer_b"):
                    method = row[verdict[-1]]["method"]
                    verdict = "baseline" if method == BASELINE else "challenger"
                outcomes.append(verdict or "pending")
            per_rater[sheet.judge_id] = _tally(outcomes)
            pooled += outcomes
        tally = _tally(pooled)
        methods[challenger] = dict(
            pooled=tally,
            per_rater=per_rater,
            conditions=len(rows),
            comparable=sum(r["state"] == "comparable" for r in rows),
            identical=sum(r["state"] == "identical" for r in rows),
            failed=[
                dict(
                    pair_id=r["pair_id"],
                    condition_id=r["condition"]["condition_id"],
                    statuses={r[k]["method"]: r[k]["status"] for k in ("a", "b")},
                )
                for r in rows
                if r["state"] == "failed"
            ],
            decision=decide(tally, raters=len(sheets), conditions=len(rows))
            if real
            else "not_evaluated",
        )
    return dict(
        schema_version=REPORT_SCHEMA,
        set_id=pset["set_id"],
        set_version=version,
        decision_rule_version=DECISION_RULE_VERSION,
        source=pset["spec"]["source"],
        raters=len(sheets),
        judge_kind=sheets[0].judge_kind if sheets else None,
        methods=methods,
    )


def load_material(directory, spec):
    """가공 JSONL 5종을 읽는다. 완료 보고서가 있으면 해시와 실행 ID를 대조한다."""
    report_path = directory / "report.json"
    report = None
    if report_path.exists():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if any(
            report.get("run_id") != batch
            for batch in spec.batches.model_dump().values()
        ):
            raise ValueError("완료 보고서의 실행 ID가 명시한 배치와 다릅니다.")
    elif spec.source != SourceKind.SYNTHETIC:
        raise ValueError("합성이 아닌 자료에는 완료 보고서가 필요합니다.")
    material, hashes = {}, {}
    for key, (model, name) in _FILES.items():
        data = (directory / f"{name}.jsonl").read_bytes()
        hashes[f"{name}.jsonl"] = hashlib.sha256(data).hexdigest()
        if report is not None and (
            report.get("processed_hashes", {}).get(f"{name}.jsonl")
            != hashes[f"{name}.jsonl"]
        ):
            raise ValueError("가공 파일 해시가 완료 보고서와 다릅니다.")
        material[key] = tuple(
            model.model_validate(json.loads(line))
            for line in data.decode("utf-8").splitlines()
            if line.strip()
        )
    return material, hashes


def _write(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        if isinstance(value, str):
            handle.write(value)
        else:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")


def _prepare(args, parser):
    if args.output_dir.exists():
        parser.error("기존 준비 폴더를 덮어쓰지 않습니다.")
    spec = SquadSpec.model_validate_json(args.spec.read_text(encoding="utf-8"))
    policy = (
        None
        if args.policy is None
        else ScoringPolicy.model_validate_json(args.policy.read_text(encoding="utf-8"))
    )
    material, hashes = load_material(args.material_dir, spec)
    pset = extract_pairs(spec, material=material, policy=policy)
    pset["source_hashes"] = hashes
    states = [r["state"] for r in pset["comparisons"]]
    summary = dict(
        set_version=content_hash(pset),
        comparisons=len(states),
        comparable=states.count("comparable"),
        identical=states.count("identical"),
        failed=states.count("failed"),
    )
    form = render_form(pset)
    args.output_dir.mkdir(parents=True)
    _write(args.output_dir / "squad-set.json", pset)
    _write(args.output_dir / "form.html", form)
    _write(args.output_dir / "judgments.template.json", judgment_template(pset))
    return summary


def _aggregate(args, parser):
    if args.output.exists():
        parser.error("기존 보고서를 덮어쓰지 않습니다.")
    pset = json.loads(args.set.read_text(encoding="utf-8"))
    sheets = [
        SquadSheet.model_validate_json(path.read_text(encoding="utf-8"))
        for path in args.judgments
    ]
    report = aggregate(pset, sheets)
    report["judgments_sha256"] = {
        sheet.judge_id: hashlib.sha256(path.read_bytes()).hexdigest()
        for sheet, path in zip(sheets, args.judgments, strict=True)
    }
    _write(args.output, report)
    return dict(
        raters=report["raters"],
        decisions={k: v["decision"] for k, v in report["methods"].items()},
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="스쿼드 선호 평가 (네트워크·DB·모델 호출 없음)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare", help="스쿼드 쌍 추출·판단 양식 생성")
    prepare.add_argument("--material-dir", required=True, type=Path)
    prepare.add_argument("--spec", required=True, type=Path)
    prepare.add_argument("--policy", type=Path)
    prepare.add_argument("--output-dir", required=True, type=Path)
    collected = commands.add_parser("aggregate", help="판단 파일 가져오기·집계")
    collected.add_argument("--set", required=True, type=Path)
    collected.add_argument("--judgments", required=True, type=Path, nargs="+")
    collected.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    run = _prepare if args.command == "prepare" else _aggregate
    print(json.dumps(run(args, parser), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
