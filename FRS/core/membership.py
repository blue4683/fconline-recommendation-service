"""소속 카드 목록을 `team_color_member` 항목으로 줄인다. I/O가 없다."""

from collections import defaultdict

from FRS.schema.live import TeamColorMember


def member_rule(team_color):
    """팀컬러 종류에 따른 소속 저장 방식."""
    if team_color.kind == "feature":
        return "whole_person"
    if team_color.type == "class":
        return "whole_season"
    return "person"


def compress_members(team_color_id, found, groups, *, rule="person"):
    """소속 카드 목록을 항목으로 줄인다.

    `found`는 소속 카드 번호 → (관측 시각, 원본 해시)이고 `groups`는 선수 ID(시즌 방식은
    시즌 ID) → 그 선수(시즌)의 모든 카드 번호다.

    - `person`: 카드가 하나라도 있으면 선수를 넣고 빠진 카드는 `exclude`로 둔다.
    - `whole_person`·`whole_season`: 선수(시즌)의 모든 카드가 소속일 때만 묶고, 아니면
      카드마다 넣는다.
    """
    divisor = 1_000_000
    grouped = defaultdict(list)
    for spid, stamp in found.items():
        key = spid // divisor if rule == "whole_season" else spid % divisor
        grouped[key].append((*stamp, spid))
    basis = "season" if rule == "whole_season" else "person"
    members = []

    def add(basis, ref_id, effect, source):
        members.append(
            TeamColorMember(
                team_color_id=team_color_id,
                basis=basis,
                ref_id=ref_id,
                effect=effect,
                observed_at=source[0],
                source_sha256=source[1],
            )
        )

    for key, cards in sorted(grouped.items()):
        first = min(cards, key=lambda item: (item[0], item[2]))
        everything = set(groups.get(key, ()))
        missing = sorted(everything - set(found))
        if rule == "person":
            add(basis, key, "include", first)
            for spid in missing:
                add("card", spid, "exclude", first)
        elif everything and not missing:
            add(basis, key, "include", first)
        else:
            for card in sorted(cards, key=lambda item: item[2]):
                add("card", card[2], "include", card)
    return members
