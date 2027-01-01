"""완료한 실데이터 실행 여럿을 오프라인으로 합쳐 파생 배치 하나를 만든다.

설계: docs/real-data-branch-design.md RD-6·§12.20. 사용자 결정(2026-10-22):

- 합치는 순서는 사용자가 `--source`로 명시한다. 같은 카드가 여러 실행에 있으면 앞
  실행의 카드·급여·가격·강화 관측을 그대로 쓴다(카드 단위, 실행끼리 섞지 않음).
  최신 관측을 자동으로 고르지 않는다.
- 팀컬러 자격은 실행마다 받은 팀이 다르므로 모든 실행의 자격을 합친다. 같은
  (카드, 유형, 팀) 자격은 앞 실행 것을 쓴다.
- 관측 시각·기한·버전은 원래 값을 유지하고 `batch_id`만 새 배치 ID로 바꾼다.
  엔진은 지금처럼 쓰인 관측의 가장 이른 기한으로 만료를 판정한다.

`--slice-plan`을 주면 시즌 조각 실행(docs/full-collection-pipeline.md FP-4)을 합친다.
우선순위로 고르지 않는다. 모든 조각이 검증을 통과하고 계획한 시즌의 급여 4~99가 빈틈과
겹침 없이 모였을 때만 합치며, 같은 카드가 두 조각에 있으면 거부한다.

`--memberships`를 주면 클럽 검색으로 받은 실행들의 소속만 합쳐 팀컬러 자료를 만든다.
같은 클럽이 두 실행에 있으면 어느 쪽인지 고르지 않고 거부한다.

원본 실행은 읽기만 하고, 새 넥슨 요청·DB 쓰기는 없다. 기본 CLI는 계획만 출력한다.
"""

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from FRS.agent.real_material import (
    MEMBERSHIP_DERIVATION,
    TEAM_COLOR_FILE,
    ObservedMaterial,
    RealMaterialError,
    read_team_colors,
)
from FRS.utils.crawling.realdata_catalog import (
    ELIGIBILITY_BASIS,
    LIST_STATS,
    MIXED_ELIGIBILITY_BASIS,
    SALARY_MAX,
    SALARY_MIN,
    SEASON_ELIGIBILITY_BASIS,
    CatalogStopped,
    season_coverage,
    validate_run_id,
)
from FRS.utils.crawling.verify_pilot import VerificationError
from FRS.utils.crawling.verify_realdata import read_catalog_record, verify

DERIVATION = "merge_priority_order"
SLICE_DERIVATION = "merge_season_slices"
# ObservedMaterial.load()의 키 → 가공 파일 이름. 줄 순서는 아래 정렬 키로 고정한다.
FILES = {
    "cards": "player_card",
    "salaries": "card_salary",
    "prices": "card_price",
    "reinforcements": "reinforce_stats",
    "team_colors": "team_color",
}
ORDER = {
    "cards": lambda row: row.spid,
    "salaries": lambda row: (row.spid, row.reinforce_level),
    "prices": lambda row: (row.spid, row.reinforce_level),
    "reinforcements": lambda row: (row.spid, row.reinforce_level),
    "team_colors": lambda row: (row.spid, row.type, row.name),
}


class MergeRefused(ValueError):
    pass


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sources(processed_root, run_ids):
    if len(run_ids) < 2 or len(set(run_ids)) != len(run_ids):
        raise MergeRefused("서로 다른 실행을 둘 이상, 합칠 순서대로 명시해야 합니다.")
    sources = []
    for run_id in run_ids:
        try:
            material = ObservedMaterial(processed_root, run_id)
        except RealMaterialError as error:
            raise MergeRefused(f"{run_id}: {error}") from None
        if material.report.get("source_mode") is not None:
            raise MergeRefused(f"{run_id}: 파생 배치나 묶음은 다시 합치지 않습니다.")
        sources.append((run_id, material, material.load(material.batches)))
    return sources


def merge_records(sources):
    """앞 실행 우선으로 카드 단위 관측과 모든 실행의 자격을 고른다."""
    owner = {}
    for run_id, _, data in sources:
        for card in data["cards"]:
            owner.setdefault(card.spid, run_id)
    merged = {key: [] for key in FILES}
    for run_id, _, data in sources:
        for key in ("cards", "salaries", "prices", "reinforcements"):
            merged[key] += [row for row in data[key] if owner.get(row.spid) == run_id]
    memberships = {}
    for _, _, data in sources:
        for row in data["team_colors"]:
            memberships.setdefault((row.spid, row.type, row.name), row)
    merged["team_colors"] = list(memberships.values())
    if any(row.spid not in owner for row in merged["team_colors"]):
        raise MergeRefused("카드 관측이 없는 팀컬러 자격이 있습니다.")
    return merged, owner


