"""소속 카드 목록을 `team_color_member` 항목으로 줄인다. I/O가 없다."""

from collections import defaultdict

from FRS.schema.live import TeamColorMember


def compress_members(team_color_id, found, person_cards):
    """선수의 카드가 소속이면 `person` 한 건, 빠진 카드는 `card`의 `exclude`로 둔다.

    `found`는 소속 카드 번호 → (관측 시각, 원본 해시)이고 `person_cards`는 선수 ID →
    그 선수의 모든 카드 번호다.
    """
    persons = defaultdict(list)
    for spid, stamp in found.items():
        persons[spid % 1_000_000].append((*stamp, spid))
    members = []
    for person, cards in sorted(persons.items()):
        observed_at, digest, _ = min(cards, key=lambda item: (item[0], item[2]))
        stamp = dict(
            team_color_id=team_color_id,
            observed_at=observed_at,
            source_sha256=digest,
        )
        members.append(
            TeamColorMember(basis="person", ref_id=person, effect="include", **stamp)
        )
        for spid in sorted(set(person_cards.get(person, ())) - set(found)):
            members.append(
                TeamColorMember(basis="card", ref_id=spid, effect="exclude", **stamp)
            )
    return members
