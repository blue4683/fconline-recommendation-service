"""출처별 삭제(FP-6)를 합성 두 출처의 임시 자료와 메모리 DB 대역으로 검증한다."""

import json
from datetime import datetime, timezone

import pytest
from test_load_observed import FakeCollection, FakeDatabase

from FRS.ops.purge import PurgeRefused, inventory, main, purge
from FRS.utils.db.load_observed import LOAD_LOG

NOW = datetime(2027, 1, 2, tzinfo=timezone.utc)
WEB_RUN, API_RUN, MIXED = "real-data-web", "api-sample", "stage-mixed"


class Collection(FakeCollection):
    def distinct(self, field, selector):
        return sorted({d[field] for d in self.find(selector)})


class Database(FakeDatabase):
    def __missing__(self, name):
        self[name] = Collection()
        return self[name]


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = content if isinstance(content, str) else json.dumps(content)
    path.write_text(text, encoding="utf-8", newline="\n")


def rows(*sources):
    return "".join(json.dumps(dict(source=s, spid=1)) + "\n" for s in sources)


@pytest.fixture
def root(tmp_path):
    for run_id, sources in (
        (WEB_RUN, ["nexon_web"]),
        (API_RUN, ["nexon_api"]),
        (MIXED, ["nexon_web", "nexon_api"]),
    ):
        write(tmp_path / "data/raw" / run_id / "manifest.json", {"run_id": run_id})
        write(
            tmp_path / "data/processed" / run_id / "player_card.jsonl", rows(*sources)
        )
    for name, run_id in (("release-web", WEB_RUN), ("release-api", API_RUN)):
        write(
            tmp_path / "data/releases" / f"{name}.json",
            {"resources": {"player_card": {"run_id": run_id, "sha256": "0"}}},
        )
    write(
        tmp_path / "data/reference/search-page/manifest.json",
        {"url": "https://fconline.nexon.com/datacenter/index"},
    )
    write(
        tmp_path / "data/reference/spid/manifest.json",
        {"url": "https://open.api.nexon.com/static/fconline/meta/spid.json"},
    )
    write(tmp_path / "data/templates/form.json", {})
    write(tmp_path / f"backups/{WEB_RUN}.dump", "web")
    write(tmp_path / "backups/everything.dump", "?")
    write(tmp_path / "artifacts/models/web-model/run.json", {"batches": [WEB_RUN]})
    write(tmp_path / "artifacts/models/api-model/run.json", {"batches": [API_RUN]})
    write(tmp_path / "artifacts/benchmarks/one/report.json", {})
    return tmp_path


def database():
    found = Database()
    found["player_card"].insert_many(
        [
            dict(source="nexon_web", batch_id=WEB_RUN),
            dict(source="nexon_api", batch_id=API_RUN),
        ]
    )
    for run_id in (WEB_RUN, API_RUN):
        found[LOAD_LOG].insert_one(dict(run_id=run_id))
    return found


def files(root):
    return sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and "purge-reports" not in p.parts
    )


def test_the_default_only_lists_what_would_be_deleted(root):
    before, db = files(root), database()
    report = purge(root, "nexon_web", database=db, clock=lambda: NOW)
    assert report["executed"] is False and report["status"] == "planned"
    assert [t["path"] for t in report["targets"]] == [
        f"data/raw/{WEB_RUN}",
        f"data/processed/{WEB_RUN}",
        "data/releases/release-web.json",
        "data/reference/search-page",
        f"backups/{WEB_RUN}.dump",
        "artifacts/models/web-model",
    ]
    assert all(len(t["sha256"]) == 64 and t["files"] >= 1 for t in report["targets"])
    assert report["database"]["documents"]["player_card"] == 1
    assert report["database"]["load_records"] == [WEB_RUN]
    assert files(root) == before and len(db["player_card"].documents) == 2
    assert not (root / "data/purge-reports").exists()


