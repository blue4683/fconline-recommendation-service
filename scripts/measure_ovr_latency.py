"""기본 OVR 추천 지연을 합성 자료로 측정한다. 네트워크·모델·DB를 쓰지 않는다.

실데이터와 비슷한 규모(기본 5,445장·약 12만 행)의 가상 실행 결과를 한 번 만든 뒤,
요청 하나에 해당하는 자료 읽기 → 스냅샷 생성 → 탐색·검증 시간을 잰다.
`--data-dir`을 같이 쓰면 서로 다른 코드 트리가 같은 파일을 읽어 결과를 비교할 수 있다.

    python scripts/measure_ovr_latency.py --data-dir <Git 밖 폴더> --repeat 3
"""

import argparse
import hashlib
import itertools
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
from FRS.core.squad_recommend.objective import (  # noqa: E402
    OVR_VALUE,
    OvrValueObjective,
)
from FRS.core.squad_recommend.snapshot import (  # noqa: E402
    SnapshotQuery,
    build_snapshot,
)
from FRS.core.squad_recommend.solver import (  # noqa: E402
    SolverConfig,
    solve_squad,
)
from FRS.core.squad_recommend.validator import (  # noqa: E402
    SquadPick,
    SquadSelection,
    prepare_snapshot,
    validate_squad,
)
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


def generate(root, *, cards, seed, salary_noise=4, price_sigma=0.7):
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
        salary = max(
            4, min(45, ovr - 72 + random_.randint(-salary_noise, salary_noise))
        )
        base_price = int(
            1.17 ** (ovr - 60) * random_.lognormvariate(0, price_sigma) * 1e6
        )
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
    objective = OvrValueObjective() if args.objective == OVR_VALUE else None
    snapshot, snapshot_seconds = timed(
        lambda: build_snapshot(
            query, **data, objective=objective, team_color=args.team_color
        )
    )
    config = args.time_limit and SolverConfig(max_time_seconds=args.time_limit)
    result, solve_seconds = timed(
        lambda: solve_squad(snapshot, config=config, clock=lambda: query.t0)
    )
    report = result.validation

    def present():
        """결과 투영이 다시 하는 스냅샷 읽기·재검증·결과 검증·만료 확인이다."""
        snapshot.to_dict()
        prepare_snapshot(snapshot, when=query.t0)
        if report is not None:
            picks = tuple(
                SquadPick(spid=p.spid, slot=p.slot, reinforce_level=p.reinforce_level)
                for p in report.players
            )
            selection = SquadSelection(snapshot_id=snapshot.snapshot_id, picks=picks)
            assert validate_squad(snapshot, selection, when=query.t0) == report
        snapshot.check_response(query.t0)

    _, present_seconds = timed(present)
    content = snapshot.to_dict()
    return dict(
        load=load_seconds,
        snapshot=snapshot_seconds,
        solve_and_validate=solve_seconds,
        present=present_seconds,
        total=round(
            load_seconds + snapshot_seconds + solve_seconds + present_seconds, 2
        ),
        status=result.status,
        price_status=result.price_optimization_status,
        total_ovr=report and report.total_ovr,
        total_price=report and report.total_price,
        team_color_ovr=report and report.team_color_ovr,
        candidates=len(content["candidates"]),
        exclusions=len(content["exclusions"]),
        candidates_sha256=hashlib.sha256(
            json.dumps(content["candidates"], sort_keys=True).encode()
        ).hexdigest()[:16],
        snapshot_id=snapshot.snapshot_id[:16],
    )


def compare_pruning(args):
    """후보를 많이 빼는 작은 문제들에서 축소를 끈 탐색과 상태·OVR 합·사용액을 비교한다."""
    from FRS.core.squad_recommend import solver as engine
    from FRS.schema.scope import FORMATION_SLOTS

    prune = engine._without_dominated
    # 급여·가격이 OVR을 덜 따르는 자료를 써서 지배 후보가 많이 빠지게 한다.
    problems = itertools.product(
        (7, 11), (1011, 2011), FORMATION_SLOTS, ((310, 10**12), (250, 10**11))
    )
    mismatches = total = comparable = 0
    for seed, cards, formation, (salary_cap, price_cap) in problems:
        with tempfile.TemporaryDirectory() as temporary:
            generate(
                temporary,
                cards=cards,
                seed=seed,
                salary_noise=15,
                price_sigma=2.0,
            )
            material = ObservedMaterial(temporary, RUN_ID)
            query = SnapshotQuery(
                formation=formation,
                team_color=args.club,
                salary_cap=salary_cap,
                price_cap=price_cap,
                allowed_reinforcements=tuple(args.levels),
                batches=material.batches,
                t0=OBSERVED + timedelta(minutes=1),
            )
            snapshot = build_snapshot(query, **material.load(material.batches))
        prepared = engine.prepare_snapshot(snapshot, when=query.t0)
        row = dict(
            seed=seed,
            cards=cards,
            formation=formation,
            salary_cap=salary_cap,
            candidates=len(prepared.candidates),
            searched=len(prune(prepared).candidates),
        )
        for name, function in (("full", lambda value: value), ("pruned", prune)):
            engine._without_dominated = function
            result, seconds = timed(
                lambda: solve_squad(snapshot, clock=lambda: query.t0)
            )
            report = result.validation
            row[name] = [
                result.status,
                result.price_optimization_status,
                report and report.total_ovr,
                report and report.total_price,
                seconds,
            ]
        engine._without_dominated = prune
        full, pruned = row["full"], row["pruned"]
        total += 1
        # 시간 제한에 걸린 결과는 비교하지 않는다.
        if {full[0], pruned[0]} <= {"optimal", "infeasible"}:
            comparable += 1
            same = full[0] == pruned[0] and full[2] == pruned[2]
            if full[1] == pruned[1] == "optimal":
                same = same and full[3] == pruned[3]
            mismatches += not same
        print(json.dumps(row), flush=True)
    print(json.dumps(dict(problems=total, comparable=comparable, mismatch=mismatches)))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", help="합성 자료 폴더. 생략하면 임시 폴더")
    parser.add_argument("--cards", type=int, default=5445)
    parser.add_argument("--seed", type=int, default=123)
    parser.add_argument("--formation", default="4-2-3-1")
    parser.add_argument("--club", default=PRIORITY_CLUBS[0])
    parser.add_argument("--levels", type=int, nargs="+", default=[8, 9, 10, 11])
    parser.add_argument("--salary-cap", type=int, default=310)
    parser.add_argument("--price-cap", type=int, default=1_000_000_000_000)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--objective", choices=("ovr", OVR_VALUE), default="ovr")
    parser.add_argument(
        "--team-color",
        action="store_true",
        help="팀컬러 적용 OVR로 고른다(web-agent.v2, 허용 강화 두 단계 이상)",
    )
    parser.add_argument(
        "--time-limit",
        type=float,
        help="탐색 제한(초). 생략하면 서비스 기본 90초",
    )
    parser.add_argument(
        "--compare-pruning",
        action="store_true",
        help="후보 축소를 끈 탐색과 작은 문제 24개의 결과를 비교한다",
    )
    args = parser.parse_args()
    if args.compare_pruning:
        compare_pruning(args)
        return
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
