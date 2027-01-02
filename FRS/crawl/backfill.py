"""수집 대기열이 비었을 때 할 일과 하루 한 번의 전체 가격 갱신.

상세는 추천을 요청받은 팀의 카드부터 한 장씩 받는다. 작업 지시서 PR 11.
"""

from collections import Counter
from datetime import timedelta

from FRS.agent.live_material import LiveMaterial, LiveMaterialError
from FRS.core.data_needs import detail_deadline, list_deadline
from FRS.schema.live import PlayerCardDoc
from FRS.schema.scope import usable_card
from FRS.utils.crawling.realdata_catalog import BANDS, SALARY_MAX, SALARY_MIN

PRICE_ALL_KEY = "price:all"
# 하루에 가격을 받은 팀이 이 수를 넘으면 전체 가격을 한 번 받는다.
PRICE_ALL_TEAMS = 42
# 전체 가격 갱신에 남아 있어야 하는 요청 수. 2027-01-01 전체 가격 실행은 1,208회였다.
PRICE_ALL_ESTIMATE = 1300
# 작은 시즌은 합쳐 이 장수까지 한 칸으로 검색한다. 200장이 차면 칸을 나눈다.
SEASON_BIN = 180
# 받을 상세가 없다고 확인한 뒤 다시 살펴보기까지의 시간
RESCAN = timedelta(minutes=10)


def price_cells(database):
    """전체 가격을 받을 검색 칸. 작은 시즌은 합치고 큰 시즌은 급여 구간으로 나눈다."""
    counts = Counter(row["season_id"] for row in database["player_card"].find({}))
    cells, group, size = [], [], 0

    def whole(seasons):
        return dict(seasons=seasons, low=SALARY_MIN, high=SALARY_MAX)

    for season in sorted(counts):
        if not usable_card(season * 1_000_000):
            continue
        if counts[season] >= SEASON_BIN:
            cells += [dict(seasons=[season], low=low, high=high) for low, high in BANDS]
            continue
        if group and size + counts[season] > SEASON_BIN:
            cells.append(whole(group))
            group, size = [], 0
        group.append(season)
        size += counts[season]
    if group:
        cells.append(whole(group))
    return cells


class DetailQueue:
    """상세를 받을 카드 번호를 순서대로 준다. 수집 스레드 하나만 쓴다."""

    def __init__(self, database, season_policy):
        self.database = database
        self.season_policy = season_policy
        self._pending = []
        self._teams = None
        self._scanned = None

    def next(self, now, teams, *, skip):
        """다음 카드 번호. 없으면 None이다. `teams`는 최근 요청 순의 팀컬러 ID다."""
        teams = tuple(teams)
        fresh = self._scanned is not None and now - self._scanned < RESCAN
        if teams != self._teams or (not self._pending and not fresh):
            self._scan(now, teams)
        while self._pending:
            spid = self._pending.pop()
            if not skip(spid) and self._wanted(spid, now):
                return spid
        return None

    def _wanted(self, spid, now):
        """목록 값이 유효하고 상세가 없거나 만료된 카드인가."""
        row = self.database["player_card"].find_one({"_id": spid})
        if row is None or not usable_card(spid):
            return False
        card = PlayerCardDoc.from_document(row)
        listed = list_deadline(card, self.season_policy)
        if listed is None or now >= listed:
            return False
        detail = detail_deadline(card, self.season_policy)
        return detail is None or now >= detail

    def _scan(self, now, teams):
        material = LiveMaterial(self.database, season_policy=self.season_policy)
        missing = set()
        for row in self.database["player_card"].find({}):
            if row.get("detail_observation") is not None:
                detail = detail_deadline(
                    PlayerCardDoc.from_document(row), self.season_policy
                )
                if detail is not None and now < detail:
                    continue
            missing.add(row["_id"])
        ordered = []
        for team in teams:
            try:
                members = material.member_cards(team)[0]
            except LiveMaterialError:
                continue
            found = sorted(missing & members.keys())
            ordered += found
            missing -= set(found)
        ordered += sorted(missing)
        # 뒤에서 꺼내므로 뒤집어 둔다.
        self._pending = ordered[::-1]
        self._teams, self._scanned = teams, now
