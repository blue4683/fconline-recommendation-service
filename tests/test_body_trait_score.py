"""`live`의 신체·특성 점수와, 뽑힌 카드의 상세만 받아 다시 푸는 계약.

선수, 능력치, 신체는 모두 가상 값이다.
"""

import pytest
from test_candidate_search import BATCHES, CLUBS, changed
from test_gk_priority_objective import stats
from test_schema import OBSERVED
from test_squad_engine import forge, solve
from test_stat_score_objective import add, base, rows

from FRS.core.squad_recommend.performance import PerformanceQuery
from FRS.core.squad_recommend.snapshot import SnapshotQuery, build_snapshot
from FRS.core.squad_recommend.stat_score import (
    DetailNeeded,
    StatScoreObjective,
    assumed_trait,
    body_trait_policy,
    body_units,
    stat_score_limits,
    stat_score_spec,
    trait_units,
)
from FRS.core.squad_recommend.validator import SnapshotError, prepare_snapshot

POLICY = body_trait_policy()


def card(**values):
    row = base()["cards"][0]
    body = dict(height=180, weight=75, physical="보통", skills=())
    return changed(row, **{**body, **values})


@pytest.mark.parametrize(
    ("profile", "body", "units"),
    [
        # 큰 쪽과 작은 쪽의 끝값은 모두 상한이다.
        ("st", (191, 89, "건장"), 300),
        ("st", (176, 72, "마름"), 300),
        # 신장 1/3, 몸무게 8/17, 보통: 작은 쪽 0.575490 × 300
        ("st", (181, 80, "보통"), 173),
        ("wide", (170, 67, "마름"), 300),
        ("wide", (184, 78, "건장"), 0),
        # 범위 밖은 끝값으로 둔다.
        ("center_back", (200, 120, "건장"), 300),
        ("center_back", (160, 50, "마름"), 0),
        ("central", (189, 84, "건장(고유)"), 170),
        # GK는 신장만 본다. 6/13 × 300
        ("gk", (192, None, None), 138),
    ],
)
def test_body_points_by_profile(profile, body, units):
    height, weight, physical = body
    assert (
        body_units(
            card(height=height, weight=weight, physical=physical), profile, POLICY
        )
        == units
    )


@pytest.mark.parametrize(
    "values",
    [dict(height=None), dict(weight=None), dict(physical=None), dict(physical="거구")],
)
def test_unknown_body_value_has_no_points(values):
    assert body_units(card(**values), "st", POLICY) is None


@pytest.mark.parametrize(
    ("profile", "skills", "level", "expected"),
    [
        ("st", (), 7, (0, None)),
        ("st", ("가상특성",), 8, (300, "스피드스터")),
        # 두 개까지만 세고 두 번째는 절반이다.
        ("st", ("트릭스터", "라인 브레이커", "스피드스터"), 7, (450, None)),
        ("st", ("스피드스터",), 8, (450, "아크로바틱 피니셔")),
        ("center_back", ("프레데터",), 8, (350, "파이터")),
        ("center_back", ("파이터", "체이서"), 8, (450, None)),
        ("gk", (), 8, (300, "GK 데드아이")),
        # GK는 전용 특성이 있으면 더 고르지 않는다.
        ("gk", ("GK 빠른 반응",), 8, (300, None)),
    ],
)
def test_trait_points_and_the_assumed_level_eight_choice(
    profile, skills, level, expected
):
    assert trait_units(card(skills=skills), profile, level, POLICY) == expected


def test_limits_come_from_the_policy():
    # 200점 + 약발 3점 + 신체 3점 + 특성 4.5점
    assert stat_score_limits() == (21050, 231550)


def test_the_default_spec_is_unchanged_and_body_spec_pins_the_policy():
    plain, body = stat_score_spec(), stat_score_spec(body_trait=True)
    assert plain["version"] == 3 and "body_trait" not in plain
    assert body["version"] == 4
    assert body["body_trait"]["policy"] == POLICY
    assert plain["objective_version"] != body["objective_version"]
    assert assumed_trait(card(skills=()), "RS", 8) == "스피드스터"
    assert assumed_trait(card(skills=None), "RS", 8) is None


HEIGHTS = (170, 178, 186, 194)
PHYSICALS = ("마름", "보통", "건장")
SKILLS = ((), ("스피드스터",), ("파이터", "2개의 심장"), ("GK 데드아이",))


def details(spid):
    """카드 번호에서 정하는 가상 상세."""
    return dict(
        height=HEIGHTS[spid % 4],
        weight=65 + spid % 25,
        physical=PHYSICALS[spid % 3],
        skills=SKILLS[spid * 7 % 4],
    )


