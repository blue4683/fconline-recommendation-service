"""선수 제외·자리 고정·보유를 전수 탐색·위조 스냅샷과 대조한다. 자료는 모두 가상이다."""

import itertools
import random

import pytest
from test_candidate_search import BATCHES, CLUBS
from test_schema import OBSERVED
from test_squad_engine import SLOTS, clone_card, data_set, forge, snapshot, solve

from FRS.core.squad_recommend import solver as engine
from FRS.core.squad_recommend.adjustments import Adjustments, check_adjustments
from FRS.core.squad_recommend.objective import OvrValueObjective
from FRS.core.squad_recommend.snapshot import SnapshotQuery, build_snapshot
from FRS.core.squad_recommend.validator import (
    SnapshotError,
    SquadPick,
    SquadSelection,
    prepare_snapshot,
    validate_squad,
)

# 4-2-2-2 자리 순서에서 GK·RB·LB의 원본 spid. 인물 ID는 1·4·5이고 OVR 100·가격 10이다.
GK, RB, LB = 123000001, 123000004, 123000005


def build(data, adjustments=None, objective=None, **changes):
    values = dict(
        formation="4-2-2-2",
        team_color=CLUBS[0],
        salary_cap=100,
        price_cap=1000,
        allowed_reinforcements=(5,),
        batches=BATCHES,
        t0=OBSERVED,
        adjustments=adjustments,
    )
    values.update(changes)
    return build_snapshot(
        SnapshotQuery(**values),
        **data,
        supported_clubs=CLUBS,
        objective=objective,
    )


def pool(seed):
    """GK·RB·LB에 후보를 두고 지정 대상으로 쓸 수 있게 카드 ID를 돌려준다."""
    random_ = random.Random(seed)
    data = data_set()
    season, added = 200, {GK: [], RB: [], LB: []}
    for original, slot in ((GK, "GK"), (RB, "RB"), (LB, "LB")):
        for _ in range(8):
            season += 1
            person = random_.randint(20, 32)
            clone_card(
                data,
                original,
                person,
                cost=random_.randint(1, 60),
                ovr={slot: random_.randint(95, 112)},
                season=season,
            )
            data["salaries"][-1] = data["salaries"][-1].model_copy(
                update=dict(salary=random_.randint(3, 7))
            )
            added[original].append(season * 1000000 + person)
    return data, added


def random_adjustments(seed, added):
    random_ = random.Random(seed + 1000)
    excluded, pinned, owned = (
        random_.choice(added[GK]),
        random_.choice(added[RB]),
        random_.sample(added[GK] + added[LB], 3),
    )
    exclude = [dict(scope="card", id=excluded)]
    if seed % 2:
        person = random_.choice(added[LB]) % 1000000
        if person != pinned % 1000000:
            exclude.append(dict(scope="person", id=person))
    return Adjustments(
        exclude=exclude,
        pin=[dict(slot="RB", spid=pinned, reinforce_level=5)] if seed % 3 else [],
        owned=[dict(spid=spid, reinforce_level=5) for spid in owned],
    )


def exhaustive(full, adjustments, price_cap, salary_cap):
    """지정 없는 스냅샷의 전체 조합을 지정 규칙으로 직접 거른다."""
    rows = [
        (
            r["slot"],
            r["spid"],
            r["observations"]["player_card"]["person_id"],
            r["observations"]["card_price"]["price"],
            r["observations"]["card_salary"]["salary"],
            r["raw_ovr"],
        )
        for r in full.to_dict()["candidates"]
    ]
    feasible = []
    for picked in itertools.product(*([r for r in rows if r[0] == s] for s in SLOTS)):
        if len({r[1] for r in picked}) != 11 or len({r[2] for r in picked}) != 11:
            continue
        if any(adjustments.excluded(spid=r[1], person_id=r[2]) for r in picked):
            continue
        if any(
            not any(r[0] == p.slot and r[1] == p.spid for r in picked)
            for p in adjustments.pin
        ):
            continue
        paid = sum(0 if adjustments.is_owned(r[1], 5) else r[3] for r in picked)
        if paid > price_cap or sum(r[4] for r in picked) > salary_cap:
            continue
        feasible.append((sum(r[5] for r in picked), paid))
    return feasible


