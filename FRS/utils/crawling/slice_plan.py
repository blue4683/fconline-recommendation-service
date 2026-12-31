"""전체 카드 수집을 조각 실행으로 나누는 계획. 네트워크를 쓰지 않는다.

조각 하나는 수집기 실행 하나다(docs/full-collection-pipeline.md FP-4). 작은 시즌은 묶고,
한 시즌이 상한을 넘으면 급여 구간으로 나눈다. 급여 분포는 공식 카드 목록에 없으므로 이전
완료 실행의 관측에서 읽는다. 요청 수는 추정치이며 실행 승인이 아니다.
"""

import argparse
import json
import math
from collections import Counter
from pathlib import Path

from FRS.utils.crawling.realdata_catalog import (
    BANDS,
    LIST_CAP,
    LIST_STATS,
    MAX_ATTEMPTS_LIMIT,
    SALARY_MAX,
    SALARY_MIN,
    STAT_ROUNDS,
    catalog_index,
    validate_run_id,
)

PLAN_VERSION = 1
# `real-data-20261228-list-a`의 비율이다(5,720장, 최종 52칸, 분할 37칸).
CARDS_PER_CELL = 110
SPLITS_PER_CELL = 0.62
# 조각의 요청 상한 제안. 추정이 틀려도 중간에 멈추지 않게 여유를 둔다.
# 저장 카드 분포로 돌린 분할 모의에서 조각에 따라 추정의 1.5배까지 나왔다(2026-12-31).
CAP_MARGIN = 1.6
# 한 번에 검색하는 작은 시즌 수의 상한. 실제 사이트에서는 2개만 확인했다(2026-12-31).
SEASONS_PER_SEARCH = 8


class PlanError(ValueError):
    pass


def estimate(cards, span=(SALARY_MIN, SALARY_MAX)):
    """카드 수와 급여 범위에서 능력치 목록 수집의 요청 수를 추정한다."""
    low, high = span
    bands = sum(1 for a, b in BANDS if a <= high and low <= b)
    if cards < LIST_CAP and span == (SALARY_MIN, SALARY_MAX):
        cells, splits = 1, 0
    else:
        cells = max(bands, math.ceil(cards / CARDS_PER_CELL))
        splits = round(SPLITS_PER_CELL * cells)
    # 1회차(칸+분할) + 2~5회차(최종 칸) + 11강 급여 대조 1회
    return cells + splits + cells * (len(STAT_ROUNDS) - 1) + 1


def salary_weights(processed_path):
    """이전 완료 실행의 5강 급여에서 시즌별 급여 분포를 읽는다."""
    path = Path(processed_path) / "card_salary.jsonl"
    weights = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["reinforce_level"] == 5 and row["salary"] is not None:
            season = row["spid"] // 1_000_000
            weights.setdefault(season, Counter())[int(row["salary"])] += 1
    return weights


def split_salary(cards, weights, limit):
    """급여 4~99를 추정 요청이 상한 안에 들도록 이어진 구간으로 나눈다."""
    total = sum(weights.values())
    if not total:
        raise PlanError("급여 분포가 비어 큰 시즌을 나눌 수 없습니다.")
    parts = math.ceil(estimate(cards) / limit)
    while True:
        spans, start, taken, done = [], SALARY_MIN, 0, 0
        for salary in range(SALARY_MIN, SALARY_MAX + 1):
            done += weights.get(salary, 0)
            last = salary == SALARY_MAX
            if last or done * parts >= total * (len(spans) + 1):
                share = round(cards * (done - taken) / total)
                spans.append(((start, salary), share))
                start, taken = salary + 1, done
        spans = _merge_empty(spans, weights)
        # 카드가 있는 급여가 하나뿐인 구간은 더 나눠도 요청이 줄지 않는다.
        splittable = any(
            estimate(n, s) > limit and len(_weighted(s, weights)) > 1 for s, n in spans
        )
        if not splittable or parts >= SALARY_MAX:
            return spans
        parts += 1


def _weighted(span, weights):
    return [salary for salary in range(span[0], span[1] + 1) if weights.get(salary)]


def _merge_empty(spans, weights):
    """카드가 없는 것으로 보이는 구간은 이웃에 붙인다. 급여 4~99는 빠짐없이 남는다."""
    merged, start = [], None
    for (low, high), share in spans:
        if _weighted((low, high), weights):
            merged.append(((low if start is None else start, high), share))
            start = None
        elif merged:
            (first, _), kept = merged[-1]
            merged[-1] = ((first, high), kept)
        elif start is None:
            start = low
    return merged


