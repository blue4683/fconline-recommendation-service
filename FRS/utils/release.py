"""공개 묶음을 검사하고 `data/releases/<release_id>.json`에 쓴다.

설계: docs/full-collection-pipeline.md FP-5. 카드(급여·강화 포함), 가격, 팀컬러를 어느
완료 실행에서 가져올지 사람이 명시한다. 최신 실행을 고르지 않는다. 비교 기준은 이전
묶음(`--previous`)이며, 첫 묶음은 `--baseline-run`으로 기준 실행을 명시한다.

기본 실행은 검사 결과만 출력한다. `--write`는 모든 검사를 통과해야 쓰고, 이미 있는
묶음은 덮어쓰지 않는다. 네트워크·DB를 쓰지 않는다. 서비스 전환은 하지 않는다.
"""

import argparse
import hashlib
import json
import statistics
from datetime import datetime, timezone
from pathlib import Path

from FRS.agent.real_material import (
    ObservedMaterial,
    RealMaterialError,
    read_team_colors,
)
from FRS.agent.release import (
    CARD_BOUND,
    RELEASE_VERSION,
    RESOURCE_NAMES,
    ReleaseError,
    is_release_id,
    release_path,
)
from FRS.schema.models import DataStatus, TeamColorType
from FRS.schema.scope import PRIORITY_CLUBS, SERVICE_CLUBS

# 첫 전체 수집 뒤에 다시 정할 값이다.
MAX_LOST_CARDS = 0.01
MAX_DAILY_PRICE_CHANGE = 0.30
MAX_TEAM_COLOR_CHANGE = 0.05


class ReleaseRefused(RuntimeError):
    pass


def _open(processed_root, run_id):
    try:
        material = ObservedMaterial(processed_root, run_id)
        return material, material.load(material.batches)
    except RealMaterialError as error:
        raise ReleaseRefused(f"{run_id}: {error}") from None


def _open_team_colors(processed_root, run_id):
    try:
        return read_team_colors(processed_root, run_id)
    except RealMaterialError as error:
        raise ReleaseRefused(f"{run_id}: {error}") from None


def _missing_ratio(report):
    """시즌 수집 보고서의 공식 목록 대비 빠진 비율. 시즌 대조가 없으면 0이다."""
    seasons = report.get("seasons") or {}
    official = sum(entry["official"] for entry in seasons.values())
    missing = sum(len(entry.get("missing", ())) for entry in seasons.values())
    return missing / official if official else 0.0


def check_missing_cards(cards, report, base_cards, base_report):
    """기준의 카드가 사라진 비율과 공식 목록 대비 누락의 증가."""
    before = {row.spid for row in base_cards}
    after = {row.spid for row in cards}
    lost = len(before - after) / len(before) if before else 1.0
    increase = _missing_ratio(report) - _missing_ratio(base_report)
    return dict(
        passed=lost <= MAX_LOST_CARDS and increase <= MAX_LOST_CARDS,
        lost_ratio=round(lost, 6),
        missing_increase=round(increase, 6),
        limit=MAX_LOST_CARDS,
    )


def check_truncated(reports):
    """완료 실행의 보고서에 잘린 최종 칸이 없어야 한다."""
    cells = sum(len(report.get("truncated_cells") or ()) for report in reports)
    return dict(passed=cells == 0, truncated_cells=cells)


def _prices(rows):
    return {
        (row.spid, row.reinforce_level): row
        for row in rows
        if row.status == DataStatus.OK and row.price
    }


def check_price_change(prices, base_prices):
    """겹치는 (카드, 강화) 가격 변화율의 중앙값을 하루 단위로 본다."""
    after, before = _prices(prices), _prices(base_prices)
    shared = after.keys() & before.keys()
    if not shared:
        return dict(passed=False, compared=0, reason="겹치는 가격이 없습니다.")
    change = statistics.median(
        abs(after[key].price - before[key].price) / before[key].price for key in shared
    )
    elapsed = max(row.observed_at for row in after.values()) - max(
        row.observed_at for row in before.values()
    )
    days = max(elapsed.total_seconds() / 86400, 1.0)
    daily = change / days
    return dict(
        passed=daily <= MAX_DAILY_PRICE_CHANGE,
        compared=len(shared),
        median_change=round(change, 6),
        days=round(days, 3),
        daily_change=round(daily, 6),
        limit=MAX_DAILY_PRICE_CHANGE,
    )


def _club_counts(rows):
    return {
        club: len(
            {
                row.spid
                for row in rows
                if row.type == TeamColorType.CLUB and row.name == club
            }
        )
        for club in SERVICE_CLUBS
    }


def check_team_colors(rows, base_rows):
    """기준에 있던 클럽의 소속 수를 비교한다. 처음 넣는 클럽은 수만 남긴다."""
    after, before = _club_counts(rows), _club_counts(base_rows)
    clubs = {
        club: dict(cards=after[club], reference=before[club]) for club in SERVICE_CLUBS
    }
    return dict(
        passed=all(
            before[club] > 0
            and abs(after[club] - before[club]) / before[club] <= MAX_TEAM_COLOR_CHANGE
            for club in SERVICE_CLUBS
            if before[club] or club in PRIORITY_CLUBS
        ),
        clubs=clubs,
        limit=MAX_TEAM_COLOR_CHANGE,
    )


