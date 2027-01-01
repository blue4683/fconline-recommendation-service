"""팀컬러를 적용한 OVR 탐색을 전수 탐색과 대조한다. 자료는 모두 가상이다."""

import itertools
import random
from datetime import timedelta

import pytest
from test_candidate_search import BATCHES, CLUBS
from test_observed_agent_api import SOURCE
from test_schema import OBSERVED, common
from test_squad_engine import SLOTS, clone_card, data_set, forge, solve
from test_web_agent_v2 import body, final, post
from test_web_agent_v2 import processed as processed  # noqa: F401
from test_web_agent_v2 import service as service  # noqa: F401

from FRS.core import team_color
from FRS.core.squad_recommend import solver as engine
from FRS.core.squad_recommend import validator
from FRS.core.squad_recommend.objective import OvrValueObjective
from FRS.core.squad_recommend.snapshot import (
    RequestSnapshot,
    SnapshotQuery,
    build_snapshot,
)
from FRS.core.squad_recommend.validator import (
    SnapshotError,
    SnapshotExpired,
    prepare_snapshot,
)
from FRS.schema.models import ReinforceStats

CLUB = "리버풀"
# 4-2-2-2에서 여러 후보를 두는 자리와 원본 spid. 나머지는 후보가 하나다.
VARIED = {"GK": 123000001, "RB": 123000004, "LB": 123000005}
LEVELS = (5, 8, 11)
SINGLE = SOURCE.replace("5강,11강", "5강")


def graded(data, spid, level, *, cost, salary, ovr):
    """원본(5강) 카드의 다른 강화 행. 가상 관측이며 파생 값이 아니다."""
    base = next(row for row in data["salaries"] if row.spid == spid)
    card = next(row for row in data["cards"] if row.spid == spid)
    data["salaries"].append(
        base.model_copy(update=dict(reinforce_level=level, salary=salary))
    )
    price = next(row for row in data["prices"] if row.spid == spid)
    data["prices"].append(
        price.model_copy(update=dict(reinforce_level=level, price=cost))
    )
    data["reinforcements"].append(
        ReinforceStats(
            **common(
                spid=spid,
                batch_id=BATCHES.reinforce_stats,
                version=base.version,
                reinforce_level=level,
                baseline_reinforce_level=5,
                baseline_card_version=card.version,
                stats_delta={"speed": 1},
                position_ovr={position: ovr for position in card.position_ovr},
            )
        )
    )


def problem(
    seed,
    *,
    value=False,
    price_cap=400,
    salary_cap=100,
    levels=LEVELS,
    budget_stretch=None,
):
    """강화마다 OVR·가격이 다른 카드. 5·8명 경계를 넘나들게 고정 자리를 섞는다."""
    random_ = random.Random(seed)
    data = data_set()
    season = 200
    # 고정 자리 8명의 강화를 바꿔 인원 조건의 경계를 만든다.
    fixed = [row.spid for row in list(data["cards"]) if row.spid not in VARIED.values()]
    high = random_.choice((2, 3, 4, 5, 6, 7))
    for index, spid in enumerate(fixed):
        level = random_.choice((8, 11)) if index < high else 5
        if level != 5:
            graded(data, spid, level, cost=10, salary=5, ovr=100)
            for name in ("salaries", "prices"):
                data[name] = [
                    row
                    for row in data[name]
                    if not (row.spid == spid and row.reinforce_level == 5)
                ]
    for slot, original in VARIED.items():
        for _ in range(3):
            season += 1
            clone_card(
                data,
                original,
                random_.randint(20, 30),
                cost=random_.randint(1, 30),
                ovr={slot: random_.randint(97, 103)},
                season=season,
            )
            card = data["cards"][-1]
            for level in (8, 11):
                graded(
                    data,
                    card.spid,
                    level,
                    cost=random_.randint(5, 60),
                    salary=random_.randint(3, 7),
                    ovr=card.position_ovr[slot] + random_.randint(0, 3),
                )
    data["team_colors"] = [
        row.model_copy(update=dict(name=CLUB)) for row in data["team_colors"]
    ]
    query = SnapshotQuery(
        formation="4-2-2-2",
        team_color=CLUB,
        salary_cap=salary_cap,
        price_cap=price_cap,
        allowed_reinforcements=levels,
        batches=BATCHES,
        t0=OBSERVED,
        budget_stretch=budget_stretch,
    )
    return build_snapshot(
        query,
        **data,
        supported_clubs=(*CLUBS, CLUB),
        objective=OvrValueObjective() if value else None,
        team_color=True,
    )


def applied(rows):
    color, _ = team_color.squad_team_color(CLUB, rows)
    return color["total_ovr"]


def exhaustive(snap):
    """모든 조합의 (적용 합, 사용액)."""
    content = snap.to_dict()
    query = content["query"]
    pools = [
        [
            (
                r["spid"],
                r["observations"]["player_card"]["person_id"],
                r["observations"]["card_price"]["price"],
                r["observations"]["card_salary"]["salary"],
                r["reinforce_level"],
                r["raw_ovr"],
            )
            for r in content["candidates"]
            if r["slot"] == slot
        ]
        for slot in SLOTS
    ]
    found = []
    for picked in itertools.product(*pools):
        spids, people, prices, salaries, levels, ovrs = zip(*picked)
        if len(set(spids)) != 11 or len(set(people)) != 11:
            continue
        if sum(prices) <= query["price_cap"] and sum(salaries) <= query["salary_cap"]:
            rows = list(zip(levels, ovrs))
            found.append((applied(rows), sum(prices)))
    return found


