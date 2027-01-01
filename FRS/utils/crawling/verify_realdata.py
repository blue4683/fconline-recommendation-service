"""완료한 실데이터 실행(`real-data-*`)의 원본·요청·분할·재파싱을 네트워크 없이 대조한다.

설계: docs/real-data-branch-design.md §8. 세 겹으로 본다.

1. manifest·원본: 시도 번호 연속, 상한·재시도 0, 같은 요청 반복 없음, 1초 간격,
   원본 해시와 보고서의 가공 해시.
2. 수집기 재생: 저장한 응답을 같은 순서로 수집기에 다시 넣어 임시 경로에서 실행하고,
   요청(주소·자원·폼)·관측 시각·분할 기록·가공 파일 바이트가 같은지 본다.
3. 독립 대조: 주 파서를 거치지 않고 원본에서 카드 ID·직접 표시 능력치를 읽어
   분할 칸의 급여 범위, 칸별 200장 미만, 카드 수, 능력치, 6~11강 파생 OVR을 대조한다.
   능력치 목록 수집(`list_stats`)은 회차별 요청 폼, 최종 칸 재사용, 18개 능력치, 양발,
   관측 시각을 원본 목록에서 다시 읽어 대조한다.

검증은 읽기 전용이다. 실행 기록·가공 파일을 고치거나 다시 만들지 않는다.
"""

import argparse
import hashlib
import json
import multiprocessing
import os
import pickle
import re
import tempfile
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bs4 import BeautifulSoup

from FRS.core.freshness import SeasonPolicy, specification
from FRS.core.reinforcement import reinforcement_delta
from FRS.schema.models import (
    CardPrice,
    CardSalary,
    PlayerCard,
    ReinforceStats,
    TeamColor,
)
from FRS.utils.crawling.ability_parser import ParseContext, keyword_map
from FRS.utils.crawling.player_list_parser import PlayerListRow, parse_player_list
from FRS.utils.crawling.realdata_catalog import (
    ABILITY_URL,
    BANDS,
    CATALOG_INDEX_FILE,
    CATALOG_URL,
    DETAIL_FIELDS,
    ELIGIBILITY_BASIS,
    LIST_CAP,
    LIST_STATS,
    LIST_VALUE_FILE,
    MIXED_ELIGIBILITY_BASIS,
    OVR_MAX,
    OVR_MIN,
    PRICE_FILES,
    PRICES_COLLECTED,
    SEASON_ELIGIBILITY_BASIS,
    ClubSpec,
    NationSpec,
    RealDataRun,
    SeasonSpec,
    ability_form,
    cell_from_description,
    list_context,
    team_ids,
    validate_run_id,
)
from FRS.utils.crawling.request_timing import SECOND_NS, SendStamp, TimedBody
from FRS.utils.crawling.verify_pilot import (
    VerificationError,
    displayed_stats,
    read_jsonl,
    require,
)

PROCESSED_FILES = (
    "player_card",
    "card_salary",
    "card_price",
    "reinforce_stats",
    "team_color",
)
ROW_ID = re.compile(rb'id="area_playerunit_([0-9]{7,9})"')
# 수집기의 국기 정규식과 독립으로 읽는다. 카드 머리의 국기만 본다.
# 수집기의 결과 없음 정규식과 따로, 표시 문구와 빈 행 표시를 각각 센다.
NO_RESULT = "검색 결과가 없습니다.".encode()
EMPTY_ROW = b'class="tr empty"'
FLAG = re.compile(rb'class="nation">\s*<img[^>]*/countries/smallflags/([0-9]+)\.png')


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _time(value):
    return datetime.fromisoformat(value)


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def timing_version(state):
    version = state.get("timing_version", 1)
    require(type(version) is int and version in (1, 2), "지원하지 않는 요청 시각 형식")
    return version


def season_policy(state, report):
    """실행 때 기록한 시즌 정책. 없으면 7일 규칙으로 끝난 실행이다."""
    recorded = state.get("freshness_policy")
    keys = ("freshness_policy_version", "freshness_policy_hash")
    if recorded is None:
        require(not any(k in report for k in keys), "신선도 정책 기록이 다릅니다")
        return None
    try:
        policy = SeasonPolicy(recorded["season_policy"])
    except (KeyError, TypeError, ValueError):
        raise VerificationError("기록한 시즌 정책을 읽을 수 없습니다") from None
    digest = specification(policy)["policy_hash"]
    require(
        recorded.get("version") == report.get(keys[0]) == 2
        and recorded.get("policy_hash") == report.get(keys[1]) == digest,
        "신선도 정책 기록이 다릅니다",
    )
    return policy