def build_release(
    processed_root,
    release_id,
    *,
    cards,
    prices,
    team_colors,
    previous=None,
    baseline_run=None,
    clock=None,
):
    """묶음 내용과 검사 결과를 만든다. 쓰지 않는다."""
    processed_root = Path(processed_root)
    if not is_release_id(release_id):
        raise ReleaseRefused("묶음 ID가 release- 형식이 아닙니다.")
    if (previous is None) == (baseline_run is None):
        raise ReleaseRefused(
            "비교 기준으로 이전 묶음이나 기준 실행 하나를 명시해야 합니다."
        )
    if previous is not None and not is_release_id(previous):
        raise ReleaseRefused("이전 묶음 ID가 release- 형식이 아닙니다.")
    roles = dict(
        player_card=cards,
        card_salary=cards,
        reinforce_stats=cards,
        card_price=prices,
        team_color=team_colors,
    )
    assert len({roles[name] for name in CARD_BOUND}) == 1
    for run_id in (cards, prices, team_colors):
        if is_release_id(run_id):
            raise ReleaseRefused(f"{run_id}: 자료에는 완료 실행을 지정해야 합니다.")
    opened = {}
    for run_id in (cards, prices):
        if run_id not in opened:
            opened[run_id] = _open(processed_root, run_id)
    # 팀컬러는 소속만 받은 실행도 쓸 수 있다.
    if team_colors in opened:
        material, data = opened[team_colors]
        team_rows, team_report = data["team_colors"], material.report
    else:
        team_rows, team_report = _open_team_colors(processed_root, team_colors)
    reports = {run_id: material.report for run_id, (material, _) in opened.items()}
    reports[team_colors] = team_report
    reference_id = previous or baseline_run
    reference, base = _open(processed_root, reference_id)
    card_material, card_data = opened[cards]
    checks = dict(
        missing_cards=check_missing_cards(
            card_data["cards"],
            card_material.report,
            base["cards"],
            # 이전 묶음의 시즌 대조는 그 카드 실행의 보고서에 있다.
            json.loads((reference.path / "report.json").read_text(encoding="utf-8")),
        ),
        truncated_cells=check_truncated(list(reports.values())),
        price_change=check_price_change(opened[prices][1]["prices"], base["prices"]),
        team_color_cards=check_team_colors(team_rows, base["team_colors"]),
    )
    resources = {
        name: dict(
            run_id=roles[name],
            sha256=reports[roles[name]]["processed_hashes"][f"{name}.jsonl"],
        )
        for name in RESOURCE_NAMES
    }
    return dict(
        release_version=RELEASE_VERSION,
        release_id=release_id,
        previous=previous,
        reference=reference_id,
        reference_material_id=reference.material_id,
        created_at=(clock or (lambda: datetime.now(timezone.utc)))().isoformat(),
        resources=resources,
        # 랭커 메타 자료는 아직 없다(FP-9).
        meta_version=None,
        checks=checks,
    )


def failed_checks(release):
    return [name for name, item in release["checks"].items() if not item["passed"]]


def write_release(processed_root, release):
    """모든 검사를 통과한 묶음만 새 파일로 쓴다."""
    failed = failed_checks(release)
    if failed:
        raise ReleaseRefused(f"검사를 통과하지 못했습니다: {', '.join(failed)}")
    path = release_path(Path(processed_root).parent / "releases", release["release_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(release, ensure_ascii=False, indent=2) + "\n"
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except FileExistsError:
        raise ReleaseRefused(
            f"{release['release_id']}가 이미 있습니다. 덮어쓰지 않습니다."
        ) from None
    return path, hashlib.sha256(text.encode()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--cards", required=True, help="카드·급여·강화의 완료 실행")
    parser.add_argument("--prices", required=True, help="가격의 완료 실행")
    parser.add_argument("--team-colors", required=True, help="팀컬러의 완료 실행")
    reference = parser.add_mutually_exclusive_group(required=True)
    reference.add_argument("--previous", help="비교 기준인 이전 묶음 ID")
    reference.add_argument("--baseline-run", help="첫 묶음의 비교 기준 실행 ID")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--write", action="store_true", help="검사 통과 시 쓴다")
    args = parser.parse_args(argv)
    processed = args.root / "data/processed"
    try:
        release = build_release(
            processed,
            args.release_id,
            cards=args.cards,
            prices=args.prices,
            team_colors=args.team_colors,
            previous=args.previous,
            baseline_run=args.baseline_run,
        )
        output = dict(release, failed_checks=failed_checks(release), written=False)
        if args.write:
            path, digest = write_release(processed, release)
            output.update(written=True, path=str(path), sha256=digest)
    except (ReleaseRefused, ReleaseError) as error:
        print(json.dumps(dict(refused=str(error)), ensure_ascii=False))
        return 1
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 1 if output["failed_checks"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
