"""기본 OVR 추천 지연을 합성 자료로 측정한다. 네트워크·모델·DB를 쓰지 않는다.

실데이터와 비슷한 규모(기본 5,445장·약 12만 행)의 가상 실행 결과를 한 번 만든 뒤,
요청 하나에 해당하는 자료 읽기 → 스냅샷 생성 → 탐색·검증 시간을 잰다.
`--data-dir`을 같이 쓰면 서로 다른 코드 트리가 같은 파일을 읽어 결과를 비교할 수 있다.

    python scripts/measure_ovr_latency.py --data-dir <Git 밖 폴더> --repeat 3
"""

import argparse
import hashlib
import json
import platform
import random
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from FRS.agent.real_material import ObservedMaterial  # noqa: E402
from FRS.core.squad_recommend.snapshot import (  # noqa: E402
    SnapshotQuery,
    build_snapshot,
)
from FRS.core.squad_recommend.solver import solve_squad  # noqa: E402
from FRS.schema.scope import PRIORITY_CLUBS  # noqa: E402

RUN_ID = "real-data-latency-synthetic"
OBSERVED = datetime(2026, 10, 21, tzinfo=timezone.utc)
STATS = tuple(f"stat_{index:02d}" for index in range(34))
# (등록 포지션 묶음, 비중)
POSITIONS = (
    (("GK",), 11),
    (("CB",), 13),
    (("CB", "CDM"), 4),
    (("RB",), 6),
    (("LB",), 6),
    (("RB", "LB"), 2),
    (("CDM",), 5),
    (("CDM", "CM"), 7),
    (("CM",), 7),
    (("CM", "CAM"), 5),
    (("CAM",), 6),
    (("RM",), 3),
    (("LM",), 3),
    (("RW", "RM"), 4),
    (("LW", "LM"), 4),
    (("ST",), 10),
    (("ST", "CF"), 4),
)
OVR_POSITIONS = (
    "GK SW RWB RB RCB CB LCB LB LWB RDM CDM LDM RM RCM CM LCM LM "
    "RAM CAM LAM RF CF LF RW RS ST LS LW"
).split()


