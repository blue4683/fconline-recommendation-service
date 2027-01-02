"""`frs_live` 적재를 합성 실행 자료와 메모리 DB 대역으로 검증한다."""

import copy
import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from FRS.agent.real_material import RealMaterialError
from FRS.core.freshness import UNTIL_CHANGED
from FRS.schema.live import LIVE_MODELS
from FRS.utils.crawling.realdata_catalog import LIST_STAT_NAMES
from FRS.utils.db import live_store
from FRS.utils.db.load_live import LiveLoadRefused, build_documents, load, main

CARDS, MEMBERS, DETAIL, PAGE = (
    "real-data-cards",
    "real-data-members",
    "real-data-detail",
    "search-page-x",
)
AT = datetime(2027, 1, 1, tzinfo=timezone.utc)
OLD = datetime(2026, 10, 22, tzinfo=timezone.utc)
# 시즌 100·101은 고정, 300은 변동, 110은 게임에서 쓸 수 없는 시즌이다.
A100, A101, A300, A110 = 100_000_001, 101_000_001, 300_000_001, 110_000_001
B100, B101, C100 = 100_000_002, 101_000_002, 100_000_003
SPIDS = (A100, A101, A300, A110, B100, B101, C100)
STATS = {name: 100 for name in LIST_STAT_NAMES}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def meta(run_id, spid, observed=AT, valid=UNTIL_CHANGED, version=None, status="ok"):
    return dict(
        schema_version=1,
        batch_id=run_id,
        source="nexon_web",
        observed_at=observed.isoformat(),
        delete_after=None,
        status=status,
        valid_until=None if valid is None else valid.isoformat(),
        spid=spid,
        version=version or sha(f"{run_id}-{spid}".encode()),
    )


def card(run_id, spid, name="선수", stats=None, **extra):
    values = dict(
        **meta(run_id, spid, **extra.pop("meta", {})),
        season_id=spid // 1_000_000,
        person_id=spid % 1_000_000,
        name=name,
        base_reinforce_level=5,
        positions=["ST"],
        position_ovr={"ST": 120},
        stats=stats or STATS,
        left_foot=3,
        right_foot=5,
    )
    return {**values, **extra}


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode()
    path.write_bytes(data)
    return sha(data)