def test_execute_deletes_one_source_and_keeps_the_other(root):
    db = database()
    report = purge(root, "nexon_web", execute=True, database=db, clock=lambda: NOW)
    assert report["status"] == "completed"
    left = files(root)
    assert not any(WEB_RUN in path or "web-model" in path for path in left)
    assert "data/releases/release-web.json" not in left
    for kept in (
        f"data/raw/{API_RUN}/manifest.json",
        f"data/processed/{API_RUN}/player_card.jsonl",
        "data/releases/release-api.json",
        "data/reference/spid/manifest.json",
        "artifacts/models/api-model/run.json",
        "backups/everything.dump",
        f"data/processed/{MIXED}/player_card.jsonl",
    ):
        assert kept in left
    assert [d["source"] for d in db["player_card"].documents] == ["nexon_api"]
    assert [d["run_id"] for d in db[LOAD_LOG].documents] == [API_RUN]
    remaining = "\n".join(report["remaining_copies"])
    for word in (MIXED, "everything.dump", "artifacts/benchmarks", "Git 이력"):
        assert word in remaining
    saved = json.loads(open(report["report_path"], encoding="utf-8").read())
    assert (
        saved["status"] == "completed" and "AGENT_DATA_MODE" in saved["synthetic_mode"]
    )


def test_the_other_source_can_be_deleted_alone(root):
    purge(root, "nexon_api", execute=True, skip_db=True, clock=lambda: NOW)
    left = files(root)
    assert f"data/processed/{WEB_RUN}/player_card.jsonl" in left
    assert not any(API_RUN in path for path in left)
    assert "data/reference/spid/manifest.json" not in left


def test_mixed_runs_and_unknown_backups_need_explicit_flags(root):
    _, targets, runs, _ = inventory(
        root, "nexon_web", include_mixed=True, all_backups=True
    )
    assert runs == [WEB_RUN, MIXED]
    assert "everything.dump" in {path.name for _, path in targets}


def test_execute_without_a_database_needs_skip_db(root):
    before = files(root)
    with pytest.raises(PurgeRefused, match="--skip-db"):
        purge(root, "nexon_web", execute=True)
    assert files(root) == before
    with pytest.raises(PurgeRefused):
        purge(root / "data", "nexon_web")


def test_a_database_failure_keeps_the_files(root):
    db = database()

    def fail(_):
        raise RuntimeError("synthetic delete failure")

    db["player_card"].delete_many = fail
    before = files(root)
    with pytest.raises(RuntimeError):
        purge(root, "nexon_web", execute=True, database=db, clock=lambda: NOW)
    assert files(root) == before
    (saved,) = (root / "data/purge-reports").iterdir()
    assert json.loads(saved.read_text(encoding="utf-8"))["status"] == "stopped"


def test_cli_lists_without_touching_files(root, capsys):
    before = files(root)
    assert main(["--source", "nexon_web", "--root", str(root), "--skip-db"]) == 0
    assert json.loads(capsys.readouterr().out)["executed"] is False
    assert files(root) == before


def live_database():
    found = Database()
    for name in ("player_card", "card_price__previous", "crawl_job", "crawl_state"):
        found[name].insert_many([dict(_id=name)])
    return found


def test_the_web_source_also_deletes_the_live_database(root):
    live = live_database()
    planned = purge(
        root, "nexon_web", database=database(), live_database=live, clock=lambda: NOW
    )
    assert planned["live_database"]["player_card"] == 1
    assert live["player_card"].documents

    report = purge(
        root,
        "nexon_web",
        execute=True,
        database=database(),
        live_database=live,
        clock=lambda: NOW,
    )
    assert report["status"] == "completed"
    assert not any(report["live_database_after"].values())
    assert not live["player_card"].documents
    assert not live["card_price__previous"].documents
    # 중단 상태는 남긴다. 지우면 확인 없이 다시 요청하게 된다.
    assert live["crawl_state"].documents


def test_another_source_keeps_the_live_database(root):
    live = live_database()
    purge(
        root,
        "nexon_api",
        execute=True,
        database=database(),
        live_database=live,
        clock=lambda: NOW,
    )
    assert live["player_card"].documents