CAPS = [(1000, 100), (140, 100), (1000, 57), (120, 55)]


@pytest.mark.parametrize("seed", range(24))
def test_three_adjustments_together_match_exhaustive_search(seed):
    data, added = pool(seed)
    adjustments = random_adjustments(seed, added)
    price_cap, salary_cap = CAPS[seed % len(CAPS)]
    caps = dict(price_cap=price_cap, salary_cap=salary_cap)
    feasible = exhaustive(build(data, price_cap=10**9), adjustments, **caps)
    ovr = solve(build(data, adjustments, **caps))
    value = solve(build(data, adjustments, OvrValueObjective(), **caps))
    if not feasible:
        assert (ovr.status, value.status) == ("infeasible", "infeasible")
        return
    top = max(o for o, _ in feasible)
    assert ovr.status == value.status == "optimal"
    report = ovr.validation
    assert (report.total_ovr, report.purchase_price) == max(feasible)
    cost = min(p for o, p in feasible if o >= top - 3)
    reached = max(o for o, p in feasible if p == cost)
    assert (value.validation.purchase_price, value.validation.total_ovr) == (
        cost,
        reached,
    )


def test_pinned_card_that_pruning_would_drop_is_still_used():
    data = data_set()
    # 11명의 서로 다른 선수보다 낮고 비싸 평소에는 후보 축소에서 사라진다.
    for index in range(12):
        clone_card(data, GK, 20 + index, cost=5, ovr={"GK": 110}, season=201 + index)
    clone_card(data, GK, 40, cost=50, ovr={"GK": 96}, season=300)
    weak = 300000040
    plain = prepare_snapshot(build(data), when=OBSERVED)
    assert weak not in {c.spid for c in engine._without_dominated(plain).candidates}
    pin = Adjustments(pin=[dict(slot="GK", spid=weak, reinforce_level=5)])
    result = solve(build(data, pin))
    assert result.status == "optimal"
    assert {p.slot: p.spid for p in result.validation.players}["GK"] == weak


def test_owned_card_above_the_budget_is_usable_and_costs_nothing():
    data = data_set()
    clone_card(data, GK, 21, cost=10**20, ovr={"GK": 120}, season=201)
    star = 201000021
    assert solve(build(data)).validation.total_ovr == 1100
    owned = Adjustments(owned=[dict(spid=star, reinforce_level=5)])
    report = solve(build(data, owned)).validation
    assert report.total_ovr == 1120
    assert report.total_price == 100 + 10**20
    assert report.purchase_price == 100
    assert [p.spid for p in report.players if p.owned] == [star]


def test_excluding_a_person_removes_every_season():
    data = data_set()
    clone_card(data, GK, 21, cost=10, ovr={"GK": 120}, season=201)
    clone_card(data, GK, 21, cost=10, ovr={"GK": 118}, season=202)
    by_card = Adjustments(exclude=[dict(scope="card", id=201000021)])
    by_person = Adjustments(exclude=[dict(scope="person", id=21)])
    assert solve(build(data, by_card)).validation.total_ovr == 1118
    assert solve(build(data, by_person)).validation.total_ovr == 1100


def test_without_adjustments_the_snapshot_bytes_are_unchanged():
    data = data_set()
    assert build(data).snapshot_id == snapshot(data).snapshot_id
    assert build(data, Adjustments()).snapshot_id == snapshot(data).snapshot_id
    assert "purchase_price" not in solve(build(data)).validation.model_dump()


def _adjusted():
    data = data_set()
    clone_card(data, GK, 21, cost=10, ovr={"GK": 120}, season=201)
    clone_card(data, RB, 22, cost=900, ovr={"RB": 115}, season=202)
    adjustments = Adjustments(
        exclude=[dict(scope="person", id=21)],
        pin=[dict(slot="RB", spid=202000022, reinforce_level=5)],
        owned=[dict(spid=202000022, reinforce_level=5)],
    )
    return data, build(data, adjustments, price_cap=200)


