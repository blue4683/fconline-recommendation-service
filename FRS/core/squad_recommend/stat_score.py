"""명시 선택 시에만 쓰는 포지션별 핵심 능력치 점수 목적의 계약(실험 정책).

점수 = 자리별 가중 능력치 합 + 약발 보정 + 포지션 적합 보정이며 100배 정수로 고정한다.
"""

from types import MappingProxyType
from typing import Literal

from FRS.core.squad_recommend.multi_factor_policy import Frozen, content_hash
from FRS.core.squad_recommend.performance import PerformanceQuery
from FRS.schema.models import PlayerCard, Position, ReinforceStats

STAT_SCORE = "stat_score"
GK_SLOT = Position.GK
# 등록 계열이 아닌 필드 자리 배치의 감점. 100배 정수 점수 단위다(-5점).
OFF_POSITION_UNITS = -500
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
        version=1,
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
        eligibility="existing_ovr_contract_then_stat_score_exclusion",
        price="maximum_total_price_at_proven_score_optimum",
    )
    return {**spec, "objective_version": content_hash(spec)}


def off_position_allowed(card: PlayerCard, slot, placement_exclusion):
    """등록 계열 밖 배치는 필드 자리의 필드 선수만 허용한다."""
    return (
        placement_exclusion == "unregistered_family"
        and slot != GK_SLOT
        and GK_SLOT not in card.positions
    )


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

    def score(
        self,
        query: PerformanceQuery,
        *,
        card: PlayerCard,
        reinforcement: ReinforceStats | None,
        off_position: bool,
    ):
        """OVR 계약으로 카드·강화 연결을 확인한 후보에만 호출한다."""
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
        return StatScore(
            score_units=units,
            input_version=content_hash(
                dict(
                    objective_version=stat_score_spec()["objective_version"],
                    query=query.model_dump(mode="json"),
                    card=card.model_dump(mode="json"),
                    reinforcement=None
                    if reinforcement is None
                    else reinforcement.model_dump(mode="json"),
                )
            ),
        )
