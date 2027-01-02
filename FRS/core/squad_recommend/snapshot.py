"""명시 자료를 한 번 복사해 순수 후보·배치·성능 결과를 불변 스냅샷에 고정한다."""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated, Iterable

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
)

from FRS.core.candidate_search.search import (
    BatchSelection,
    CandidateQuery,
    candidate_search,
)
from FRS.core.squad_recommend.adjustments import (
    Adjustments,
    adjustments_spec,
    cost_of,
)
from FRS.core.squad_recommend.objective import (
    MultiFactorObjective,
    OvrValueObjective,
    objective_spec,
    ovr_value_spec,
)
from FRS.core.squad_recommend.performance import (
    PerformanceQuery,
    performance_spec,
    score_performance,
)
from FRS.core.squad_recommend.placement import (
    PlacementQuery,
    placement,
    placement_spec,
)
from FRS.core.squad_recommend.player_conditions import (
    PlayerConditions,
    player_conditions_spec,
    rule_exclusion,
)
from FRS.core.squad_recommend.stat_score import (
    GK_SLOT,
    Contender,
    StatScoreObjective,
    off_position_allowed,
    stat_score_spec,
    undominated,
)
from FRS.core.team_color import basis_applies, basis_spec
from FRS.schema.models import (
    CardPrice,
    CardSalary,
    NonNegative,
    PlayerCard,
    Position,
    ReinforceStats,
    TeamColor,
    TeamColorType,
    Text,
)
from FRS.schema.scope import FORMATION_SLOTS, SERVICE_CLUBS

# 사용자가 확장 버튼으로 요청한 경우에만 예산의 110%까지 쓴다.
BUDGET_STRETCH = 10
_PRICE_LIMIT = 10**34 - 1


def stretched_cap(price_cap, percent=BUDGET_STRETCH):
    """예산을 percent만큼 넓힌 상한. 정수로만 계산한다."""
    return price_cap * (100 + percent) // 100


def spend_cap(query):
    """지불할 수 있는 상한. query.price_cap은 입력한 원래 예산 그대로 둔다."""
    if query.budget_stretch is None:
        return query.price_cap
    return stretched_cap(query.price_cap, query.budget_stretch)


def over_budget(paid, price_cap):
    """예산을 넘긴 금액과 0.1% 단위로 올림한 초과율. 넘지 않았으면 None이다."""
    if paid <= price_cap:
        return None
    tenths = ((paid - price_cap) * 1000 + price_cap - 1) // price_cap
    return dict(amount=str(paid - price_cap), percent=f"{tenths // 10}.{tenths % 10}")


def budget_stretch_spec():
    return dict(
        percent=BUDGET_STRETCH,
        spend_cap="price_cap_times_100_plus_percent_floor_divided_by_100",
        price_cap="kept_as_entered",
    )


class SnapshotQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    formation: Text
    team_color: Text
    salary_cap: NonNegative
    price_cap: Annotated[int, Field(strict=True, ge=0, le=10**34 - 1)]
    allowed_reinforcements: Annotated[
        tuple[Annotated[int, Field(strict=True, ge=5, le=11)], ...],
        Field(min_length=1),
    ]
    batches: BatchSelection
    t0: AwareDatetime
    player: PlayerConditions | None = None
    adjustments: Adjustments | None = None
    budget_stretch: (
        Annotated[int, Field(strict=True, ge=BUDGET_STRETCH, le=BUDGET_STRETCH)] | None
    ) = None

    @model_serializer(mode="wrap")
    def _omit_player(self, handler):
        # 선수 조건·지정·예산 확장이 없는 스냅샷의 bytes를 도입 전과 같게 유지한다.
        data = handler(self)
        if self.player is None:
            data.pop("player", None)
        if self.adjustments is None:
            data.pop("adjustments", None)
        if self.budget_stretch is None:
            data.pop("budget_stretch", None)
        return data

    @field_validator("adjustments")
    @classmethod
    def no_empty_adjustments(cls, value):
        return None if value is None or value.empty else value

    @field_validator("formation")
    @classmethod
    def supported_formation(cls, value):
        if value not in FORMATION_SLOTS:
            raise ValueError("MVP에서 지원하지 않는 포메이션입니다.")
        return value

    @field_validator("allowed_reinforcements")
    @classmethod
    def unique_levels(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("허용 강화 집합에 중복이 있습니다.")
        return tuple(sorted(value))

    @field_validator("t0")
    @classmethod
    def utc(cls, value):
        return value.astimezone(timezone.utc)


def _canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def snapshot_spec():
    spec = dict(
        version=1,
        formations={name: list(slots) for name, slots in FORMATION_SLOTS.items()},
        supported_reinforcements=list(range(5, 12)),
        batch_selection="explicit_per_resource",
        material="single_read_validated_copy_of_requested_club_cards",
        candidate_search="exact_registered_position_union_by_placement_family",
        reinforcements="explicit_allowed_set_per_card",
        salary_link="direct_version_or_same_source_derived_v1",
        expiry="earliest_used_observation_deadline_inclusive",
        expired_response="data_expired_without_candidates_or_recomputation",
        empty="no_candidates_in_provided_material_not_global_infeasibility",
        model_extension="disabled",
        scorer_version=performance_spec()["scorer_version"],
        placement_version=placement_spec()["placement_version"],
    )
    return {
        **spec,
        "snapshot_policy_version": hashlib.sha256(_canonical(spec)).hexdigest(),
    }


@dataclass(frozen=True)
class RequestSnapshot:
    """변경 가능한 사전 대신 bytes를 보관하고 읽을 때 독립 복사본을 반환한다."""

    _payload: bytes
    # 독립 검증기가 이 객체의 bytes를 검증한 결과. 같은 요청 안의 재검증을 줄인다.
    _verified: object = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self):
        if type(self._payload) is not bytes:
            raise TypeError("스냅샷은 불변 bytes로 고정해야 합니다.")

    @property
    def snapshot_id(self):
        return hashlib.sha256(self._payload).hexdigest()

    def to_dict(self):
        return {**json.loads(self._payload), "snapshot_id": self.snapshot_id}

    def check_response(self, when: datetime):
        """응답 시각만 확인한다. 만료된 후보를 반환하거나 자료를 다시 읽지 않는다."""
        if (
            not isinstance(when, datetime)
            or when.tzinfo is None
            or when.utcoffset() is None
        ):
            raise ValueError("응답 확인 시각에는 시간대가 필요합니다.")
        when = when.astimezone(timezone.utc)
        content = self.to_dict()
        if when < datetime.fromisoformat(content["query"]["t0"]):
            raise ValueError("응답 확인 시각은 t0 이상이어야 합니다.")
        deadline = content["metadata"]["valid_until"]
        expired = deadline is not None and when >= datetime.fromisoformat(deadline)
        status = (
            "data_expired"
            if expired
            else ("ready" if content["candidates"] else "no_candidates")
        )
        return dict(
            status=status,
            evaluated_at=when.isoformat(),
            snapshot_id=self.snapshot_id,
            metadata=content["metadata"],
            candidates=[] if expired else content["candidates"],
            exclusions=content["exclusions"],
        )


def _copy_rows(rows, model, spids=None):
    """spids를 주면 그 카드의 행만 검증·복사한다. 형식 검사는 모든 행에 한다."""
    copied = []
    for row in rows:
        if not isinstance(row, model):
            raise TypeError(f"{model.__name__} 관측이 필요합니다.")
        if spids is None or row.spid in spids:
            copied.append(model.model_validate(row.model_dump()))
    return tuple(copied)


def _club_material(query, *, cards, salaries, prices, reinforcements, team_colors):
    """요청 클럽의 소속 관측이 있는 카드만 남긴다.

    소속 관측의 상태·기한은 여기서 보지 않는다. 만료·unknown 소속은 후보 검색이
    사유와 함께 제외한다. 선택한 팀컬러 배치에 요청 클럽 관측이 없는 카드는 후보가
    될 수 없으므로 제외 기록도 만들지 않는다.
    """
    team_colors = _copy_rows(team_colors, TeamColor)
    members = {
        row.spid
        for row in team_colors
        if row.batch_id == query.batches.team_color
        and row.type == TeamColorType.CLUB
        and row.name == query.team_color
    }
    return dict(
        cards=_copy_rows(cards, PlayerCard, members),
        salaries=_copy_rows(salaries, CardSalary, members),
        prices=_copy_rows(prices, CardPrice, members),
        reinforcements=_copy_rows(reinforcements, ReinforceStats, members),
        team_colors=team_colors,
    )


