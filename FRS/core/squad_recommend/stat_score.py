"""명시 선택 시에만 쓰는 포지션별 핵심 능력치 점수 목적의 계약(실험 정책).

점수 = 자리별 가중 능력치 합 + 약발 보정 + 포지션 적합 보정이며 100배 정수로 고정한다.
"""

from functools import cache
from types import MappingProxyType
from typing import Literal, NamedTuple

from FRS.core.squad_recommend.multi_factor_policy import Frozen, content_hash
from FRS.core.squad_recommend.performance import PerformanceQuery
from FRS.schema.models import PlayerCard, Position, ReinforceStats

STAT_SCORE = "stat_score"
GK_SLOT = Position.GK
# 등록 계열이 아닌 필드 자리 배치의 감점. 100배 정수 점수 단위다(-5점).
OFF_POSITION_UNITS = -500
# GK를 고를 때 필드 10명 점수 합을 최댓값에서 양보하는 폭이다(10점).
GK_CONCESSION_UNITS = 1000
# 한 후보를 빼려면 그 후보를 지배하는 서로 다른 인물이 이만큼 있어야 한다.
# 다른 10자리가 모두 써도 1명이 남는 수다.
DOMINATING_PEOPLE = 11
# 양발 중 낮은 값(약발) 기준 가산점. 표에 없으면 0이다.
WEAK_FOOT_UNITS = MappingProxyType({5: 300, 4: 100})

# 천분율 가중치. 각 행의 합은 1000이다. '속력·가속력' 같은 묶음은 반씩 나눴다.
_ST = dict(
    speed=175,
    accelartion=175,
    goal_determination=300,
    composure=200,
    struggle=150,
)
_WIDE = dict(
    speed=200,
    accelartion=200,
    dribble=150,
    agility=150,
    cross=150,
    stamina=150,
)
_CAM = dict(
    short_pass=300,
    dribble=150,
    agility=150,
    speed=125,
    accelartion=125,
    goal_determination=150,
)
_CENTRAL = dict(stamina=300, intercept=150, tackle=150, short_pass=250, struggle=150)
_FULLBACK = {
    "speed": 175,
    "accelartion": 175,
    "man-to-man_defense": 150,
    "tackle": 150,
    "cross": 200,
    "stamina": 150,
}
_CENTER_BACK = {
    "speed": 175,
    "accelartion": 175,
    "man-to-man_defense": 150,
    "tackle": 150,
    "struggle": 250,
    "jump": 50,
    "header": 50,
}
_GK = dict(gk_reaction_speed=450, gk_diving=300, gk_positioning=250)

_PROFILES = MappingProxyType(
    dict(
        st=_ST,
        wide=_WIDE,
        cam=_CAM,
        central=_CENTRAL,
        fullback=_FULLBACK,
        center_back=_CENTER_BACK,
        gk=_GK,
    )
)
_SLOT_PROFILES = MappingProxyType(
    {
        **dict.fromkeys(("ST", "RS", "LS"), "st"),
        **dict.fromkeys(("LW", "RW", "LM", "RM"), "wide"),
        **dict.fromkeys(("CAM", "RAM", "LAM"), "cam"),
        **dict.fromkeys(("CDM", "RDM", "LDM", "RCM", "LCM"), "central"),
        **dict.fromkeys(("LB", "RB"), "fullback"),
        **dict.fromkeys(("RCB", "LCB"), "center_back"),
        "GK": "gk",
    }
)


def stat_score_spec():
    """호출마다 새 사양을 반환한다. 내용이 바뀌면 objective_version이 달라진다."""
    spec = dict(
        version=3,
        objective=STAT_SCORE,
        status="experimental",
        weight_unit="per_mille",
        score_unit="one_hundredth_point",
        profiles={name: dict(weights) for name, weights in _PROFILES.items()},
        slots=dict(_SLOT_PROFILES),
        reinforcement="base5 stats + linked target delta once",
        rounding="stat sum half up to 0.01 point",
        weak_foot="min(left,right)",
        weak_foot_units={str(k): v for k, v in WEAK_FOOT_UNITS.items()},
        off_position_units=OFF_POSITION_UNITS,
        off_position="field_slots_only_goalkeepers_excluded",
        sub_position="not_used_no_observation",
        team_color_bonus="not_modelled",
        missing="exclude_pair_no_fallback",
        selection="outfield_score_sum_then_goalkeeper_within_concession",
        gk_concession_units=GK_CONCESSION_UNITS,
        eligibility="existing_ovr_contract_then_stat_score_exclusion",
        price="maximum_total_price_at_proven_outfield_and_goalkeeper",
        candidate_pruning=dict(
            scope="same_slot",
            dominates="strictly_higher_score_and_no_greater_price_and_salary",
            remove_when="dominated_by_same_person_or_distinct_people",
            distinct_people=DOMINATING_PEOPLE,
        ),
    )
    return {**spec, "objective_version": content_hash(spec)}