def reached(result):
    report = result.validation
    return report.team_color_ovr, report.total_price


CAPS = [(400, 100), (220, 100), (400, 57), (200, 60)]


@pytest.mark.parametrize("seed", range(32))
def test_applied_ovr_matches_exhaustive_search(seed):
    price_cap, salary_cap = CAPS[seed % len(CAPS)]
    snap = problem(seed, price_cap=price_cap, salary_cap=salary_cap)
    result = solve(snap)
    found = exhaustive(snap)
    if not found:
        assert result.status == "infeasible"
        return
    top = max(total for total, _ in found)
    assert result.status == "optimal"
    assert result.price_optimization_status == "optimal"
    assert (
        result.engine_version == engine.team_color_engine_spec(False)["engine_version"]
    )
    assert reached(result) == (top, max(p for total, p in found if total == top))


@pytest.mark.parametrize("seed", range(32))
def test_value_concession_uses_the_applied_ovr(seed):
    price_cap, salary_cap = CAPS[seed % len(CAPS)]
    snap = problem(seed, value=True, price_cap=price_cap, salary_cap=salary_cap)
    result = solve(snap)
    found = exhaustive(snap)
    if not found:
        assert result.status == "infeasible"
        return
    top = max(total for total, _ in found)
    cost = min(price for total, price in found if total >= top - 3)
    assert result.status == "optimal"
    assert result.max_ovr == top
    assert reached(result) == (max(t for t, p in found if p == cost), cost)


def test_grade_blind_pruning_would_miss_the_best_squad(monkeypatch):
    """OVR이 높고 강화가 낮은 카드가 지배하면 인원 조건이 깨진다."""
    original = engine._without_dominated
    differing = 0
    for seed in range(32):
        snap = problem(seed)
        expected = solve(snap)
        monkeypatch.setattr(
            engine,
            "_without_dominated",
            lambda prepared, graded=False: original(prepared),
        )
        blind = solve(snap)
        monkeypatch.setattr(engine, "_without_dominated", original)
        if expected.status == "optimal" and reached(blind)[0] < reached(expected)[0]:
            differing += 1
    assert differing


def test_enhancement_cases_drop_weaker_alternatives():
    cases = team_color.enhancement_cases(range(5, 12))

    assert len(cases) == 4
    assert [sorted(bonus.values())[-1] for _, bonus in cases] == [5, 4, 4, 3]


def test_single_level_keeps_the_previous_snapshot_bytes():
    data = data_set()
    query = SnapshotQuery(
        formation="4-2-2-2",
        team_color=CLUBS[0],
        salary_cap=100,
        price_cap=1000,
        allowed_reinforcements=(5,),
        batches=BATCHES,
        t0=OBSERVED,
    )

    plain = build_snapshot(query, **data, supported_clubs=CLUBS)
    flagged = build_snapshot(query, **data, supported_clubs=CLUBS, team_color=True)

    assert plain.snapshot_id == flagged.snapshot_id
    assert solve(flagged).engine_version == engine.engine_spec()["engine_version"]


def test_forged_basis_marker_is_rejected():
    snap = problem(0)
    forged = forge(
        snap, lambda c: c["metadata"]["team_color_basis"].update(rules_version="0")
    )

    with pytest.raises(SnapshotError):
        prepare_snapshot(forged, when=OBSERVED)


def test_api_applies_team_colour_only_to_v2_with_several_levels(service):
    several = final(post(service, body("ovr")))[1]
    single = final(post(service, body("ovr", message=SINGLE)))[1]
    v1 = final(post(service, body(contract="web-agent.v1")))[1]

    assert several["objective"]["ovr_basis"] == "team_color"
    assert "팀컬러" in several["answer"]
    assert "ovr_basis" not in single["objective"]
    assert "팀컬러" not in single["answer"] + v1["answer"]
    assert several["versions"]["engine"] != single["versions"]["engine"]
    assert single["versions"]["engine"] == v1["versions"]["engine"]


def test_one_snapshot_object_is_verified_once(monkeypatch):
    """같은 객체의 재검증은 시각 조건만 다시 본다. 새 객체는 다시 검증한다."""
    snap = problem(0)
    calls = []
    original = validator._read
    monkeypatch.setattr(
        validator, "_read", lambda *args: calls.append(args) or original(*args)
    )

    first = prepare_snapshot(snap, when=OBSERVED)

    assert prepare_snapshot(snap, when=OBSERVED) is first
    assert solve(snap).validation.valid
    assert len(calls) == 1
    with pytest.raises(SnapshotError, match="time_before_snapshot"):
        prepare_snapshot(snap, when=OBSERVED - timedelta(seconds=1))
    with pytest.raises(SnapshotExpired):
        prepare_snapshot(snap, when=first.valid_until)
    prepare_snapshot(RequestSnapshot(snap._payload), when=OBSERVED)
    assert len(calls) == 2


def test_rejected_snapshot_is_not_remembered():
    forged = forge(
        problem(0), lambda c: c["metadata"]["team_color_basis"].update(version=0)
    )

    for _ in range(2):
        with pytest.raises(SnapshotError):
            prepare_snapshot(forged, when=OBSERVED)
