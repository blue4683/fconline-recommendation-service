"""`python -m FRS.crawl status` / `resume --reason "..."`. 네트워크를 쓰지 않는다."""

import argparse
import json
from datetime import datetime, timezone

from FRS.crawl.settings import CrawlSettings
from FRS.crawl.store import CrawlStore
from FRS.utils.db.live_store import live_client


def status(store, settings, at):
    halted = store.halted()
    used = store.used(at)
    jobs = {}
    for job in store.jobs.find({}):
        jobs[job["state"]] = jobs.get(job["state"], 0) + 1
    return dict(
        auto=settings.auto,
        halted=None
        if halted is None
        else dict(reason=halted["reason"], at=halted["at"].isoformat()),
        daily_limit=settings.daily_limit,
        used_today=used,
        remaining_today=max(0, settings.daily_limit - used),
        jobs=dict(sorted(jobs.items())),
    )


def run(argv, *, store, settings, at):
    parser = argparse.ArgumentParser(prog="python -m FRS.crawl", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="중단 여부, 남은 횟수, 작업 수")
    resume = commands.add_parser("resume", help="중단을 사람이 확인하고 푼다")
    resume.add_argument("--reason", required=True)
    args = parser.parse_args(argv)
    if args.command == "resume":
        halted = store.resume(args.reason, at)
        if halted is None:
            print("중단 상태가 아닙니다.")
        else:
            print(f"재개했습니다. 중단 사유: {halted['reason']}")
    print(json.dumps(status(store, settings, at), ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    settings = CrawlSettings.from_env()
    with live_client() as client:
        client.ping()
        return run(
            argv,
            store=CrawlStore(client.db),
            settings=settings,
            at=datetime.now(timezone.utc),
        )


if __name__ == "__main__":
    raise SystemExit(main())
