"""탐색기와 독립적으로 같은 스냅샷의 원래 관측과 11인 제약을 검증한다."""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_serializer

from FRS.core.squad_recommend.adjustments import (
    adjustments_spec,
    cost_of,
    is_owned,
)
from FRS.core.squad_recommend.objective import (
    OVR_VALUE,
    MultiFactorObjective,
    OvrValueObjective,
    objective_from_spec,
    ovr_value_spec,
)
from FRS.core.squad_recommend.performance import PerformanceQuery, score_performance
from FRS.core.squad_recommend.placement import PlacementQuery, placement
from FRS.core.squad_recommend.player_conditions import (
    player_conditions_spec,
    rule_exclusion,
)
from FRS.core.squad_recommend.snapshot import (
    RequestSnapshot,
    SnapshotQuery,
    budget_stretch_spec,
    snapshot_spec,
    spend_cap,
)
from FRS.core.squad_recommend.stat_score import (
    OFF_POSITION_UNITS,
    STAT_SCORE,
    StatScoreObjective,
    off_position_allowed,
    stat_score_spec,
)
from FRS.core.team_color import basis_applies, basis_spec, squad_team_color
from FRS.schema.models import (
    CardId,
    CardPrice,
    CardSalary,
    PlayerCard,
    Position,
    ReinforceStats,
    TeamColor,
)
from FRS.schema.scope import FORMATION_SLOTS

Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Grade = Annotated[int, Field(strict=True, ge=5, le=11)]


