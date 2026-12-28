"""선택한 카드의 시즌·능력치 조회. 현재 서비스 배치의 관측만 읽고 값을 만들지 않는다.

추천 응답 계약(web-agent.v1/v2)을 바꾸지 않기 위한 별도 읽기 전용 계약이다.
"""

import json
from datetime import datetime

from FRS.schema.models import DataStatus

CARD_SCHEMA = "agent-card.v1"
CARD_LEVELS = range(5, 12)
SEASON_LABEL_FILE = "season_label.json"


class CardUnavailable(LookupError):
    def __init__(self, code, status_code):
        self.code, self.status_code = code, status_code
        super().__init__(code)


def season_labels(material):
    """시즌 코드 파일은 선택 사항이다. 없거나 형식이 다르면 코드를 비워 둔다."""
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
    if card is None or card.status != DataStatus.OK:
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
