"""`frs_live`의 현재 값을 기존 관측 모델로 바꿔 공급한다. DB에 쓰지 않는다.

`LiveMaterial.snapshot(t0, ...)`이 팀컬러와 카드를 한 번 읽어 `MaterialProvider`를
만든다. 한 요청의 계산은 그 스냅샷만 본다. 수집기가 그사이 DB를 바꿔도 값은 같다.
만료된 값은 버리지 않고 기한과 함께 넘기며, 후보 검색이 사유를 붙여 제외한다.
"""

import hashlib
import json
from datetime import timedelta

from FRS.core.candidate_search.search import BatchSelection
from FRS.core.data_needs import (
    detail_deadline,
    list_deadline,
    membership_deadline,
    price_deadline,
    team_needs,
)
from FRS.core.freshness import load_season_policy, utc
from FRS.schema.live import CardPriceDoc, PlayerCardDoc, TeamColorDoc, TeamColorMember
from FRS.schema.models import (
    CardPrice,
    CardSalary,
    DataStatus,
    PlayerCard,
    PriceType,
    SourceKind,
    TeamColor,
    TeamColorType,
)
from FRS.schema.scope import SUPPORTED_REINFORCEMENTS, usable_card
from FRS.utils.crawling.realdata_catalog import LIST_STAT_NAMES, graded_records

BASE_LEVEL = 5
# 이 ID들이 가리키는 카드 필드
_BASIS_FIELDS = {"person": "person_id", "season": "season_id", "card": "_id"}


class LiveMaterialError(ValueError):
    pass


def _find(database, name, model, selector):
    return [model.from_document(row) for row in database[name].find(selector)]


def _status(deadline):
    return DataStatus.UNKNOWN if deadline is None else DataStatus.OK


def _fingerprint(rows):
    """배치 ID를 뺀 값. 같은 관측이면 요청 시각이 달라도 같다."""
    return [
        [
            row.spid,
            row.version,
            str(row.observed_at),
            str(row.valid_until),
            getattr(row, "price", None),
            getattr(row, "salary", None),
        ]
        for key in ("cards", "salaries", "prices", "team_colors")
        for row in rows[key]
    ]