def _documents(candidate):
    return {
        "player_card": candidate.card,
        "card_salary": candidate.salary,
        "card_price": candidate.price,
        "team_color": candidate.team_color,
        **(
            {"reinforce_stats": candidate.reinforcement}
            if candidate.reinforcement
            else {}
        ),
    }


def _adjusted_out(adjustments, pinned_people, card, slot, level):
    """제외·고정 때문에 이 자리의 후보가 될 수 없는 이유."""
    if adjustments is None:
        return None
    if adjustments.excluded(spid=card.spid, person_id=card.person_id):
        return "excluded"
    pin = adjustments.pinned_slot(slot)
    if pin is not None:
        return (
            None if (pin.spid, pin.reinforce_level) == (card.spid, level) else "pinned"
        )
    return "pinned_elsewhere" if card.person_id in pinned_people else None


def _prune(objective, query, eligible):
    """능력치 점수 목적에서 지배 후보를 빼고, 남긴 후보에만 입력 해시를 만든다."""
    kept = undominated(
        [
            Contender(
                slot=slot,
                score_units=extra["score_units"],
                price=cost_of(query, spid, level, candidate.price.price),
                salary=candidate.salary.salary,
                person_id=candidate.card.person_id,
            )
            for slot, spid, level, candidate, _, _, _, extra in eligible
        ]
    )
    removed = dict.fromkeys(FORMATION_SLOTS[query.formation], 0)
    result = []
    for index, row in enumerate(eligible):
        slot, spid, level, candidate, _, _, off_position, extra = row
        if index not in kept:
            removed[slot] += 1
            continue
        scored = objective.score(
            PerformanceQuery(
                spid=spid, slot=slot, reinforce_level=level, when=query.t0
            ),
            card=candidate.card,
            reinforcement=candidate.reinforcement,
            off_position=off_position,
        )
        extra["score_input_version"] = scored.input_version
        result.append(row)
    pruning = [dict(slot=slot, removed=count) for slot, count in removed.items()]
    return result, pruning


