"""`frs_live` DB의 연결, 색인, 전체 교체.

전체 교체는 임시 컬렉션에 모두 쓰고 대조한 뒤 이름을 바꾼다. 쓰거나 대조하다 실패하면
기존 컬렉션은 그대로다. 이름을 바꾸다 실패하면 이미 바꾼 것을 되돌린다. 그 사이에
프로세스가 죽은 경우에는 적재를 다시 실행한다.
"""

import os

from dotenv import load_dotenv

from FRS.schema.live import LIVE_MODELS
from FRS.utils.db.client import ENV_PATH, Client, DatabaseConfig

DEFAULT_LIVE_DATABASE = "frs_live"
# 자료 컬렉션과, 수집기(PR 3)가 쓰는 상태 컬렉션
DATA_COLLECTIONS = tuple(LIVE_MODELS)
STATE_COLLECTIONS = ("crawl_job", "crawl_state", "crawl_log")
STAGING, PREVIOUS = "__staging", "__previous"
BATCH_SIZE = 5_000

# 컬렉션 → (키, 이름, 고유 여부)
INDEXES = {
    "team_color": (
        ((("kind", 1), ("type", 1)), "live_team_color_kind", False),
        ((("name", 1),), "live_team_color_name", False),
    ),
    "team_color_member": (
        (
            (("team_color_id", 1), ("basis", 1), ("ref_id", 1)),
            "live_member_unique",
            True,
        ),
        ((("basis", 1), ("ref_id", 1)), "live_member_ref", False),
    ),
    "player": (((("name", 1),), "live_player_name", False),),
    "player_card": (
        ((("person_id", 1),), "live_card_person", False),
        ((("season_id", 1),), "live_card_season", False),
    ),
    "card_price": (((("valid_until", 1),), "live_price_valid_until", False),),
    "crawl_job": (
        ((("state", 1), ("priority", 1), ("created_at", 1)), "live_job_queue", False),
    ),
}


class LiveStoreError(RuntimeError):
    pass


def live_database_name(environ=None):
    if environ is None:
        load_dotenv(ENV_PATH, override=False)
        environ = os.environ
    name = environ.get("MONGO_LIVE_DATABASE", "").strip() or DEFAULT_LIVE_DATABASE
    if name == environ.get("MONGO_DATABASE", "frs"):
        raise LiveStoreError("MONGO_LIVE_DATABASE는 MONGO_DATABASE와 달라야 합니다.")
    return name


def live_client():
    """로컬 MongoDB의 live DB 연결."""
    config = DatabaseConfig.from_env()
    if config.host not in ("127.0.0.1", "localhost", "::1"):
        raise LiveStoreError("live DB의 MongoDB는 로컬 호스트만 허용합니다.")
    return Client(live_database_name(), config=config, retry_reads=False)


def create_indexes(database, name, collection=None):
    target = database[collection or name]
    for keys, index_name, unique in INDEXES.get(name, ()):
        target.create_index(list(keys), name=index_name, unique=unique)


def _batches(documents):
    for start in range(0, len(documents), BATCH_SIZE):
        yield documents[start : start + BATCH_SIZE]


def _key(name, document):
    if name == "team_color_member":
        return (document["team_color_id"], document["basis"], document["ref_id"])
    return document["_id"]


def _verify(database, name, collection, documents):
    """쓴 문서를 다시 읽어 값 전체를 대조한다."""
    expected = {_key(name, document): document for document in documents}
    if len(expected) != len(documents):
        raise LiveStoreError(f"{name}: 같은 키의 문서가 둘 이상입니다.")
    for stored in database[collection].find({}):
        if name == "team_color_member":
            stored = {k: v for k, v in stored.items() if k != "_id"}
        if expected.pop(_key(name, stored), None) != stored:
            raise LiveStoreError(f"{name}: DB의 값이 만든 문서와 다릅니다.")
    if expected:
        raise LiveStoreError(f"{name}: DB에 없는 문서가 {len(expected)}건입니다.")


def replace_collections(database, documents):
    """컬렉션들을 통째로 바꾼다. `documents`는 컬렉션 → 문서 목록(`_id` 포함)이다."""
    unknown = set(documents) - set(DATA_COLLECTIONS)
    if unknown:
        raise LiveStoreError(f"live 자료 컬렉션이 아닙니다: {sorted(unknown)}")
    try:
        for name, rows in documents.items():
            staging = name + STAGING
            database.drop_collection(staging)
            database.create_collection(staging)
            create_indexes(database, name, staging)
            for batch in _batches(rows):
                # insert_many는 넘긴 사전에 _id를 덧붙이므로 사본을 준다.
                database[staging].insert_many([dict(row) for row in batch])
            _verify(database, name, staging, rows)
        _swap(database, list(documents))
    finally:
        for name in documents:
            database.drop_collection(name + STAGING)
    for name in STATE_COLLECTIONS:
        create_indexes(database, name)


def _swap(database, names):
    existing = set(database.list_collection_names())
    moved = []
    try:
        for name in names:
            if name in existing:
                database[name].rename(name + PREVIOUS, dropTarget=True)
            moved.append(name)
            database[name + STAGING].rename(name, dropTarget=True)
    except BaseException:
        for name in moved:
            if name in existing:
                database[name + PREVIOUS].rename(name, dropTarget=True)
            else:
                database.drop_collection(name)
        raise
    for name in names:
        database.drop_collection(name + PREVIOUS)
