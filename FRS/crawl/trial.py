"""멈춤 B의 시험 수집. 확인받은 실행 ID와 요청 상한 안에서만 보낸다.

`--execute`가 없으면 계획만 출력하고 DB에 접속하지 않는다. `CRAWL_AUTO`와 무관하다.

    python -m FRS.crawl.trial --run-id ID list --execute
    python -m FRS.crawl.trial --run-id ID collect --team ID --detail SPID --execute

`list`는 팀컬러 목록 한 쪽을 원본으로만 남긴다. `collect`는 팀컬러의 명단·가격과 카드
상세를 받아 DB에 쓰고, 게임 화면과 대조할 수 있게 요약을 남긴다.
"""

import argparse
import json
import re
from datetime import datetime, timezone

from FRS.agent.live_material import LiveMaterial
from FRS.crawl.settings import CrawlSettings
from FRS.crawl.worker import Crawler
from FRS.utils.db.live_store import live_client

# 작업 지시서의 멈춤 B 상한. 단계를 나눠 실행해도 합쳐서 센다.
LIMIT = 30
LIST_URL = "https://fconline.nexon.com/datacenter/teamcolor"
RUN_ID = re.compile(r"real-data-[a-z0-9]+(?:-[a-z0-9]+)*")
DETAIL_FIELDS = ("height", "weight", "physical", "dribble_skill", "skills")


def fetch_list(crawler):
    _, entry = crawler.send(LIST_URL, None, "metadata")
    return dict(step="list", response=entry["path"], sha256=entry["sha256"])


def collect(crawler, teams, details):
    database = crawler.database
    live = LiveMaterial(database)
    members = {team: f"members:{team}" for team in teams}
    before = {team: set(live.member_cards(team)[0]) for team in teams}
    # 상세는 카드가 있어야 하므로 명단을 모두 받은 뒤에 넣는다.
    for keys in (list(members.values()), [f"detail:{spid}" for spid in details]):
        for key in keys:
            crawler.submit(key, reason="missing")
        while keys and crawler.run_next(keys):
            pass
    report = dict(step="collect", teams={}, details={})
    for team, key in members.items():
        job = crawler.store.job(key)
        cards, _ = live.member_cards(team)
        report["teams"][team] = dict(
            state=job["state"],
            failure=job["failure"],
            requests=job["requests"]["done"],
            cards_before=len(before[team]),
            cards_after=len(cards),
            added=sorted(set(cards) - before[team]),
            removed=sorted(before[team] - set(cards)),
            names=sorted({card.name for card in cards.values()}),
        )
    for spid in details:
        job = crawler.store.job(f"detail:{spid}")
        found = database["player_card"].find_one({"_id": spid}) or {}
        report["details"][str(spid)] = dict(
            state=job["state"],
            failure=job["failure"],
            name=found.get("name"),
            missing=[
                name for name in DETAIL_FIELDS if found.get(name) in (None, [], ())
            ],
        )
    return report


def parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="python -m FRS.crawl.trial", description=__doc__
    )
    parser.add_argument("--run-id", required=True)
    steps = parser.add_subparsers(dest="step", required=True)
    listing = steps.add_parser("list", help="팀컬러 목록 1회")
    collecting = steps.add_parser("collect", help="명단·가격과 상세")
    collecting.add_argument("--team", action="append", default=[])
    collecting.add_argument("--detail", action="append", type=int, default=[])
    for step in (listing, collecting):
        step.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)
    if not RUN_ID.fullmatch(args.run_id):
        parser.error("--run-id는 real-data-... 형식입니다.")
    if args.step == "collect" and not (args.team or args.detail):
        parser.error("--team이나 --detail이 필요합니다.")
    return args


def run(args, database, settings, **crawler_options):
    crawler = Crawler(
        database,
        settings=settings,
        allow_manual=True,
        max_requests=LIMIT,
        run_id=args.run_id,
        **crawler_options,
    )
    if args.step == "list":
        report = fetch_list(crawler)
    else:
        report = collect(crawler, args.team, args.detail)
    halted = crawler.store.halted()
    report.update(
        run_id=args.run_id,
        at=crawler.clock().isoformat(),
        used=crawler.store.run_used(args.run_id),
        limit=LIMIT,
        halted=None if halted is None else halted["reason"],
    )
    folder = settings.raw_root / "trials"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    path = folder / f"{args.run_id}-{args.step}-{stamp}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report, path


def main(argv=None):
    args = parse_args(argv)
    if not args.execute:
        print(json.dumps(dict(vars(args), limit=LIMIT), ensure_ascii=False, indent=2))
        print("계획만 출력했습니다. 보내려면 --execute를 붙입니다.")
        return 0
    settings = CrawlSettings.from_env()
    with live_client() as client:
        client.ping()
        report, path = run(args, client.db, settings)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"요약 파일: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
