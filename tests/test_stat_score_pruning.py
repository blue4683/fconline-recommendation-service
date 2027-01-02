"""가상 선수로 능력치 점수 목적의 후보 축소가 최적 결과를 바꾸지 않는지 검증한다."""

import random
from unittest.mock import patch

import pytest
from test_gk_priority_objective import mf
from test_gk_priority_objective import stats as flat_stats
from test_squad_engine import SLOTS, forge, snapshot, solve
from test_stat_score_objective import add, base, rows, scored

from FRS.core.squad_recommend.multi_factor_policy import content_hash
from FRS.core.squad_recommend.stat_score import (
    Contender,
    stat_score_spec,
    undominated,
)

PRUNE = "FRS.core.squad_recommend.snapshot.undominated"
FAMILIES = ("GK", "CB", "RB", "LB", "CDM", "RM", "LM", "ST")


def unpruned(data, **changes):
    with patch(PRUNE, lambda rows: set(range(len(rows)))):
        return scored(data, **changes)


def contender(person, score=100, price=10, salary=5, slot="RS"):
    return Contender(slot, score, price, salary, person)


def dominators(count, **changes):
    return [contender(person, 101, **changes) for person in range(1, count + 1)]


@pytest.mark.parametrize("count,kept", [(10, True), (11, False)])
def test_eleven_distinct_dominating_people_remove_a_candidate(count, kept):
    rows_ = [*dominators(count), contender(99)]
    assert (count in undominated(rows_)) is kept
    assert set(range(count)) <= undominated(rows_)


def test_one_dominator_of_the_same_person_removes_a_candidate():
    assert undominated([contender(1, 101), contender(1)]) == {0}
    # 같은 인물 여러 장은 다른 인물 수를 늘리지 않는다.
    repeated = [contender(1, 101 + i) for i in range(11)]
    assert len(repeated) in undominated([*repeated, contender(99)])


@pytest.mark.parametrize(
    "other",
    [
        contender(1, 100),  # 같은 점수
        contender(1, 101, price=11),
        contender(1, 101, salary=6),
        contender(1, 101, slot="LS"),
    ],
)
def test_candidate_survives_without_strict_dominance(other):
    assert undominated([other, contender(1)]) == {0, 1}


def test_result_does_not_depend_on_input_order_and_dominance_is_transitive():
    rng = random.Random(3)
    values = [
        contender(
            rng.randint(1, 20),
            rng.randint(1, 30),
            rng.randint(1, 4),
            rng.randint(1, 3),
        )
        for _ in range(300)
    ]

    def removable(row):
        over = [
            d
            for d in values
            if d.score_units > row.score_units
            and d.price <= row.price
            and d.salary <= row.salary
        ]
        people = {d.person_id for d in over}
        return row.person_id in people or len(people) >= 11

    expected = sorted(v for v in values if not removable(v))
    for _ in range(3):
        rng.shuffle(values)
        assert sorted(values[i] for i in undominated(values)) == expected
    assert len(expected) < len(values)


def random_case(seed):
    rng = random.Random(seed)
    data = base()
    for index in range(40):
        add(
            data,
            rng.choice(FAMILIES),
            rng.randint(1, 30),
            season=200 + index,
            stats=flat_stats(rng.choice((90, 100, 101, 110))),
            price=rng.randint(5, 14),
            salary=rng.randint(3, 6),
            left_foot=rng.choice((3, 4, 5)),
            right_foot=5,
        )
    caps = dict(salary_cap=rng.randint(30, 60), price_cap=rng.randint(60, 140))
    return data, caps


def outcome(snap):
    result = solve(snap)
    report = result.validation
    keeper = None
    if report:
        spid = next(p.spid for p in report.players if p.slot == "GK")
        keeper = next(c["score_units"] for c in rows(snap, "GK") if c["spid"] == spid)
    return (
        result.status,
        result.price_optimization_status,
        keeper,
        report and report.total_score_units,
        report and report.total_price,
    )


@pytest.mark.parametrize(
    "seed",
    [
        *range(4),
        *(pytest.param(seed, marks=pytest.mark.full) for seed in range(4, 20)),
    ],
)
def test_pruned_and_full_candidates_reach_the_same_result(seed):
    data, caps = random_case(seed)
    full, pruned = unpruned(data, **caps), scored(data, **caps)
    assert outcome(pruned) == outcome(full)
    removed = sum(row["removed"] for row in pruned.to_dict()["pruning"])
    assert removed == len(full.to_dict()["candidates"]) - len(
        pruned.to_dict()["candidates"]
    )


@pytest.mark.full
def test_random_cases_cover_removal_optimal_and_infeasible():
    statuses, removed = set(), 0
    for seed in range(20):
        data, caps = random_case(seed)
        snap = scored(data, **caps)
        removed += sum(row["removed"] for row in snap.to_dict()["pruning"])
        statuses.add(solve(snap).status)
    assert removed and {"optimal", "infeasible"} <= statuses


def test_weak_candidate_stays_when_better_players_are_needed_elsewhere():
    data = base()
    # 기본 RS 선수를 빼면 더 높은 점수의 필드 9명은 모두 다른 9자리에 필요하다.
    index = SLOTS.index("RS")
    for resource in ("cards", "salaries", "prices", "team_colors"):
        del data[resource][index]
    weak = add(data, "ST", 40, stats=flat_stats(50), left_foot=1, right_foot=5)
    result = solve(scored(data))
    assert result.status == "optimal"
    assert weak in {player.spid for player in result.validation.players}


def test_better_card_of_the_same_person_replaces_the_weaker_one():
    data = base()
    person = SLOTS.index("RS") + 1
    better = add(
        data,
        "ST",
        person,
        season=124,
        stats=flat_stats(120),
        left_foot=1,
        right_foot=5,
    )
    snap = scored(data)
    assert {c["spid"] for c in rows(snap, "RS")} >= {better}
    assert 123_000_000 + person not in {c["spid"] for c in rows(snap, "RS")}
    assert {row["slot"]: row["removed"] for row in snap.to_dict()["pruning"]}["RS"] == 1


def test_snapshot_bytes_do_not_depend_on_material_order():
    data, caps = random_case(1)
    reversed_data = {name: list(reversed(values)) for name, values in data.items()}
    assert scored(data, **caps).snapshot_id == scored(reversed_data, **caps).snapshot_id


@pytest.mark.parametrize("build", [snapshot, mf])
def test_other_objectives_are_never_pruned(build):
    with patch(PRUNE, side_effect=AssertionError("pruned")):
        assert "pruning" not in build(base()).to_dict()


def test_old_specification_without_pruning_is_rejected():
    def old(content):
        spec = stat_score_spec()
        del spec["objective_version"], spec["candidate_pruning"]
        spec["version"] = 1
        content["metadata"]["objective"] = {
            **spec,
            "objective_version": content_hash(spec),
        }

    result = solve(forge(scored(base()), old))
    assert result.status == "internal_error"
    assert result.reasons == ("objective_mismatch",)