class LiveMaterial:
    """`database`는 `frs_live`의 pymongo Database(또는 같은 조회를 지원하는 것)다."""

    data_mode = "observed"

    def __init__(self, database, *, season_policy=None):
        self.database = database
        self.season_policy = season_policy or load_season_policy()

    def team_color(self, team_color_id):
        found = _find(self.database, "team_color", TeamColorDoc, {"_id": team_color_id})
        if not found:
            raise LiveMaterialError("DB에 없는 팀컬러입니다.")
        return found[0]

    def club(self, name):
        """클럽 이름의 팀컬러. 소속을 받은 적 없는 클럽은 이름만으로 찾지 못한다."""
        found = _find(
            self.database, "team_color", TeamColorDoc, {"type": "club", "name": name}
        )
        if len(found) != 1:
            raise LiveMaterialError("클럽의 팀컬러를 하나로 정할 수 없습니다.")
        return found[0]

    def member_cards(self, team_color_id):
        """(카드 번호 → 카드 문서, 카드 번호 → 그 소속을 준 항목). exclude를 뺀다."""
        entries = _find(
            self.database,
            "team_color_member",
            TeamColorMember,
            {"team_color_id": team_color_id},
        )
        cards, sources = {}, {}
        for basis, field in _BASIS_FIELDS.items():
            included = {
                row.ref_id: row
                for row in entries
                if row.basis == basis and row.effect == "include"
            }
            if not included:
                continue
            for card in self._cards({field: {"$in": sorted(included)}}):
                ref = card.id if field == "_id" else getattr(card, field)
                cards[card.id] = card
                best = sources.get(card.id)
                if best is None or included[ref].observed_at < best.observed_at:
                    sources[card.id] = included[ref]
        for row in entries:
            if row.basis == "card" and row.effect == "exclude":
                cards.pop(row.ref_id, None)
                sources.pop(row.ref_id, None)
        return cards, sources

    def prices(self, spids):
        found = _find(
            self.database, "card_price", CardPriceDoc, {"_id": {"$in": sorted(spids)}}
        )
        return {row.id: row for row in found}

    def needs(self, team_color_id, at, *, price_margin=timedelta(0)):
        team_color = self.team_color(team_color_id)
        cards, _ = self.member_cards(team_color_id)
        return team_needs(
            team_color,
            cards.values(),
            self.prices(cards),
            at=at,
            season=self.season_policy,
            price_margin=price_margin,
        )

    def snapshot(self, t0, *, teams=(), spids=(), drop_stale=None):
        """이 클럽들의 소속 카드와 지정한 카드를 읽은 요청 하나의 공급기.

        `drop_stale`을 주면 남은 유효시간이 그 이하인 가격은 빼고 `unpriced`에 센다.
        """
        return LiveSnapshot(self, utc(t0), tuple(teams), tuple(spids), drop_stale)

    def _cards(self, selector):
        return _find(self.database, "player_card", PlayerCardDoc, selector)

    def _memberships(self, cards):
        """카드 번호 → 이 카드가 속한 클럽 팀컬러와 그 소속을 준 항목."""
        entries = []
        for basis, field in _BASIS_FIELDS.items():
            refs = sorted(
                {c.id if field == "_id" else getattr(c, field) for c in cards.values()}
            )
            entries += _find(
                self.database,
                "team_color_member",
                TeamColorMember,
                {"basis": basis, "ref_id": {"$in": refs}},
            )
        index = {}
        for row in entries:
            index.setdefault((row.basis, row.ref_id), []).append(row)
        clubs = {
            row.id: row
            for row in _find(
                self.database,
                "team_color",
                TeamColorDoc,
                {"_id": {"$in": sorted({row.team_color_id for row in entries})}},
            )
            if row.type == "club" and row.members_observed_at is not None
        }
        found = {}
        for spid, card in cards.items():
            matched, excluded = {}, set()
            for basis, ref in (
                ("person", card.person_id),
                ("season", card.season_id),
                ("card", spid),
            ):
                for row in index.get((basis, ref), ()):
                    if row.effect == "exclude":
                        excluded.add(row.team_color_id)
                        continue
                    best = matched.get(row.team_color_id)
                    if best is None or row.observed_at < best.observed_at:
                        matched[row.team_color_id] = row
            found[spid] = [
                (clubs[key], row)
                for key, row in sorted(matched.items())
                if key in clubs and key not in excluded
            ]
        return found


