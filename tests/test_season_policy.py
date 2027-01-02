"""시즌별 유효기간(v2)과 7일 규칙(v1)의 공존을 확인한다. 네트워크 없음."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from test_list_stats import collect as collect_list
from test_real_material import selection
from test_realdata_catalog import OBSERVED
from test_verify_realdata import collect

from FRS.agent.real_material import ObservedMaterial
from FRS.core.freshness import (
    KST,
    UNTIL_CHANGED,
    Resource,
    SeasonPolicy,
    apply_roster_patch,
    assess,
    load_season_policy,
    specification,
    window,
)
from FRS.schema.models import CardSalary, TeamColor
from FRS.utils.crawling.verify_pilot import VerificationError
from FRS.utils.crawling.verify_realdata import verify

pytestmark = pytest.mark.usefixtures("reuse_parsed_lists")

POLICY = load_season_policy()
LIVE, PL, UCL = 300_000_001, 519_000_001, 856_000_001
SEEN = datetime(2026, 11, 1, tzinfo=timezone.utc)
# 합성 실행의 관측(2026-10-21)보다 앞선 패치일. 패치 만료가 끼지 않는 경우를 본다.
LONG_AGO = "2026-01-01"


def policy(**changes):
    return SeasonPolicy({**POLICY.to_dict(), **changes})


def synthetic_volatile(**changes):
    """합성 카드의 시즌(123)을 로스터 패치 변동 시즌으로 둔다."""
    entry = dict(name="합성 LIVE", trigger="roster_patch", refresh_days=28)
    changes.setdefault("last_roster_patch", LONG_AGO)
    return policy(volatile={"123": entry}, **changes)


def test_the_shipped_policy_lists_only_the_current_pl_and_live():
    data = POLICY.to_dict()
    assert set(data["volatile"]) == {"300", "519"}
    assert data["volatile_max_days"] == data["team_color_max_days"] == 35


@pytest.mark.parametrize("resource", [Resource.SALARY, Resource.ABILITY])
@pytest.mark.parametrize("spid", [LIVE, PL])
def test_volatile_seasons_expire_exactly_after_35_days(resource, spid):
    edge = SEEN + timedelta(days=35)
    before = window(
        resource, SEEN, at=edge - timedelta(microseconds=1), spid=spid, season=POLICY
    )
    assert before.policy_expires_at == edge and not before.expired_by_policy
    assert window(resource, SEEN, at=edge, spid=spid, season=POLICY).expired_by_policy


@pytest.mark.parametrize("resource", [Resource.SALARY, Resource.ABILITY])
@pytest.mark.parametrize("spid", [UCL, 868_000_001, 325_000_001, 123_000_001])
def test_other_seasons_stay_valid_until_a_change_is_found(resource, spid):
    timing = window(
        resource, SEEN, at=SEEN + timedelta(days=3650), spid=spid, season=POLICY
    )
    assert timing.policy_expires_at == timing.refresh_due_at == UNTIL_CHANGED
    assert not timing.refresh_due and not timing.expired_by_policy


def test_team_color_lasts_35_days_and_price_stays_24_hours():
    edge = SEEN + timedelta(days=35)
    color = window(Resource.TEAM_COLOR, SEEN, at=edge, season=POLICY)
    assert color.policy_expires_at == edge and color.expired_by_policy
    assert color.refresh_due_at == SEEN + timedelta(days=28)
    price = window(Resource.PRICE, SEEN, at=SEEN, season=POLICY)
    assert price == window(Resource.PRICE, SEEN, at=SEEN)


def test_card_number_is_required_for_season_rules():
    with pytest.raises(ValueError):
        window(Resource.ABILITY, SEEN, at=SEEN, season=POLICY)


def test_a_new_roster_patch_expires_only_live_cards_and_team_colors():
    patched = policy(last_roster_patch="2026-11-10")
    moment = datetime(2026, 11, 10, tzinfo=KST)

    def expires(resource, spid, season):
        return window(
            resource, SEEN, at=SEEN, spid=spid, season=season
        ).policy_expires_at

    for resource in (Resource.SALARY, Resource.ABILITY):
        assert expires(resource, LIVE, patched) == moment
        assert expires(resource, LIVE, POLICY) == SEEN + timedelta(days=35)
        # 26 PL은 매주 갱신 대상이며 로스터 패치 만료 대상이 아니다.
        assert expires(resource, PL, patched) == SEEN + timedelta(days=35)
        assert expires(resource, UCL, patched) == UNTIL_CHANGED
    assert expires(Resource.TEAM_COLOR, UCL, patched) == moment
    # 패치 당일 관측은 패치 전 관측이 아니다.
    later = window(
        Resource.TEAM_COLOR, moment, at=moment, spid=LIVE, season=patched
    ).policy_expires_at
    assert later == moment + timedelta(days=35)


def stored(model, spid, **extra):
    return model(
        batch_id="synthetic",
        source="synthetic",
        observed_at=SEEN,
        delete_after=None,
        spid=spid,
        version="synthetic-v1",
        status="ok",
        valid_until=SEEN + timedelta(days=35),
        **extra,
    )


def test_roster_patch_only_shortens_a_stored_deadline():
    patched = policy(last_roster_patch="2026-11-10")
    moment = datetime(2026, 11, 10, tzinfo=KST)
    live = stored(CardSalary, LIVE, reinforce_level=5, salary=20)
    stable = stored(CardSalary, UCL, reinforce_level=5, salary=20)
    color = stored(TeamColor, UCL, type="club", name="가상클럽")
    assert apply_roster_patch(live, patched).valid_until == moment
    assert apply_roster_patch(color, patched).valid_until == moment
    assert apply_roster_patch(stable, patched) is stable
    assert apply_roster_patch(live, POLICY) is live
    assert live.valid_until == SEEN + timedelta(days=35)
    assert assess(live, at=moment - timedelta(seconds=1), season=patched).usable
    assert not assess(live, at=moment, season=patched).usable


def test_specification_versions_do_not_share_a_hash():
    old, new = specification(), specification(POLICY)
    assert old["version"] == 1 and new["version"] == 2
    assert old["policy_hash"] != new["policy_hash"]
    assert new["rules"]["price"] == old["rules"]["price"]
    moved = specification(policy(last_roster_patch="2026-11-10"))
    assert moved["season_policy_hash"] != new["season_policy_hash"]


@pytest.mark.parametrize(
    "changes",
    [
        {"version": 2},
        {"stable": "forever"},
        {"last_roster_patch": "곧"},
        {"volatile_max_days": 3},
        {"volatile": {"x": {"name": "a", "trigger": "roster_patch"}}},
    ],
)
def test_malformed_policies_are_rejected(changes):
    with pytest.raises(ValueError):
        policy(**changes)


def rows(processed, name):
    path = processed / f"{name}.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def deadlines(processed, name):
    return {
        datetime.fromisoformat(row["valid_until"]) - _observed(row)
        for row in rows(processed, name)
    }


def _observed(row):
    return datetime.fromisoformat(row["observed_at"])


def test_a_run_records_the_policy_and_verifies_with_it(tmp_path):
    recorded = policy(last_roster_patch=LONG_AGO)
    raw, processed, report = collect(tmp_path, season_policy=recorded)
    assert report["status"] == "completed", report
    assert report["freshness_policy_version"] == 2
    manifest = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["freshness_policy"]["season_policy"] == recorded.to_dict()
    forever = {
        datetime.fromisoformat(r["valid_until"]) for r in rows(processed, "player_card")
    }
    assert forever == {UNTIL_CHANGED}
    assert deadlines(processed, "team_color") == {timedelta(days=35)}
    assert deadlines(processed, "card_price") == {timedelta(hours=24)}
    assert verify(raw, processed)["verified"]


def test_a_volatile_season_run_expires_after_35_days(tmp_path):
    raw, processed, report = collect_list(tmp_path, season_policy=synthetic_volatile())
    assert report["status"] == "completed", report
    for name in ("player_card", "card_salary", "reinforce_stats"):
        assert deadlines(processed, name) == {timedelta(days=35)}
    assert verify(raw, processed)["verified"]


def test_a_changed_policy_record_is_rejected(tmp_path):
    raw, processed, _ = collect_list(tmp_path, season_policy=POLICY)
    assert verify(raw, processed)["verified"]
    path = raw / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["freshness_policy"]["season_policy"]["volatile_max_days"] = 40
    path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(VerificationError, match="신선도 정책"):
        verify(raw, processed)


def test_observations_before_a_patch_are_collected_with_the_patch_deadline(tmp_path):
    # 기록한 패치일이 관측보다 뒤이면 변동 시즌과 팀컬러의 기한은 패치 시각이다.
    season = synthetic_volatile(last_roster_patch="2026-10-29")
    raw, processed, report = collect_list(tmp_path, season_policy=season)
    assert report["status"] == "completed", report
    for name in ("player_card", "card_salary", "team_color"):
        assert {
            datetime.fromisoformat(r["valid_until"]) for r in rows(processed, name)
        } == {season.roster_patched_at}
    assert verify(raw, processed)["verified"]


def test_a_run_without_a_policy_keeps_seven_days(tmp_path):
    raw, processed, report = collect_list(tmp_path)
    assert "freshness_policy_version" not in report
    assert deadlines(processed, "player_card") == {timedelta(days=7)}
    assert verify(raw, processed)["verified"]


def test_only_the_serving_material_applies_a_later_roster_patch(tmp_path):
    raw, processed, _ = collect_list(tmp_path, season_policy=synthetic_volatile())
    root, run_id = processed.parent, processed.name
    day = (OBSERVED.astimezone(KST) + timedelta(days=3)).date()
    patched = synthetic_volatile(last_roster_patch=day.isoformat())
    plain = ObservedMaterial(root, run_id)
    served = ObservedMaterial(root, run_id, season_policy=patched)
    moment = patched.roster_patched_at
    before = plain.load(selection(run_id))
    after = served.load(selection(run_id))
    for key in ("cards", "salaries", "reinforcements", "team_colors"):
        assert {row.valid_until for row in after[key]} == {moment}
        assert all(row.valid_until > moment for row in before[key])
    assert after["prices"] == before["prices"]
    # 원본 파일과 검증은 그대로다.
    assert verify(raw, processed)["verified"]
