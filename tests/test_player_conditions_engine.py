"""가상 선수로 약발 조건, 공격 점수 우선의 단계 순서, 독립 검증의 거부를 검증한다."""

import itertools
import random
from unittest.mock import patch

import pytest
from ortools.sat.python import cp_model
from test_candidate_search import BATCHES, CLUBS, changed
from test_gk_priority_objective import mf, stats
from test_schema import OBSERVED, VALID
from test_squad_engine import SLOTS, forge, snapshot, solve
from test_stat_score_objective import add, base, rows, scored

from FRS.core.squad_recommend import solver
from FRS.core.squad_recommend.player_conditions import (
    ATTACK_CONCESSION_UNITS,
    PlayerConditions,
    player_conditions_spec,
)
from FRS.core.squad_recommend.snapshot import SnapshotQuery, build_snapshot
from FRS.core.squad_recommend.stat_score import (
    GK_CONCESSION_UNITS,
    StatScoreObjective,
)

PRUNE = "FRS.core.squad_recommend.snapshot.undominated"
STAGE = "FRS.core.squad_recommend.solver._solve_stage"
ATTACK = ("RS", "LS")
SECOND = ("RM", "LM")
RULE = PlayerConditions(rules=[dict(group="attackers", attribute="weak_foot", min=4)])
FOCUS = PlayerConditions(focus=dict(group="attackers"))


def card_id(slot):
    return 123_000_000 + SLOTS.index(slot) + 1


def footed(data, left=5, right=5):
    data["cards"] = [
        changed(row, left_foot=left, right_foot=right) for row in data["cards"]
    ]
    return data


def set_feet(data, spid, left, right):
    data["cards"] = [
        changed(row, left_foot=left, right_foot=right) if row.spid == spid else row
        for row in data["cards"]
    ]


def extra(data, position, person, values, *, salary=5, price=10, feet=(1, 5), **kw):
    return add(
        data,
        position,
        person,
        stats=values,
        salary=salary,
        price=price,
        left_foot=feet[0],
        right_foot=feet[1],
        **kw,
    )


def reasons(snap):
    return {
        (row["spid"], row["slot"], row["reason"])
        for row in snap.to_dict()["exclusions"]
        if row["resource"] == "player_rule"
    }


def picked(result):
    return {player.slot: player.spid for player in result.validation.players}


def test_conditions_are_absent_unless_requested():
    content = scored(base()).to_dict()
    assert "player" not in content["query"]
    assert "player_conditions" not in content["metadata"]
    content = scored(base(), player=FOCUS).to_dict()
    assert content["query"]["player"] == {"focus": {"group": "attackers"}}
    assert content["metadata"]["player_conditions"] == player_conditions_spec()
    with pytest.raises(ValueError):
        PlayerConditions()


@pytest.mark.parametrize(
    "feet,reason",
    [
        ((5, 3), "weak_foot_below_min"),
        ((4, 5), None),
        ((5, 5), None),
        ((None, 5), "weak_foot_unknown"),
        ((6, 5), "weak_foot_unknown"),
    ],
)
@pytest.mark.parametrize("build", [snapshot, scored])
def test_weak_foot_boundary_applies_only_to_target_slots(build, feet, reason):
    data = footed(base())
    spid = card_id("RS")
    set_feet(data, spid, *feet)
    snap = build(data, player=RULE)
    kept = {(c["spid"], c["slot"]) for c in snap.to_dict()["candidates"]}
    assert ((spid, "RS") in kept) is (reason is None)
    found = {r for r in reasons(snap) if r[0] == spid and r[1] == "RS"}
    assert found == (set() if reason is None else {(spid, "RS", reason)})
    assert all(r[1] in ATTACK for r in reasons(snap))


def test_second_line_is_added_only_when_requested():
    data = footed(base(), 1, 5)
    both = PlayerConditions(
        rules=[dict(group="attackers_and_second_line", attribute="weak_foot", min=4)]
    )
    assert {r[1] for r in reasons(scored(data, player=RULE))} == set(ATTACK)
    assert {r[1] for r in reasons(scored(data, player=both))} == set(ATTACK + SECOND)


@pytest.mark.parametrize("build", [snapshot, mf, scored])
def test_no_qualified_attacker_is_infeasible(build):
    result = solve(build(footed(base(), 1, 5), player=RULE))
    assert result.status == "infeasible"
    assert set(result.reasons) == {f"empty_slot:{slot}" for slot in ATTACK}


