"""D8의 시각 계산. 원본 상태/기한을 변경하거나 품질·자격을 승격하지 않는다.

규칙은 두 벌이다. `season=None`은 2026-10-19의 자료 종류별 규칙(v1)이며 이미 끝난
실행의 재생과 합성 자료가 쓴다. `season`에 `SeasonPolicy`를 주면 2026-12-31의 시즌별
규칙(v2)을 쓴다.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

from FRS.schema.models import (
    CardPrice,
    CardSalary,
    PlayerCard,
    ReinforceStats,
    TeamColor,
)


class Resource(StrEnum):
    PRICE = "price"
    SALARY = "salary"
    ABILITY = "ability"
    TEAM_COLOR = "team_color"


@dataclass(frozen=True)
class FreshnessRule:
    valid_for: timedelta
    refresh_every: timedelta

    def __post_init__(self):
        if not timedelta(0) < self.refresh_every <= self.valid_for:
            raise ValueError("갱신 간격은 양수이고 유효기간 이하여야 합니다.")


RULES = MappingProxyType(
    {
        Resource.PRICE: FreshnessRule(timedelta(hours=24), timedelta(hours=12)),
        Resource.SALARY: FreshnessRule(timedelta(days=7), timedelta(days=3)),
        Resource.ABILITY: FreshnessRule(timedelta(days=7), timedelta(days=3)),
        Resource.TEAM_COLOR: FreshnessRule(timedelta(days=7), timedelta(days=3)),
    }
)

SEASON_POLICY_PATH = Path(__file__).with_name("season_policy.v1.json")
# "변화가 감지될 때까지"의 기한. ok 관측에는 기한이 있어야 하므로 상수를 쓴다.
UNTIL_CHANGED = datetime(9999, 12, 31, tzinfo=timezone.utc)
ROSTER_PATCH = "roster_patch"
TRIGGERS = (ROSTER_PATCH, "weekly_friday_1100_kst")
KST = timezone(timedelta(hours=9))


class SeasonPolicy:
    """시즌 분류 설정. 만든 뒤에는 바뀌지 않으며 실행 기록에 그대로 남길 수 있다."""

    def __init__(self, data):
        keys = {
            "version",
            "checked_at",
            "volatile",
            "volatile_max_days",
            "team_color_max_days",
            "team_color_refresh_days",
            "last_roster_patch",
            "stable",
        }
        if not isinstance(data, dict) or set(data) != keys or data["version"] != 1:
            raise ValueError("시즌 정책의 항목이나 버전이 다릅니다.")
        if data["stable"] != "until_changed":
            raise ValueError("고정 시즌은 until_changed만 지원합니다.")
        volatile = data["volatile"]
        if not isinstance(volatile, dict):
            raise ValueError("변동 시즌 목록이 필요합니다.")
        for key, entry in volatile.items():
            if (
                not (isinstance(key, str) and key.isdigit())
                or not isinstance(entry, dict)
                or set(entry) != {"name", "trigger", "refresh_days"}
                or entry["trigger"] not in TRIGGERS
            ):
                raise ValueError("변동 시즌 항목의 형식이 다릅니다.")
        for refresh, maximum in (
            *(
                (e["refresh_days"], data["volatile_max_days"])
                for e in volatile.values()
            ),
            (data["team_color_refresh_days"], data["team_color_max_days"]),
        ):
            if type(refresh) is not int or type(maximum) is not int:
                raise ValueError("기간은 정수 일수여야 합니다.")
            if not 0 < refresh <= maximum:
                raise ValueError("갱신 간격은 양수이고 유효기간 이하여야 합니다.")
        for key in ("checked_at", "last_roster_patch"):
            date.fromisoformat(data[key])
        self._canonical = json.dumps(
            data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        self._data = json.loads(self._canonical)

    def to_dict(self):
        return json.loads(self._canonical)

    def volatile_entry(self, spid):
        if type(spid) is not int or spid <= 0:
            raise ValueError("급여·능력치 기한에는 카드 번호가 필요합니다.")
        return self._data["volatile"].get(str(spid // 1_000_000))

    def rule(self, resource, spid=None):
        """(유효기간, 갱신 간격). 둘 다 None이면 변화 감지 때까지 유효하다."""
        if resource == Resource.PRICE:
            price = RULES[Resource.PRICE]
            return price.valid_for, price.refresh_every
        if resource == Resource.TEAM_COLOR:
            return (
                timedelta(days=self._data["team_color_max_days"]),
                timedelta(days=self._data["team_color_refresh_days"]),
            )
        entry = self.volatile_entry(spid)
        if entry is None:
            return None, None
        return (
            timedelta(days=self._data["volatile_max_days"]),
            timedelta(days=entry["refresh_days"]),
        )

    @property
    def roster_patched_at(self):
        """마지막 로스터 패치일의 한국 시각 0시. 그 전 관측만 영향을 받는다."""
        day = date.fromisoformat(self._data["last_roster_patch"])
        return datetime.combine(day, time(), KST).astimezone(timezone.utc)


def load_season_policy(path=SEASON_POLICY_PATH):
    return SeasonPolicy(json.loads(Path(path).read_text(encoding="utf-8")))


def roster_deadline(resource, observed_at, spid, season):
    """로스터 패치 때문에 이 관측이 만료되는 시각. 해당이 없으면 None이다."""
    if resource == Resource.TEAM_COLOR:
        affected = True
    elif resource in (Resource.SALARY, Resource.ABILITY):
        entry = season.volatile_entry(spid)
        affected = entry is not None and entry["trigger"] == ROSTER_PATCH
    else:
        affected = False
    patched = season.roster_patched_at
    return patched if affected and utc(observed_at) < patched else None


def apply_roster_patch(record, season):
    """패치 전 관측의 기한을 패치 시각까지로 줄인 사본. 원본은 바꾸지 않는다."""
    deadline = roster_deadline(
        resource_for(record), record.observed_at, record.spid, season
    )
    if deadline is None or record.valid_until is None or record.valid_until <= deadline:
        return record
    return record.model_copy(update={"valid_until": deadline})


def utc(value: datetime) -> datetime:
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError("시간대가 있는 시각이 필요합니다.")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class FreshnessWindow:
    observed_at: datetime
    refresh_due_at: datetime
    policy_expires_at: datetime
    refresh_due: bool
    expired_by_policy: bool
    future_observation: bool


def window(
    resource: Resource,
    observed_at: datetime,
    *,
    at: datetime,
    spid: int | None = None,
    season: SeasonPolicy | None = None,
) -> FreshnessWindow:
    resource = Resource(resource)
    observed_at, at = utc(observed_at), utc(at)
    if season is None:
        rule = RULES[resource]
        refresh_due_at = observed_at + rule.refresh_every
        expires_at = observed_at + rule.valid_for
    else:
        valid_for, refresh_every = season.rule(resource, spid)
        expires_at = UNTIL_CHANGED if valid_for is None else observed_at + valid_for
        refresh_due_at = (
            UNTIL_CHANGED if refresh_every is None else observed_at + refresh_every
        )
        patched = roster_deadline(resource, observed_at, spid, season)
        if patched is not None:
            expires_at = min(expires_at, patched)
            refresh_due_at = min(refresh_due_at, patched)
    return FreshnessWindow(
        observed_at,
        refresh_due_at,
        expires_at,
        at >= refresh_due_at,
        at >= expires_at,
        at < observed_at,
    )


def resource_for(record):
    if isinstance(record, CardPrice):
        return Resource.PRICE
    if isinstance(record, CardSalary):
        return Resource.SALARY
    if isinstance(record, (PlayerCard, ReinforceStats)):
        return Resource.ABILITY
    if isinstance(record, TeamColor):
        return Resource.TEAM_COLOR
    raise TypeError("신선도를 평가할 수 없는 문서 종류입니다.")


@dataclass(frozen=True)
class ObservationFreshness:
    window: FreshnessWindow
    source_status: str
    effective_valid_until: datetime | None
    usable: bool


def assess(record, *, at: datetime, season=None) -> ObservationFreshness:
    """기존 기한을 연장하지 않는다. unknown/자격/가격 의미 판단은 기존 상태를 따른다."""
    temporal = window(
        resource_for(record),
        record.observed_at,
        at=at,
        spid=record.spid,
        season=season,
    )
    deadline = (
        min(record.valid_until, temporal.policy_expires_at)
        if record.valid_until is not None
        else None
    )
    return ObservationFreshness(
        temporal,
        record.status,
        deadline,
        record.is_usable_at(utc(at)) and not temporal.expired_by_policy,
    )


def _seconds(valid_for, refresh_every):
    return dict(
        valid_for_seconds=int(valid_for.total_seconds()),
        refresh_every_seconds=int(refresh_every.total_seconds()),
    )


def specification(season: SeasonPolicy | None = None):
    rules = {
        kind.value: _seconds(rule.valid_for, rule.refresh_every)
        for kind, rule in RULES.items()
    }
    payload = dict(version=1, rules=rules, mode="manual", auto_execution=False)
    if season is not None:
        data = season.to_dict()
        rules["team_color"] = _seconds(*season.rule(Resource.TEAM_COLOR))
        for kind in ("salary", "ability"):
            rules[kind] = dict(
                volatile_max_days=data["volatile_max_days"], stable=data["stable"]
            )
        payload.update(
            version=2,
            season_policy_hash=hashlib.sha256(
                json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
        )
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {**payload, "policy_hash": digest}
