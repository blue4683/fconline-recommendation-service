"""출처 하나의 수집 자료를 지운다. 설계: docs/full-collection-pipeline.md FP-6.

기본 실행은 지울 목록만 보여 주고 `--execute`가 있어야 지운다. 네트워크를 쓰지 않는다.
대상은 `data/raw`, `data/processed`, 그 실행을 쓰는 공개 묶음, `data/reference`의 받은
자료, `backups`, 그 배치로 학습한 모델, MongoDB의 문서와 적재 기록이다. 웹 출처는
live DB의 자료와 수집 작업·요청 이력도 지운다. 중단 상태(`crawl_state`)는 수집 값이 없고
지우면 확인 없이 다시 요청하게 되므로 남긴다.

출처가 섞였거나 알 수 없는 것은 지우지 않고 남아 있는 사본으로 표시한다. 섞인 실행
폴더는 `--include-mixed`, 내용을 알 수 없는 백업은 `--all-backups`가 있어야 지운다.
"""

import argparse
import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from FRS.agent.real_material import RUN_ID_PATTERN
from FRS.schema.models import DOCUMENT_MODELS, SourceKind
from FRS.utils.db.live_store import (
    DATA_COLLECTIONS,
    PREVIOUS,
    STAGING,
    live_database_name,
)
from FRS.utils.db.load_observed import LOAD_LOG

SOURCES = tuple(kind.value for kind in SourceKind)
# live DB의 문서는 모두 웹에서 온다.
LIVE_COLLECTIONS = tuple(
    name + suffix for name in DATA_COLLECTIONS for suffix in ("", STAGING, PREVIOUS)
) + ("crawl_job", "crawl_log")
REFERENCE_HOSTS = {
    "fconline.nexon.com": SourceKind.WEB.value,
    "open.api.nexon.com": SourceKind.API.value,
}
REMAINING_COPIES = (
    "README 화면 캡처(docs/images)와 Git 이력은 대상이 아닙니다.",
    "data/templates의 검색 폼 정의에는 카드 자료가 없어 남깁니다.",
)
SYNTHETIC_MODE = (
    "서비스를 합성 모드로 돌리려면 .env의 AGENT_DATA_MODE를 비우거나 synthetic으로 "
    "두고 AGENT_MATERIAL_SOURCE를 비운 뒤, AGENT_RUN_ID와 AGENT_OBSERVED_AT을 "
    "합성 값으로 지정해 다시 시작합니다. 시연은 python -m scripts.demo_agent입니다."
)


class PurgeRefused(RuntimeError):
    pass


def _json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _children(folder):
    return sorted(folder.iterdir()) if folder.is_dir() else []


def _row_sources(folder):
    """가공 행의 출처. 큰 파일은 한 줄씩 읽는다."""
    found = set()
    pattern = re.compile(rb'"source"\s*:\s*"([a-z_]+)"')
    for path in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        with path.open("rb") as handle:
            for line in handle:
                found.update(
                    m.decode() for m in pattern.findall(line) if m.decode() in SOURCES
                )
    return found


def _runs(root):
    """실행 ID별 (출처 집합, 폴더들). `real-data-*` 실행은 웹 수집기의 산출물이다."""
    folders = {}
    for name in ("data/raw", "data/processed"):
        for path in _children(root / name):
            if path.is_dir():
                folders.setdefault(path.name, []).append(path)
    runs = {}
    for run_id, paths in folders.items():
        sources = set()
        if re.fullmatch(RUN_ID_PATTERN, run_id):
            sources.add(SourceKind.WEB.value)
        sources |= _row_sources(root / "data/processed" / run_id)
        runs[run_id] = (sources, paths)
    return runs


def _model_batches(folder):
    batches = set(_json(folder / "run.json").get("batches") or ())
    batches |= set(_json(folder / "report.json").get("source_hashes") or ())
    return {value for value in batches if isinstance(value, str)}


def _relative(root, path):
    return path.relative_to(root).as_posix()