def test_filter_runs_before_pruning():
    data = footed(base())
    person = SLOTS.index("RS") + 1
    # 점수가 높지만 조건 밖인 같은 인물 카드가 조건에 맞는 카드를 밀어내면 안 된다.
    weak = extra(data, "ST", person, stats(120), feet=(1, 5), season=124)
    assert card_id("RS") not in {c["spid"] for c in rows(scored(data), "RS")}
    snap = scored(data, player=RULE)
    attackers = {c["spid"] for c in rows(snap, "RS")}
    assert card_id("RS") in attackers and weak not in attackers
    assert solve(snap).status == "optimal"


def test_focus_needs_the_stat_score_objective():
    with pytest.raises(ValueError):
        snapshot(footed(base()), player=FOCUS)

    def claim(content):
        content["query"]["player"] = {"focus": {"group": "attackers"}}
        content["metadata"]["player_conditions"] = player_conditions_spec()

    result = solve(forge(snapshot(footed(base())), claim))
    assert result.reasons == ("player_focus_without_stat_score",)


def test_validator_rechecks_feet_and_conditions():
    data = footed(base(), 1, 5)

    def claim(content):
        content["query"]["player"] = RULE.model_dump(mode="json")
        content["metadata"]["player_conditions"] = player_conditions_spec()

    assert solve(forge(scored(data), claim)).reasons == ("player_rule_mismatch",)

    def drop(content):
        del content["metadata"]["player_conditions"]

    bad = forge(scored(footed(base()), player=RULE), drop)
    assert solve(bad).reasons == ("snapshot_metadata_mismatch",)


def concession_case(defender_value):
    """급여 때문에 공격수 +2점은 수비수 한 명을 낮춰야만 얻는 가상 구성."""
    data = base()
    striker = extra(data, "ST", 40, stats(102), salary=6)
    extra(data, "CB", 41, stats(defender_value), salary=4)
    return data, striker


@pytest.mark.parametrize("value,taken", [(93, True), (92, False)])
def test_focus_trades_field_score_within_five_points(value, taken):
    data, striker = concession_case(value)
    plain = solve(scored(data, salary_cap=55))
    assert striker not in picked(plain).values()
    result = solve(scored(data, salary_cap=55, player=FOCUS))
    assert result.status == "optimal"
    assert (striker in picked(result).values()) is taken


def test_focus_uses_a_separate_engine_specification():
    plain = solve(scored(base()))
    focused = solve(scored(base(), player=FOCUS))
    assert plain.engine_version == solver.stat_score_engine_spec()["engine_version"]
    version = solver.stat_score_focus_engine_spec()["engine_version"]
    assert focused.engine_version == version != plain.engine_version
    expired = solver.solve_squad(scored(base(), player=FOCUS), clock=lambda: VALID)
    assert (expired.status, expired.engine_version) == ("data_expired", version)


@pytest.mark.parametrize("unfinished", [1, 2, 3])
def test_unproven_focus_stage_stops_without_claiming_optimal(unfinished):
    real, calls = solver._solve_stage, []

    def limited(*args):
        raw, values = real(*args)
        calls.append(raw)
        return (cp_model.FEASIBLE if len(calls) == unfinished else raw), values

    with patch(STAGE, limited):
        result = solve(scored(base(), player=FOCUS))
    assert result.status == "feasible" and len(calls) == unfinished
    assert result.price_optimization_status == "not_run"


def test_exhausted_time_budget_is_not_optimal():
    config = solver.SolverConfig(max_time_seconds=1e-9)
    result = solve(scored(base(), player=FOCUS), config=config)
    assert result.status == "unknown" and result.validation is None


def random_case(seed):
    """기본 11명에 신규 후보 5명을 정해진 자리에만 더한 가상 문제."""
    rng = random.Random(seed)
    data = base()
    data["cards"] = [
        changed(row, stats=stats(rng.choice((96, 100, 104))), left_foot=5)
        for row in data["cards"]
    ]
    allowed = {(card_id(slot), slot) for slot in SLOTS}
    for index in range(5):
        slot = rng.choice(("RS", "LS", "RM", "RCB", "GK", "LDM"))
        position = {"RS": "ST", "LS": "ST", "RM": "RM", "RCB": "CB", "LDM": "CDM"}
        spid = extra(
            data,
            position.get(slot, slot),
            40 + index,
            stats(rng.choice((94, 99, 102, 106, 112))),
            salary=rng.randint(3, 8),
            price=rng.randint(5, 25),
            feet=(5, rng.choice((3, 4, 5))),
        )
        allowed.add((spid, slot))
    caps = dict(salary_cap=rng.randint(52, 62), price_cap=rng.randint(105, 150))
    return data, allowed, caps


