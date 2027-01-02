"""보관 중인 수집 자료를 `frs_live`에 적재한다(docs/db-first-recommendation.md PR 1).

기본 실행은 계획(건수)만 출력하고 `--write`가 있어야 쓴다. 네트워크를 쓰지 않으며
`data/`의 원본을 고치지 않는다. 실행 ID는 명시한 값만 읽는다(최신 자동 선택 없음).
수집기가 이미 쓴 DB(`crawl_log`가 있음)에는 적재하지 않는다. 더 새 값을 덮기 때문이다.
"""

import argparse
import hashlib
import json
import re
import time
from collections import Counter, defaultdict
from pathlib import Path

from FRS.agent.real_material import ObservedMaterial, parse_rows, read_team_colors
from FRS.api.agent_cards import SEASON_LABEL_FILE
from FRS.core.freshness import (
    UNTIL_CHANGED,
    Resource,
    load_season_policy,
    window,
)
from FRS.schema.live import (
    PRICE_LEVELS,
    CardPriceDoc,
    PlayerCardDoc,
    PlayerDoc,
    SeasonDoc,
    TeamColorDoc,
    TeamColorMember,
)
from FRS.schema.models import CardPrice, CardSalary, DataStatus, PlayerCard
from FRS.schema.scope import usable_card
from FRS.utils.crawling.realdata_catalog import LIST_STAT_NAMES, nation_flag
from FRS.utils.db.live_store import replace_collections

CARDS_RUN = "real-data-20270101-refresh-a"
MEMBERS_RUN = "real-data-20270101-clubs-all-a"
DETAIL_RUN = "real-data-20261022-b"
SEARCH_PAGE = "search-page-20261231"

# 검색 화면의 팀컬러 항목과 클럽 항목
_TEAM_COLOR = re.compile(
    r'tcboosts_(affiliation|feature|enhance) _(\d+)" data-no="\d+" '
    r"onclick=\"DataCenter\.SetTeamColorId\('\d+','teamcolorid'\);\">"
    r"<span>([^<]+)</span>"
)
_CLUB = re.compile(
    r'club_item selector_item _(\d+)" data-no="(\d+)" '
    r"onclick=\"DataCenter\.SetAbilitySearch\('\d+', 'n4TeamId'\);[^\"]*\">"
    r"<span>([^<]+)</span>"
)
_SEASON = re.compile(r'data-no="(\d+)"\s*>\s*<label for="season_[^>]*title="([^"]+)"')
_KINDS = {
    "affiliation": "affiliation",
    "feature": "feature",
    "enhance": "enhancement",
}


class LiveLoadRefused(RuntimeError):
    pass


def _rows(path, model, run_id):
    """해시를 확인한 가공 파일을 한 줄씩 읽는다."""
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            yield from parse_rows(line, model, run_id)


def read_search_page(root, name):
    """저장한 검색 화면의 팀컬러, 클럽, 시즌 이름."""
    folder = Path(root) / "data/reference" / name
    body = (folder / "index.html").read_bytes()
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if hashlib.sha256(body).hexdigest() != manifest["sha256"]:
        raise LiveLoadRefused("검색 화면의 해시가 기록과 다릅니다.")
    text = body.decode("utf-8")
    colors = {}
    for kind, number, label in _TEAM_COLOR.findall(text):
        colors[f"{_KINDS[kind]}:{number}"] = (_KINDS[kind], label.strip())
    clubs = defaultdict(set)
    for team, league, label in _CLUB.findall(text):
        clubs[label.strip()].add((league, team))
    seasons = {int(number): label for number, label in _SEASON.findall(text)}
    return colors, clubs, seasons


def _season_codes(processed, run_id):
    path = processed / run_id / SEASON_LABEL_FILE
    if not path.is_file():
        raise LiveLoadRefused("카드 실행에 시즌 코드 파일이 없습니다.")
    found = json.loads(path.read_text(encoding="utf-8"))["seasons"]
    return {int(key): value for key, value in found.items()}


def _nation_ids(root, run_id, versions):
    """상세 원본의 국기 번호. 원본이 없거나 읽지 못하면 비워 둔다."""
    folder = Path(root) / "data/raw" / run_id
    manifest = folder / "manifest.json"
    if not manifest.is_file():
        return {}
    paths = {
        entry["sha256"]: entry["path"]
        for entry in json.loads(manifest.read_text(encoding="utf-8"))["responses"]
        if entry["resource"] == "ability"
    }
    found = {}
    for version in versions:
        name = paths.get(version)
        if name is None:
            continue
        body = (folder / name).read_bytes()
        if hashlib.sha256(body).hexdigest() != version:
            raise LiveLoadRefused(f"{name}: 원본의 해시가 다릅니다.")
        if flag := nation_flag(body):
            found[version] = flag
    return found


def _salaries(processed, run_id):
    """5강 급여. 모든 강화의 급여가 같아야 읽을 때 다시 만들 수 있다."""
    five, others = {}, defaultdict(set)
    for row in _rows(processed / run_id / "card_salary.jsonl", CardSalary, run_id):
        others[row.spid].add(row.salary)
        if row.reinforce_level == 5:
            five[row.spid] = row
    differs = [k for k, row in five.items() if others[k] != {row.salary}]
    if differs:
        raise LiveLoadRefused(f"강화마다 급여가 다른 카드가 {len(differs)}장입니다.")
    return five