@pytest.mark.parametrize(
    "change",
    [
        # 제외한 인물을 후보에 되돌린다.
        lambda content, full: content["candidates"].extend(
            r for r in full["candidates"] if r["spid"] == 201000021
        ),
        # 고정 자리에 다른 카드를 되돌린다.
        lambda content, full: content["candidates"].extend(
            r for r in full["candidates"] if r["spid"] == RB and r["slot"] == "RB"
        ),
    ],
)
def test_forged_candidates_that_break_adjustments_are_rejected(change):
    data, snap = _adjusted()
    full = build(data).to_dict()
    forged = forge(snap, lambda content: change(content, full))
    with pytest.raises(SnapshotError, match="adjustment_mismatch"):
        prepare_snapshot(forged, when=OBSERVED)


def test_removing_the_owned_mark_makes_the_expensive_card_invalid():
    _, snap = _adjusted()
    forged = forge(snap, lambda c: c["query"]["adjustments"].pop("owned"))
    with pytest.raises(SnapshotError, match="invalid_candidate_cost"):
        prepare_snapshot(forged, when=OBSERVED)


def test_selection_that_drops_a_pin_is_rejected():
    data = data_set()
    clone_card(data, RB, 22, cost=10, ovr={"RB": 115}, season=202)
    pin = Adjustments(pin=[dict(slot="RB", spid=202000022, reinforce_level=5)])
    snap = build(data, pin)
    picks = [
        SquadPick(spid=123000000 + i, slot=slot, reinforce_level=5)
        for i, slot in enumerate(SLOTS, 1)
    ]
    report = validate_squad(
        snap,
        SquadSelection(snapshot_id=snap.snapshot_id, picks=picks),
        when=OBSERVED,
    )
    assert not report.valid


def codes(data, **changes):
    values = dict(
        formation="4-2-2-2",
        team_color=CLUBS[0],
        allowed_reinforcements=(5,),
        batches=BATCHES,
        t0=OBSERVED,
        cards=data["cards"],
        team_colors=data["team_colors"],
    )
    adjustments = changes.pop("adjustments")
    values.update(changes)
    return [code for code, _ in check_adjustments(Adjustments(**adjustments), **values)]


def pin(slot, spid, level=5):
    return dict(slot=slot, spid=spid, reinforce_level=level)


@pytest.mark.parametrize(
    "adjustments, expected",
    [
        (dict(exclude=[dict(scope="card", id=999)]), "adjust.not_found"),
        (dict(exclude=[dict(scope="person", id=999)]), "adjust.not_found"),
        (dict(owned=[dict(spid=999, reinforce_level=5)]), "adjust.not_found"),
        (dict(pin=[pin("GK", 999)]), "adjust.not_found"),
        (dict(pin=[pin("CDM", GK)]), "adjust.slot_not_in_formation"),
        (dict(pin=[pin("RB", GK)]), "adjust.slot_not_allowed"),
        (dict(pin=[pin("GK", GK, 8)]), "adjust.level_not_allowed"),
        (
            dict(owned=[dict(spid=GK, reinforce_level=8)]),
            "adjust.level_not_allowed",
        ),
        (dict(pin=[pin("GK", GK), pin("GK", RB)]), "adjust.conflict"),
        (dict(pin=[pin("RB", RB), pin("LB", RB)]), "adjust.conflict"),
        (
            dict(pin=[pin("GK", GK)], exclude=[dict(scope="person", id=1)]),
            "adjust.conflict",
        ),
    ],
)
def test_unusable_adjustments_are_asked_back(adjustments, expected):
    assert expected in codes(data_set(), adjustments=adjustments)


def test_usable_adjustments_have_no_issue():
    adjustments = dict(
        exclude=[dict(scope="person", id=4)],
        pin=[pin("GK", GK)],
        owned=[dict(spid=LB, reinforce_level=5)],
    )
    assert codes(data_set(), adjustments=adjustments) == []


@pytest.mark.parametrize(
    "value",
    [
        dict(exclude=[dict(scope="card", id=1)] * 2),
        dict(exclude=[dict(scope="card", id=i) for i in range(51)]),
        dict(pin=[pin("GK", i) for i in range(12)]),
        dict(owned=[dict(spid=i, reinforce_level=5) for i in range(31)]),
    ],
)
def test_duplicates_and_limits_are_format_errors(value):
    with pytest.raises(ValueError):
        Adjustments(**value)