def write_run(root, run_id, **files):
    folder = root / "data/processed" / run_id
    names = (
        "player_card",
        "card_salary",
        "card_price",
        "reinforce_stats",
        "team_color",
    )
    hashes = {
        f"{name}.jsonl": write_jsonl(folder / f"{name}.jsonl", files.get(name, []))
        for name in names
    }
    report = dict(
        run_id=run_id,
        status="completed",
        auto_activation=False,
        processed_hashes=hashes,
    )
    (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")
    return folder


def salary(spid, level, value=20):
    return dict(**meta(CARDS, spid), reinforce_level=level, salary=value)


def price(spid, level, value):
    unknown = value is None
    return dict(
        **meta(
            CARDS,
            spid,
            valid=None if unknown else AT + timedelta(hours=24),
            status="unknown" if unknown else "ok",
        ),
        reinforce_level=level,
        price_type="reference",
        price=value,
    )


def membership(spid, name):
    return dict(
        **meta(MEMBERS, spid, valid=AT + timedelta(days=35)), type="club", name=name
    )


def write_page(root):
    def color(kind, number, label):
        return (
            f'<a class="ability_item selector_item tcboosts_{kind} _{number}" '
            f'data-no="{number}" onclick="DataCenter.SetTeamColorId('
            f"'{number}','teamcolorid');\"><span>{label}</span></a>"
        )

    def club(team, label):
        return (
            f'<a class="club_item selector_item _{team}" data-no="31" '
            f"onclick=\"DataCenter.SetAbilitySearch('{team}', 'n4TeamId'); x();\">"
            f"<span>{label}</span></a>"
        )

    html = "\n".join(
        (
            color("affiliation", 1001, "가팀"),
            color("feature", 40018, "특성 하나"),
            color("enhance", 10002, "은빛 물결"),
            club(1, "가팀"),
            club(1745, "작은팀"),
            '<input id="season_a" data-no="100" >\n'
            '<label for="season_a" alt="A" title="시즌 A">',
        )
    ).encode()
    folder = root / "data/reference" / PAGE
    folder.mkdir(parents=True)
    (folder / "index.html").write_bytes(html)
    (folder / "manifest.json").write_text(
        json.dumps({"sha256": sha(html)}), encoding="utf-8"
    )


def write_detail(root):
    body = b'<div class="nation">\n<img src="https://x/smallflags/27.png">'
    version = sha(body)
    old = dict(observed=OLD, valid=OLD + timedelta(days=7))
    full = {**STATS, "curve": 90}

    def row(spid, name="선수", stats=full, **extra):
        return card(
            DETAIL,
            spid,
            name=name,
            stats=stats,
            meta=dict(**old, version=version if spid == A100 else None),
            height=180,
            weight=75,
            physical="보통",
            dribble_skill=4,
            skills=["칩슛 선호"],
            **extra,
        )

    write_run(
        root,
        DETAIL,
        player_card=[
            row(A100, name="옛 이름"),
            row(A101, stats={**full, "speed": 99}),  # 능력치가 바뀐 카드
            row(A300),  # 변동 시즌
            row(100_000_009),  # 지금 카드 목록에 없는 카드
        ],
    )
    raw = root / "data/raw" / DETAIL
    raw.mkdir(parents=True)
    (raw / "0001.body").write_bytes(body)
    (raw / "manifest.json").write_text(
        json.dumps(
            dict(responses=[dict(resource="ability", sha256=version, path="0001.body")])
        ),
        encoding="utf-8",
    )


def write_root(root, *, salaries=None):
    folder = write_run(
        root,
        CARDS,
        player_card=[card(CARDS, spid) for spid in SPIDS],
        card_salary=salaries
        or [salary(spid, level) for spid in SPIDS for level in (5, 6)],
        card_price=[price(A100, 5, 1000), price(A100, 6, None), price(B100, 5, 10**15)],
    )
    (folder / "season_label.json").write_text(
        json.dumps(dict(run_id=CARDS, seasons={"100": "AAA"})), encoding="utf-8"
    )
    members = root / "data/processed" / MEMBERS
    digest = write_jsonl(
        members / "team_color.jsonl",
        # 가팀: 1번 선수의 카드 하나가 빠진다. 작은팀은 전용 팀컬러가 없다.
        [membership(spid, "가팀") for spid in (A100, A101, A300)]
        + [membership(spid, "작은팀") for spid in (B100, B101)],
    )
    (members / "report.json").write_text(
        json.dumps(
            dict(
                run_id=MEMBERS,
                status="completed",
                source_mode="derived",
                derivation="merge_memberships",
                auto_activation=False,
                eligibility_basis="club_career_search",
                processed_hashes={"team_color.jsonl": digest},
            )
        ),
        encoding="utf-8",
    )
    write_page(root)
    write_detail(root)
    return root


def build(root):
    return build_documents(
        root,
        cards_run=CARDS,
        members_run=MEMBERS,
        detail_run=DETAIL,
        search_page=PAGE,
    )


@pytest.fixture
def root(tmp_path):
    return write_root(tmp_path)


class Collection:
    def __init__(self, database, name):
        self.database, self.name = database, name
        self.documents, self.indexes = [], []

    def create_index(self, keys, name, unique=False):
        self.database.existing.add(self.name)
        self.indexes.append((tuple(keys), name, unique))
        return name

    def insert_many(self, documents):
        if self.name == self.database.fail_insert:
            raise RuntimeError("synthetic insert failure")
        self.database.existing.add(self.name)
        for index, document in enumerate(documents):
            document.setdefault("_id", f"{self.name}-{len(self.documents) + index}")
        self.documents.extend(copy.deepcopy(documents))

    def find(self, selector):
        def matches(document, key, wanted):
            if isinstance(wanted, dict) and set(wanted) == {"$in"}:
                return document.get(key) in wanted["$in"]
            return document.get(key) == wanted

        return [
            copy.deepcopy(d)
            for d in self.documents
            if all(matches(d, k, v) for k, v in selector.items())
        ]

    def count_documents(self, selector, limit=0):
        found = len(self.find(selector))
        return min(found, limit) if limit else found

    def delete_many(self, selector):
        kept = [d for d in self.documents if d not in self.find(selector)]
        self.documents = kept

    def rename(self, new_name, dropTarget=False):
        if self.name == self.database.fail_rename:
            raise RuntimeError("synthetic rename failure")
        database = self.database
        assert dropTarget or new_name not in database.existing
        database.pop(self.name)
        database.existing.discard(self.name)
        self.name = new_name
        database[new_name] = self
        database.existing.add(new_name)


class Database(dict):
    def __init__(self):
        super().__init__()
        self.existing, self.fail_insert, self.fail_rename = set(), None, None

    def __missing__(self, name):
        self[name] = Collection(self, name)
        return self[name]

    def create_collection(self, name):
        self.existing.add(name)
        return self[name]

    def drop_collection(self, name):
        self.pop(name, None)
        self.existing.discard(name)

    def list_collection_names(self):
        return sorted(self.existing)

    def snapshot(self):
        """자료 컬렉션의 값. 소속의 `_id`는 DB가 만들어 비교에서 뺀다."""
        found = {}
        for name in live_store.DATA_COLLECTIONS:
            drop = {"_id"} if name == "team_color_member" else set()
            found[name] = sorted(
                (
                    {k: v for k, v in document.items() if k not in drop}
                    for document in self[name].documents
                ),
                key=repr,
            )
        return found


def by_id(documents, name):
    return {row["_id"]: row for row in documents[name]}


def test_documents_follow_the_live_contract(root):
    documents, counts = build(root)
    for name, model in LIVE_MODELS.items():
        for document in documents[name]:
            assert model.from_document(document).to_document() == document
    assert set(counts) >= {"detail_used", "member_exclusions"}


def test_only_unchanged_stable_detail_is_reused(root):
    documents, counts = build(root)
    assert counts["detail_rows"] == 4
    assert (counts["detail_used"], counts["detail_changed"]) == (1, 1)
    assert counts["detail_volatile_season"] == 1
    assert counts["detail_not_in_cards"] == 1
    cards = by_id(documents, "player_card")
    used = cards[A100]
    assert used["height"] == 180 and used["nation_id"] == 27
    assert used["stats"]["curve"] == 90 and used["name"] == "선수"
    assert used["detail_observation"]["observed_at"] == OLD
    assert used["detail_observation"]["valid_until"] == UNTIL_CHANGED
    for spid in (A101, A300, B100):
        row = cards[spid]
        assert row["detail_observation"] is None and row["height"] is None
        assert row["skills"] is None and set(row["stats"]) == set(LIST_STAT_NAMES)
    players = by_id(documents, "player")
    assert players[1] == {"_id": 1, "name": "선수", "aliases": ["옛 이름"]}


def test_membership_is_compressed_to_people_with_card_exceptions(root):
    documents, counts = build(root)
    members = {
        (row["team_color_id"], row["basis"], row["ref_id"], row["effect"])
        for row in documents["team_color_member"]
    }
    assert members == {
        ("affiliation:1001", "person", 1, "include"),
        ("affiliation:1001", "card", A110, "exclude"),
        ("single_club:1745", "person", 2, "include"),
    }
    assert counts["membership_rows"] == 5 and counts["member_exclusions"] == 1
    colors = by_id(documents, "team_color")
    assert set(colors) == {
        "affiliation:1001",
        "feature:40018",
        "enhancement:10002",
        "single_club:1745",
    }
    assert colors["affiliation:1001"]["search_filter"] == {
        "n4LeagueId": "31",
        "n4TeamId": "1",
    }
    assert colors["single_club:1745"]["type"] == "club"
    assert colors["feature:40018"]["members_observed_at"] is None


def test_salary_prices_and_seasons(root):
    documents, counts = build(root)
    cards, prices = by_id(documents, "player_card"), by_id(documents, "card_price")
    assert cards[A100]["salary"] == 20
    assert prices[A100]["prices"]["6"] is None
    assert str(prices[B100]["prices"]["5"]) == str(10**15)
    assert prices[A100]["valid_until"] == AT + timedelta(hours=24)
    # 가격이 없는 카드는 가격 문서를 만들지 않는다.
    assert set(prices) == {A100, B100} and counts["cards_without_price"] == 5
    seasons = by_id(documents, "season")
    assert seasons[100] == {
        "_id": 100,
        "code": "AAA",
        "name": "시즌 A",
        "volatile": False,
        "usable": True,
    }
    assert seasons[300]["volatile"] and not seasons[110]["usable"]


def test_salary_that_differs_by_level_is_refused(tmp_path):
    rows = [salary(spid, 5) for spid in SPIDS] + [salary(A100, 6, 21)]
    write_root(tmp_path, salaries=rows)
    with pytest.raises(LiveLoadRefused, match="급여"):
        build(tmp_path)


def test_changed_files_are_refused(root):
    path = root / "data/processed" / CARDS / "card_price.jsonl"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(RealMaterialError):
        build(root)


def test_loading_twice_gives_the_same_database(root):
    documents, _ = build(root)
    database = Database()
    load(database, documents)
    first = database.snapshot()
    load(database, build(root)[0])
    assert database.snapshot() == first
    assert {name: len(rows) for name, rows in first.items()} == {
        name: len(rows) for name, rows in documents.items()
    }
    assert not [n for n in database.existing if "__" in n]
    unique = [i for i in database["team_color_member"].indexes if i[2]]
    assert unique[0][0] == (("team_color_id", 1), ("basis", 1), ("ref_id", 1))


@pytest.mark.parametrize(
    "failure",
    (
        dict(fail_insert="card_price__staging"),
        dict(fail_rename="player__staging"),
        dict(fail_rename="player_card__staging"),
    ),
)
def test_a_failed_load_keeps_the_previous_state(root, failure):
    documents, _ = build(root)
    database = Database()
    load(database, documents)
    before = database.snapshot()
    changed = copy.deepcopy(documents)
    for row in changed["player_card"]:
        row["name"] = "새 이름"
    for row in changed["team_color"]:
        row["name"] = "새 팀컬러"
    for key, value in failure.items():
        setattr(database, key, value)
    with pytest.raises(RuntimeError, match="synthetic"):
        load(database, changed)
    assert database.snapshot() == before
    assert not [n for n in database.existing if "__" in n]


def test_a_stored_value_that_differs_is_refused(root):
    documents, _ = build(root)
    database = Database()
    original = Collection.insert_many

    def corrupt(self, rows):
        original(self, rows)
        if self.name.startswith("player_card"):
            self.documents[0]["salary"] = 99

    Collection.insert_many = corrupt
    try:
        with pytest.raises(live_store.LiveStoreError, match="다릅니다"):
            load(database, documents)
    finally:
        Collection.insert_many = original
    assert "player_card" not in database.existing


def test_a_database_the_crawler_wrote_is_not_overwritten(root):
    documents, _ = build(root)
    database = Database()
    database["crawl_log"].insert_many([{"batch_id": "live-x"}])
    with pytest.raises(LiveLoadRefused, match="수집기"):
        load(database, documents)
    assert not database["player_card"].documents


def test_cli_only_prints_the_plan_without_write(root, capsys, monkeypatch):
    def forbidden():
        raise AssertionError("계획 실행은 DB에 연결하지 않는다.")

    monkeypatch.setattr(live_store, "live_client", forbidden)
    assert (
        main(
            [
                "--root",
                str(root),
                "--cards-run",
                CARDS,
                "--members-run",
                MEMBERS,
                "--detail-run",
                DETAIL,
                "--search-page",
                PAGE,
            ]
        )
        == 0
    )
    output = json.loads(capsys.readouterr().out)
    assert output["written"] is False
    assert output["documents"]["player_card"] == len(SPIDS)
    assert output["team_colors"]["single_club"] == 1


def test_live_database_name_must_differ_from_the_observed_one():
    assert live_store.live_database_name({}) == "frs_live"
    with pytest.raises(live_store.LiveStoreError):
        live_store.live_database_name({"MONGO_LIVE_DATABASE": "frs"})
