"""팀컬러 표시용 보너스 계산(docs/gk-concession-team-color.md §2).

추천 점수·후보·탐색에는 쓰지 않는다. 11명 전원이 같은 클럽이라는 추천 결과를 전제로 한다.
"""

import hashlib
import json
from functools import cache
from pathlib import Path

RULES_PATH = Path(__file__).with_name("team_color_rules.v1.json")


@cache
def _load():
    rules = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    canonical = json.dumps(
        rules, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return rules, hashlib.sha256(canonical).hexdigest()


def rules_version():
    return _load()[1]


def club_color(name):
    """규칙표에 없는 클럽은 추측하지 않고 None이다."""
    club = _load()[0]["club"]
    if name not in club["stats"]:
        return None
    return dict(
        name=name,
        tier=club["tier"],
        members=club["members"],
        all_stats=club["all_stats"],
        stats=dict(club["stats"][name]),
    )


def active_enhancements(members_at_least):
    """members_at_least(최소 강화)는 11명 중 그 강화 이상인 인원이다."""
    result = []
    for rule in _load()[0]["enhancements"]:
        members = members_at_least(rule["min_level"])
        reached = [t for t in rule["tiers"] if members >= t["members"]]
        if reached:
            best = max(reached, key=lambda t: t["members"])
            result.append(
                dict(
                    name=rule["name"],
                    tier=best["tier"],
                    min_level=rule["min_level"],
                    members=members,
                    all_stats=best["all_stats"],
                )
            )
    return result


def card_enhancement(active, level):
    """카드는 받을 수 있는 강화 팀컬러 중 가장 큰 것 하나만 받는다. 같으면 뒤 규칙이다."""
    own = [row for row in active if level >= row["min_level"]]
    return max(reversed(own), key=lambda row: row["all_stats"], default=None)


def squad_team_color(club_name, rows):
    """검증된 11명의 (강화, OVR)로 squad 항목과 행별 보너스를 만든다."""
    club = club_color(club_name)
    if club is None or len(rows) != club["members"]:
        return None
    active = active_enhancements(
        lambda minimum: sum(level >= minimum for level, _ in rows)
    )
    chosen = [card_enhancement(active, level) for level, _ in rows]
    bonuses = [club["all_stats"] + (e["all_stats"] if e else 0) for e in chosen]
    color = dict(
        rules_version=rules_version(),
        club=club,
        # 실제로 받는 카드가 있는 것만 규칙표 순서로 남긴다.
        enhancements=[row for row in active if row in chosen],
        total_ovr=sum(ovr + bonus for (_, ovr), bonus in zip(rows, bonuses)),
    )
    return color, bonuses
