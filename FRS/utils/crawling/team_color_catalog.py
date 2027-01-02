"""검색 화면의 팀컬러를 국가·클럽·클래스로 나누고 명단 검색 조건을 정한다. I/O가 없다."""

from FRS.utils.crawling.realdata_catalog import TeamColorSpec

# 팀컬러 이름 → 검색 화면의 클럽 이름. 2026-12-31에 저장한 화면에서 앞뒤 공백을 빼고도
# 이름이 다른 것은 이것 하나다.
CLUB_ALIASES = {"울산 현대": "울산 HD FC"}
# 검색 화면의 클럽 목록에 없는 클럽. 팀컬러 ID로 검색한다.
CLUBS_WITHOUT_OPTION = frozenset({"스페치아", "SD 우에스카"})


def club_name(name):
    return CLUB_ALIASES.get(name, name)


def affiliation_type(number, name, clubs):
    """`clubs`는 클럽 이름 → {(리그 ID, 클럽 ID)}다."""
    if 2000 <= number < 2100:
        return "nation"
    if club_name(name) in clubs or name in CLUBS_WITHOUT_OPTION:
        return "club"
    return "class"


def search_filter(kind, number, name, clubs):
    """명단을 받을 때 검색 폼에 넣는 값. 강화 팀컬러는 명단이 없다."""
    if kind == "enhancement":
        return None
    if kind == "affiliation" and affiliation_type(number, name, clubs) == "club":
        found = clubs.get(club_name(name), ())
        if len(found) == 1:
            ((league, team),) = found
            return dict(n4LeagueId=league, n4TeamId=team)
    return TeamColorSpec(name, number, kind).form_ids()
