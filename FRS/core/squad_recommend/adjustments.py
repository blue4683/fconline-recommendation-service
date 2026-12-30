"""선수 제외·자리 고정·보유 지정 (docs/squad-options-contract.md §6). I/O는 없다."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from FRS.core.squad_recommend.placement import PlacementQuery, placement
from FRS.core.squad_recommend.player_conditions import rule_exclusion
from FRS.core.squad_recommend.stat_score import off_position_allowed
from FRS.schema.models import TeamColorType
from FRS.schema.scope import FORMATION_SLOTS

EXCLUDE_LIMIT = 50
PIN_LIMIT = 11
OWNED_LIMIT = 30

Number = Annotated[int, Field(strict=True, ge=0, le=10**30 - 1)]
Level = Annotated[int, Field(strict=True, ge=5, le=11)]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExcludeItem(_Frozen):
    scope: Literal["person", "card"]
    id: Number


class OwnedItem(_Frozen):
    spid: Number
    reinforce_level: Level


class PinItem(OwnedItem):
    slot: Annotated[str, Field(strict=True, min_length=1)]


class Adjustments(_Frozen):
    exclude: Annotated[tuple[ExcludeItem, ...], Field(max_length=EXCLUDE_LIMIT)] = ()
    pin: Annotated[tuple[PinItem, ...], Field(max_length=PIN_LIMIT)] = ()
    owned: Annotated[tuple[OwnedItem, ...], Field(max_length=OWNED_LIMIT)] = ()

    @model_validator(mode="after")
    def distinct(self):
        # 완전히 같은 항목만 거부한다. 같은 자리·인물의 다른 고정은 되묻는다.
        for items in (self.exclude, self.pin, self.owned):
            if len(set(items)) != len(items):
                raise ValueError("지정에 중복 항목이 있습니다.")
        return self

    @model_serializer(mode="wrap")
    def _omit_empty(self, handler):
        return {key: value for key, value in handler(self).items() if value}

    @property
    def empty(self):
        return not (self.exclude or self.pin or self.owned)

    def excluded(self, *, spid, person_id):
        return any(
            item.id == (person_id if item.scope == "person" else spid)
            for item in self.exclude
        )

    def is_owned(self, spid, reinforce_level):
        return any(
            (item.spid, item.reinforce_level) == (spid, reinforce_level)
            for item in self.owned
        )

    def pinned_slot(self, slot):
        return next((item for item in self.pin if item.slot == slot), None)


def is_owned(query, spid, reinforce_level):
    found = query.adjustments
    return found is not None and found.is_owned(spid, reinforce_level)


def cost_of(query, spid, reinforce_level, price):
    """계산에 쓰는 가격. 보유 카드는 0이며 관측 가격은 고치지 않는다."""
    return 0 if is_owned(query, spid, reinforce_level) else price


def adjustments_spec():
    return dict(
        version=1,
        exclude="person_or_card_removed_before_candidate_pruning",
        pin="only_pinned_card_in_slot_and_no_same_person_elsewhere",
        owned="calculation_price_zero_observed_price_unchanged",
    )


_MESSAGES = {
    "not_found": "지정한 카드나 선수가 자료 또는 요청 클럽에 없습니다. 지정을 지워 주세요.",
    "slot_not_in_formation": "포메이션에 없는 자리를 고정했습니다: {detail}.",
    "slot_not_allowed": "이 추천 방식에서 설 수 없는 자리를 고정했습니다: {detail}.",
    "level_not_allowed": (
        "허용 강화 밖의 고정·보유가 있습니다: {detail}. 강화 조건을 넓혀 주세요."
    ),
    "conflict": "서로 모순되는 지정이 있습니다: {detail}.",
    "player_rule": "약발 조건을 못 채우는 카드를 고정했습니다: {detail}.",
}


def check_adjustments(
    adjustments,
    *,
    formation,
    team_color,
    allowed_reinforcements,
    batches,
    t0,
    cards,
    team_colors,
    stat_mode=False,
    player=None,
):
    """엔진을 부르기 전에 모순되거나 쓸 수 없는 지정을 (코드, 안내)로 모은다."""
    members = {
        row.spid
        for row in team_colors
        if row.batch_id == batches.team_color
        and row.type == TeamColorType.CLUB
        and row.name == team_color
    }
    by_spid = {
        row.spid: row
        for row in cards
        if row.batch_id == batches.player_card and row.spid in members
    }
    people = {row.person_id for row in by_spid.values()}
    found = {}

    def add(code, detail=""):
        details = found.setdefault(code, [])
        if detail and detail not in details:
            details.append(detail)

    for item in adjustments.exclude:
        if item.id not in (people if item.scope == "person" else by_spid):
            add("not_found")
    slots, pinned_people = set(), set()
    for item in adjustments.pin:
        card = by_spid.get(item.spid)
        if item.slot not in FORMATION_SLOTS[formation]:
            add("slot_not_in_formation", item.slot)
        if card is None:
            add("not_found")
            continue
        label = f"{card.name}({item.slot})"
        if item.reinforce_level not in allowed_reinforcements:
            add("level_not_allowed", f"{card.name} {item.reinforce_level}강")
        if item.slot in slots or card.person_id in pinned_people:
            add("conflict", f"{label}을 두 번 고정")
        slots.add(item.slot)
        pinned_people.add(card.person_id)
        if adjustments.excluded(spid=card.spid, person_id=card.person_id):
            add("conflict", f"{card.name} 고정과 제외")
        if item.slot not in FORMATION_SLOTS[formation]:
            continue
        allowed = placement(
            PlacementQuery(
                spid=card.spid,
                slot=item.slot,
                reinforce_level=item.reinforce_level,
                when=t0,
            ),
            card=card,
        )
        if not (
            allowed.allowed
            or (stat_mode and off_position_allowed(card, item.slot, allowed.exclusion))
        ):
            # 자료 상태 때문에 못 서는 경우는 후보 제외가 알린다.
            if allowed.exclusion == "unregistered_family":
                add("slot_not_allowed", label)
        elif rule_exclusion(player, card, item.slot) is not None:
            add("player_rule", label)
    for item in adjustments.owned:
        card = by_spid.get(item.spid)
        if card is None:
            add("not_found")
        elif item.reinforce_level not in allowed_reinforcements:
            add("level_not_allowed", f"{card.name} {item.reinforce_level}강")
    return tuple(
        (f"adjust.{code}", _MESSAGES[code].format(detail=", ".join(found[code])))
        for code in _MESSAGES
        if code in found
    )


def text_form(data):
    """직렬화한 지정의 식별자를 문자열로 바꾼다. 응답은 요청과 같은 형식이다."""
    return {
        key: [
            {
                name: str(value) if name in ("id", "spid") else value
                for name, value in item.items()
            }
            for item in items
        ]
        for key, items in data.items()
    }