def _prices(processed, run_id, cards, counts):
    found = defaultdict(dict)
    for row in _rows(processed / run_id / "card_price.jsonl", CardPrice, run_id):
        level = str(row.reinforce_level)
        if level in PRICE_LEVELS and row.spid in cards:
            found[row.spid][level] = row
    documents = []
    for spid, levels in sorted(found.items()):
        rows = [levels[level] for level in PRICE_LEVELS if level in levels]
        first = min(rows, key=lambda row: row.observed_at)
        prices = {
            str(row.reinforce_level): row.price if row.status == DataStatus.OK else None
            for row in rows
        }
        deadlines = [row.valid_until for row in rows if row.valid_until is not None]
        counts["unknown_price_values"] += sum(v is None for v in prices.values())
        documents.append(
            CardPriceDoc(
                id=spid,
                prices=prices,
                observed_at=first.observed_at,
                valid_until=min(deadlines)
                if deadlines
                else window(
                    Resource.PRICE, first.observed_at, at=first.observed_at
                ).policy_expires_at,
                source_sha256=first.version,
            ).to_document()
        )
    counts["cards_without_price"] = len(cards) - len(documents)
    return documents


def _detail(processed, run_id, cards, policy, counts):
    """10월 상세 가운데 능력치 18개와 양발이 지금 목록 값과 같은 카드."""
    used, aliases = {}, defaultdict(set)
    for row in _rows(processed / run_id / "player_card.jsonl", PlayerCard, run_id):
        counts["detail_rows"] += 1
        base = cards.get(row.spid)
        if base is None:
            counts["detail_not_in_cards"] += 1
            continue
        if row.name != base.name:
            aliases[row.person_id].add(row.name)
        if policy.volatile_entry(row.spid) is not None:
            counts["detail_volatile_season"] += 1
        elif any(
            row.stats.get(name) is None or row.stats[name] != base.stats.get(name)
            for name in LIST_STAT_NAMES
        ) or (row.left_foot, row.right_foot) != (base.left_foot, base.right_foot):
            counts["detail_changed"] += 1
        else:
            used[row.spid] = row
    counts["detail_used"] = len(used)
    return used, aliases


def _card_documents(cards, salaries, details, nations):
    for spid, card in sorted(cards.items()):
        salary = salaries.get(spid)
        deadlines = [card.valid_until, salary.valid_until if salary else None]
        detail = details.get(spid)
        values = dict(
            id=spid,
            person_id=card.person_id,
            season_id=card.season_id,
            name=card.name,
            positions=card.positions,
            position_ovr=card.position_ovr,
            salary=salary.salary if salary else None,
            stats=card.stats,
            left_foot=card.left_foot,
            right_foot=card.right_foot,
            list_observation=dict(
                observed_at=card.observed_at,
                valid_until=None if None in deadlines else min(deadlines),
                source_sha256=card.version,
            ),
        )
        if detail is not None:
            values.update(
                stats=detail.stats,
                height=detail.height,
                weight=detail.weight,
                physical=detail.physical,
                dribble_skill=detail.dribble_skill,
                skills=detail.skills,
                nation_id=nations.get(detail.version),
                detail_observation=dict(
                    observed_at=detail.observed_at,
                    # 2027-01-02 사용자 결정: 이 카드들만 기한을 무기한으로 둔다.
                    valid_until=UNTIL_CHANGED,
                    source_sha256=detail.version,
                ),
            )
        yield PlayerCardDoc(**values).to_document()


def _team_colors(colors, clubs, memberships, cards, counts):
    """팀컬러 목록과 압축한 소속. 모든 카드가 소속인 선수는 한 건이 된다."""
    by_club = defaultdict(dict)
    for row in memberships:
        by_club[row.name][row.spid] = row
    counts["membership_rows"] = len(memberships)
    counts["membership_clubs"] = len(by_club)
    person_cards = defaultdict(set)
    for spid in cards:
        person_cards[spid % 1_000_000].add(spid)

    names = defaultdict(list)
    for key, (kind, label) in colors.items():
        if kind == "affiliation":
            names[label].append(key)

    documents = {
        key: dict(id=key, kind=kind, name=label)
        for key, (kind, label) in colors.items()
    }
    members = []
    for club, rows in sorted(by_club.items()):
        filters = clubs.get(club, set())
        if len(filters) != 1:
            raise LiveLoadRefused(
                f"{club}: 검색 화면의 클럽을 하나로 정할 수 없습니다."
            )
        ((league, team),) = filters
        if len(names[club]) > 1:
            raise LiveLoadRefused(f"{club}: 같은 이름의 소속 팀컬러가 둘 이상입니다.")
        # 전용 팀컬러가 없는 클럽은 단일 팀으로 만든다.
        key = names[club][0] if names[club] else f"single_club:{team}"
        entry = documents.setdefault(key, dict(id=key, kind="single_club", name=club))
        deadlines = [row.valid_until for row in rows.values()]
        entry.update(
            type="club",
            search_filter=dict(n4LeagueId=league, n4TeamId=team),
            members_observed_at=min(row.observed_at for row in rows.values()),
            members_valid_until=None if None in deadlines else min(deadlines),
        )
        persons = defaultdict(list)
        for spid, row in rows.items():
            if spid in cards:
                persons[spid % 1_000_000].append(row)
            else:
                counts["members_not_in_cards"] += 1
        for person, found in sorted(persons.items()):
            first = min(found, key=lambda row: (row.observed_at, row.spid))
            stamp = dict(
                team_color_id=key,
                observed_at=first.observed_at,
                source_sha256=first.version,
            )
            members.append(
                TeamColorMember(
                    basis="person", ref_id=person, effect="include", **stamp
                )
            )
            for spid in sorted(person_cards[person] - set(rows)):
                counts["member_exclusions"] += 1
                members.append(
                    TeamColorMember(
                        basis="card", ref_id=spid, effect="exclude", **stamp
                    )
                )
    return (
        [TeamColorDoc(**values).to_document() for values in documents.values()],
        [row.to_document() for row in members],
    )