class LiveSnapshot:
    """`MaterialProvider` 프로토콜을 따른다. 읽은 범위 밖의 요청은 거절한다."""

    data_mode = "observed"

    def __init__(self, source, t0, teams, spids, drop_stale=None):
        self.t0 = t0
        self.batch_id = f"live-{t0:%Y%m%dT%H%M%S}{t0.microsecond // 1000:03d}Z"
        self._teams = frozenset(teams)
        cards = {}
        for name in sorted(self._teams):
            cards.update(source.member_cards(source.club(name).id)[0])
        if spids:
            cards.update(
                {c.id: c for c in source._cards({"_id": {"$in": sorted(spids)}})}
            )
        self._covered = frozenset(cards) | frozenset(spids)
        self._rows, self._members = {}, {name: set() for name in self._teams}
        prices = source.prices(cards)
        memberships = source._memberships(cards)
        stamps = [price.observed_at for price in prices.values()]
        self.price_checked_at = max(stamps, default=None)
        stale = set()
        if drop_stale is not None:
            for spid in cards:
                price = prices.get(spid)
                if (
                    price is None
                    or price_deadline(price, source.season_policy) <= t0 + drop_stale
                ):
                    stale.add(spid)
        self.unpriced = frozenset(spid for spid in stale if usable_card(spid))
        self.priced = any(
            value is not None
            for spid, price in prices.items()
            if spid not in stale
            for value in price.prices.values()
        )
        for spid in stale:
            prices.pop(spid, None)
        digest = []
        for spid, card in sorted(cards.items()):
            rows = self._convert(
                card, prices.get(spid), memberships[spid], source.season_policy
            )
            self._rows[spid] = rows
            for row in rows["team_colors"]:
                self._members.setdefault(row.name, set()).add(spid)
            digest.append(_fingerprint(rows))
        self.material_id = hashlib.sha256(
            json.dumps(digest, separators=(",", ":")).encode()
        ).hexdigest()

    @property
    def batches(self):
        return BatchSelection(
            **{name: self.batch_id for name in BatchSelection.model_fields}
        )

    def load(self, batches):
        return self._pick(batches, self._rows)

    def load_teams(self, batches, names):
        wanted = frozenset(names)
        if not wanted <= self._teams:
            raise LiveMaterialError("이 스냅샷에서 읽지 않은 클럽입니다.")
        spids = set().union(*(self._members[name] for name in wanted))
        return self._pick(batches, spids)

    def load_cards(self, batches, spids):
        wanted = set(spids)
        if not wanted <= self._covered:
            raise LiveMaterialError("이 스냅샷에서 읽지 않은 카드입니다.")
        return self._pick(batches, wanted & self._rows.keys())

    def _pick(self, batches, spids):
        if not isinstance(batches, BatchSelection):
            raise TypeError("자료 종류별 BatchSelection을 명시해야 합니다.")
        if BatchSelection.model_validate(batches.model_dump()) != self.batches:
            raise LiveMaterialError("명시한 배치가 이 스냅샷과 일치하지 않습니다.")
        ordered = sorted(spids)
        return {
            key: tuple(row for spid in ordered for row in self._rows[spid][key])
            for key in (
                "cards",
                "salaries",
                "prices",
                "reinforcements",
                "team_colors",
            )
        }

    def _convert(self, card, price, memberships, season):
        common = dict(
            batch_id=self.batch_id,
            source=SourceKind.WEB,
            delete_after=None,
            spid=card.id,
        )
        listed = card.list_observation
        deadline = list_deadline(card, season)
        detail = detail_deadline(card, season)
        detailed = detail is not None and self.t0 < detail
        meta = dict(
            **common,
            observed_at=listed.observed_at,
            valid_until=deadline,
            version=listed.source_sha256,
        )
        # 상세 기한이 지났으면 목록 값만 남긴다.
        values = (
            dict(
                stats=card.stats,
                height=card.height,
                weight=card.weight,
                physical=card.physical,
                dribble_skill=card.dribble_skill,
                skills=card.skills,
            )
            if detailed
            else dict(
                stats={k: card.stats[k] for k in LIST_STAT_NAMES if k in card.stats}
            )
        )
        base = PlayerCard(
            **meta,
            **values,
            status=_status(deadline)
            if card.positions and values["stats"]
            else DataStatus.UNKNOWN,
            season_id=card.season_id,
            person_id=card.person_id,
            name=card.name,
            base_reinforce_level=BASE_LEVEL,
            positions=card.positions,
            position_ovr=card.position_ovr,
            left_foot=card.left_foot,
            right_foot=card.right_foot,
        )
        salary = CardSalary(
            **meta,
            status=DataStatus.UNKNOWN if card.salary is None else _status(deadline),
            reinforce_level=BASE_LEVEL,
            salary=card.salary,
        )
        salaries, reinforcements = graded_records(base, salary)
        return dict(
            cards=(base,),
            salaries=tuple(salaries),
            prices=self._prices(common, price, season),
            reinforcements=tuple(reinforcements),
            team_colors=tuple(
                self._team_color(common, team_color, member, season)
                for team_color, member in memberships
            ),
        )

    def _prices(self, common, price, season):
        if price is None:
            return ()
        rows = []
        for level in SUPPORTED_REINFORCEMENTS:
            if str(level) not in price.prices:
                continue
            value = price.prices[str(level)]
            # 값이 없는 가격은 파일 배치와 같이 unknown이며 기한이 없다.
            deadline = None if value is None else price_deadline(price, season)
            rows.append(
                CardPrice(
                    **common,
                    observed_at=price.observed_at,
                    valid_until=deadline,
                    status=_status(deadline),
                    version=price.source_sha256,
                    reinforce_level=level,
                    price_type=PriceType.REFERENCE,
                    price=value,
                )
            )
        return tuple(rows)

    def _team_color(self, common, team_color, member, season):
        deadline = membership_deadline(team_color, season)
        return TeamColor(
            **common,
            observed_at=member.observed_at,
            valid_until=deadline,
            status=_status(deadline),
            version=member.source_sha256,
            type=TeamColorType.CLUB,
            name=team_color.name,
        )