@cache
def _objective_version():
    return stat_score_spec()["objective_version"]


def off_position_allowed(card: PlayerCard, slot, placement_exclusion):
    """등록 계열 밖 배치는 필드 자리의 필드 선수만 허용한다."""
    return (
        placement_exclusion == "unregistered_family"
        and slot != GK_SLOT
        and GK_SLOT not in card.positions
    )


class Contender(NamedTuple):
    slot: str
    score_units: int
    price: int
    salary: int
    person_id: int
    # 0이 아니면 이 값이 같거나 높은 후보만 지배한다(강화 팀컬러 탐색).
    level: int = 0


def _removable(row, kept):
    """kept는 점수 내림차순이다. row를 최적해에서 배제할 만큼 지배되는지 본다."""
    people = set()
    for other in kept:
        if other.score_units <= row.score_units:
            return False
        if (
            other.price <= row.price
            and other.salary <= row.salary
            and other.level >= row.level
        ):
            if other.person_id == row.person_id:
                return True
            people.add(other.person_id)
            if len(people) >= DOMINATING_PEOPLE:
                return True
    return False


def undominated(contenders):
    """최적해에 들어갈 수 있는 후보의 위치를 반환한다.

    11명·인물당 1명·가격과 급여 합 상한만 있다는 전제에서만 옳다.
    지배는 추이적이므로 남긴 후보만 세어도 결과가 같고, 입력 순서에 무관하다.
    """
    slots = {}
    for index, row in enumerate(contenders):
        slots.setdefault(row.slot, []).append((index, row))
    result = set()
    for rows in slots.values():
        kept = []
        for index, row in sorted(rows, key=lambda item: -item[1].score_units):
            if not _removable(row, kept):
                kept.append(row)
                result.add(index)
    return result


class StatScore(Frozen):
    score_units: int | None = None
    input_version: str | None = None
    exclusion: (
        Literal["missing_feature", "missing_stat_delta", "invalid_foot"] | None
    ) = None


class StatScoreObjective(Frozen):
    """호출자가 이 객체를 넘길 때만 적용한다. 기본 목적은 OVR 그대로다."""

    @property
    def name(self):
        return STAT_SCORE

    def units(
        self,
        query: PerformanceQuery,
        *,
        card: PlayerCard,
        reinforcement: ReinforceStats | None,
        off_position: bool,
    ):
        """입력 해시 없이 점수만 계산한다. 후보 축소 전에 쓴다.

        OVR 계약으로 카드·강화 연결을 확인한 후보에만 호출한다.
        """
        total = 0
        for name, weight in _PROFILES[_SLOT_PROFILES[query.slot]].items():
            if name not in card.stats:
                return StatScore(exclusion="missing_feature")
            raw = card.stats[name]
            if reinforcement is not None:
                if name not in reinforcement.stats_delta:
                    return StatScore(exclusion="missing_stat_delta")
                raw += reinforcement.stats_delta[name]
            total += raw * weight
        feet = card.left_foot, card.right_foot
        if None in feet:
            return StatScore(exclusion="missing_feature")
        if not all(1 <= foot <= 5 for foot in feet):
            return StatScore(exclusion="invalid_foot")
        # 천분율 합을 1/100점 단위로 한 번만 반올림한다.
        units = (total + 5) // 10 + WEAK_FOOT_UNITS.get(min(feet), 0)
        if off_position:
            units += OFF_POSITION_UNITS
        return StatScore(score_units=units)

    def score(
        self,
        query: PerformanceQuery,
        *,
        card: PlayerCard,
        reinforcement: ReinforceStats | None,
        off_position: bool,
    ):
        """점수와 입력 해시를 함께 반환한다."""
        scored = self.units(
            query,
            card=card,
            reinforcement=reinforcement,
            off_position=off_position,
        )
        if scored.exclusion is not None:
            return scored
        return StatScore(
            score_units=scored.score_units,
            input_version=content_hash(
                dict(
                    objective_version=_objective_version(),
                    query=query.model_dump(mode="json"),
                    card=card.model_dump(mode="json"),
                    reinforcement=None
                    if reinforcement is None
                    else reinforcement.model_dump(mode="json"),
                )
            ),
        )