def inventory(root, source, *, include_mixed=False, all_backups=False):
    """파일 대상과 남는 것. 아무것도 바꾸지 않는다."""
    root = Path(root).resolve()
    if source not in SOURCES:
        raise PurgeRefused(f"알 수 없는 출처입니다: {source}")
    if not (root / "data").is_dir():
        raise PurgeRefused("data 폴더가 있는 저장소 루트를 --root로 지정해야 합니다.")
    targets, remaining, runs = [], [], set()

    for run_id, (sources, paths) in sorted(_runs(root).items()):
        if source in sources and (len(sources) == 1 or include_mixed):
            runs.add(run_id)
            targets += [("run", path) for path in paths]
        elif source in sources:
            others = ", ".join(sorted(sources - {source}))
            remaining += [
                f"{_relative(root, p)}: {others} 행이 섞여 남깁니다(--include-mixed)."
                for p in paths
            ]
        elif not sources:
            remaining += [
                f"{_relative(root, p)}: 출처를 알 수 없어 남깁니다." for p in paths
            ]

    for path in _children(root / "data/releases"):
        resources = _json(path).get("resources")
        used = {
            item.get("run_id")
            for item in (resources.values() if isinstance(resources, dict) else ())
            if isinstance(item, dict)
        }
        if used & runs:
            targets.append(("release", path))

    for path in _children(root / "data/reference"):
        url = _json(path / "manifest.json").get("url") if path.is_dir() else None
        found = REFERENCE_HOSTS.get(urlsplit(url).hostname) if url else None
        if found == source:
            targets.append(("reference", path))
        elif found is None:
            remaining.append(f"{_relative(root, path)}: 출처 기록이 없어 남깁니다.")

    for path in _children(root / "backups"):
        if all_backups or any(run_id in path.name for run_id in runs):
            targets.append(("backup", path))
        else:
            remaining.append(
                f"{_relative(root, path)}: 내용의 출처를 알 수 없어 "
                "남깁니다(--all-backups)."
            )

    for path in _children(root / "artifacts/models"):
        batches = _model_batches(path)
        if batches & runs:
            targets.append(("model", path))
        elif not batches:
            remaining.append(
                f"{_relative(root, path)}: 학습 배치 기록이 없어 남깁니다."
            )

    for path in _children(root / "artifacts"):
        if path.name != "models":
            remaining.append(
                f"{_relative(root, path)}: 실행 기록은 대상이 아닙니다. "
                "수집 값이 들어 있는지 확인해야 합니다."
            )

    safe = []
    for kind, path in targets:
        # 링크나 접합점이 다른 곳을 가리키면 따라가 지우지 않는다.
        if path.is_symlink() or path.resolve() != path:
            remaining.append(f"{_relative(root, path)}: 링크라서 지우지 않습니다.")
        else:
            safe.append((kind, path))
    return root, safe, sorted(runs), remaining + list(REMAINING_COPIES)


def _files(path):
    if path.is_file():
        return [path]
    return sorted(p for p in path.rglob("*") if p.is_file() and not p.is_symlink())


def _summary(root, kind, path):
    """지우기 전의 파일 수·크기와 (경로, 해시) 목록의 해시."""
    digest, size, files = hashlib.sha256(), 0, _files(path)
    for file in files:
        content = hashlib.sha256()
        with file.open("rb") as handle:
            while block := handle.read(1 << 20):
                content.update(block)
                size += len(block)
        digest.update(f"{_relative(root, file)}\0{content.hexdigest()}\n".encode())
    return dict(
        kind=kind,
        path=_relative(root, path),
        files=len(files),
        bytes=size,
        sha256=digest.hexdigest(),
    )


def database_plan(database, source, runs):
    """이 출처의 문서 수와 지울 적재 기록의 실행 ID."""
    selector = {"source": source}
    counts, batches = {}, set(runs)
    for name in DOCUMENT_MODELS:
        counts[name] = database[name].count_documents(selector)
        if counts[name]:
            batches.update(database[name].distinct("batch_id", selector))
    logs = sorted(
        run_id
        for run_id in batches
        if database[LOAD_LOG].count_documents({"run_id": run_id}, limit=1)
    )
    return dict(documents=counts, load_records=logs)


