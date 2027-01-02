"""선택한 카드의 시즌·능력치 조회. 현재 서비스 배치의 관측만 읽고 값을 만들지 않는다.

추천 응답 계약(web-agent.v1/v2)을 바꾸지 않기 위한 별도 읽기 전용 계약이다.
"""

import json
from datetime import datetime

from FRS.core.team_color import (
    active_enhancements,
    card_enhancement,
    club_color,
    rules_version,
)
from FRS.schema.models import DataStatus
from FRS.schema.scope import SERVICE_CLUBS, usable_card

CARD_SCHEMA = "agent-card.v1"
TEAM_COLOR_SCHEMA = "agent-card-team-color.v1"
CARD_LEVELS = range(5, 12)
SEARCH_SCHEMA = "agent-card-search.v1"
SEARCH_LIMIT = 20
SEARCH_QUERY_LENGTH = 30
SEASON_LABEL_FILE = "season_label.json"


class CardUnavailable(LookupError):
    def __init__(self, code, status_code):
        self.code, self.status_code = code, status_code
        super().__init__(code)


def season_labels(material):
    """시즌 코드 파일은 선택 사항이다. 없거나 형식이 다르면 코드를 비워 둔다."""
    # live 공급기는 시즌 컬렉션의 코드를 쓴다.
    if callable(getattr(type(material), "season_labels", None)):
        return material.season_labels()
    path = getattr(material, "path", None) or getattr(
        getattr(material, "_reference", None), "path", None
    )
    if path is None:
        return {}
    try:
        data = json.loads((path / SEASON_LABEL_FILE).read_text(encoding="utf-8"))
        return {int(key): str(value) for key, value in data["seasons"].items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _one(rows, spid, level=None):
    for row in rows:
        if row.spid == spid and (level is None or row.reinforce_level == level):
            return row
    return None


def card_detail(records, spid, level, labels, now: datetime):
    if level not in CARD_LEVELS:
        raise CardUnavailable("unsupported_level", 422)
    card = _one(records["cards"], spid)
    if card is None or card.status != DataStatus.OK or not usable_card(card.spid):
        raise CardUnavailable("card_not_found", 404)
    if card.valid_until is None or now >= card.valid_until:
        raise CardUnavailable("data_expired", 409)
    stats, position_ovr = dict(card.stats), dict(card.position_ovr)
    if level != card.base_reinforce_level:
        delta = _one(records["reinforcements"], spid, level)
        if (
            delta is None
            or delta.status != DataStatus.OK
            or delta.baseline_card_version != card.version
        ):
            raise CardUnavailable("level_not_observed", 404)
        # 차이값이 없는 능력치는 기준 강화 값을 올리지 않고 빼서 표시한다.
        stats = {
            name: value + delta.stats_delta[name]
            for name, value in stats.items()
            if name in delta.stats_delta
        }
        position_ovr = dict(delta.position_ovr)
    salary = _one(records["salaries"], spid, level)
    return dict(
        schema_version=CARD_SCHEMA,
        spid=str(spid),
        name=card.name,
        season_id=card.season_id,
        season=labels.get(card.season_id),
        reinforce_level=level,
        positions=list(card.positions),
        position_ovr=position_ovr,
        stats=stats,
        left_foot=card.left_foot,
        right_foot=card.right_foot,
        salary=None
        if salary is None or salary.status != DataStatus.OK
        else str(salary.salary),
        observed_at=card.observed_at.isoformat(),
    )


def card_team_color(records, spid, level, club_name, members8, members11, now):
    """추천 전제(11명 같은 클럽·5강 이상)에서 이 카드의 팀컬러 적용 값을 만든다."""
    club = club_color(club_name)
    if club is None:
        raise CardUnavailable("unsupported_club", 422)
    detail = card_detail(records, spid, level, {}, now)
    # 인원 수는 11명 안에서 이 카드를 포함해야 한다.
    counts = {8: members8, 11: members11}
    if not 0 <= members11 <= members8 <= 11 or any(
        not int(level >= minimum) <= count <= 10 + int(level >= minimum)
        for minimum, count in counts.items()
    ):
        raise CardUnavailable("invalid_members", 422)
    memberships = [
        row
        for row in records["team_colors"]
        if row.spid == spid
        and row.type == "club"
        and row.name == club_name
        and row.status == DataStatus.OK
    ]
    if not memberships:
        raise CardUnavailable("club_not_observed", 404)
    if all(r.valid_until is None or now >= r.valid_until for r in memberships):
        raise CardUnavailable("data_expired", 409)
    active = active_enhancements(lambda minimum: counts.get(minimum, 11))
    enhancement = card_enhancement(active, level)
    bonus = club["all_stats"] + (enhancement["all_stats"] if enhancement else 0)
    return dict(
        schema_version=TEAM_COLOR_SCHEMA,
        rules_version=rules_version(),
        spid=str(spid),
        reinforce_level=level,
        all_stats=bonus,
        # 수집하지 않은 능력치는 값을 만들지 않는다.
        stats={
            name: value + bonus + club["stats"].get(name, 0)
            for name, value in detail["stats"].items()
        },
        position_ovr={
            name: value + bonus for name, value in detail["position_ovr"].items()
        },
        club=club,
        enhancement=enhancement,
        missing_stats=[name for name in club["stats"] if name not in detail["stats"]],
    )


def _squash(text):
    return "".join(text.split()).casefold()


def _usable(row, now):
    return (
        row.status == DataStatus.OK
        and row.valid_until is not None
        and now < row.valid_until
    )


def search_cards(records, club_name, query, level, labels, now: datetime):
    """결과에 없는 카드를 지정할 수 있게 요청 클럽 카드를 이름으로 찾는다."""
    if level not in CARD_LEVELS:
        raise CardUnavailable("unsupported_level", 422)
    if club_name not in SERVICE_CLUBS:
        raise CardUnavailable("unsupported_club", 422)
    needle = _squash(query)
    if not needle or len(query) > SEARCH_QUERY_LENGTH:
        raise CardUnavailable("invalid_query", 422)
    memberships = [
        row
        for row in records["team_colors"]
        if row.type == "club" and row.name == club_name and row.status == DataStatus.OK
    ]
    if not memberships:
        raise CardUnavailable("club_not_observed", 404)
    members = {row.spid for row in memberships if _usable(row, now)}
    if not members:
        raise CardUnavailable("data_expired", 409)
    named = [
        card
        for card in records["cards"]
        if card.spid in members
        and usable_card(card.spid)
        and card.status == DataStatus.OK
        and needle in _squash(card.name)
    ]
    cards = [card for card in named if _usable(card, now)]
    if named and not cards:
        raise CardUnavailable("data_expired", 409)
    wanted = {card.spid for card in cards}

    def graded(resource):
        return {
            row.spid: row
            for row in records[resource]
            if row.spid in wanted and row.reinforce_level == level
        }

    deltas = graded("reinforcements")
    salaries, prices = graded("salaries"), graded("prices")
    found = []
    for card in cards:
        position_ovr = card.position_ovr
        if level != card.base_reinforce_level:
            delta = deltas.get(card.spid)
            if (
                delta is None
                or delta.status != DataStatus.OK
                or delta.baseline_card_version != card.version
            ):
                continue
            position_ovr = delta.position_ovr
        position_ovr = {
            str(p): position_ovr[p] for p in card.positions if p in position_ovr
        }
        if not position_ovr:
            continue
        salary, price = salaries.get(card.spid), prices.get(card.spid)
        found.append(
            dict(
                spid=str(card.spid),
                person_id=str(card.person_id),
                name=card.name,
                season_id=card.season_id,
                season=labels.get(card.season_id),
                reinforce_level=level,
                positions=list(position_ovr),
                position_ovr=position_ovr,
                salary=None
                if salary is None or not _usable(salary, now)
                else str(salary.salary),
                price=None
                if price is None or not _usable(price, now)
                else str(price.price),
            )
        )
    found.sort(
        key=lambda item: (-max(item["position_ovr"].values()), int(item["spid"]))
    )
    return dict(
        schema_version=SEARCH_SCHEMA,
        items=found[:SEARCH_LIMIT],
        truncated=len(found) > SEARCH_LIMIT,
    )