def build_snapshot(
    query: SnapshotQuery,
    *,
    cards: Iterable[PlayerCard],
    salaries: Iterable[CardSalary],
    prices: Iterable[CardPrice],
    reinforcements: Iterable[ReinforceStats],
    team_colors: Iterable[TeamColor],
    supported_clubs=SERVICE_CLUBS,
    objective: MultiFactorObjective
    | StatScoreObjective
    | OvrValueObjective
    | None = None,
    team_color: bool = False,
):
    """전달 자료만 사용한다. DB 일관 읽기·팀 합계 제약·11인 탐색은 수행하지 않는다.

    objective가 없으면 기존 OVR 스냅샷과 같은 bytes를 만든다.
    """
    if not isinstance(query, SnapshotQuery):
        raise TypeError("SnapshotQuery로 요청을 명시해야 합니다.")
    query = SnapshotQuery.model_validate(query.model_dump())
    if objective is not None:
        kind = type(objective)
        if kind not in (MultiFactorObjective, StatScoreObjective, OvrValueObjective):
            raise TypeError("지원하는 목적 객체로 목적을 명시해야 합니다.")
        objective = kind.model_validate(objective.model_dump())
    stat_mode = isinstance(objective, StatScoreObjective)
    # 가성비는 OVR만 쓰므로 후보와 점수 필드가 기본 OVR 스냅샷과 같다.
    value_mode = isinstance(objective, OvrValueObjective)
    scored_mode = objective is not None and not value_mode
    if query.player and query.player.focus and not stat_mode:
        raise ValueError("공격 점수 우선은 능력치 점수 목적에서만 지원합니다.")
    if query.budget_stretch is not None and objective is not None:
        raise ValueError("예산 확장은 OVR 목적에서만 지원합니다.")
    field_positions = tuple(p for p in Position if p != GK_SLOT)
    if query.team_color not in supported_clubs:
        raise ValueError("지원하지 않는 클럽입니다.")
    # 호출자의 generator는 각각 한 번만 순회하고 중첩 필드까지 재검증·복사한다.
    material = _club_material(
        query,
        cards=cards,
        salaries=salaries,
        prices=prices,
        reinforcements=reinforcements,
        team_colors=team_colors,
    )
    policy = snapshot_spec()
    families = placement_spec()["families"]
    cache, groups = {}, {}
    eligible, exclusions = [], []
    adjustments = query.adjustments
    # 고정한 인물은 지정한 자리 밖에서 모두 뺀다.
    pinned_people = set()
    if adjustments is not None:
        people = {
            row.spid: row.person_id
            for row in material["cards"]
            if row.batch_id == query.batches.player_card
        }
        pinned_people = {people.get(item.spid) for item in adjustments.pin}
    for slot in FORMATION_SLOTS[query.formation]:
        family = families.get(slot, slot)
        registered = tuple(p for p in Position if families.get(p, p) == family)
        # 점수 목적은 필드 자리에 다른 계열의 필드 선수도 감점해 후보로 둔다.
        if stat_mode and slot != GK_SLOT:
            registered = field_positions
        for level in query.allowed_reinforcements:
            successes, failures = {}, {}
            for position in registered:
                key = (position, level)
                if key not in cache:
                    search_query = CandidateQuery(
                        position=position,
                        salary_cap=query.salary_cap,
                        price_cap=min(spend_cap(query), _PRICE_LIMIT),
                        team_color=query.team_color,
                        reinforce_level=level,
                        when=query.t0,
                        batches=query.batches,
                    )
                    cache[key] = candidate_search(
                        search_query,
                        **material,
                        supported_clubs=supported_clubs,
                        group_cache=groups,
                        free_spids=frozenset()
                        if adjustments is None
                        else frozenset(
                            item.spid
                            for item in adjustments.owned
                            if item.reinforce_level == level
                        ),
                    )
                result = cache[key]
                for candidate in result.candidates:
                    successes[candidate.card.spid] = candidate
                for excluded in result.exclusions:
                    failures.setdefault(excluded.spid, set()).add(
                        (excluded.resource, excluded.reason)
                    )
            for spid in sorted(failures.keys() - successes.keys()):
                reasons = failures[spid] - {("player_card", "position_mismatch")}
                for resource, reason in sorted(reasons or failures[spid]):
                    exclusions.append(
                        dict(
                            spid=spid,
                            reinforce_level=level,
                            slot=slot,
                            resource=resource,
                            reason=reason,
                        )
                    )
            for spid, candidate in sorted(successes.items()):
                pair = dict(spid=spid, slot=slot, reinforce_level=level, when=query.t0)
                allowed = placement(PlacementQuery(**pair), card=candidate.card)
                score = score_performance(
                    PerformanceQuery(**pair),
                    card=candidate.card,
                    reinforcement=candidate.reinforcement,
                )
                off_position = stat_mode and off_position_allowed(
                    candidate.card, slot, allowed.exclusion
                )
                placeable = allowed.allowed or off_position
                if not placeable or score.exclusion is not None:
                    exclusions.append(
                        dict(
                            spid=spid,
                            reinforce_level=level,
                            slot=slot,
                            resource="placement" if not placeable else "performance",
                            reason=allowed.exclusion
                            if not placeable
                            else score.exclusion,
                        )
                    )
                    continue
                # 지배 후보 제외보다 먼저 빼야 조건 밖 카드가 맞는 카드를 밀어내지 않는다.
                # 지정도 축소보다 먼저 걸러 고정 카드가 사라지지 않게 한다.
                unmet = _adjusted_out(
                    adjustments, pinned_people, candidate.card, slot, level
                )
                if unmet is not None:
                    exclusions.append(
                        dict(
                            spid=spid,
                            reinforce_level=level,
                            slot=slot,
                            resource="adjustment",
                            reason=unmet,
                        )
                    )
                    continue
                unmet = rule_exclusion(query.player, candidate.card, slot)
                if unmet is not None:
                    exclusions.append(
                        dict(
                            spid=spid,
                            reinforce_level=level,
                            slot=slot,
                            resource="player_rule",
                            reason=unmet,
                        )
                    )
                    continue
                extra = {}
                if scored_mode:
                    # 점수 목적은 축소 뒤에 남은 후보만 해시하므로 점수만 먼저 구한다.
                    evaluate = objective.units if stat_mode else objective.score
                    scored = evaluate(
                        PerformanceQuery(**pair),
                        card=candidate.card,
                        reinforcement=candidate.reinforcement,
                        **({"off_position": off_position} if stat_mode else {}),
                    )
                    if scored.exclusion is not None:
                        # 다요소 제외를 OVR로 대신하지 않고 관측도 기한에 넣지 않는다.
                        exclusions.append(
                            dict(
                                spid=spid,
                                reinforce_level=level,
                                slot=slot,
                                resource="stat_score" if stat_mode else "multi_factor",
                                reason=scored.exclusion,
                            )
                        )
                        continue
                    # 점수 목적의 입력 해시는 축소 뒤 _prune이 채운다.
                    extra = dict(score_units=scored.score_units)
                    if not stat_mode:
                        extra["score_input_version"] = scored.input_version
                eligible.append(
                    (
                        slot,
                        spid,
                        level,
                        candidate,
                        allowed,
                        score,
                        off_position,
                        extra,
                    )
                )
    pruning = None
    if stat_mode:
        eligible, pruning = _prune(objective, query, eligible)
    # 기한·배치·관측 수는 스냅샷에 남는 후보의 관측으로만 계산한다.
    candidates, used = [], {}
    for slot, spid, level, candidate, allowed, score, off_position, extra in eligible:
        documents = _documents(candidate)
        for resource, row in documents.items():
            used[(resource, _canonical(row.model_dump(mode="json")))] = row
        candidates.append(
            dict(
                spid=spid,
                reinforce_level=level,
                slot=slot,
                performance=score.performance,
                raw_ovr=score.raw_ovr,
                ovr_position=score.ovr_position,
                placement_type="off_position"
                if off_position
                else allowed.placement_type,
                matched_positions=list(allowed.matched_positions),
                observations={
                    r: row.model_dump(mode="json") for r, row in documents.items()
                },
                **extra,
            )
        )
    rows = tuple(used.values())
    observed = [row.observed_at for row in rows]
    deadlines = [
        d for row in rows for d in (row.valid_until, row.delete_after) if d is not None
    ]
    metadata = dict(
        t0=query.t0.isoformat(),
        observed_at_min=min(observed).isoformat() if observed else None,
        observed_at_max=max(observed).isoformat() if observed else None,
        valid_until=min(deadlines).isoformat() if deadlines else None,
        batches=sorted({row.batch_id for row in rows}),
        used_observation_count=len(rows),
        model_version=None,
        **policy,
    )
    if objective is not None:
        if value_mode:
            metadata["objective"] = ovr_value_spec()
        else:
            metadata["objective"] = (
                stat_score_spec(objective.body_trait)
                if stat_mode
                else objective_spec(objective)
            )
    # 팀컬러 반영은 OVR만 쓰는 목적의 여러 강화 요청에만 표시한다.
    if (
        team_color
        and not scored_mode
        and basis_applies(query.team_color, query.allowed_reinforcements)
    ):
        metadata["team_color_basis"] = basis_spec()
    if query.player is not None:
        metadata["player_conditions"] = player_conditions_spec()
    if query.adjustments is not None:
        metadata["adjustments"] = adjustments_spec()
    if query.budget_stretch is not None:
        metadata["budget_stretch"] = budget_stretch_spec()
    content = dict(
        query=query.model_dump(mode="json"),
        metadata=metadata,
        candidates=candidates,
        exclusions=exclusions,
    )
    if pruning is not None:
        content["pruning"] = pruning
    return RequestSnapshot(_canonical(content))