def generate(root, *, cards, seed):
    """실행 결과 폴더 형식의 가상 자료를 만든다. 이름·수치는 모두 가상이다."""
    path = Path(root) / RUN_ID
    if (path / "report.json").is_file():
        return
    path.mkdir(parents=True, exist_ok=True)
    random_ = random.Random(seed)
    common = dict(
        schema_version=1,
        batch_id=RUN_ID,
        source="nexon_web",
        observed_at=OBSERVED.isoformat(),
        delete_after=None,
        status="ok",
        valid_until=(OBSERVED + timedelta(days=3650)).isoformat(),
    )
    names = ("player_card", "card_salary", "card_price", "reinforce_stats")
    rows = {name: [] for name in (*names, "team_color")}
    groups, weights = zip(*POSITIONS)
    people = max(1, cards * 2 // 5)
    seen = set()
    while len(seen) < cards:
        season = random_.randint(100, 899)
        person = random_.randint(1, people)
        spid = season * 1_000_000 + person
        if spid in seen:
            continue
        seen.add(spid)
        positions = random_.choices(groups, weights)[0]
        ovr = min(130, max(60, round(random_.gauss(95, 11))))
        version = hashlib.sha256(f"{seed}:{spid}".encode()).hexdigest()
        position_ovr = {
            position: ovr
            if position in positions
            else max(1, ovr - random_.randint(2, 25))
            for position in OVR_POSITIONS
        }
        identity = dict(common, spid=spid)
        rows["player_card"].append(
            dict(
                identity,
                version=version,
                season_id=season,
                person_id=person,
                name=f"가상선수_{spid}",
                base_reinforce_level=5,
                positions=list(positions),
                stats={name: random_.randint(30, ovr) for name in STATS},
                position_ovr=position_ovr,
                height=180,
                weight=75,
                physical="normal",
                dribble_skill=3,
                left_foot=random_.randint(1, 5),
                right_foot=5,
                skills=[],
                used=None,
            )
        )
        # 92는 평균 급여가 상한 310 / 11 근처에 오도록 둔 값이다.
        salary = max(4, min(45, ovr - 72 + random_.randint(-4, 4)))
        base_price = int(1.17 ** (ovr - 60) * random_.lognormvariate(0, 0.7) * 1e6)
        for level in range(5, 12):
            derived = level > 5
            rows["card_salary"].append(
                dict(
                    identity,
                    version=f"{version}-same-salary-{level}" if derived else version,
                    reinforce_level=level,
                    salary=salary,
                )
            )
            rows["card_price"].append(
                dict(
                    identity,
                    version=version,
                    reinforce_level=level,
                    price_type="reference",
                    price=int(base_price * 1.9 ** (level - 5)) + 1,
                )
            )
            if derived:
                delta = (level - 5) * 2
                rows["reinforce_stats"].append(
                    dict(
                        identity,
                        version=f"{version}-derived-{level}",
                        reinforce_level=level,
                        baseline_reinforce_level=5,
                        baseline_card_version=version,
                        stats_delta=dict.fromkeys(STATS, delta),
                        position_ovr={p: v + delta for p, v in position_ovr.items()},
                    )
                )
        rows["team_color"].append(
            dict(
                identity,
                version=version,
                type="club",
                name=random_.choices(PRIORITY_CLUBS, (30, 35, 35))[0],
            )
        )
    hashes = {}
    for name, items in rows.items():
        data = "".join(
            json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n"
            for item in items
        ).encode()
        (path / f"{name}.jsonl").write_bytes(data)
        hashes[f"{name}.jsonl"] = hashlib.sha256(data).hexdigest()
    report = dict(
        status="completed",
        run_id=RUN_ID,
        auto_activation=False,
        processed_hashes=hashes,
    )
    (path / "report.json").write_text(
        json.dumps(report), encoding="utf-8", newline="\n"
    )


def timed(call):
    start = perf_counter()
    value = call()
    return value, round(perf_counter() - start, 2)


def request(material, args):
    """요청 하나가 거치는 순서다. 시작 때의 첫 읽기는 호출자가 따로 한다."""
    data, load_seconds = timed(lambda: material.load(material.batches))
    query = SnapshotQuery(
        formation=args.formation,
        team_color=args.club,
        salary_cap=args.salary_cap,
        price_cap=args.price_cap,
        allowed_reinforcements=tuple(args.levels),
        batches=material.batches,
        t0=OBSERVED + timedelta(minutes=1),
    )
    snapshot, snapshot_seconds = timed(lambda: build_snapshot(query, **data))
    result, solve_seconds = timed(lambda: solve_squad(snapshot, clock=lambda: query.t0))
    content = snapshot.to_dict()
    report = result.validation
    return dict(
        load=load_seconds,
        snapshot=snapshot_seconds,
        solve_and_validate=solve_seconds,
        total=round(load_seconds + snapshot_seconds + solve_seconds, 2),
        status=result.status,
        price_status=result.price_optimization_status,
        total_ovr=report and report.total_ovr,
        total_price=report and report.total_price,
        candidates=len(content["candidates"]),
        exclusions=len(content["exclusions"]),
        candidates_sha256=hashlib.sha256(
            json.dumps(content["candidates"], sort_keys=True).encode()
        ).hexdigest()[:16],
        snapshot_id=snapshot.snapshot_id[:16],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", help="합성 자료 폴더. 생략하면 임시 폴더")
    parser.add_argument("--cards", type=int, default=5445)
    parser.add_argument("--seed", type=int, default=123)
    parser.add_argument("--formation", default="4-2-3-1")
    parser.add_argument("--club", default=PRIORITY_CLUBS[0])
    parser.add_argument("--levels", type=int, nargs="+", default=[8, 9, 10, 11])
    parser.add_argument("--salary-cap", type=int, default=310)
    parser.add_argument("--price-cap", type=int, default=20_000_000_000)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temporary:
        root = args.data_dir or temporary
        generate(root, cards=args.cards, seed=args.seed)
        material, startup = timed(lambda: ObservedMaterial(root, RUN_ID))
        rows, first = timed(lambda: material.load(material.batches))
        print(
            json.dumps(
                dict(
                    python=platform.python_version(),
                    platform=platform.platform(),
                    cards=len(rows["cards"]),
                    rows=sum(map(len, rows.values())),
                    startup_load=round(startup + first, 2),
                    levels=args.levels,
                    formation=args.formation,
                    price_cap=args.price_cap,
                )
            )
        )
        del rows
        for _ in range(args.repeat):
            print(json.dumps(request(material, args), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
