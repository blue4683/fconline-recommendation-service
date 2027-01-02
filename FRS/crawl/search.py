"""팀 목록 검색과 카드 상세 요청을 실행해 `frs_live`를 갱신한다.

응답 하나를 검증한 뒤 그 응답의 카드만 바꾼다. 검증에 실패한 응답은 DB를 바꾸지 않는다.
목록 값(급여·OVR·능력치 18개·양발)은 다섯 회차를 모두 받은 카드만 새 값으로 쓴다.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime

from FRS.core.data_needs import list_deadline
from FRS.core.freshness import Resource, window
from FRS.core.membership import compress_members, member_rule
from FRS.schema.live import (
    CardPriceDoc,
    PlayerCardDoc,
    PlayerDoc,
    SeasonDoc,
    TeamColorDoc,
)
from FRS.schema.scope import usable_card
from FRS.utils.crawling.ability_parser import ParseContext, ParseError, parse_ability
from FRS.utils.crawling.player_list_parser import parse_player_list
from FRS.utils.crawling.realdata_catalog import (
    ABILITY_URL,
    CATALOG_URL,
    LIST_CAP,
    LIST_STAT_NAMES,
    STAT_ROUNDS,
    CannotSplit,
    Cell,
    ability_form,
    build_form,
    initial_cells,
    is_empty_list,
    list_context,
    nation_flag,
    split_cell,
    validate_template,
)

BATCH_ID = "live-crawl"
_BOUNDS = ("ovr", "birth", "height")


class JobFailed(RuntimeError):
    """이 작업만 실패다. 전체 수집은 멈추지 않는다."""

    def __init__(self, kind, message=""):
        self.kind = kind
        super().__init__(f"{kind}: {message}" if message else kind)


class AbnormalResponse(RuntimeError):
    """구조가 다르거나 요청 조건을 어긴 응답. 전체 수집을 멈춘다."""


@dataclass(frozen=True)
class SearchTarget:
    """검색 폼에 넣을 팀 조건. 수집기의 ClubSpec과 같은 모양이다."""

    name: str
    ids: tuple[tuple[str, str], ...]
    seasons: tuple[int, ...] = ()

    kind = "team_color"

    def form_ids(self):
        values = dict(self.ids)
        if self.seasons:
            values["strSeason"] = f",{','.join(map(str, self.seasons))},"
        return values


def describe_cell(cell):
    item = dict(low=cell.low, high=cell.high)
    for name in _BOUNDS:
        span = getattr(cell, name)
        if span is not None:
            item[name] = list(span)
    return item


def restore_cell(target, item):
    spans = {name: tuple(item[name]) for name in _BOUNDS if name in item}
    return Cell(target, item["low"], item["high"], **spans)


def _time(entry):
    return datetime.fromisoformat(entry["observed_at"])


def _identity(row):
    return (
        row.name,
        row.salary,
        row.listed_position_ovr,
        row.left_foot,
        row.right_foot,
    )


def _differs(card, row):
    """1회차 목록 값이 저장 값과 다른가."""
    feet = (row.left_foot, row.right_foot)
    return (
        row.name != card.name
        or row.salary != card.salary
        or row.listed_position_ovr != card.position_ovr
        or (None not in feet and feet != (card.left_foot, card.right_foot))
        or any(card.stats.get(k) != v for k, v in row.displayed_stats.items())
    )


def _replace(database, name, document):
    database[name].replace_one({"_id": document["_id"]}, document, upsert=True)


def _find_cards(database, selector):
    return {
        row["_id"]: PlayerCardDoc.from_document(row)
        for row in database["player_card"].find(selector)
    }


def expire_card(database, card):
    """목록 값과 상세 값을 만료시킨다. 값 자체는 남긴다."""
    changes = dict(
        list_observation=card.list_observation.model_copy(update={"valid_until": None})
    )
    if card.detail_observation is not None:
        changes["detail_observation"] = card.detail_observation.model_copy(
            update={"valid_until": None}
        )
    _replace(database, "player_card", card.model_copy(update=changes).to_document())


class TeamSearch:
    """팀컬러 하나의 검색. `send`는 요청 하나를 보내고 (본문, 기록)을 돌려준다."""

    def __init__(self, database, send, *, template, season_policy, progress=None):
        self.database = database
        self.send = send
        self.template = validate_template(template)
        self.season_policy = season_policy
        self.progress = progress or (lambda done, expected: None)
        self.done = self.expected = 0
        # 이 작업에서 본 가격. 응답마다 다르면 그 강화만 unknown이다.
        self._prices = {}
        self._conflicts = set()
        self.unknown_cards = False

    def run(self, team_color: TeamColorDoc, *, members, scope, cells=None):
        """검색을 마치고 전체 범위였으면 다음에 시작할 칸을 돌려준다.

        `members`가 참이면 전체 범위를 받아 소속을 바꾼다.
        """
        if not team_color.search_filter:
            raise JobFailed("no_search_filter", team_color.id)
        seasons = () if members else tuple(scope["season_ids"] or ())
        salary = None if members else scope["salary"]
        full = not seasons and salary is None
        target = SearchTarget(
            team_color.id, tuple(sorted(team_color.search_filter.items())), seasons
        )
        if full and cells:
            queue = [restore_cell(target, item) for item in cells]
        else:
            queue = list(
                initial_cells(
                    [target], salary_range=None if salary is None else tuple(salary)
                )
            )
        leaves, rows, found, truncated = self._first_round(target, queue)
        pending = self._needing_stats(rows)
        self._stat_rounds(leaves, rows, pending)
        if members:
            if truncated:
                raise JobFailed("truncated", "잘린 칸이 있어 소속을 바꾸지 않습니다.")
            self._replace_members(team_color, found)
        elif truncated:
            raise JobFailed("truncated", "잘린 칸이 있습니다.")
        return [describe_cell(cell) for cell, _ in leaves] if full else None

    def price_cells(self, pending, should_yield):
        """시즌 칸을 하나씩 받아 가격을 쓴다. 양보하면 남은 칸을 돌려준다.

        능력치는 다시 받지 않는다. 목록 값이 달라진 카드는 만료시켜 팀 검색이 받게 한다.
        """
        queue = list(pending)
        self.expected = len(queue)
        while queue:
            if should_yield():
                return queue
            item = queue[0]
            target = SearchTarget("season", (), tuple(item["seasons"]))
            cell = restore_cell(target, item)
            listed, entry = self._rows(target, cell)
            self._write_prices(listed, entry)
            self._needing_stats({row.spid: row for row in listed})
            queue.pop(0)
            if len(listed) == LIST_CAP:
                try:
                    children = split_cell(cell, split_ovr=True, split_detail=True)
                except CannotSplit:
                    continue
                queue[0:0] = [
                    dict(describe_cell(child), seasons=item["seasons"])
                    for child in children
                ]
                self.expected += len(children)
        return []

    # 요청

    def _rows(self, target, cell, skills=None):
        form = build_form(self.template, cell)
        if skills:
            form.update({f"strSkill{i}": s for i, s in enumerate(skills, 1)})
        body, entry = self.send(CATALOG_URL, form, "player_list", level=5)
        self.done += 1
        self.progress(self.done, max(self.expected, self.done))
        if b"area_playerunit_" not in body:
            if not is_empty_list(body):
                raise AbnormalResponse("목록 응답의 구조가 다릅니다.")
            return (), entry
        try:
            rows = parse_player_list(body, list_context(BATCH_ID, entry, form, 5))
        except ParseError as error:
            raise AbnormalResponse(str(error)) from None
        if len(rows) > LIST_CAP:
            raise AbnormalResponse(f"{len(rows)}장은 상한을 넘습니다.")
        if any(not cell.low <= row.salary <= cell.high for row in rows):
            raise AbnormalResponse("요청 급여 구간과 응답이 다릅니다.")
        if target.seasons and any(
            row.spid // 1_000_000 not in target.seasons for row in rows
        ):
            raise AbnormalResponse("요청하지 않은 시즌의 카드가 응답에 있습니다.")
        return rows, entry

    def _first_round(self, target, queue):
        """칸을 나누며 가격을 쓰고 카드별 목록 값을 모은다."""
        leaves, rows, found, truncated = [], {}, {}, False
        self.expected = len(queue)
        while queue:
            cell = queue.pop(0)
            listed, entry = self._rows(target, cell)
            self._write_prices(listed, entry)
            for row in listed:
                first = rows.setdefault(row.spid, row)
                if _identity(first) != _identity(row):
                    raise JobFailed("changed_during_crawl", str(row.spid))
                found.setdefault(row.spid, (_time(entry), entry["sha256"]))
            if len(listed) == LIST_CAP:
                try:
                    children = split_cell(cell, split_ovr=True, split_detail=True)
                except CannotSplit:
                    truncated = True
                else:
                    queue[0:0] = children
                    self.expected += len(children)
                    continue
            leaves.append((cell, [(row.spid, entry) for row in listed]))
        return leaves, rows, found, truncated

    # 저장

    def _write_prices(self, rows, entry):
        observed = _time(entry)
        valid_until = window(Resource.PRICE, observed, at=observed).policy_expires_at
        for row in rows:
            seen = self._prices.setdefault(row.spid, {})
            prices = {}
            for price in row.prices:
                level = str(price.reinforce_level)
                if seen.setdefault(level, price.price) != price.price:
                    self._conflicts.add((row.spid, level))
                prices[level] = (
                    None if (row.spid, level) in self._conflicts else price.price
                )
            document = CardPriceDoc(
                id=row.spid,
                prices=prices,
                observed_at=observed,
                valid_until=valid_until,
                source_sha256=entry["sha256"],
            )
            _replace(self.database, "card_price", document.to_document())

    def _needing_stats(self, rows):
        """다섯 회차가 필요한 카드. 값이 달라진 카드는 먼저 만료시킨다."""
        stored = _find_cards(self.database, {"_id": {"$in": sorted(rows)}})
        pending = set()
        for spid, row in rows.items():
            card = stored.get(spid)
            if card is None:
                self.unknown_cards = True
                pending.add(spid)
            elif _differs(card, row):
                expire_card(self.database, card)
                pending.add(spid)
            else:
                deadline = list_deadline(card, self.season_policy)
                if deadline is None or row.observed_at >= deadline:
                    pending.add(spid)
        return pending

    def _stat_rounds(self, leaves, rows, pending):
        wanted = [
            (cell, [(spid, entry) for spid, entry in listed if spid in pending])
            for cell, listed in leaves
        ]
        wanted = [(cell, listed) for cell, listed in wanted if listed]
        self.expected += (len(STAT_ROUNDS) - 1) * len(wanted)
        for cell, listed in wanted:
            target = cell.club
            stats = {spid: dict(rows[spid].displayed_stats) for spid, _ in listed}
            entries = {spid: [entry] for spid, entry in listed}
            for skills in STAT_ROUNDS[1:]:
                again, entry = self._rows(target, cell, skills)
                found = {row.spid: row for row in again}
                for spid, _ in listed:
                    row = found.get(spid)
                    if row is None or _identity(row) != _identity(rows[spid]):
                        raise JobFailed("changed_during_crawl", str(spid))
                    for name, value in row.displayed_stats.items():
                        if stats[spid].setdefault(name, value) != value:
                            raise JobFailed("changed_during_crawl", str(spid))
                    entries[spid].append(entry)
            for spid, _ in listed:
                self._write_card(rows[spid], stats[spid], entries[spid])

    def _write_card(self, row, stats, entries):
        spid = row.spid
        old = _find_cards(self.database, {"_id": spid}).get(spid)
        observed = min(_time(entry) for entry in entries)
        listed = {name: stats[name] for name in LIST_STAT_NAMES}
        values = dict(
            id=spid,
            person_id=spid % 1_000_000,
            season_id=spid // 1_000_000,
            name=row.name,
            positions=tuple(row.listed_position_ovr),
            position_ovr=row.listed_position_ovr,
            salary=row.salary,
            stats=listed,
            left_foot=row.left_foot,
            right_foot=row.right_foot,
        )
        deadline = window(
            Resource.ABILITY,
            observed,
            at=observed,
            spid=spid,
            season=self.season_policy,
        ).policy_expires_at
        values["list_observation"] = dict(
            observed_at=observed,
            valid_until=deadline,
            source_sha256=hashlib.sha256(
                "\n".join(entry["sha256"] for entry in entries).encode()
            ).hexdigest(),
        )
        if old is not None and old.detail_observation is not None:
            same = (
                old.salary == row.salary
                and old.position_ovr == row.listed_position_ovr
                and (old.left_foot, old.right_foot) == (row.left_foot, row.right_foot)
                and all(old.stats.get(k) == v for k, v in listed.items())
            )
            for field in (
                "height",
                "weight",
                "physical",
                "dribble_skill",
                "skills",
                "nation_id",
            ):
                values[field] = getattr(old, field)
            stamp = old.detail_observation
            if same:
                values["stats"] = old.stats
            else:
                stamp = stamp.model_copy(update={"valid_until": None})
            values["detail_observation"] = stamp
        _replace(self.database, "player_card", PlayerCardDoc(**values).to_document())
        self._write_names(values["person_id"], row.name)
        self._write_season(values["season_id"])

    def _write_names(self, person_id, name):
        found = self.database["player"].find_one({"_id": person_id})
        if found is None:
            document = PlayerDoc(id=person_id, name=name)
        else:
            document = PlayerDoc.from_document(found)
            if name == document.name or name in document.aliases:
                return
            document = document.model_copy(
                update={"aliases": tuple(sorted({*document.aliases, name}))}
            )
        _replace(self.database, "player", document.to_document())

    def _write_season(self, season_id):
        if self.database["season"].find_one({"_id": season_id}) is not None:
            return
        spid = season_id * 1_000_000
        _replace(
            self.database,
            "season",
            SeasonDoc(
                id=season_id,
                volatile=self.season_policy.volatile_entry(spid) is not None,
                usable=usable_card(spid),
            ).to_document(),
        )

    def _replace_members(self, team_color, found):
        if not found:
            raise JobFailed("empty_members", team_color.id)
        rule = member_rule(team_color)
        if rule == "whole_season":
            field, key = "season_id", lambda spid: spid // 1_000_000
        else:
            field, key = "person_id", lambda spid: spid % 1_000_000
        wanted = sorted({key(spid) for spid in found})
        groups = {}
        for spid in _find_cards(self.database, {field: {"$in": wanted}}):
            groups.setdefault(key(spid), set()).add(spid)
        members = compress_members(team_color.id, found, groups, rule=rule)
        collection = self.database["team_color_member"]
        keys = set()
        # 새 항목을 먼저 쓰고 남은 것을 지운다. 읽는 쪽이 빈 소속을 보지 않는다.
        for member in members:
            key = dict(
                team_color_id=member.team_color_id,
                basis=member.basis,
                ref_id=member.ref_id,
            )
            keys.add((member.basis, member.ref_id))
            collection.replace_one(key, member.to_document(), upsert=True)
        for stored in list(collection.find({"team_color_id": team_color.id})):
            if (stored["basis"], stored["ref_id"]) not in keys:
                collection.delete_one({"_id": stored["_id"]})
        observed = min(stamp[0] for stamp in found.values())
        deadline = window(
            Resource.TEAM_COLOR, observed, at=observed, season=self.season_policy
        ).policy_expires_at
        updated = team_color.model_copy(
            update=dict(
                members_observed_at=observed,
                members_valid_until=deadline,
            )
        )
        _replace(self.database, "team_color", updated.to_document())


def fetch_detail(database, send, spid, *, season_policy, now):
    """카드 한 장의 상세를 받아 저장한다. 목록 값과 다르면 그 카드를 만료시킨다."""
    card = _find_cards(database, {"_id": spid}).get(spid)
    if card is None:
        raise JobFailed("unknown_card", str(spid))
    deadline = list_deadline(card, season_policy)
    if deadline is None or now >= deadline:
        raise JobFailed("list_expired", str(spid))
    body, entry = send(
        ABILITY_URL, ability_form(spid, 5), "ability", spid=spid, level=5
    )
    context = ParseContext(
        batch_id=BATCH_ID,
        source="nexon_web",
        observed_at=entry["observed_at"],
        delete_after=None,
        spid=spid,
        reinforce_level=5,
        version=entry["sha256"],
    )
    try:
        parsed = parse_ability(body, context)
    except ParseError as error:
        raise AbnormalResponse(f"{spid}: {error}") from None
    seen = parsed.card
    feet = (seen.left_foot, seen.right_foot)
    if (
        parsed.salary.salary != card.salary
        or any(seen.stats.get(k) != card.stats.get(k) for k in LIST_STAT_NAMES)
        or (None not in feet and feet != (card.left_foot, card.right_foot))
    ):
        expire_card(database, card)
        raise JobFailed("list_changed", str(spid))
    values = card.model_dump(by_alias=True)
    values.update(
        stats=seen.stats,
        height=seen.height,
        weight=seen.weight,
        physical=seen.physical,
        dribble_skill=seen.dribble_skill,
        skills=seen.skills,
        nation_id=nation_flag(body),
        detail_observation=dict(
            observed_at=entry["observed_at"],
            # 상세 값의 기한은 같은 카드의 목록 값과 같다.
            valid_until=deadline,
            source_sha256=entry["sha256"],
        ),
    )
    _replace(database, "player_card", PlayerCardDoc(**values).to_document())