def expected_deadline(state, spid, observed):
    """수집기의 계산을 거치지 않고 기록한 정책에서 급여·능력치 기한을 구한다."""
    recorded = state.get("freshness_policy")
    if recorded is None:
        return observed + timedelta(days=7)
    policy = recorded["season_policy"]
    entry = policy["volatile"].get(str(spid // 1_000_000))
    if entry is None:
        return datetime(9999, 12, 31, tzinfo=timezone.utc)
    deadline = observed + timedelta(days=policy["volatile_max_days"])
    patched = _time(policy["last_roster_patch"] + "T00:00:00+09:00")
    if entry["trigger"] == "roster_patch" and observed < patched:
        deadline = min(deadline, patched)
    return deadline


def check_intervals(state, responses):
    version = timing_version(state)
    interval = state["min_request_interval_seconds"]
    require(type(interval) is int and interval >= 1, "요청 간격 설정이 잘못됐습니다")
    if version == 1:
        require(
            all("sent_at" not in e and "send_started_ns" not in e for e in responses),
            "기존 형식에 새 전송 시각이 섞여 있습니다",
        )
        times = [_time(e["observed_at"]) for e in responses]
        # 이미 종료한 실행의 기록·원래 허용 오차는 바꾸지 않는다.
        valid = all(
            (b - a).total_seconds() >= interval - 0.001
            for a, b in zip(times, times[1:])
        )
    else:
        for entry in responses:
            require(
                isinstance(entry.get("sent_at"), str)
                and entry["sent_at"] == entry.get("observed_at")
                and type(entry.get("send_started_ns")) is int
                and entry["send_started_ns"] >= 0,
                "전송 시작 시각이 없거나 잘못됐습니다",
            )
            try:
                sent_at = _time(entry["sent_at"])
            except ValueError:
                raise VerificationError(
                    "전송 시작 시각의 ISO 형식이 잘못됐습니다"
                ) from None
            require(
                sent_at.utcoffset() is not None, "전송 시작 시각에 시간대가 없습니다"
            )
        starts = [e["send_started_ns"] for e in responses]
        valid = all(b - a >= interval * SECOND_NS for a, b in zip(starts, starts[1:]))
    require(valid, "요청 간격이 1초보다 짧습니다")


def prices_only(state):
    return state.get("mode") == "prices_only"


# 수집기의 회차 구성·저장 이름과 따로 적어 대조한다.
ROUND_COLUMNS = (
    ("sprintspeed", "acceleration", "strength", "stamina"),
    ("finishing", "composure", "shortpassing", "crossing"),
    ("dribbling", "agility", "interceptions", "standingtackle"),
    ("marking", "headingaccuracy", "jumping", "gkreflexes"),
    ("gkdiving", "gkpositioning", "sprintspeed", "stamina"),
)
COLUMN_NAMES = dict(
    sprintspeed="speed",
    acceleration="accelartion",
    strength="struggle",
    stamina="stamina",
    finishing="goal_determination",
    composure="composure",
    shortpassing="short_pass",
    crossing="cross",
    dribbling="dribble",
    agility="agility",
    interceptions="intercept",
    standingtackle="tackle",
    marking="man-to-man_defense",
    headingaccuracy="header",
    jumping="jump",
    gkreflexes="gk_reaction_speed",
    gkdiving="gk_diving",
    gkpositioning="gk_positioning",
)


def list_stats(state):
    return state.get("mode") == LIST_STATS


def _columns(form):
    return tuple(form.get(f"strSkill{i}") for i in range(1, 5))


def expected_files(state):
    if not prices_only(state):
        return PROCESSED_FILES
    extra = (LIST_VALUE_FILE,) if state.get("list_values") else ()
    return PRICE_FILES + extra


def read_catalog_record(raw_path, state):
    """시즌 실행이 대조한 공식 카드 번호. 시즌 실행이 아니면 None이다."""
    if not state.get("seasons"):
        return None
    path = raw_path / CATALOG_INDEX_FILE
    require(path.is_file(), "공식 카드 목록 기록이 없습니다")
    require(
        _sha256(path) == state.get("catalog_index_sha256"),
        "공식 카드 목록 해시 불일치",
    )
    record = json.loads(path.read_text(encoding="utf-8"))
    requested = {str(i) for ids in state["seasons"].values() for i in ids}
    require(set(record) == requested, "공식 카드 목록의 시즌이 요청과 다릅니다")
    return {int(key): set(value) for key, value in record.items()}


# 목록 파싱이 검증 시간의 대부분이라 여러 프로세스에 나눈다(2026-12-31 실측 98%).
# 응답이 적으면 프로세스를 띄우는 시간이 더 길다.
PARALLEL_MIN_BODIES = 16
PARALLEL_MAX_WORKERS = 8


def _parse_both(body, context, independent):
    """작업 프로세스에서 주 파서와 독립 파서를 따로 실행한다.

    실패는 None으로 넘긴다. 본 검증이 같은 자리에서 직접 다시 읽고 같은 이유로 실패한다.
    결과는 pickle 바이트로 돌려준다. 읽은 객체를 그대로 모두 들고 있으면 메모리가 크게 는다.
    """
    primary = None
    if b"area_playerunit_" in body:  # 수집기는 행 없는 응답을 주 파서로 읽지 않는다.
        try:
            primary = parse_player_list(body, context)
        except Exception:
            primary = None
    rows = None
    if independent:
        try:
            rows = _list_rows(body)
        except Exception:
            rows = None
    return tuple(
        None if value is None else pickle.dumps(value, pickle.HIGHEST_PROTOCOL)
        for value in (primary, rows)
    )


def parse_ahead(state, bodies, workers=None):
    """목록 응답을 미리 읽어 (주 파서, 독립 파서) 조회 함수를 돌려준다.

    결과는 본문 해시와 읽는 조건으로만 찾는다. 없는 응답은 그 자리에서 직접 읽으므로
    작업 수는 검증 결과를 바꾸지 않는다.
    """
    jobs = {}
    for entry, body in zip(state["responses"], bodies, strict=True):
        if entry["resource"] != "player_list":
            continue
        try:
            level = int(entry["form"]["n1Strong"])
            context = list_context(state["run_id"], entry, entry["form"], level)
        except (KeyError, ValueError):
            continue  # 잘못된 기록은 재생 검증이 거부한다.
        independent = list_stats(state) and level == 5
        if not independent and b"area_playerunit_" not in body:
            continue
        jobs[entry["sha256"], context.model_dump_json()] = (body, context, independent)
    if workers is None:
        workers = min(os.cpu_count() or 1, PARALLEL_MAX_WORKERS)
        if len(jobs) < PARALLEL_MIN_BODIES:
            workers = 1
    primary, independent_rows = {}, {}
    if workers > 1 and jobs:
        # 모든 OS에서 새 인터프리터로 띄운다. fork는 부모의 스레드·상태를 그대로 복제한다.
        spawn = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=workers, mp_context=spawn) as pool:
            results = pool.map(_parse_both, *zip(*jobs.values(), strict=True))
            for key, (parsed, rows) in zip(jobs, results, strict=True):
                if parsed is not None:
                    primary[key] = parsed
                if rows is not None:
                    independent_rows[key[0]] = rows

    def parse_list(body, context):
        key = (hashlib.sha256(body).hexdigest(), context.model_dump_json())
        found = primary.get(key)
        if found is None:
            return parse_player_list(body, context)
        return pickle.loads(found)

    def list_rows(body):
        found = independent_rows.get(hashlib.sha256(body).hexdigest())
        return _list_rows(body) if found is None else pickle.loads(found)

    return parse_list, list_rows


def check_records(raw_path, processed_path):
    """1단계. manifest·원본·보고서의 형식과 해시를 대조하고 원본 본문을 돌려준다."""
    state = json.loads((raw_path / "manifest.json").read_text(encoding="utf-8"))
    report = json.loads((processed_path / "report.json").read_text(encoding="utf-8"))
    run_id = state.get("run_id")
    validate_run_id(run_id)
    require(
        raw_path.name == processed_path.name == run_id == report.get("run_id"),
        "실행 ID와 경로가 다릅니다",
    )
    require(
        state.get("mode") == report.get("mode")
        and state["status"]
        == report["status"]
        == (PRICES_COLLECTED if prices_only(state) else "completed"),
        "완료한 실행만 검증합니다",
    )
    require(timing_version(state) == timing_version(report), "요청 시각 형식 불일치")
    season_policy(state, report)
    require("pending" not in state, "결과를 모르는 요청이 남아 있습니다")
    basis = MIXED_ELIGIBILITY_BASIS if state.get("nations") else ELIGIBILITY_BASIS
    if state.get("seasons"):
        basis = SEASON_ELIGIBILITY_BASIS
    require(
        state["eligibility_basis"] == report["eligibility_basis"] == basis,
        "자격 근거가 검색 기록과 다릅니다",
    )
    require(report["auto_activation"] is False, "자동 활성화 표시가 있습니다")
    responses = state["responses"]
    require(
        state["retries"] == 0
        and state["attempts"] == report["attempts"] == len(responses)
        and 0 < len(responses) <= state["max_attempts"] == report["max_attempts"],
        "요청 수·상한·재시도 기록이 다릅니다",
    )
    require(
        [entry["attempt"] for entry in responses] == list(range(1, len(responses) + 1)),
        "시도 번호가 연속하지 않습니다",
    )
    seen = set()
    bodies = []
    for entry in responses:
        key = (entry["url"], entry["resource"], _canonical(entry["form"]))
        require(key not in seen, "같은 요청을 다시 보냈습니다")
        seen.add(key)
        require(
            entry["method"] == "POST" and entry["status_code"] == 200,
            "요청 방식·상태 기록이 다릅니다",
        )
        require(
            entry["path"].startswith(f"{entry['attempt']:04d}-{entry['resource']}-"),
            "원본 파일 이름이 시도 번호와 다릅니다",
        )
        path = (raw_path / entry["path"]).resolve()
        require(path.parent == raw_path.resolve(), "원본 경로가 실행 폴더 밖입니다")
        body = path.read_bytes()
        require(hashlib.sha256(body).hexdigest() == entry["sha256"], "원본 해시 불일치")
        bodies.append(body)
    require(
        {p.name for p in raw_path.glob("*.body")} == {e["path"] for e in responses},
        "기록에 없는 원본 파일이 있습니다",
    )
    check_intervals(state, responses)
    times = [_time(entry["observed_at"]) for entry in responses]
    require(
        _time(state["started_at"]) <= times[0]
        and times[-1] <= _time(state["finished_at"]),
        "관측 시각이 실행 시간 밖입니다",
    )
    hashes = report["processed_hashes"]
    require(
        set(hashes) == {f"{name}.jsonl" for name in expected_files(state)}
        and {p.name for p in processed_path.glob("*.jsonl")} == set(hashes),
        "가공 파일 목록이 다릅니다",
    )
    for name, digest in hashes.items():
        require(_sha256(processed_path / name) == digest, f"{name} 해시 불일치")
    return state, report, bodies


def replay(
    state,
    report,
    bodies,
    processed_path,
    *,
    positions,
    position_field,
    allow_empty_cells,
    catalog=None,
    parse_list=None,
):
    """2단계. 저장한 응답으로 수집기를 다시 실행해 요청·가공 결과가 같은지 본다."""
    responses = state["responses"]
    lists = [e for e in responses if e["resource"] == "player_list"]
    require(bool(lists) and lists[0]["url"] == CATALOG_URL, "목록 요청이 없습니다")
    template = dict(lists[0]["form"])
    ids = list(dict.fromkeys(team_ids(e["form"]) for e in lists))
    require(len(ids) == len(state["clubs"]), "클럽 기록과 목록 요청이 다릅니다")
    clubs = [_team(name, key) for name, key in zip(state["clubs"], ids, strict=True)]
    require(
        [c.name for c in clubs if c.kind == "nation"] == state.get("nations", []),
        "국가 기록과 목록 요청이 다릅니다",
    )
    # 클럽 칸의 폼은 템플릿 값을, 국가 칸의 폼은 리그·클럽 0을 쓴다. 클럽 칸에서 다시 만든다.
    first = next((e for e in lists if team_ids(e["form"])[2] == "0"), None)
    if first is not None:
        template = dict(first["form"])
    else:
        template.update(n4LeagueId="0", n4TeamId="0", n4NationId="0")
    # 지난 칸에서 시작한 실행은 첫 요청이 이미 좁은 범위일 수 있다.
    for low_key, high_key, span in narrowed_keys(state):
        template.update({low_key: str(span[0]), high_key: str(span[1])})
    seeds = None
    if "seed_cells" in state:
        named = {c.name: c for c in clubs}
        seeds = [cell_from_description(item, named) for item in state["seed_cells"]]
    holder = {}

    def clock():
        run = holder.get("run")
        if run is None:
            return _time(state["started_at"])
        pending = run.state.get("pending")
        if pending:
            return _time(responses[pending["attempt"] - 1]["observed_at"])
        done = run.state["responses"]
        return _time(done[-1]["observed_at"]) if done else _time(state["started_at"])

    def fetch(url, form, resource):
        attempt = holder["run"].state["attempts"]
        require(attempt <= len(responses), "재생이 기록보다 많은 요청을 보냅니다")
        entry = responses[attempt - 1]
        require(
            (url, resource, _canonical(form))
            == (entry["url"], entry["resource"], _canonical(entry["form"])),
            f"{attempt}번째 요청이 기록과 다릅니다",
        )
        if timing_version(state) == 2:
            return TimedBody(
                bodies[attempt - 1],
                SendStamp(_time(entry["sent_at"]), entry["send_started_ns"]),
            )
        return bodies[attempt - 1]

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = RealDataRun(
            root / "raw" / state["run_id"],
            root / "processed" / state["run_id"],
            fetch,
            run_id=state["run_id"],
            clubs=clubs,
            template=template,
            max_attempts=state["max_attempts"],
            positions=positions,
            position_field=position_field,
            allow_empty_cells=allow_empty_cells,
            prices_only=prices_only(state),
            split_ovr=state.get("split_ovr", False),
            split_detail=state.get("split_detail", False),
            list_stats=list_stats(state),
            clock=clock,
            timing_version=timing_version(state),
            season_policy=season_policy(state, report),
            catalog=catalog,
            salary_range=state.get("salary_range"),
            parse_list=parse_list,
            list_values=state.get("list_values", False),
            cells=seeds,
            cells_from=state.get("cells_from", ()),
        )
        holder["run"] = run
        replayed = run.execute()
        require(
            replayed["status"] == state["status"],
            f"재생이 멈췄습니다: {replayed['stop_reason']}",
        )
        require(
            _canonical(run.state["responses"]) == _canonical(responses),
            "재생한 요청·관측 기록이 다릅니다",
        )
        # 가격 충돌 기록이 생기기 전 실행(예: real-data-20261021-b)은 충돌 0건으로 본다.
        defaults = dict(price_conflicts=[])
        for key in ("split_log", "truncated_cells", "salary_parity", "price_conflicts"):
            require(
                _canonical(run.state.get(key, defaults.get(key)))
                == _canonical(state.get(key, defaults.get(key))),
                f"재생한 {key}가 다릅니다",
            )
        for key in (
            "eligibility_basis",
            "catalog_cards",
            "cards_by_club",
            "profile_cards",
            "split_cells",
            "empty_cells",
            "truncated_cells",
            "salary_parity",
            "price_conflicts",
            "processed_hashes",
            "coverage",
            "seasons",
        ):
            require(
                _canonical(replayed.get(key, 0)) == _canonical(report.get(key, 0)),
                f"재생한 보고서의 {key}가 다릅니다",
            )
        if list_stats(state):
            require(
                run.state.get("later_price_changes")
                == state.get("later_price_changes"),
                "재생한 later_price_changes가 다릅니다",
            )
            for key in ("mode", "list_stat_names", "later_price_changes"):
                require(
                    _canonical(replayed.get(key)) == _canonical(report.get(key)),
                    f"재생한 보고서의 {key}가 다릅니다",
                )
        for name in expected_files(state):
            require(
                (root / "processed" / state["run_id"] / f"{name}.jsonl").read_bytes()
                == (processed_path / f"{name}.jsonl").read_bytes(),
                f"재생한 {name}.jsonl이 다릅니다",
            )


def narrowed_keys(state):
    """지난 칸에서 시작한 실행이 나눴을 수 있는 (시작 키, 끝 키, 전체 범위)."""
    if "seed_cells" not in state:
        return
    if state.get("split_ovr"):
        yield "n4OvrMin", "n4OvrMax", (OVR_MIN, OVR_MAX)
    if state.get("split_detail"):
        for low_key, high_key, span, _ in DETAIL_FIELDS.values():
            yield low_key, high_key, span


def _team(name, key):
    league, team, nation, season = key
    if season:
        require(
            league == team == nation == "0", f"{name}: 시즌 칸에 다른 조건이 있습니다"
        )
        first, *rest = (int(i) for i in season.strip(",").split(","))
        return SeasonSpec(name, first, tuple(rest))
    if league == team == "0":
        return NationSpec(name, int(nation))
    require(nation == "0", f"{name}: 클럽 칸에 국적 조건이 있습니다")
    return ClubSpec(name, int(league), int(team))


def _club_names(state):
    lists = [e for e in state["responses"] if e["resource"] == "player_list"]
    ids = list(dict.fromkeys(team_ids(e["form"]) for e in lists))
    return dict(zip(ids, state["clubs"], strict=True))


def collapse_positions(leaves, split_rows):
    """포지션 칸은 가장 안쪽 분할이다. 나누기 전 칸의 카드가 모두 있어야 하나로 합친다.

    한 카드가 여러 포지션 칸에 나올 수 있어 칸끼리 겹치는 것은 정상이다.
    """
    groups = {}
    for cell in list(leaves):
        if cell[3] is not None:
            parent = (*cell[:3], None, *cell[4:])
            groups.setdefault(parent, set()).update(leaves.pop(cell))
    for parent, found in groups.items():
        require(
            parent in split_rows and parent not in leaves,
            f"{parent[:3]}: 포지션 칸의 나누기 전 칸 기록이 다릅니다",
        )
        require(
            split_rows[parent] <= found,
            f"{parent[:3]}: 나누기 전 칸의 카드가 포지션 칸에 없습니다",
        )
        leaves[parent] = found


def check_ovr_leaves(state, leaves, split_rows):
    """OVR로 나눈 칸: 범위가 0~200을 빈틈·겹침 없이 덮고, 카드가 겹치지 않으며,
    나눈 칸의 카드는 모두 그 범위 안의 마지막 칸에서 다시 보여야 한다."""
    groups = {}
    for cell, rows in leaves.items():
        if cell[4] is not None:
            groups.setdefault(cell[:4], []).append((cell[4], rows))
    require(
        bool(groups) <= bool(state.get("split_ovr")),
        "OVR 분할을 쓰지 않은 실행에 OVR 범위 칸이 있습니다",
    )
    for group, items in groups.items():
        items.sort()
        edge = OVR_MIN
        seen = set()
        for (low, high), rows in items:
            require(low == edge and low <= high, f"{group}: OVR 칸이 비거나 겹칩니다")
            require(not seen & rows, f"{group}: OVR 칸끼리 같은 카드가 있습니다")
            seen |= rows
            edge = high + 1
        require(edge == OVR_MAX + 1, f"{group}: OVR 범위를 다 덮지 않습니다")
    for cell, rows in split_rows.items():
        # OVR로 나누지 않은 칸(급여 범위를 나눈 칸 포함)은 여기서 볼 것이 없다.
        if cell[:4] not in groups:
            continue
        low, high = cell[4] or (OVR_MIN, OVR_MAX)
        inner = set()
        for (low2, high2), found in groups.get(cell[:4], ()):
            if low <= low2 and high2 <= high:
                inner |= found
        require(rows <= inner, f"{cell[:4]}: 나눈 OVR 칸의 카드가 아래 칸에 없습니다")


def collapse_detail(state, leaves, split_rows, index, full, name):
    """출생 연도·키로 나눈 마지막 칸을 나누기 전 칸으로 합친다. 범위가 전체를 빈틈·겹침
    없이 덮고, 카드가 겹치지 않으며, 나눈 칸의 카드가 모두 그 안에 있어야 한다."""

    def parent(cell):
        return (*cell[:index], None, *cell[index + 1 :])

    groups = {}
    for cell in list(leaves):
        if cell[index] is not None:
            groups.setdefault(parent(cell), []).append((cell[index], leaves.pop(cell)))
    require(
        bool(groups) <= bool(state.get("split_detail")),
        f"{name} 분할을 쓰지 않은 실행에 {name} 범위 칸이 있습니다",
    )
    for group, items in groups.items():
        items.sort()
        edge = full[0]
        seen = set()
        for (low, high), rows in items:
            require(
                low == edge and low <= high, f"{group}: {name} 칸이 비거나 겹칩니다"
            )
            require(not seen & rows, f"{group}: {name} 칸끼리 같은 카드가 있습니다")
            seen |= rows
            edge = high + 1
        require(edge == full[1] + 1, f"{group}: {name} 범위를 다 덮지 않습니다")
        require(group not in leaves, f"{group}: 나눈 칸이 마지막 칸에도 있습니다")
        leaves[group] = seen
    for cell, rows in split_rows.items():
        items = groups.get(parent(cell))
        if items is None:
            continue
        low, high = cell[index] or full
        inner = set()
        for (low2, high2), found in items:
            if low <= low2 and high2 <= high:
                inner |= found
        require(
            rows <= inner, f"{cell[:4]}: 나눈 {name} 칸의 카드가 아래 칸에 없습니다"
        )


def check_coverage(report, official, catalog_cards, *, partial=False):
    """보고서의 시즌별 누락·목록 밖 카드를 원본의 카드 번호로 다시 센다."""
    require(
        report["coverage"] == ("partial" if partial else "full"),
        "시즌 대조 범위 기록이 다릅니다",
    )
    for season_id, known in official.items():
        collected = {s for s in catalog_cards if s // 1_000_000 == season_id}
        expected = dict(official=len(known), collected=len(collected))
        if not partial:
            expected["missing"] = sorted(known - collected)
        expected["unlisted"] = sorted(collected - known)
        require(
            report["seasons"][str(season_id)] == expected,
            f"{season_id}: 시즌 카드 대조 기록이 다릅니다",
        )


def check_independently(
    state,
    report,
    bodies,
    processed_path,
    position_field,
    allow_empty_cells=False,
    catalog_record=None,
    list_rows=None,
):
    """3단계. 주 파서 없이 원본에서 읽은 값으로 분할·카드·능력치·파생을 대조한다."""
    names = _club_names(state)

    def logged(item):
        # 범위는 그 조건으로 나눈 칸의 기록에만 있다. 없으면 범위 없는 칸이다.
        ranges = (
            (item[f"{name}_low"], item[f"{name}_high"])
            if f"{name}_low" in item
            else None
            for name in ("ovr", *DETAIL_FIELDS)
        )
        return (item["club"], item["low"], item["high"], item["position"], *ranges)

    split = {logged(s) for s in state["split_log"]}
    truncated = {logged(t) for t in state["truncated_cells"]}
    split_rows = {}
    leaves = {}
    catalog = set()
    memberships = set()  # (클럽 이름, spid). 여러 클럽 경력 카드는 클럽마다 하나씩
    abilities = []
    leaf_requests = []  # 최종 칸의 (요청 기록, 원본)
    lists = [e for e in state["responses"] if e["resource"] == "player_list"]
    # 포지션 칸이 아니면 폼의 포지션 값은 저장된 템플릿 값 그대로다.
    blank = lists[0]["form"].get(position_field) if position_field else None
    range_keys = [("n4OvrMin", "n4OvrMax")] + [s[:2] for s in DETAIL_FIELDS.values()]
    # 첫 요청은 나누기 전 칸이므로 그 폼의 값이 범위 없음이다.
    full = [tuple(map(lists[0]["form"].get, keys)) for keys in range_keys]
    for low_key, _, span in narrowed_keys(state):
        index = [keys[0] for keys in range_keys].index(low_key)
        full[index] = tuple(map(str, span))
    for entry, body in zip(state["responses"], bodies, strict=True):
        form = entry["form"]
        if entry["resource"] == "ability":
            abilities.append((entry, body))
            continue
        require(entry["url"] == CATALOG_URL, "목록 주소가 다릅니다")
        if form["n1Strong"] != "5":
            continue  # 11강 급여 대조 요청. 카드 목록에 넣지 않는다.
        if list_stats(state) and _columns(form) != ROUND_COLUMNS[0]:
            continue  # 2~5회차는 check_list_stats가 1회차 칸과 대조한다.
        position = form.get(position_field) if position_field else None
        if position is not None and position != blank:
            position = position.strip(",")
        ranges = []
        for keys, default in zip(range_keys, full, strict=True):
            span = tuple(map(form.get, keys))
            ranges.append(None if span == default else (int(span[0]), int(span[1])))
        cell = (
            names[team_ids(form)],
            int(form["n4SalaryMin"]),
            int(form["n4SalaryMax"]),
            None if position == blank else position,
            *ranges,
        )
        rows = set(ROW_ID.findall(body))
        if not rows and not allow_empty_cells:
            require(
                body.count(EMPTY_ROW) == 1 and body.count(NO_RESULT) == 1,
                "행 없는 목록이 결과 없음 화면이 아닙니다",
            )
        if cell in split:
            require(len(rows) == LIST_CAP, "200장이 아닌 칸을 나눴습니다")
            split_rows[cell] = rows
            continue
        require(
            len(rows) < LIST_CAP or cell in truncated,
            "200장 칸을 나누지도 잘림으로 표시하지도 않았습니다",
        )
        leaves[cell] = rows
        leaf_requests.append((entry, body))
        catalog |= {int(spid) for spid in rows}
        season = team_ids(form)[3]
        if season:
            wanted = {int(i) for i in season.strip(",").split(",")}
            require(
                {int(spid) // 1_000_000 for spid in rows} <= wanted,
                f"{cell[0]}: 요청하지 않은 시즌의 카드가 있습니다",
            )
        else:
            memberships |= {(cell[0], int(spid)) for spid in rows}
    for club in state["clubs"]:
        # 포지션으로 나눈 칸은 같은 급여 한 값을 공유하므로 급여 범위로만 덮음을 본다.
        spans = sorted({(low, high) for name, low, high, *_ in leaves if name == club})
        # 조각 실행은 기록한 급여 범위만 덮는다.
        first, last = state.get("salary_range", (BANDS[0][0], BANDS[-1][1]))
        edge = first
        for low, high in spans:
            require(low == edge and low <= high, f"{club}: 급여 칸이 비거나 겹칩니다")
            edge = high + 1
        require(edge == last + 1, f"{club}: 급여 범위를 다 덮지 않습니다")
    leaf_count = len(leaves)
    # 가장 안쪽 조건(포지션, 키, 출생 연도)부터 합친 뒤 OVR 칸을 확인한다.
    collapse_positions(leaves, split_rows)
    for index, name in ((6, "height"), (5, "birth")):
        collapse_detail(state, leaves, split_rows, index, DETAIL_FIELDS[name][2], name)
    check_ovr_leaves(state, leaves, split_rows)
    require(len(catalog) == report["catalog_cards"], "목록 카드 수가 다릅니다")
    if catalog_record is not None:
        check_coverage(report, catalog_record, catalog, partial="salary_range" in state)
    if prices_only(state):
        require(not abilities, "가격 갱신 실행에 능력치 요청이 있습니다")
        salaries = read_jsonl(processed_path / "catalog_salary.jsonl", CardSalary)
        require(
            sorted(s.spid for s in salaries) == sorted(catalog)
            and all(s.reinforce_level == 5 for s in salaries)
            and report["profile_cards"] == 0,
            "목록 급여가 목록 카드와 다릅니다",
        )
        if state.get("list_values"):
            check_list_values(state, processed_path, leaf_requests, list_rows)
    elif list_stats(state):
        require(not abilities, "능력치 목록 수집에 상세 요청이 있습니다")
        require(not truncated, "잘린 칸이 있는 실행입니다")
        check_list_stats(
            state, report, bodies, processed_path, leaf_requests, list_rows
        )
    else:
        check_profiles(report, abilities, catalog, memberships, names, processed_path)
    check_memberships_and_prices(state, report, processed_path, memberships)
    return leaf_count


def check_profiles(report, abilities, catalog, memberships, names, processed_path):
    """능력치 상세·강화 파생을 원본에서 읽은 값과 대조한다(전체 수집 실행)."""
    cards = {
        c.spid: c for c in read_jsonl(processed_path / "player_card.jsonl", PlayerCard)
    }
    require(
        [e["form"]["spid"] for e, _ in abilities] == sorted(catalog) == sorted(cards)
        and len(cards) == report["profile_cards"],
        "능력치 요청 카드가 목록 카드와 다릅니다",
    )
    labels = keyword_map()
    for entry, body in abilities:
        spid = entry["form"]["spid"]
        require(
            entry["url"] == ABILITY_URL
            and _canonical(entry["form"]) == _canonical(ability_form(spid, 5)),
            f"{spid}: 능력치 요청 폼이 다릅니다",
        )
        card = cards[spid]
        require(
            card.version == entry["sha256"]
            and card.observed_at
            == ParseContext.normalize_time(_time(entry["observed_at"]))
            and card.base_reinforce_level == 5,
            f"{spid}: 카드 출처가 원본과 다릅니다",
        )
        shown = {labels[label]: value for label, value in displayed_stats(body).items()}
        require(card.stats == shown, f"{spid}: 능력치 직접 표시 숫자와 다릅니다")
        nations = {
            int(nation)
            for (league, team, nation, _), name in names.items()
            if league == team == "0" and (name, spid) in memberships
        }
        if nations:
            flags = {int(flag) for flag in FLAG.findall(body)}
            require(flags == nations, f"{spid}: 상세 국적이 국적 검색 조건과 다릅니다")

    check_derivations(cards, processed_path)


def check_derivations(cards, processed_path):
    derived = read_jsonl(processed_path / "reinforce_stats.jsonl", ReinforceStats)
    require(len(derived) == len(cards) * 6, "6~11강 파생 행 수가 다릅니다")
    for row in derived:
        card = cards[row.spid]
        delta = reinforcement_delta(5, row.reinforce_level)
        require(
            row.baseline_reinforce_level == 5
            and row.baseline_card_version == card.version
            and row.stats_delta == {name: delta for name in card.stats}
            and row.position_ovr
            == {p: v + delta for p, v in card.position_ovr.items()},
            f"{row.spid}: {row.reinforce_level}강 파생이 강화 표와 다릅니다",
        )


def _list_rows(body):
    """주 파서 없이 목록 행의 값을 읽는다."""
    rows = {}
    for node in BeautifulSoup(body, "html.parser").select('[id^="area_playerunit_"]'):
        spid = int(node["id"].rsplit("_", 1)[1])
        require(spid not in rows, f"{spid}: 목록 행이 중복됩니다")

        def shown(element):
            return int("".join(element.find_all(string=True, recursive=False)))

        stats = node.select("[data-type]")
        feet = re.findall(
            r"L\s*([1-5])\s*-\s*R\s*([1-5])",
            " ".join(e.get_text(" ", strip=True) for e in node.select("div.foot")),
        )
        require(len(feet) == 1, f"{spid}: 양발 표시를 읽을 수 없습니다")
        rows[spid] = dict(
            name=node.select_one(".info_top .name").get_text(strip=True),
            salary=int(node.select_one(".pay").get_text(strip=True)),
            positions=[
                (
                    p.select_one(".txt").get_text(strip=True),
                    shown(p.select_one(f".skillData_{spid}")),
                )
                for p in node.select(".info_middle .position")
            ],
            feet=(int(feet[0][0]), int(feet[0][1])),
            columns=tuple(e["data-type"] for e in stats),
            values=[shown(e) for e in stats],
        )
    return rows


def check_list_stats(state, report, bodies, processed_path, leaves, list_rows=None):
    """회차별 요청 폼과 원본 목록 값으로 만든 카드를 대조한다."""
    lists = [
        (entry, body)
        for entry, body in zip(state["responses"], bodies, strict=True)
        if entry["form"]["n1Strong"] == "5"
    ]
    rounds = [
        [item for item in lists if _columns(item[0]["form"]) == columns]
        for columns in ROUND_COLUMNS
    ]
    require(
        [item for items in rounds for item in items] == lists,
        "회차 순서가 다르거나 알 수 없는 열을 요청했습니다",
    )
    read = list_rows or _list_rows
    first_rows = [read(body) for _, body in leaves]
    cards = {}  # spid -> 원본에서 모은 값
    for number, (columns, items) in enumerate(zip(ROUND_COLUMNS, rounds)):
        if number:
            require(
                [_canonical(entry["form"]) for entry, _ in items]
                == [
                    _canonical(
                        {
                            **entry["form"],
                            **{f"strSkill{i}": c for i, c in enumerate(columns, 1)},
                        }
                    )
                    for entry, _ in leaves
                ],
                f"{number + 1}회차 요청이 1회차 최종 칸과 다릅니다",
            )
        for index, (entry, body) in enumerate(items if number else leaves):
            rows = read(body) if number else first_rows[index]
            require(len(rows) < LIST_CAP, "200장 응답이 있습니다")
            require(
                set(rows) == set(first_rows[index]), "회차마다 카드 집합이 다릅니다"
            )
            for spid, row in rows.items():
                require(row["columns"] == columns, f"{spid}: 응답 열이 요청과 다릅니다")
                identity = {k: row[k] for k in ("name", "salary", "positions", "feet")}
                card = cards.setdefault(
                    spid, dict(identity=identity, stats={}, entries=[])
                )
                require(
                    card["identity"] == identity,
                    f"{spid}: 급여·포지션·OVR·양발이 응답마다 다릅니다",
                )
                for column, value in zip(columns, row["values"], strict=True):
                    require(
                        card["stats"].setdefault(COLUMN_NAMES[column], value) == value,
                        f"{spid}: {column} 값이 응답마다 다릅니다",
                    )
                if len(card["entries"]) == number:
                    card["entries"].append(entry)
    stored = {
        c.spid: c for c in read_jsonl(processed_path / "player_card.jsonl", PlayerCard)
    }
    salaries = {
        s.spid: s
        for s in read_jsonl(processed_path / "card_salary.jsonl", CardSalary)
        if s.reinforce_level == 5
    }
    require(
        sorted(stored) == sorted(salaries) == sorted(cards)
        and len(cards) == report["profile_cards"],
        "선수 카드가 목록 카드와 다릅니다",
    )
    require(
        set(report["list_stat_names"]) == set(COLUMN_NAMES.values()),
        "수집한 능력치 이름 기록이 다릅니다",
    )
    for spid, source in cards.items():
        card, salary = stored[spid], salaries[spid]
        entries = source["entries"]
        observed = ParseContext.normalize_time(
            min(_time(e["observed_at"]) for e in entries)
        )
        version = hashlib.sha256(
            "\n".join(e["sha256"] for e in entries).encode()
        ).hexdigest()
        require(
            len(entries) == len(ROUND_COLUMNS)
            and card.version == salary.version == version
            and card.observed_at == salary.observed_at == observed
            and card.valid_until
            == salary.valid_until
            == expected_deadline(state, spid, observed),
            f"{spid}: 카드 출처·관측 시각·기한이 원본과 다릅니다",
        )
        identity = source["identity"]
        require(card.stats == source["stats"], f"{spid}: 능력치가 원본과 다릅니다")
        require(
            card.name == identity["name"]
            and card.base_reinforce_level == 5
            and list(card.positions) == [p for p, _ in identity["positions"]]
            and card.position_ovr == dict(identity["positions"])
            and (card.left_foot, card.right_foot) == identity["feet"]
            and salary.salary == identity["salary"],
            f"{spid}: 이름·포지션·OVR·양발·급여가 원본과 다릅니다",
        )
        require(
            all(
                value is None
                for value in (
                    card.height,
                    card.weight,
                    card.physical,
                    card.dribble_skill,
                    card.skills,
                    card.used,
                )
            ),
            f"{spid}: 확인하지 않은 값이 채워져 있습니다",
        )
    check_derivations(stored, processed_path)


def check_list_values(state, processed_path, leaves, list_rows=None):
    """가격 실행이 남긴 목록 값을 원본에서 따로 읽은 값과 대조한다."""
    read = list_rows or _list_rows
    shown = {}  # spid -> (원본 값, 그 카드를 보여 준 응답 해시)
    for entry, body in leaves:
        for spid, row in read(body).items():
            value = (
                row["name"],
                row["salary"],
                dict(row["positions"]),
                row["feet"],
                {
                    COLUMN_NAMES[c]: v
                    for c, v in zip(row["columns"], row["values"], strict=True)
                },
            )
            known, versions = shown.setdefault(spid, (value, set()))
            require(known == value, f"{spid}: 칸마다 목록 값이 다릅니다")
            versions.add(entry["sha256"])
    path = processed_path / f"{LIST_VALUE_FILE}.jsonl"
    stored = {row.spid: row for row in read_jsonl(path, PlayerListRow)}
    require(sorted(stored) == sorted(shown), "목록 값 파일의 카드가 원본과 다릅니다")
    for spid, (value, versions) in shown.items():
        row = stored[spid]
        require(
            (
                row.name,
                row.salary,
                dict(row.listed_position_ovr),
                (row.left_foot, row.right_foot),
                dict(row.displayed_stats),
            )
            == value
            and row.version in versions
            and row.batch_id == state["run_id"]
            and not row.prices,
            f"{spid}: 저장한 목록 값이 원본과 다릅니다",
        )


def check_memberships_and_prices(state, report, processed_path, memberships):
    colors = read_jsonl(processed_path / "team_color.jsonl", TeamColor)
    require(
        {(c.name, c.spid) for c in colors} == memberships
        and len(colors) == len(memberships)
        and all(
            c.type == ("nation" if c.name in state.get("nations", []) else "club")
            for c in colors
        ),
        "클럽 자격 관측이 클럽별 목록 카드와 다릅니다",
    )
    prices = {
        (p.spid, p.reinforce_level): p
        for p in read_jsonl(processed_path / "card_price.jsonl", CardPrice)
    }
    conflicts = state.get("price_conflicts", [])
    require(
        report.get("price_conflicts", 0) == len(conflicts)
        and all(
            len(set(c["prices"])) > 1
            and prices[(c["spid"], c["reinforce_level"])].price is None
            and prices[(c["spid"], c["reinforce_level"])].status == "unknown"
            for c in conflicts
        ),
        "가격 충돌 키가 unknown으로 남지 않았습니다",
    )


def verify(
    raw_path,
    processed_path,
    *,
    positions=(),
    position_field=None,
    allow_empty_cells=False,
    workers=None,
):
    """저장한 원본으로 실행 하나를 검증한다. `workers`는 파싱 프로세스 수다."""
    raw_path, processed_path = Path(raw_path), Path(processed_path)
    state, report, bodies = check_records(raw_path, processed_path)
    official = read_catalog_record(raw_path, state)
    parse_list, list_rows = parse_ahead(state, bodies, workers)
    replay(
        state,
        report,
        bodies,
        processed_path,
        positions=tuple(positions),
        position_field=position_field,
        allow_empty_cells=allow_empty_cells,
        catalog=official,
        parse_list=parse_list,
    )
    leaves = check_independently(
        state,
        report,
        bodies,
        processed_path,
        position_field,
        allow_empty_cells=allow_empty_cells,
        catalog_record=official,
        list_rows=list_rows,
    )
    return dict(
        run_id=state["run_id"],
        verified=True,
        attempts=state["attempts"],
        list_requests=sum(e["resource"] == "player_list" for e in state["responses"]),
        ability_requests=sum(e["resource"] == "ability" for e in state["responses"]),
        **({"mode": LIST_STATS} if list_stats(state) else {}),
        leaf_cells=leaves,
        catalog_cards=report["catalog_cards"],
        profile_cards=report["profile_cards"],
        replayed_processed_files=len(expected_files(state)),
        network_requests=0,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--position-field", help="수집 때 쓴 포지션 필터 필드 이름")
    parser.add_argument("--position", action="append", default=[])
    parser.add_argument("--allow-empty-cells", action="store_true")
    parser.add_argument(
        "--workers", type=int, help="파싱 프로세스 수(기본: CPU 수, 최대 8)"
    )
    args = parser.parse_args(argv)
    try:
        result = verify(
            args.root / "data/raw" / args.run_id,
            args.root / "data/processed" / args.run_id,
            positions=args.position,
            position_field=args.position_field,
            allow_empty_cells=args.allow_empty_cells,
            workers=args.workers,
        )
    except VerificationError as error:
        print(json.dumps(dict(verified=False, reason=str(error)), ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