def build_documents(
    root,
    *,
    cards_run=CARDS_RUN,
    members_run=MEMBERS_RUN,
    detail_run=DETAIL_RUN,
    search_page=SEARCH_PAGE,
    season_policy=None,
):
    """(컬렉션 → 문서, 건수). DB에 접근하지 않는다."""
    root = Path(root)
    processed = root / "data/processed"
    policy = season_policy or load_season_policy()
    counts = Counter()
    # 완료 보고서와 파일 해시를 먼저 확인한다.
    ObservedMaterial(processed, cards_run)
    ObservedMaterial(processed, detail_run)
    memberships, _ = read_team_colors(processed, members_run)
    colors, clubs, season_names = read_search_page(root, search_page)

    cards = {
        row.spid: row
        for row in _rows(
            processed / cards_run / "player_card.jsonl", PlayerCard, cards_run
        )
    }
    salaries = _salaries(processed, cards_run)
    prices = _prices(processed, cards_run, cards, counts)
    details, aliases = _detail(processed, detail_run, cards, policy, counts)
    nations = _nation_ids(root, detail_run, [row.version for row in details.values()])
    counts["detail_with_nation"] = sum(
        row.version in nations for row in details.values()
    )

    players = {}
    for card in sorted(cards.values(), key=lambda row: row.spid):
        players.setdefault(card.person_id, card.name)
    codes = _season_codes(processed, cards_run)
    team_colors, members = _team_colors(colors, clubs, memberships, cards, counts)
    documents = dict(
        team_color=team_colors,
        team_color_member=members,
        player=[
            PlayerDoc(
                id=person,
                name=name,
                aliases=tuple(sorted(aliases.get(person, set()) - {name})),
            ).to_document()
            for person, name in sorted(players.items())
        ],
        season=[
            SeasonDoc(
                id=season,
                code=codes.get(season),
                name=season_names.get(season),
                volatile=policy.volatile_entry(season * 1_000_000) is not None,
                usable=usable_card(season * 1_000_000),
            ).to_document()
            for season in sorted({card.season_id for card in cards.values()})
        ],
        player_card=list(_card_documents(cards, salaries, details, nations)),
        card_price=prices,
    )
    return documents, counts


def summarize(documents, counts):
    kinds = Counter(row["kind"] for row in documents["team_color"])
    return dict(
        documents={name: len(rows) for name, rows in documents.items()},
        team_colors=dict(sorted(kinds.items())),
        sources=dict(sorted(counts.items())),
        price_valid_until_latest=max(
            row["valid_until"] for row in documents["card_price"]
        ).isoformat(),
    )


def load(database, documents):
    if database["crawl_log"].count_documents({}, limit=1):
        raise LiveLoadRefused(
            "수집기가 이미 쓴 DB입니다. 더 새 값을 덮어쓰지 않습니다."
        )
    replace_collections(database, documents)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."), help="data/의 상위")
    parser.add_argument("--cards-run", default=CARDS_RUN)
    parser.add_argument("--members-run", default=MEMBERS_RUN)
    parser.add_argument("--detail-run", default=DETAIL_RUN)
    parser.add_argument("--search-page", default=SEARCH_PAGE)
    parser.add_argument(
        "--write", action="store_true", help="로컬 MongoDB의 live DB에 적재"
    )
    args = parser.parse_args(argv)
    started = time.monotonic()
    documents, counts = build_documents(
        args.root,
        cards_run=args.cards_run,
        members_run=args.members_run,
        detail_run=args.detail_run,
        search_page=args.search_page,
    )
    output = dict(
        summarize(documents, counts),
        written=False,
        build_seconds=round(time.monotonic() - started, 1),
    )
    if args.write:
        from FRS.utils.db.live_store import live_client

        started = time.monotonic()
        with live_client() as client:
            client.ping()
            load(client.db, documents)
        output.update(written=True, write_seconds=round(time.monotonic() - started, 1))
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
