"""명시한 로컬 MongoDB 배치를 원본 파일과 대조한 뒤 기존 Agent에 공급한다.

파일은 무결성 기준이며 반환할 관측은 DB에서 읽는다. 장애/불일치 시 파일로
대체하거나 적재·인덱스 생성·최신 선택을 하지 않는다. import/생성 시 DB I/O는 없다.
"""

import hashlib
import json

from bson.codec_options import CodecOptions
from pymongo.errors import PyMongoError

from FRS.agent.real_material import (
    CardIndex,
    ObservedMaterial,
    RealMaterialError,
    expire_patched,
)
from FRS.agent.release import is_release_id
from FRS.core.candidate_search.search import BatchSelection
from FRS.schema.models import DOCUMENT_MODELS
from FRS.utils.db.client import Client, DatabaseConfig
from FRS.utils.db.load_observed import COLLECTIONS, LOAD_LOG


def _digest(rows):
    """Mongo _id·문서 순서 외에는 typed model의 모든 값을 대조한다."""
    encoded = sorted(
        json.dumps(
            row.model_dump(mode="json"),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        for row in rows
    )
    return hashlib.sha256(json.dumps(encoded, ensure_ascii=False).encode()).hexdigest()


def local_client():
    config = DatabaseConfig.from_env()
    if config.host not in ("127.0.0.1", "localhost", "::1"):
        raise RealMaterialError("관측 Agent의 MongoDB는 로컬 호스트만 허용합니다.")
    return Client(config=config, retry_reads=False)


class MongoObservedMaterial:
    """매 load마다 연결을 닫고 원본과 같은 DB 행만 반환한다.

    시작할 때 원본에서 전체 해시와 카드별 해시를 만들고 행은 버린다. 클럽·카드 범위
    읽기는 요청한 카드의 문서만 읽어 카드별 해시와 대조한다. 묶음 ID는 자료마다 그
    원본 실행의 배치를 읽는다.
    """

    data_mode = "observed"

    def __init__(
        self, processed_root, run_id, *, client_factory=local_client, season_policy=None
    ):
        # 대조는 원본 기한으로 하고, 패치 만료는 돌려줄 때만 적용한다.
        self.season_policy = season_policy
        self._reference = ObservedMaterial(processed_root, run_id)
        self.run_id = run_id
        self._client_factory = client_factory
        source = self._reference.load(self.batches)
        self._counts = {COLLECTIONS[key]: len(rows) for key, rows in source.items()}
        self._digests = {key: _digest(rows) for key, rows in source.items()}
        index = CardIndex(source)
        self._members = {name: frozenset(v) for name, v in index.members.items()}
        # 카드별 (행 수, 해시). 원본 파일이 기준이며 DB의 기록을 믿지 않는다.
        self._cards = {
            key: {spid: (len(rows), _digest(rows)) for spid, rows in found.items()}
            for key, found in index.by_spid.items()
        }
        self._reference.forget_rows()
        self._hashes = dict(self._reference.report["processed_hashes"])
        self._report_digest = hashlib.sha256(
            self._reference.manifest_path.read_bytes()
        ).hexdigest()

    @property
    def batches(self):
        return self._reference.batches

    @property
    def material_id(self):
        return self._reference.material_id

    @property
    def path(self):
        return self._reference.path

    def _log(self, database, run_id):
        with database[LOAD_LOG].find({"run_id": run_id}).limit(2) as cursor:
            logs = list(cursor)
        if len(logs) != 1:
            raise RealMaterialError("명시한 실행의 단일 적재 기록이 필요합니다.")
        counts = logs[0].get("counts")
        if not isinstance(counts, dict) or any(
            type(value) is not int for value in counts.values()
        ):
            raise RealMaterialError("DB 적재 기록이 원본 계약과 다릅니다.")
        return logs[0]

    def _audit(self, database):
        if not is_release_id(self.run_id):
            record = self._log(database, self.run_id)
            if (
                record.get("material_id") != self.material_id
                or record.get("processed_hashes") != self._hashes
                or record["counts"] != self._counts
            ):
                raise RealMaterialError("DB 적재 기록이 원본 계약과 다릅니다.")
            return
        records = {}
        for name, (run_id, _, digest) in self._reference.sources.items():
            if run_id not in records:
                records[run_id] = self._log(database, run_id)
            record = records[run_id]
            hashes = record.get("processed_hashes")
            if (
                not isinstance(hashes, dict)
                or hashes.get(f"{name}.jsonl") != digest
                or record["counts"].get(name) != self._counts[name]
            ):
                raise RealMaterialError("DB 적재 기록이 묶음의 원본과 다릅니다.")

    def _check(self, batches):
        if not isinstance(batches, BatchSelection):
            raise TypeError("자료 종류별 BatchSelection을 명시해야 합니다.")
        if BatchSelection.model_validate(batches.model_dump()) != self.batches:
            raise RealMaterialError("명시한 배치가 이 실행과 일치하지 않습니다.")
        if (
            hashlib.sha256(self._reference.manifest_path.read_bytes()).hexdigest()
            != self._report_digest
        ):
            raise RealMaterialError("시작 후 원본 보고서가 변경됐습니다.")
        self._reference.verify_hashes()

    def _rows(self, database, key, selector, limit):
        """정상/기한 필터로 unknown·충돌·만료 행을 숨기지 않는다."""
        name = COLLECTIONS[key]
        model = DOCUMENT_MODELS[name]
        selector = {"batch_id": getattr(self.batches, name), **selector}
        with database[name].find(selector).limit(limit) as cursor:
            return tuple(model.from_document(doc) for doc in cursor)

    def _read(self, batches, query):
        self._check(batches)
        try:
            with self._client_factory() as client:
                database = client.db.with_options(
                    codec_options=CodecOptions(tz_aware=True)
                )
                self._audit(database)
                result = query(database)
                self._audit(database)
                return expire_patched(result, self.season_policy)
        except PyMongoError:
            # 드라이버 예외의 주소/자격 정보는 외부에 전달하지 않는다. 재시도 없음.
            raise RealMaterialError("로컬 관측 DB를 읽을 수 없습니다.") from None

    def load(self, batches: BatchSelection) -> dict:
        def query(database):
            result = {}
            for key, name in COLLECTIONS.items():
                rows = self._rows(database, key, {}, self._counts[name] + 1)
                if (
                    len(rows) != self._counts[name]
                    or _digest(rows) != self._digests[key]
                ):
                    raise RealMaterialError("DB 관측이 원본 행과 다릅니다.")
                result[key] = rows
            return result

        return self._read(batches, query)

    def _scoped(self, database, spids):
        ordered = sorted(spids)
        result = {}
        for key in COLLECTIONS:
            expected = self._cards[key]
            total = sum(expected.get(spid, (0,))[0] for spid in ordered)
            found = {}
            rows = self._rows(database, key, {"spid": {"$in": ordered}}, total + 1)
            for row in rows:
                found.setdefault(row.spid, []).append(row)
            if len(rows) != total or any(
                (len(found[spid]), _digest(found[spid])) != expected.get(spid)
                for spid in found
            ):
                raise RealMaterialError("DB 관측이 원본 행과 다릅니다.")
            result[key] = tuple(row for spid in ordered for row in found.get(spid, ()))
        return result

    def load_teams(self, batches: BatchSelection, names) -> dict:
        def query(database):
            expected = set().union(*(self._members.get(name, ()) for name in names))
            selector = {"type": "club", "name": {"$in": sorted(names)}}
            limit = sum(len(self._members.get(name, ())) for name in names)
            rows = self._rows(database, "team_colors", selector, 2 * limit + 1)
            # 소속이 늘거나 줄었으면 읽을 카드부터 달라지므로 먼저 확인한다.
            if {row.spid for row in rows} != expected:
                raise RealMaterialError("DB 소속 카드가 원본과 다릅니다.")
            return self._scoped(database, expected)

        return self._read(batches, query)

    def load_cards(self, batches: BatchSelection, spids) -> dict:
        return self._read(batches, lambda database: self._scoped(database, set(spids)))