def material():
    data = base()
    person = 40
    for position in ("ST", "CB", "GK", "CB", "ST", "GK"):
        person += 1
        add(
            data,
            position,
            person,
            stats=stats(99 + person % 3),
            price=10 + person % 5,
            left_foot=1,
            right_foot=5,
        )
    return data


def snapshot_of(data, revealed, **objective):
    """`revealed`에 없는 카드는 상세를 받지 않은 상태다."""
    cards = [
        changed(row, **details(row.spid)) if row.spid in revealed else row
        for row in data["cards"]
    ]
    return build_snapshot(
        SnapshotQuery(
            formation="4-2-2-2",
            team_color=CLUBS[0],
            salary_cap=100,
            price_cap=1000,
            allowed_reinforcements=(5,),
            batches=BATCHES,
            t0=OBSERVED,
        ),
        **{**data, "cards": cards},
        supported_clubs=CLUBS,
        objective=StatScoreObjective(body_trait=True, **objective),
    )


def scores(snap, result):
    report = result.validation
    keeper = next(p.spid for p in report.players if p.slot == "GK")
    keeper = next(c["score_units"] for c in rows(snap, "GK") if c["spid"] == keeper)
    return report.total_score_units - keeper, keeper


def test_fetching_only_the_picked_cards_gives_the_same_scores():
    data = material()
    everyone = {row.spid for row in data["cards"]}
    full = snapshot_of(data, everyone)
    expected = solve(full)
    assert expected.status == "optimal"

    revealed, rounds = set(), 0
    while True:
        snap = snapshot_of(data, revealed)
        try:
            result = solve(snap)
        except DetailNeeded as need:
            assert need.spids and not revealed & set(need.spids)
            revealed |= set(need.spids)
            rounds += 1
            continue
        break

    assert rounds >= 1
    assert result.status == "optimal"
    assert scores(snap, result) == scores(full, expected)
    assert {p.spid for p in result.validation.players} <= revealed
    assert result.validation.total_price == expected.validation.total_price


def test_a_card_without_detail_gets_the_upper_bound():
    data = material()
    waiting = snapshot_of(data, set())
    known = snapshot_of(data, {row.spid for row in data["cards"]})
    bound = {(c["slot"], c["spid"]): c["score_units"] for c in rows(waiting, "RS")}
    for row in rows(known, "RS"):
        # 지배 후보 축소 뒤에 남은 같은 카드끼리만 비교한다.
        key = row["slot"], row["spid"]
        if key in bound:
            assert bound[key] >= row["score_units"]
    prepare_snapshot(waiting, when=OBSERVED)


def test_without_any_more_fetching_nothing_is_claimed_as_infeasible():
    data = material()
    snap = snapshot_of(data, set(), fetch_detail=False)

    assert not snap.to_dict()["candidates"]
    assert {row["reason"] for row in snap.to_dict()["exclusions"]} >= {"missing_detail"}
    assert solve(snap).status == "unknown"


def test_a_result_that_skipped_cards_is_not_called_optimal():
    data = material()
    everyone = {row.spid for row in data["cards"]}
    extra = max(everyone)
    snap = snapshot_of(data, everyone - {extra}, skipped_detail=frozenset({extra}))

    result = solve(snap)

    assert result.status == "feasible"
    assert extra not in {p.spid for p in result.validation.players}


def test_a_forged_policy_is_rejected():
    data = material()
    snap = snapshot_of(data, {row.spid for row in data["cards"]})

    def change(content):
        content["metadata"]["objective"]["body_trait"]["policy"]["version"] = 2

    with pytest.raises(SnapshotError, match="objective_mismatch"):
        prepare_snapshot(forge(snap, change), when=OBSERVED)


def test_units_of_a_known_card_add_body_and_trait_once():
    objective = StatScoreObjective(body_trait=True)
    known = card(
        stats=stats(100),
        left_foot=1,
        right_foot=5,
        height=191,
        weight=89,
        physical="건장",
        skills=("스피드스터",),
    )
    query = PerformanceQuery(
        spid=known.spid, slot="RS", reinforce_level=5, when=OBSERVED
    )
    scored = objective.units(query, card=known, reinforcement=None, off_position=False)
    assert scored.score_units == 10000 + 300 + 300


def test_the_request_lists_other_cards_that_could_take_the_same_slots():
    with pytest.raises(DetailNeeded) as need:
        solve(snapshot_of(material(), set()))

    assert need.value.alternatives
    assert not set(need.value.alternatives) & set(need.value.spids)
    assert len(need.value.alternatives) == len(set(need.value.alternatives))