def restricted(data, allowed, caps, **changes):
    def keep(content):
        content["candidates"] = [
            c for c in content["candidates"] if (c["spid"], c["slot"]) in allowed
        ]
        content["metadata"]["used_observation_count"] = len(
            {
                (name, str(row))
                for c in content["candidates"]
                for name, row in c["observations"].items()
                if row is not None
            }
        )

    return forge(scored(data, **caps, **changes), keep)


def brute_focus(snap):
    """계약의 단계 순서를 모든 11인 조합에서 그대로 계산한다."""
    query = snap.to_dict()["query"]
    feasible = []
    for squad in itertools.product(*(rows(snap, slot) for slot in SLOTS)):
        if len({r["spid"] for r in squad}) != 11:
            continue
        price = sum(r["observations"]["card_price"]["price"] for r in squad)
        salary = sum(r["observations"]["card_salary"]["salary"] for r in squad)
        if price > query["price_cap"] or salary > query["salary_cap"]:
            continue
        units = {slot: r["score_units"] for slot, r in zip(SLOTS, squad, strict=True)}
        keeper = units.pop("GK")
        attack = sum(units[slot] for slot in ATTACK)
        feasible.append((sum(units.values()), attack, keeper, price))
    if not feasible:
        return None
    best = max(row[0] for row in feasible)
    attack, field = max(
        (a, f) for f, a, _, _ in feasible if f >= best - ATTACK_CONCESSION_UNITS
    )
    keeper, field = max(
        (g, f)
        for f, a, g, _ in feasible
        if f >= field - GK_CONCESSION_UNITS and a >= attack
    )
    price, attack_sum = max(
        (p, a) for f, a, g, p in feasible if (f, g) == (field, keeper) and a >= attack
    )
    assert field >= best - ATTACK_CONCESSION_UNITS - GK_CONCESSION_UNITS
    return field + keeper, keeper, price


def outcome(snap):
    result = solve(snap)
    if result.validation is None:
        assert result.status == "infeasible"
        return None
    assert (result.status, result.price_optimization_status) == ("optimal", "optimal")
    keeper = picked(result)["GK"]
    score = next(c["score_units"] for c in rows(snap, "GK") if c["spid"] == keeper)
    report = result.validation
    return report.total_score_units, score, report.total_price


@pytest.mark.parametrize("seed", range(30))
@pytest.mark.parametrize("rules", [False, True])
def test_focus_matches_brute_force_with_and_without_pruning(seed, rules):
    data, allowed, caps = random_case(seed)
    player = PlayerConditions(focus=FOCUS.focus, rules=RULE.rules if rules else ())
    pruned = restricted(data, allowed, caps, player=player)
    with patch(PRUNE, lambda values: set(range(len(values)))):
        full = restricted(data, allowed, caps, player=player)
    expected = brute_focus(full)
    assert outcome(full) == expected
    assert outcome(pruned) == expected


@pytest.mark.parametrize("seed", range(10))
def test_focus_pruning_keeps_the_result_on_unrestricted_candidates(seed):
    data, _, caps = random_case(seed)
    pruned = scored(data, player=FOCUS, **caps)
    with patch(PRUNE, lambda values: set(range(len(values)))):
        full = scored(data, player=FOCUS, **caps)
    assert outcome(pruned) == outcome(full)


def test_direct_builder_accepts_conditions():
    query = SnapshotQuery(
        formation="4-2-2-2",
        team_color=CLUBS[0],
        salary_cap=100,
        price_cap=1000,
        allowed_reinforcements=(5,),
        batches=BATCHES,
        t0=OBSERVED,
        player=RULE,
    )
    snap = build_snapshot(
        query,
        **footed(base()),
        supported_clubs=CLUBS,
        objective=StatScoreObjective(),
    )
    assert solve(snap).status == "optimal"