class SquadPick(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    spid: CardId
    reinforce_level: Grade
    slot: Position


class SquadSelection(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    snapshot_id: Hash
    picks: tuple[SquadPick, ...]


class SnapshotObservations(BaseModel):
    model_config = ConfigDict(extra="forbid")
    player_card: PlayerCard
    card_salary: CardSalary
    card_price: CardPrice
    team_color: TeamColor
    reinforce_stats: ReinforceStats | None = None


class SnapshotCandidate(SquadPick):
    performance: Annotated[float, Field(strict=True, ge=0, le=100, allow_inf_nan=False)]
    raw_ovr: Annotated[int, Field(strict=True, ge=1, le=200)]
    ovr_position: Position
    placement_type: str
    matched_positions: tuple[Position, ...]
    observations: SnapshotObservations
    score_units: Annotated[int, Field(strict=True, ge=OFF_POSITION_UNITS)] | None = None
    score_input_version: Hash | None = None


class ValidatedPlayer(SquadPick):
    person_id: int
    name: str
    price: int
    salary: int
    performance: float
    raw_ovr: int
    placement_type: str
    score_units: int | None = None
    owned: bool = False

    @model_serializer(mode="wrap")
    def _omit_unused_score(self, handler):
        # OVR 목적 결과의 직렬화를 다요소 도입 전과 같게 유지한다.
        data = handler(self)
        if self.score_units is None:
            data.pop("score_units", None)
        if not self.owned:
            data.pop("owned", None)
        return data


class ValidationReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    snapshot_id: str
    valid: bool
    errors: tuple[str, ...]
    players: tuple[ValidatedPlayer, ...] = ()
    total_price: int | None = None
    total_salary: int | None = None
    total_ovr: int | None = None
    performance: float | None = None
    total_score_units: int | None = None
    # 보유 지정이 있을 때만 싣는 실제 구매 비용. total_price는 참고가격 합이다.
    purchase_price: int | None = None
    # 팀컬러를 적용한 OVR로 고른 결과에만 싣는다.
    team_color_ovr: int | None = None

    @model_serializer(mode="wrap")
    def _omit_unused_score(self, handler):
        data = handler(self)
        if self.total_score_units is None:
            data.pop("total_score_units", None)
        if self.purchase_price is None:
            data.pop("purchase_price", None)
        if self.team_color_ovr is None:
            data.pop("team_color_ovr", None)
        return data


class SnapshotError(ValueError):
    pass


class SnapshotExpired(SnapshotError):
    pass


@dataclass(frozen=True)
class PreparedSnapshot:
    query: SnapshotQuery
    snapshot_id: str
    candidates: tuple[SnapshotCandidate, ...]
    valid_until: datetime | None
    objective: MultiFactorObjective | StatScoreObjective | None = None
    team_color: bool = False


def _key(candidate):
    return candidate.slot, candidate.spid, candidate.reinforce_level


def _encoded(row):
    return json.dumps(
        row.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )


def _aware(when):
    if (
        not isinstance(when, datetime)
        or when.tzinfo is None
        or when.utcoffset() is None
    ):
        raise ValueError("검증 시각에는 시간대가 필요합니다.")
    return when.astimezone(timezone.utc)


def _salary_provenance_valid(card, salary, reinforcement):
    ability = reinforcement or card
    if salary.version == ability.version:
        return True
    # 후보 검색 함수를 재사용하지 않고 동일 원본의 파생 연결을 다시 확인한다.
    if reinforcement is None or re.fullmatch(r"[0-9a-f]{64}", card.version) is None:
        return False
    grade = salary.reinforce_level
    if (
        card.source != "nexon_web"
        or card.base_reinforce_level != 5
        or grade not in range(6, 12)
        or reinforcement.reinforce_level != grade
        or reinforcement.baseline_reinforce_level != 5
        or reinforcement.baseline_card_version != card.version
        or (salary.version, reinforcement.version)
        != (f"{card.version}-same-salary-{grade}", f"{card.version}-derived-{grade}")
    ):
        return False
    fields = (
        "spid",
        "batch_id",
        "source",
        "observed_at",
        "valid_until",
        "delete_after",
    )
    origin = tuple(getattr(card, name) for name in fields)
    return (
        tuple(getattr(salary, name) for name in fields) == origin
        and tuple(getattr(reinforcement, name) for name in fields) == origin
    )


def _scored(objective):
    """후보에 점수가 있는 목적인지 본다. 가성비는 OVR만 쓴다."""
    return objective is not None and not isinstance(objective, OvrValueObjective)


def _read(snapshot, when):
    """스냅샷 bytes의 내용을 검증한다. 만료는 호출자가 매번 확인한다."""
    data = snapshot.to_dict()
    query = SnapshotQuery.model_validate(data["query"])
    if when < query.t0:
        raise SnapshotError("time_before_snapshot")
    objective = None
    if "objective" in data["metadata"]:
        try:
            spec = data["metadata"]["objective"]
            if spec.get("objective") == STAT_SCORE:
                body_trait = "body_trait" in spec
                if spec != stat_score_spec(body_trait):
                    raise ValueError("objective_mismatch")
                objective = StatScoreObjective(body_trait=body_trait)
            elif spec.get("objective") == OVR_VALUE:
                if spec != ovr_value_spec():
                    raise ValueError("objective_mismatch")
                objective = OvrValueObjective()
            else:
                objective = objective_from_spec(spec)
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise SnapshotError("objective_mismatch") from error
    candidates = tuple(
        SnapshotCandidate.model_validate(row) for row in data["candidates"]
    )
    stat_mode = isinstance(objective, StatScoreObjective)
    scored_mode = _scored(objective)
    if query.player and query.player.focus and not stat_mode:
        raise SnapshotError("player_focus_without_stat_score")
    if query.budget_stretch is not None and objective is not None:
        raise SnapshotError("budget_stretch_without_ovr")
    keys, used, identities = set(), {}, {}
    adjustments = query.adjustments
    pinned_people = {
        c.observations.player_card.person_id
        for c in candidates
        if adjustments is not None
        and any((item.slot, item.spid) == (c.slot, c.spid) for item in adjustments.pin)
    }
    for candidate in candidates:
        key = _key(candidate)
        if key in keys:
            raise SnapshotError("duplicate_snapshot_pair")
        keys.add(key)
        if (
            candidate.slot not in FORMATION_SLOTS[query.formation]
            or candidate.reinforce_level not in query.allowed_reinforcements
        ):
            raise SnapshotError("candidate_outside_request")
        observations = candidate.observations
        rows = {
            name: getattr(observations, name)
            for name in type(observations).model_fields
            if getattr(observations, name) is not None
        }
        for resource, row in rows.items():
            if (
                row.spid != candidate.spid
                or row.batch_id != getattr(query.batches, resource)
                or not row.is_usable_at(query.t0)
            ):
                raise SnapshotError("invalid_candidate_observation")
            grade = getattr(row, "reinforce_level", None)
            if grade is not None and grade != candidate.reinforce_level:
                raise SnapshotError("observation_grade_mismatch")
            identity = resource, row.spid, grade
            encoded = _encoded(row)
            if identity in identities and identities[identity] != encoded:
                raise SnapshotError("conflicting_snapshot_observation")
            identities[identity] = encoded
            used[(resource, encoded)] = row
        card, salary, price, color = (
            observations.player_card,
            observations.card_salary,
            observations.card_price,
            observations.team_color,
        )
        reinforcement = observations.reinforce_stats
        if candidate.reinforce_level == 5 and reinforcement is not None:
            raise SnapshotError("unused_reinforcement")
        if (
            not _salary_provenance_valid(card, salary, reinforcement)
            or salary.salary > query.salary_cap
            or cost_of(query, candidate.spid, candidate.reinforce_level, price.price)
            > spend_cap(query)
        ):
            raise SnapshotError("invalid_candidate_cost")
        if color.type != "club" or color.name != query.team_color:
            raise SnapshotError("club_mismatch")
        if adjustments is not None:
            # 제출된 후보가 제외·고정을 지켰는지 원관측으로 다시 확인한다.
            pin = adjustments.pinned_slot(candidate.slot)
            if adjustments.excluded(spid=card.spid, person_id=card.person_id) or (
                (pin.spid, pin.reinforce_level)
                != (candidate.spid, candidate.reinforce_level)
                if pin is not None
                else card.person_id in pinned_people
            ):
                raise SnapshotError("adjustment_mismatch")
        if rule_exclusion(query.player, card, candidate.slot) is not None:
            raise SnapshotError("player_rule_mismatch")
        pair = dict(
            spid=candidate.spid,
            slot=candidate.slot,
            reinforce_level=candidate.reinforce_level,
            when=query.t0,
        )
        allowed = placement(PlacementQuery(**pair), card=card)
        score = score_performance(
            PerformanceQuery(**pair), card=card, reinforcement=reinforcement
        )
        off_position = stat_mode and off_position_allowed(
            card, candidate.slot, allowed.exclusion
        )
        if (
            not (allowed.allowed or off_position)
            or candidate.placement_type != ("off_position" if off_position else "base")
            or candidate.matched_positions != allowed.matched_positions
        ):
            raise SnapshotError("placement_mismatch")
        if (
            score.exclusion is not None
            or candidate.raw_ovr != score.raw_ovr
            or candidate.performance != score.performance
            or candidate.ovr_position != score.ovr_position
        ):
            raise SnapshotError("performance_mismatch")
        if not scored_mode:
            if (candidate.score_units, candidate.score_input_version) != (None, None):
                raise SnapshotError("multi_factor_mismatch")
        else:
            # 제출된 점수를 믿지 않고 스냅샷의 정책 원문으로 원관측에서 다시 계산한다.
            scored = objective.score(
                PerformanceQuery(**pair),
                card=card,
                reinforcement=reinforcement,
                **({"off_position": off_position} if stat_mode else {}),
            )
            if scored.exclusion is not None or (
                candidate.score_units,
                candidate.score_input_version,
            ) != (scored.score_units, scored.input_version):
                raise SnapshotError("multi_factor_mismatch")
    rows = tuple(used.values())
    observed = [row.observed_at for row in rows]
    deadlines = [
        d for row in rows for d in (row.valid_until, row.delete_after) if d is not None
    ]
    expected = dict(
        t0=query.t0.isoformat(),
        observed_at_min=min(observed).isoformat() if observed else None,
        observed_at_max=max(observed).isoformat() if observed else None,
        valid_until=min(deadlines).isoformat() if deadlines else None,
        batches=sorted({r.batch_id for r in rows}),
        used_observation_count=len(rows),
        model_version=None,
        **snapshot_spec(),
    )
    if objective is not None:
        expected["objective"] = data["metadata"]["objective"]
    if query.player is not None:
        expected["player_conditions"] = player_conditions_spec()
    if query.adjustments is not None:
        expected["adjustments"] = adjustments_spec()
    if query.budget_stretch is not None:
        expected["budget_stretch"] = budget_stretch_spec()
    team_color = "team_color_basis" in data["metadata"]
    if team_color:
        if _scored(objective) or not basis_applies(
            query.team_color, query.allowed_reinforcements
        ):
            raise SnapshotError("snapshot_metadata_mismatch")
        expected["team_color_basis"] = basis_spec()
    if data["metadata"] != expected:
        raise SnapshotError("snapshot_metadata_mismatch")
    return PreparedSnapshot(
        query,
        snapshot.snapshot_id,
        candidates,
        min(deadlines) if deadlines else None,
        objective,
        team_color,
    )


def prepare_snapshot(snapshot, *, when):
    """모든 유효 후보의 관측/계약/메타를 재검증한다. 원본 저장소를 조회하지 않는다.

    bytes가 바뀌지 않는 같은 스냅샷 객체는 내용 검증을 한 번만 하고, 시각 조건은
    호출할 때마다 확인한다. 검증에 실패한 결과는 남기지 않는다.
    """
    when = _aware(when)
    if not isinstance(snapshot, RequestSnapshot):
        raise SnapshotError("invalid_snapshot")
    prepared = snapshot._verified
    if prepared is None:
        try:
            prepared = _read(snapshot, when)
        except SnapshotError:
            raise
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            raise SnapshotError("invalid_snapshot") from error
        object.__setattr__(snapshot, "_verified", prepared)
    elif when < prepared.query.t0:
        raise SnapshotError("time_before_snapshot")
    if prepared.valid_until is not None and when >= prepared.valid_until:
        raise SnapshotExpired("data_expired")
    return prepared


def validate_squad(snapshot, selection: SquadSelection, *, when):
    """무효 스쿼드에는 선수 목록/합계를 반환하지 않는다. 가격·급여는 정수로 더한다."""
    when = _aware(when)
    snapshot_id = snapshot.snapshot_id if isinstance(snapshot, RequestSnapshot) else ""

    def invalid(*errors):
        return ValidationReport(snapshot_id=snapshot_id, valid=False, errors=errors)

    try:
        prepared = prepare_snapshot(snapshot, when=when)
    except SnapshotExpired:
        return invalid("data_expired")
    except SnapshotError as error:
        return invalid(str(error))
    if not isinstance(selection, SquadSelection):
        return invalid("invalid_selection")
    try:
        selection = SquadSelection.model_validate(selection.model_dump())
    except ValidationError:
        return invalid("invalid_selection")
    if selection.snapshot_id != prepared.snapshot_id:
        return invalid("snapshot_mismatch")
    errors = []
    expected_slots = FORMATION_SLOTS[prepared.query.formation]
    if len(selection.picks) != 11:
        errors.append("player_count")
    if sorted(p.slot for p in selection.picks) != sorted(expected_slots):
        errors.append("formation_slots")
    candidates = {_key(c): c for c in prepared.candidates}
    spids, people, players = set(), set(), []
    for index, pick in enumerate(selection.picks):
        candidate = candidates.get(_key(pick))
        if candidate is None:
            errors.append(f"pick_{index}:not_in_snapshot")
            continue
        card = candidate.observations.player_card
        if card.spid in spids:
            errors.append("duplicate_card")
        if card.person_id in people:
            errors.append("duplicate_person")
        spids.add(card.spid)
        people.add(card.person_id)
        players.append(
            ValidatedPlayer(
                **pick.model_dump(),
                person_id=card.person_id,
                name=card.name,
                price=candidate.observations.card_price.price,
                salary=candidate.observations.card_salary.salary,
                performance=candidate.performance,
                raw_ovr=candidate.raw_ovr,
                placement_type=candidate.placement_type,
                score_units=candidate.score_units,
                owned=is_owned(prepared.query, pick.spid, pick.reinforce_level),
            )
        )
    total_price = sum(p.price for p in players)
    total_salary = sum(p.salary for p in players)
    purchase = sum(0 if p.owned else p.price for p in players)
    adjustments = prepared.query.adjustments
    for pin in () if adjustments is None else adjustments.pin:
        if not any(
            (p.slot, p.spid, p.reinforce_level)
            == (pin.slot, pin.spid, pin.reinforce_level)
            for p in players
        ):
            errors.append("pin_missing")
    if purchase > spend_cap(prepared.query):
        errors.append("over_budget")
    if total_salary > prepared.query.salary_cap:
        errors.append("over_salary")
    if errors:
        return invalid(*dict.fromkeys(errors))
    ordered = tuple(sorted(players, key=lambda p: expected_slots.index(p.slot)))
    total_ovr = sum(p.raw_ovr for p in ordered)
    return ValidationReport(
        snapshot_id=snapshot_id,
        valid=True,
        errors=(),
        players=ordered,
        total_price=total_price,
        total_salary=total_salary,
        total_ovr=total_ovr,
        performance=total_ovr / 2,
        purchase_price=purchase
        if adjustments is not None and adjustments.owned
        else None,
        team_color_ovr=squad_team_color(
            prepared.query.team_color,
            [(p.reinforce_level, p.raw_ovr) for p in ordered],
        )[0]["total_ovr"]
        if prepared.team_color
        else None,
        total_score_units=sum(p.score_units for p in ordered)
        if _scored(prepared.objective)
        else None,
    )
