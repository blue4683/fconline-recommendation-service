"""팀컬러 분류, 검색 조건, 소속 저장 방식과 시험 수집 명령."""

# test_crawl의 fixture를 인자 이름으로 다시 쓴다.
# ruff: noqa: F811

from datetime import datetime, timezone

import pytest
from test_crawl import (  # noqa: F401
    CARDS,
    TEAM,
    Harness,
    Site,
    database,
    settings,
)

from FRS.agent.live_material import LiveMaterial
from FRS.core.membership import compress_members, member_rule
from FRS.crawl.trial import LIMIT, LIST_URL, main, parse_args, run
from FRS.schema.live import TeamColorDoc
from FRS.utils.crawling.realdata_catalog import TeamColorSpec
from FRS.utils.crawling.team_color_catalog import affiliation_type, search_filter

CLUBS = {"가팀": {("13", "9")}, "울산 HD FC": {("83", "1473")}}
AT = datetime(2027, 1, 2, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("number", "name", "expected"),
    [
        (2020, "호주", "nation"),
        (1001, "가팀", "club"),
        (1034, "울산 현대", "club"),
        (40102, "스페치아", "club"),
        (40154, "ICON", "class"),
    ],
)
def test_affiliations_are_split_into_nation_club_and_class(number, name, expected):
    assert affiliation_type(number, name, CLUBS) == expected


def test_clubs_use_the_club_filter_and_the_rest_the_team_color_filter():
    assert search_filter("affiliation", 1034, "울산 현대", CLUBS) == dict(
        n4LeagueId="83", n4TeamId="1473"
    )
    by_id = dict(
        n4LeagueId="0",
        n4TeamId="0",
        teamcolorid="40102",
        strTeamColorCategory="affiliation",
    )
    assert search_filter("affiliation", 40102, "스페치아", CLUBS) == by_id
    feature = search_filter("feature", 30003, "더블", CLUBS)
    assert feature["strTeamColorCategory"] == "feature"
    assert search_filter("enhancement", 10001, "금빛 물결", CLUBS) is None
    with pytest.raises(ValueError):
        TeamColorSpec("이름", 1, "enhance")


def team(kind="affiliation", type="club"):
    return TeamColorDoc(id=f"{kind}:1", kind=kind, type=type, name="가")


def entries(members):
    return {(m.basis, m.ref_id, m.effect) for m in members}


def test_member_storage_depends_on_the_kind():
    assert member_rule(team()) == "person"
    assert member_rule(team(type="nation")) == "person"
    assert member_rule(team(type="class")) == "whole_season"
    assert member_rule(team("feature", None)) == "whole_person"


def test_features_and_classes_are_grouped_only_when_complete():
    stamp = (AT, "a" * 64)
    found = {100_000_001: stamp, 101_000_001: stamp, 100_000_002: stamp}
    persons = {1: {100_000_001, 101_000_001}, 2: {100_000_002, 101_000_002}}
    assert entries(
        compress_members("feature:1", found, persons, rule="whole_person")
    ) == {
        ("person", 1, "include"),
        ("card", 100_000_002, "include"),
    }
    seasons = {100: {100_000_001, 100_000_002}, 101: {101_000_001, 101_000_002}}
    assert entries(
        compress_members("affiliation:1", found, seasons, rule="whole_season")
    ) == {("season", 100, "include"), ("card", 101_000_001, "include")}


@pytest.mark.parametrize(
    ("kind", "type", "expected"),
    [
        ("feature", None, {("person", 1, "include"), ("person", 2, "include")}),
        (
            "affiliation",
            "class",
            {
                ("season", 100, "include"),
                ("season", 101, "include"),
                ("season", 300, "include"),
            },
        ),
    ],
)
def test_the_crawler_stores_members_by_kind(
    database,
    settings,
    kind,
    type,
    expected,
):
    database["team_color"].insert_one(
        TeamColorDoc(
            id=f"{kind}:7",
            kind=kind,
            type=type,
            name="나",
            search_filter=TeamColorSpec("나", 7, kind).form_ids(),
        ).to_document()
    )
    harness = Harness(database, settings)

    job = harness.run(f"members:{kind}:7")

    assert (job["state"], job["failure"]) == ("done", None)
    assert harness.site.calls[0][2]["teamcolorid"] == "7"
    stored = database["team_color_member"].find({})
    assert {(m["basis"], m["ref_id"], m["effect"]) for m in stored} == expected
    cards, _ = LiveMaterial(database).member_cards(f"{kind}:7")
    assert set(cards) == set(harness.site.cards)


def trial(database, settings, argv):
    # 첫 카드의 목록 값은 합성 상세 응답(급여 20, OVR 105)과 같다.
    harness = Harness(database, settings, Site({**CARDS, 100_000_001: (20, 105)}))
    report, path = run(
        parse_args(argv),
        database,
        settings,
        session=harness.site,
        clock=harness.time.now,
        pacer=harness.time.pacer(),
    )
    return harness, report, path


def test_the_trial_collects_and_reports(database, settings):
    argv = ["--run-id", "real-data-trial-a", "collect", "--team", TEAM]
    harness, report, path = trial(
        database, settings, [*argv, "--detail", "100000001", "--execute"]
    )

    assert path.is_file()
    assert report["used"] == len(harness.site.calls) == 18
    found = report["teams"][TEAM]
    assert (found["cards_before"], found["cards_after"]) == (0, 3)
    assert found["requests"] == 17 and len(found["names"]) == 2
    assert report["details"]["100000001"]["failure"] is None
    assert report["details"]["100000001"]["missing"] == []
    # 같은 실행 ID는 이어서 센다.
    second, again, _ = trial(database, settings, [*argv, "--execute"])
    assert again["used"] == 18 + len(second.site.calls)


def test_the_trial_never_passes_its_limit(database, settings):
    argv = ["--run-id", "real-data-trial-a", "collect", "--team", TEAM, "--execute"]
    sent = 0
    for _ in range(4):
        harness, report, _ = trial(database, settings, argv)
        sent += len(harness.site.calls)
    assert sent == report["used"] == LIMIT
    assert report["teams"][TEAM]["failure"] == "budget_exhausted"
    assert report["halted"] is None


def test_the_trial_list_step_is_one_get_kept_as_raw(database, settings):
    harness = Harness(database, settings)
    seen = []

    class Page:
        def request(self, method, url, **options):
            seen.append((method, url, options.get("data")))
            return Response()

    class Response:
        status_code, content = 200, "<div>목록</div>".encode()

        def close(self):
            pass

    report, _ = run(
        parse_args(["--run-id", "real-data-trial-a", "list", "--execute"]),
        database,
        settings,
        session=Page(),
        clock=harness.time.now,
        pacer=harness.time.pacer(),
    )

    assert seen == [("GET", LIST_URL, None)]
    assert report["used"] == 1
    assert (settings.raw_root / "2027-01-02" / report["response"]).is_file()


def test_the_trial_plans_without_execute(capsys):
    assert main(["--run-id", "real-data-trial-a", "list"]) == 0
    assert "계획만" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        parse_args(["--run-id", "abc", "list"])
    with pytest.raises(SystemExit):
        parse_args(["--run-id", "real-data-trial-a", "collect"])
