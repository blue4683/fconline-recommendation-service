"""팀컬러 하나에 필요한 크롤링을 계산한다. I/O가 없다.

기한 규칙은 `FRS.core.freshness`의 것을 쓴다(docs/db-first-recommendation.md PR 2).
저장한 기한을 늘리지 않으며, 기한을 모르는 값은 만료로 본다.
"""

from dataclasses import dataclass
from datetime import timedelta

from FRS.core.freshness import Resource, roster_deadline, utc, window
from FRS.schema.scope import usable_card

CATALOG_VALID = timedelta(days=7)
MISSING, EXPIRED = "missing", "expired"


def _expired(at, deadline):
    return deadline is None or at >= deadline


def _capped(deadline, patched):
    if deadline is None or patched is None:
        return deadline
    return min(deadline, patched)


def list_deadline(card, season):
    """목록 값(급여·OVR·능력치 18개·양발)이 만료되는 시각. 모르면 None이다."""
    stamp = card.list_observation
    patched = roster_deadline(Resource.ABILITY, stamp.observed_at, card.id, season)
    return _capped(stamp.valid_until, patched)


def detail_deadline(card, season):
    """상세 값의 기한. 같은 카드의 목록 값보다 오래 남지 않는다."""
    stamp = card.detail_observation
    if stamp is None:
        return None
    listed = list_deadline(card, season)
    if stamp.valid_until is None or listed is None:
        return None
    return min(stamp.valid_until, listed)


def price_deadline(price, season):
    """저장한 기한과 가격 규칙(24시간) 가운데 이른 시각."""
    policy = window(
        Resource.PRICE,
        price.observed_at,
        at=price.observed_at,
        spid=price.id,
        season=season,
    ).policy_expires_at
    return min(price.valid_until, policy)


def membership_deadline(team_color, season):
    """소속의 기한. 한 번도 받지 않았으면 None이다."""
    observed = team_color.members_observed_at
    if observed is None:
        return None
    patched = roster_deadline(Resource.TEAM_COLOR, observed, None, season)
    return _capped(team_color.members_valid_until, patched)


def catalog_due(observed_at, at):
    """전체 카드 목록을 다시 받아야 하는가. 받은 적이 없으면 받아야 한다."""
    return observed_at is None or utc(at) - utc(observed_at) >= CATALOG_VALID


@dataclass(frozen=True)
class Need:
    """크롤링 하나. `key`는 작업 대기열의 대상 키다."""

    kind: str  # "members" | "price"
    team_color_id: str
    reason: str
    spids: tuple[int, ...] = ()
    # 목록 값까지 만료돼 능력치 검색을 함께 받아야 하는 카드
    stats_spids: tuple[int, ...] = ()
    # 일부 카드만 만료면 검색을 이 범위로 좁힌다. None이면 팀 전체다.
    season_ids: tuple[int, ...] | None = None
    salary: tuple[int, int] | None = None

    @property
    def key(self):
        return f"{self.kind}:{self.team_color_id}"


def _price_need(team_color_id, cards, prices, *, at, season, margin):
    usable = [card for card in cards if usable_card(card.id)]
    missing, expired, stats = set(), set(), set()
    for card in usable:
        price = prices.get(card.id)
        if price is None:
            missing.add(card.id)
        elif _expired(at + margin, price_deadline(price, season)):
            expired.add(card.id)
        if _expired(at, list_deadline(card, season)):
            stats.add(card.id)
    wanted = missing | expired | stats
    if not wanted:
        return None
    seasons = salary = None
    if len(wanted) < len(usable):
        narrowed = [card for card in usable if card.id in wanted]
        seasons = tuple(sorted({card.season_id for card in narrowed}))
        values = [card.salary for card in narrowed]
        if None not in values:
            salary = (min(values), max(values))
    return Need(
        "price",
        team_color_id,
        MISSING if missing else EXPIRED,
        tuple(sorted(wanted)),
        tuple(sorted(stats)),
        seasons,
        salary,
    )


def team_needs(
    team_color, cards, prices, *, at, season, price_margin=timedelta(0)
) -> tuple[Need, ...]:
    """이 팀컬러로 추천하기 전에 받아야 하는 것. 모두 유효하면 빈 튜플이다.

    `cards`는 소속 카드 문서, `prices`는 카드 번호별 가격 문서다. 남은 유효시간이
    `price_margin` 이하인 가격은 만료로 본다.
    """
    at = utc(at)
    needs = []
    deadline = membership_deadline(team_color, season)
    if team_color.members_observed_at is None:
        # 받은 적이 없으면 소속 검색이 가격까지 가져온다.
        return (Need("members", team_color.id, MISSING),)
    if _expired(at, deadline):
        needs.append(Need("members", team_color.id, EXPIRED))
    price = _price_need(
        team_color.id,
        tuple(cards),
        prices,
        at=at,
        season=season,
        margin=price_margin,
    )
    if price is not None:
        needs.append(price)
    return tuple(needs)
