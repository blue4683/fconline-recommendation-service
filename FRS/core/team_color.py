"""팀컬러 보너스 계산(docs/gk-concession-team-color.md §2, squad-options 계약 §9).

11명 전원이 같은 클럽이라는 추천 결과를 전제로 한다. 표시에 쓰며, v2의 OVR·가성비에서
허용 강화가 두 단계 이상이면 강화 팀컬러를 탐색에도 넣는다.
"""

import hashlib
import json
from functools import cache
from itertools import product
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


def basis_spec():
    """팀컬러를 적용한 OVR로 고른 스냅샷의 표시. 규칙표가 바뀌면 달라진다."""
    return dict(
        version=1,
        rules_version=rules_version(),
        objective="sum_position_ovr_plus_all_stats",
        club_bonus="constant_for_eleven_same_club",
    )


def basis_applies(club_name, levels):
    """강화가 한 단계면 보너스가 모두 같아 기존 결과와 같다."""
    return len(set(levels)) > 1 and club_color(club_name) is not None


def enhancement_cases(levels):
    """허용 강화에서 가능한 강화 팀컬러 달성 조합.

    각 항목은 (조건, 강화별 보너스)다. 조건은 (최소 강화, 필요한 인원)이며 모두
    "이상"이다. 조건이 더 약하면서 보너스가 같거나 큰 조합이 있으면 뺀다.
    """
    levels = sorted(set(levels))
    rules = _load()[0]["enhancements"]
    total = _load()[0]["club"]["members"]
    choices = []
    for rule in rules:
        sizes = [tier["members"] for tier in rule["tiers"]]
        if levels[-1] < rule["min_level"]:
            choices.append([0])
        elif levels[0] >= rule["min_level"]:
            choices.append([total])  # 11명 모두 해당해 저절로 달성한다.
        else:
            choices.append([0, *sizes])
    cases = []
    for picked in product(*choices):
        # 높은 강화의 인원은 낮은 강화의 인원에도 든다.
        need = {
            rule["min_level"]: max(
                size
                for other, size in zip(rules, picked, strict=True)
                if other["min_level"] >= rule["min_level"]
            )
            for rule in rules
        }
        active = active_enhancements(need.__getitem__)
        bonuses = tuple(
            (card_enhancement(active, level) or {}).get("all_stats", 0)
            for level in levels
        )
        needed = tuple(
            need[rule["min_level"]] if rule["min_level"] > levels[0] else 0
            for rule in rules
        )
        if (needed, bonuses) not in cases:
            cases.append((needed, bonuses))

    def covers(other, case):
        return all(a <= b for a, b in zip(other[0], case[0], strict=True)) and all(
            a >= b for a, b in zip(other[1], case[1], strict=True)
        )

    kept = [
        case
        for case in cases
        if not any(other != case and covers(other, case) for other in cases)
    ]
    return tuple(
        (
            tuple(
                (rule["min_level"], size)
                for rule, size in zip(rules, needed, strict=True)
                if size
            ),
            dict(zip(levels, bonuses, strict=True)),
        )
        for needed, bonuses in sorted(kept, key=lambda case: (-sum(case[1]), case[0]))
    )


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
