"""선수 조건(공격수 약발·공격 점수 우선)의 계약. 조건이 없으면 어디에도 싣지 않는다."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from FRS.core.squad_recommend.multi_factor_policy import content_hash
from FRS.schema.models import PlayerCard, Position

_ATTACKERS = tuple(Position(name) for name in ("ST", "LS", "RS", "LW", "RW"))
_SECOND_LINE = tuple(Position(name) for name in ("CAM", "LAM", "RAM", "LM", "RM"))

Group = Literal["attackers", "attackers_and_second_line"]
GROUP_SLOTS = {
    "attackers": frozenset(_ATTACKERS),
    "attackers_and_second_line": frozenset(_ATTACKERS + _SECOND_LINE),
}
# 공격 점수 우선에서 필드 10명 점수 합을 최댓값에서 양보하는 폭이다(5점).
ATTACK_CONCESSION_UNITS = 500


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PlayerRule(_Frozen):
    group: Group
    attribute: Literal["weak_foot"]
    min: Annotated[int, Field(strict=True, ge=1, le=5)]


class Focus(_Frozen):
    group: Group


class PlayerConditions(_Frozen):
    rules: Annotated[tuple[PlayerRule, ...], Field(max_length=1)] = ()
    focus: Focus | None = None

    @model_validator(mode="after")
    def not_empty(self):
        if not self.rules and self.focus is None:
            raise ValueError("선수 조건이 비어 있습니다. 조건이 없으면 생략합니다.")
        return self

    @model_serializer(mode="wrap")
    def _omit_empty(self, handler):
        data = handler(self)
        if not self.rules:
            data.pop("rules", None)
        if self.focus is None:
            data.pop("focus", None)
        return data


def weak_foot(card: PlayerCard):
    """양발 중 낮은 값. 한쪽이라도 관측이 없거나 범위 밖이면 None이다."""
    feet = card.left_foot, card.right_foot
    if None in feet or not all(1 <= foot <= 5 for foot in feet):
        return None
    return min(feet)


def rule_exclusion(conditions: PlayerConditions | None, card: PlayerCard, slot):
    """대상 자리에서 조건을 못 채우는 이유. 조건이 없거나 통과하면 None이다."""
    for rule in conditions.rules if conditions else ():
        if slot not in GROUP_SLOTS[rule.group]:
            continue
        value = weak_foot(card)
        if value is None:
            return "weak_foot_unknown"
        if value < rule.min:
            return "weak_foot_below_min"
    return None


def player_conditions_spec():
    spec = dict(
        version=1,
        groups={
            name: sorted(slot.value for slot in slots)
            for name, slots in GROUP_SLOTS.items()
        },
        weak_foot="min(left,right)",
        missing="exclude_slot_candidate_with_reason",
        filter_order="before_candidate_pruning",
        focus="stat_score_only_attack_units_after_field_concession",
        attack_concession_units=ATTACK_CONCESSION_UNITS,
    )
    return {**spec, "player_conditions_version": content_hash(spec)}