def database_purge(database, source, plan):
    for name, count in plan["documents"].items():
        if count:
            database[name].delete_many({"source": source})
    for run_id in plan["load_records"]:
        database[LOAD_LOG].delete_many({"run_id": run_id})
    return {
        name: database[name].count_documents({"source": source})
        for name in plan["documents"]
    }


def live_plan(database, source):
    if source != SourceKind.WEB.value:
        return {}
    return {name: database[name].count_documents({}) for name in LIVE_COLLECTIONS}


def live_purge(database, plan):
    for name, count in plan.items():
        if count:
            database[name].delete_many({})
    return {name: database[name].count_documents({}) for name in plan}


def purge(
    root,
    source,
    *,
    execute=False,
    database=None,
    live_database=None,
    skip_db=False,
    include_mixed=False,
    all_backups=False,
    clock=None,
):
    """`database`가 없고 `skip_db`가 아니면 지우지 않는다."""
    root, targets, runs, remaining = inventory(
        root, source, include_mixed=include_mixed, all_backups=all_backups
    )
    if execute and database is None and not skip_db:
        raise PurgeRefused(
            "MongoDB를 확인할 수 없습니다. DB를 켜거나, DB에 적재한 적이 없으면 "
            "--skip-db를 지정합니다."
        )
    now = (clock or (lambda: datetime.now(timezone.utc)))()
    report = dict(
        source=source,
        executed=execute,
        status="planned",
        created_at=now.isoformat(),
        runs=runs,
        targets=[_summary(root, kind, path) for kind, path in targets],
        database=None if database is None else database_plan(database, source, runs),
        live_database=(
            None if live_database is None else live_plan(live_database, source)
        ),
        remaining_copies=remaining,
        synthetic_mode=SYNTHETIC_MODE,
    )
    if not execute:
        return report
    if database is None:
        report["remaining_copies"].append("MongoDB는 확인하지 않았습니다(--skip-db).")
    folder = root / "data/purge-reports"
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / f"purge-{source}-{now:%Y%m%dT%H%M%S%fZ}.json"
    report["status"] = "stopped"
    try:
        # DB를 먼저 지운다. 실패하면 파일이 남아 있어 다시 실행할 수 있다.
        if database is not None:
            report["database"]["after"] = database_purge(
                database, source, report["database"]
            )
            if any(report["database"]["after"].values()):
                raise PurgeRefused("MongoDB에 지우지 못한 문서가 있습니다.")
        if live_database is not None:
            report["live_database_after"] = live_purge(
                live_database, report["live_database"]
            )
            if any(report["live_database_after"].values()):
                raise PurgeRefused("live DB에 지우지 못한 문서가 있습니다.")
        for _, path in targets:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        report["status"] = "completed"
    finally:
        output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
            newline="\n",
        )
    return dict(report, report_path=str(output))


def _local_database():
    """로컬 MongoDB 연결. 설정이 없거나 연결할 수 없으면 None이다."""
    from FRS.agent.mongo_material import local_client

    try:
        client = local_client()
        client.ping()
    except Exception:  # 주소·자격 정보를 내보내지 않는다.
        return None
    return client


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, choices=SOURCES)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--execute", action="store_true", help="목록을 실제로 지운다")
    parser.add_argument("--skip-db", action="store_true", help="MongoDB를 보지 않는다")
    parser.add_argument("--include-mixed", action="store_true")
    parser.add_argument("--all-backups", action="store_true")
    args = parser.parse_args(argv)
    client = None if args.skip_db else _local_database()
    try:
        report = purge(
            args.root,
            args.source,
            execute=args.execute,
            database=None if client is None else client.db,
            live_database=(
                None if client is None else client.client[live_database_name()]
            ),
            skip_db=args.skip_db,
            include_mixed=args.include_mixed,
            all_backups=args.all_backups,
        )
    except PurgeRefused as error:
        print(json.dumps(dict(refused=str(error)), ensure_ascii=False))
        return 1
    finally:
        if client is not None:
            client.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