def plan(processed_root, run_ids, merged_id):
    validate_run_id(merged_id)
    if merged_id in run_ids:
        raise MergeRefused("새 배치 ID는 원본 실행 ID와 달라야 합니다.")
    sources = _sources(processed_root, run_ids)
    merged, owner = merge_records(sources)
    seen = Counter(card.spid for _, _, data in sources for card in data["cards"])
    return dict(
        merged_id=merged_id,
        derivation=DERIVATION,
        priority=list(run_ids),
        counts={FILES[key]: len(rows) for key, rows in merged.items()},
        cards_by_source=dict(Counter(owner.values())),
        overlapping_cards=sum(1 for n in seen.values() if n > 1),
        network_requests=0,
    )


def merge(processed_root, run_ids, merged_id, *, clock=None):
    """새 파생 배치를 `processed_root/merged_id`에 쓴다. 이미 있으면 거부한다."""
    processed_root = Path(processed_root)
    summary = plan(processed_root, run_ids, merged_id)
    target = processed_root / merged_id
    if target.exists():
        raise MergeRefused(f"{merged_id}가 이미 있습니다. 덮어쓰지 않습니다.")
    sources = _sources(processed_root, run_ids)
    merged, _ = merge_records(sources)
    target.mkdir(parents=True)
    for key, rows in merged.items():
        lines = "".join(
            row.model_copy(update={"batch_id": merged_id}).model_dump_json() + "\n"
            for row in sorted(rows, key=ORDER[key])
        )
        (target / f"{FILES[key]}.jsonl").write_text(
            lines, encoding="utf-8", newline="\n"
        )
    bases = {material.report.get("eligibility_basis") for _, material, _ in sources}
    report = dict(
        run_id=merged_id,
        status="completed",
        source_mode="derived",
        derivation=DERIVATION,
        priority=list(run_ids),
        sources=[
            dict(
                run_id=run_id,
                report_sha256=_sha256(material.path / "report.json"),
                processed_hashes=material.report["processed_hashes"],
            )
            for run_id, material, _ in sources
        ],
        eligibility_basis=(
            MIXED_ELIGIBILITY_BASIS
            if MIXED_ELIGIBILITY_BASIS in bases
            else ELIGIBILITY_BASIS
        ),
        catalog_cards=len(merged["cards"]),
        profile_cards=len(merged["cards"]),
        cards_by_club=dict(Counter(row.name for row in merged["team_colors"])),
        cards_by_source=summary["cards_by_source"],
        overlapping_cards=summary["overlapping_cards"],
        network_requests=0,
        auto_activation=False,
        created_at=(clock or (lambda: datetime.now(timezone.utc)))().isoformat(),
        processed_hashes={
            f"{name}.jsonl": _sha256(target / f"{name}.jsonl")
            for name in sorted(FILES.values())
        },
    )
    (target / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    return report


def _memberships(processed_root, run_ids, merged_id):
    """합친 소속 파일의 내용과 원본 기록. 원본은 읽기만 한다."""
    validate_run_id(merged_id)
    if len(run_ids) < 2 or len(set(run_ids)) != len(run_ids) or merged_id in run_ids:
        raise MergeRefused(
            "새 ID와 겹치지 않는 서로 다른 실행을 둘 이상 명시해야 합니다."
        )
    rows, sources, clubs = [], [], {}
    for run_id in run_ids:
        try:
            found, report = read_team_colors(processed_root, run_id)
        except RealMaterialError as error:
            raise MergeRefused(f"{run_id}: {error}") from None
        if report.get("source_mode") is not None:
            raise MergeRefused(f"{run_id}: 파생 배치나 묶음은 다시 합치지 않습니다.")
        if report.get("eligibility_basis") != ELIGIBILITY_BASIS:
            raise MergeRefused(f"{run_id}: 클럽 검색으로 받은 소속이 아닙니다.")
        for name, count in Counter(row.name for row in found).items():
            if name in clubs:
                raise MergeRefused(f"{name}의 소속이 두 실행에 있습니다.")
            clubs[name] = count
        rows += found
        sources.append(
            dict(
                run_id=run_id,
                report_sha256=_sha256(processed_root / run_id / "report.json"),
                processed_hashes={
                    TEAM_COLOR_FILE: report["processed_hashes"][TEAM_COLOR_FILE]
                },
            )
        )
    text = "".join(
        row.model_copy(update={"batch_id": merged_id}).model_dump_json() + "\n"
        for row in sorted(rows, key=ORDER["team_colors"])
    )
    return text.encode("utf-8"), sources, clubs


def merge_memberships(processed_root, run_ids, merged_id, *, write=False, clock=None):
    """소속만 합친 팀컬러 자료 실행을 만든다. `write`가 아니면 계획만 돌려준다."""
    processed_root = Path(processed_root)
    data, sources, clubs = _memberships(processed_root, run_ids, merged_id)
    summary = dict(
        merged_id=merged_id,
        derivation=MEMBERSHIP_DERIVATION,
        priority=list(run_ids),
        cards_by_club=clubs,
        network_requests=0,
    )
    if not write:
        return summary
    target = processed_root / merged_id
    if target.exists():
        raise MergeRefused(f"{merged_id}가 이미 있습니다. 덮어쓰지 않습니다.")
    target.mkdir(parents=True)
    (target / TEAM_COLOR_FILE).write_bytes(data)
    report = dict(
        summary,
        run_id=merged_id,
        status="completed",
        source_mode="derived",
        sources=sources,
        eligibility_basis=ELIGIBILITY_BASIS,
        auto_activation=False,
        created_at=(clock or (lambda: datetime.now(timezone.utc)))().isoformat(),
        processed_hashes={TEAM_COLOR_FILE: _sha256(target / TEAM_COLOR_FILE)},
    )
    (target / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    return report


def verify_memberships(processed_root, merged_id):
    """원본 실행으로 다시 합쳐 소속 파일과 원본 기록이 같은지 본다."""
    processed_root = Path(processed_root)
    try:
        _, report = read_team_colors(processed_root, merged_id)
    except RealMaterialError as error:
        raise MergeRefused(f"{merged_id}: {error}") from None
    if report.get("derivation") != MEMBERSHIP_DERIVATION:
        raise MergeRefused("소속을 합친 배치의 보고서가 아닙니다.")
    data, sources, clubs = _memberships(processed_root, report["priority"], merged_id)
    if (
        data != (processed_root / merged_id / TEAM_COLOR_FILE).read_bytes()
        or sources != report["sources"]
        or clubs != report["cards_by_club"]
    ):
        raise MergeRefused("원본 실행으로 다시 합친 결과가 다릅니다.")
    return dict(
        merged_id=merged_id,
        verified=True,
        sources=report["priority"],
        cards_by_club=clubs,
        network_requests=0,
    )


def read_slice_plan(path):
    """조각 계획에서 합칠 시즌 ID 집합과 포지션 필터를 읽는다."""
    plan_data = json.loads(Path(path).read_text(encoding="utf-8"))
    if (
        not isinstance(plan_data, dict)
        or plan_data.get("plan_version") != 1
        or plan_data.get("mode") != LIST_STATS
        or not plan_data.get("slices")
    ):
        raise MergeRefused("능력치 목록 수집의 조각 계획이 아닙니다.")
    return (
        {int(i) for item in plan_data["slices"] for i in item["seasons"]},
        tuple(plan_data.get("positions", ())),
        plan_data.get("position_field"),
    )


def _check_ranges(units, planned):
    """계획한 시즌마다 급여 전체가 빈틈·겹침 없이 모였는지 본다."""
    if set(units) != planned:
        raise MergeRefused(
            f"계획과 시즌이 다릅니다. 없음 {sorted(planned - set(units))}, "
            f"계획 밖 {sorted(set(units) - planned)}"
        )
    for season_id, spans in sorted(units.items()):
        edge = SALARY_MIN
        for low, high in sorted(spans):
            if low != edge:
                raise MergeRefused(
                    f"시즌 {season_id}: 급여 {edge}부터 비거나 겹칩니다."
                )
            edge = high + 1
        if edge != SALARY_MAX + 1:
            raise MergeRefused(f"시즌 {season_id}: 급여 {edge}부터 조각이 없습니다.")


def _slices(processed_root, raw_root, planned, run_ids, positions, position_field):
    if not run_ids or len(set(run_ids)) != len(run_ids):
        raise MergeRefused("조각 실행을 겹치지 않게 명시해야 합니다.")
    sources, units, official = [], {}, {}
    for run_id in run_ids:
        validate_run_id(run_id)
        raw, processed = Path(raw_root) / run_id, Path(processed_root) / run_id
        try:
            verify(raw, processed, positions=positions, position_field=position_field)
            state = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
            if state.get("mode") != LIST_STATS or not state.get("seasons"):
                raise MergeRefused(f"{run_id}: 시즌 능력치 목록 실행이 아닙니다.")
            record = read_catalog_record(raw, state)
            material = ObservedMaterial(processed_root, run_id)
            data = material.load(material.batches)
        except (VerificationError, RealMaterialError, OSError) as error:
            raise MergeRefused(f"{run_id}: {error}") from None
        span = tuple(state.get("salary_range", (SALARY_MIN, SALARY_MAX)))
        for season_id, cards in record.items():
            if official.setdefault(season_id, cards) != cards:
                raise MergeRefused(f"시즌 {season_id}: 조각마다 공식 카드가 다릅니다.")
            units.setdefault(season_id, []).append(span)
        sources.append((run_id, material, data))
    _check_ranges(units, planned)
    return sources, official


def merge_slices(
    processed_root,
    raw_root,
    planned,
    run_ids,
    merged_id,
    *,
    positions=(),
    position_field=None,
    clock=None,
    write=True,
):
    """검증한 시즌 조각을 모두 합친 파생 배치를 만든다. `write=False`는 검사만 한다."""
    processed_root = Path(processed_root)
    validate_run_id(merged_id)
    if merged_id in run_ids:
        raise MergeRefused("새 배치 ID는 원본 실행 ID와 달라야 합니다.")
    target = processed_root / merged_id
    if write and target.exists():
        raise MergeRefused(f"{merged_id}가 이미 있습니다. 덮어쓰지 않습니다.")
    sources, official = _slices(
        processed_root, raw_root, planned, run_ids, positions, position_field
    )
    merged = {key: [] for key in FILES}
    seen = {}
    for run_id, _, data in sources:
        for card in data["cards"]:
            if seen.setdefault(card.spid, run_id) != run_id:
                # 조각 사이에 급여가 바뀌면 두 조각에 나온다. 어느 쪽도 고르지 않는다.
                raise MergeRefused(f"카드 {card.spid}가 두 조각에 있습니다.")
        for key in FILES:
            merged[key] += data[key]
    summary = dict(
        run_id=merged_id,
        status="completed",
        source_mode="derived",
        derivation=SLICE_DERIVATION,
        planned_seasons=sorted(planned),
        priority=list(run_ids),
        position_field=position_field,
        positions=list(positions),
        eligibility_basis=SEASON_ELIGIBILITY_BASIS,
        catalog_cards=len(merged["cards"]),
        profile_cards=len(merged["cards"]),
        cards_by_club={},
        coverage="full",
        seasons=season_coverage(official, seen),
        network_requests=0,
        auto_activation=False,
    )
    if not write:
        return summary
    target.mkdir(parents=True)
    for key, rows in merged.items():
        lines = "".join(
            row.model_copy(update={"batch_id": merged_id}).model_dump_json() + "\n"
            for row in sorted(rows, key=ORDER[key])
        )
        (target / f"{FILES[key]}.jsonl").write_text(
            lines, encoding="utf-8", newline="\n"
        )
    report = dict(
        summary,
        sources=[
            dict(
                run_id=run_id,
                report_sha256=_sha256(material.path / "report.json"),
                processed_hashes=material.report["processed_hashes"],
            )
            for run_id, material, _ in sources
        ],
        created_at=(clock or (lambda: datetime.now(timezone.utc)))().isoformat(),
        processed_hashes={
            f"{name}.jsonl": _sha256(target / f"{name}.jsonl")
            for name in sorted(FILES.values())
        },
    )
    (target / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    return report


def verify_slices(processed_root, raw_root, merged_id):
    """같은 조각으로 다시 합쳐 가공 파일 바이트가 같은지 본다."""
    import tempfile

    processed_root = Path(processed_root)
    report = json.loads(
        (processed_root / merged_id / "report.json").read_text(encoding="utf-8")
    )
    if (
        report.get("run_id") != merged_id
        or report.get("derivation") != SLICE_DERIVATION
    ):
        raise MergeRefused("조각을 합쳐 만든 파생 배치의 보고서가 아닙니다.")
    ObservedMaterial(processed_root, merged_id)
    run_ids = report["priority"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for run_id in run_ids:
            (root / run_id).mkdir()
            for path in (processed_root / run_id).iterdir():
                (root / run_id / path.name).write_bytes(path.read_bytes())
        again = merge_slices(
            root,
            raw_root,
            set(report["planned_seasons"]),
            run_ids,
            merged_id,
            positions=report["positions"],
            position_field=report["position_field"],
        )
    for key in ("sources", "seasons", "catalog_cards", "processed_hashes"):
        if again[key] != report[key]:
            raise MergeRefused(f"다시 합친 {key}가 다릅니다.")
    for name, digest in report["processed_hashes"].items():
        if _sha256(processed_root / merged_id / name) != digest:
            raise MergeRefused(f"{name}이 다릅니다.")
    return dict(
        merged_id=merged_id,
        verified=True,
        sources=run_ids,
        catalog_cards=report["catalog_cards"],
        network_requests=0,
    )


def verify_merged(processed_root, merged_id):
    """원본 실행으로 같은 순서의 합치기를 다시 해 가공 파일 바이트가 같은지 본다."""
    import tempfile

    processed_root = Path(processed_root)
    report = json.loads(
        (processed_root / merged_id / "report.json").read_text(encoding="utf-8")
    )
    if (
        report.get("run_id") != merged_id
        or report.get("source_mode") != "derived"
        or report.get("derivation") != DERIVATION
    ):
        raise MergeRefused("합치기로 만든 파생 배치의 보고서가 아닙니다.")
    ObservedMaterial(processed_root, merged_id)  # 상태·해시·출처·배치 대조
    run_ids = report["priority"]
    for source in report["sources"]:
        path = processed_root / source["run_id"]
        if (
            _sha256(path / "report.json") != source["report_sha256"]
            or {name: _sha256(path / name) for name in source["processed_hashes"]}
            != source["processed_hashes"]
        ):
            raise MergeRefused(f"{source['run_id']}: 원본 실행이 합칠 때와 다릅니다.")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for run_id in run_ids:
            # 원본은 읽기만 한다. 임시 경로에 같은 파일을 복사해 다시 합친다.
            (root / run_id).mkdir()
            for path in (processed_root / run_id).iterdir():
                (root / run_id / path.name).write_bytes(path.read_bytes())
        again = merge(
            root, run_ids, merged_id, clock=lambda: datetime.now(timezone.utc)
        )
        for name in again["processed_hashes"]:
            if (root / merged_id / name).read_bytes() != (
                processed_root / merged_id / name
            ).read_bytes():
                raise MergeRefused(f"다시 합친 {name}이 다릅니다.")
        for key in (
            "priority",
            "sources",
            "eligibility_basis",
            "catalog_cards",
            "cards_by_club",
            "cards_by_source",
            "overlapping_cards",
            "processed_hashes",
        ):
            if again[key] != report[key]:
                raise MergeRefused(f"다시 합친 보고서의 {key}가 다릅니다.")
    return dict(
        merged_id=merged_id,
        verified=True,
        sources=run_ids,
        catalog_cards=report["catalog_cards"],
        network_requests=0,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        action="append",
        default=[],
        help="합칠 완료 실행 ID. 앞에 둔 실행의 관측이 우선한다",
    )
    parser.add_argument("--slice-plan", type=Path, help="시즌 조각 계획(JSON)")
    parser.add_argument(
        "--memberships", action="store_true", help="--source 실행들의 소속만 합친다"
    )
    parser.add_argument("--merged-id", required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--run", action="store_true", help="파생 배치 파일을 쓴다")
    action.add_argument(
        "--verify", action="store_true", help="이미 만든 파생 배치를 다시 합쳐 대조한다"
    )
    args = parser.parse_args(argv)
    processed_root = args.root / "data/processed"
    raw_root = args.root / "data/raw"
    try:
        if args.verify:
            report_path = processed_root / args.merged_id / "report.json"
            derivation = json.loads(report_path.read_text(encoding="utf-8")).get(
                "derivation"
            )
            if derivation == SLICE_DERIVATION:
                result = verify_slices(processed_root, raw_root, args.merged_id)
            elif derivation == MEMBERSHIP_DERIVATION:
                result = verify_memberships(processed_root, args.merged_id)
            else:
                result = verify_merged(processed_root, args.merged_id)
        elif args.memberships:
            result = merge_memberships(
                processed_root, args.source, args.merged_id, write=args.run
            )
        elif args.slice_plan:
            planned, positions, position_field = read_slice_plan(args.slice_plan)
            result = merge_slices(
                processed_root,
                raw_root,
                planned,
                args.source,
                args.merged_id,
                positions=positions,
                position_field=position_field,
                write=args.run,
            )
        elif args.run:
            result = merge(processed_root, args.source, args.merged_id)
        else:
            result = plan(processed_root, args.source, args.merged_id)
    except (MergeRefused, CatalogStopped) as error:
        print(json.dumps(dict(error=str(error)), ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