def group_small(counts):
    """200장 미만 시즌을 합쳐도 200장 미만이 되게 묶는다. 묶음 하나를 한 번에 검색한다."""
    groups = []
    for season_id, count in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
        for group in groups:
            if (
                len(group) < SEASONS_PER_SEARCH
                and sum(group.values()) + count < LIST_CAP
            ):
                group[season_id] = count
                break
        else:
            groups.append({season_id: count})
    return [dict(sorted(group.items())) for group in groups]


def season_argument(ids):
    joined = [str(i) for i in ids]
    return f"{'-'.join(joined)}:{','.join(joined)}"


def build_plan(
    official,
    *,
    run_prefix,
    limit=400,
    weights=None,
    positions=(),
    position_field=None,
):
    """시즌별 공식 카드 수로 조각 목록을 만든다.

    급여 한 값에 200장이 넘는 시즌은 OVR, 출생 연도, 키로 나누고 마지막에 포지션을 쓴다.
    이 분할 인자는 확인한 포지션 필터를 넘길 때 붙는다. 잘린 조각은 검증을 통과하지 못한다.
    """
    validate_run_id(run_prefix)
    if type(limit) is not int or not 10 <= limit <= MAX_ATTEMPTS_LIMIT:
        raise PlanError("조각당 상한이 범위를 벗어났습니다.")
    if bool(positions) != bool(position_field):
        raise PlanError("포지션 필드와 값은 함께 지정해야 합니다.")
    weights = weights or {}
    groups, searches, tiny = [], [], {}
    for season_id, cards in sorted(official.items()):
        count = len(cards)
        if count < LIST_CAP:
            tiny[season_id] = count
            continue
        if estimate(count) <= limit:
            searches.append({season_id: count})
            continue
        if season_id not in weights:
            raise PlanError(
                f"시즌 {season_id}({count}장)는 급여로 나눠야 합니다. 그 시즌의 급여가 "
                "있는 완료 실행을 --salary-weights로 지정하세요."
            )
        for span, share in split_salary(count, weights[season_id], limit):
            groups.append(([{season_id: share}], span, estimate(share, span)))
    searches += group_small(tiny)
    # 큰 것부터 처음 들어가는 묶음에 넣는다.
    bins = []
    for search in sorted(searches, key=lambda s: (-estimate(sum(s.values())), min(s))):
        requests = estimate(sum(search.values()))
        for packed in bins:
            if packed[0] + requests <= limit:
                packed[0] += requests
                packed[1].append(search)
                break
        else:
            bins.append([requests, [search]])
    groups += [(sorted(found, key=min), None, requests) for requests, found in bins]
    slices = []
    for number, (found, span, requests) in enumerate(groups, 1):
        name = f"s{number:02d}"
        seasons = sorted((i, n) for search in found for i, n in search.items())
        arguments = ["--list-stats"]
        for search in found:
            arguments += ["--season", season_argument(search)]
        if span is not None:
            arguments += ["--salary-range", f"{span[0]}:{span[1]}"]
        if positions:
            arguments += ["--split-ovr", "--split-detail"]
            arguments += ["--position-field", position_field]
            for value in positions:
                arguments += ["--position", value]
        slices.append(
            dict(
                slice=name,
                run_id=f"{run_prefix}-{name}",
                seasons={str(i): count for i, count in seasons},
                salary_range=None if span is None else list(span),
                estimated_requests=requests,
                suggested_max_attempts=min(
                    MAX_ATTEMPTS_LIMIT, math.ceil(requests * CAP_MARGIN) + 5
                ),
                over_limit=requests > limit,
                arguments=arguments,
            )
        )
    return dict(
        plan_version=PLAN_VERSION,
        mode=LIST_STATS,
        limit=limit,
        position_field=position_field,
        positions=list(positions),
        seasons=len(official),
        cards=sum(len(c) for c in official.values()),
        estimated_requests=sum(s["estimated_requests"] for s in slices),
        slices=slices,
        execution_authorized=False,
        network_requests=0,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog-index", type=Path, required=True)
    parser.add_argument("--run-prefix", required=True, help="예: real-data-...-a")
    parser.add_argument("--limit", type=int, default=400, help="조각당 추정 요청 상한")
    parser.add_argument(
        "--salary-weights", type=Path, help="급여 분포를 읽을 완료 실행의 가공 폴더"
    )
    parser.add_argument("--position-field", help="확인된 포지션 필터 필드 이름")
    parser.add_argument("--position", action="append", default=[])
    args = parser.parse_args(argv)
    try:
        official = catalog_index(
            json.loads(args.catalog_index.read_text(encoding="utf-8"))
        )
        result = build_plan(
            official,
            run_prefix=args.run_prefix,
            limit=args.limit,
            weights=None
            if args.salary_weights is None
            else salary_weights(args.salary_weights),
            positions=tuple(args.position),
            position_field=args.position_field,
        )
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
