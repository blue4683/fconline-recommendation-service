"""실데이터 브랜치의 클럽 경력·국적 검색 수집기.

설계: docs/real-data-branch-design.md §4. 이 모듈은 요청 계획·분할 규칙·관측 변환·
실행 상태를 담당한다. 네트워크 전송은 주입한 `fetch`가 맡으므로 단위 테스트는
합성 응답만 쓴다. 기본 CLI 실행은 계획 출력이며 `--run`은 별도 승인 범위에서만 쓴다.

`--list-stats`는 목록의 능력치 네 열을 바꿔 다섯 번 받고 회차끼리 대조해 선수 카드를
만든다(능력치 상세 요청 0회). 그 밖의 목록 결과는 `PlayerCard`로 저장하지 않는다.

`--season`은 시즌 필터로 전체 카드를 나눠 받는다(docs/full-collection-pipeline.md FP-3).
시즌 칸은 팀컬러 소속을 만들지 않으며, 저장해 둔 공식 `spid.json`(`--catalog-index`)과
대조해 빠진 카드를 보고한다. `--salary-range`는 큰 시즌을 나눈 조각(FP-4)에 쓰며 그
실행만으로는 누락을 판단하지 않는다. `--trait`는 확인용이라 `--catalog-only`에서만 쓴다.
"""

import argparse
import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from FRS.core.freshness import Resource, load_season_policy, specification
from FRS.schema.models import (
    CardPrice,
    CardSalary,
    DataStatus,
    PlayerCard,
    ReinforceStats,
    TeamColor,
)
from FRS.schema.scope import SUPPORTED_REINFORCEMENTS
from FRS.utils.crawling.ability_parser import (
    ParseContext,
    ParsedAbility,
    ParseError,
    parse_ability,
)
from FRS.utils.crawling.player_list_parser import (
    STAT_NAMES,
    PlayerListContext,
    parse_player_list,
)
from FRS.utils.crawling.refresh_observations import (
    CATALOG_URL,
    _policy_values,
    adopt_ability,
)
from FRS.utils.crawling.request_timing import SECOND_NS, SendStartPacer, TimedBody

LIST_CAP = 200
# 포지션까지 나눠도 200장인 칸을 나누는 OVR 범위다(2026-10-22 사용자 결정 1-나). 저장된
# 공식 폼의 기본값과 같아야 하며, 범위 칸은 이 안에서 반씩 나눈다.
OVR_MIN, OVR_MAX = 0, 200
# 카드가 몰린 5강 OVR 범위다. 분할 위치를 정할 때만 쓰며 칸은 0~200을 모두 덮는다.
OVR_DENSE = (40, 120)
# OVR 한 값까지 200장인 칸을 더 나누는 조건(2026-12-31 시험 수집의 26 LIVE). 앞의 것부터
# 나눈다. 값은 (최소 필드, 최대 필드, 저장된 폼의 전체 범위, 카드가 몰린 구간)이다.
DETAIL_FIELDS = dict(
    birth=("n4BirthYearMin", "n4BirthYearMax", (1900, 2010), (1980, 2010)),
    height=("n4HeightMin", "n4HeightMax", (140, 250), (165, 200)),
)
BANDS = ((4, 20), (21, 25), (26, 30), (31, 35), (36, 99))
SALARY_MIN, SALARY_MAX = BANDS[0][0], BANDS[-1][1]
ABILITY_URL = "https://fconline.nexon.com/datacenter/PlayerAbility"
ELIGIBILITY_BASIS = "club_career_search"
# 국가 팀컬러는 국적 검색 결과를 자격 근거로 쓴다(2026-10-22 사용자 결정). 클럽만 담은
# 실행은 기존 근거 문자열을 그대로 써서 이전 실행의 재생·검증 결과가 바뀌지 않게 한다.
MIXED_ELIGIBILITY_BASIS = "club_career_and_nationality_search"
# 시즌 검색은 어느 팀의 소속인지 알려 주지 않는다.
SEASON_ELIGIBILITY_BASIS = "season_search_without_membership"
# 실행이 대조한 공식 카드 번호를 원본 폴더에 남기는 파일이다.
CATALOG_INDEX_FILE = "catalog_index.json"
TRAIT_FIELD = "strTrait1"
# 공식 목록의 결과 없음 화면(2026-10-22 real-data-20261022-measure-b 66번째 응답에서 확인).
# 이 구조 하나만 빈 칸으로 인정하고, 행도 이 구조도 없는 응답은 멈춘다.
EMPTY_LIST = re.compile(
    r'<div class="tr empty">\s*<span class="txt">\s*검색 결과가 없습니다\.\s*</span>\s*</div>'.encode()
)
NATION_FLAG = re.compile(
    rb'<div class="nation">\s*<img src="[^"]*/smallflags/([0-9]+)\.png"'
)
SKILLS = ("sprintspeed", "acceleration", "strength", "stamina")
# 능력치 수집 모드의 회차별 열. 1회차는 저장된 폼의 열이고, 5회차의 sprintspeed·stamina는
# 1회차 값과 대조한다. 다섯 회차로 `stat_score`가 읽는 18개 능력치가 모인다.
STAT_ROUNDS = (
    SKILLS,
    ("finishing", "composure", "shortpassing", "crossing"),
    ("dribbling", "agility", "interceptions", "standingtackle"),
    ("marking", "headingaccuracy", "jumping", "gkreflexes"),
    ("gkdiving", "gkpositioning", "sprintspeed", "stamina"),
)
LIST_STAT_NAMES = tuple(
    dict.fromkeys(STAT_NAMES[skill] for skills in STAT_ROUNDS for skill in skills)
)
LIST_STATS = "list_stats"
RUN_ID_PATTERN = r"real-data-[a-z0-9]+(?:-[a-z0-9]+)*"
# 코드의 안전 상한이다. 실행마다 승인받은 --max-attempts가 실제 상한이다.
# 3클럽 한 실행(측정 기준 약 5,530회)을 담도록 2026-10-22 사용자 결정으로 올렸다(RD-4).
MAX_ATTEMPTS_LIMIT = 8000
# 템플릿에 이미 있어야 하는 키다. 없으면 저장된 공식 폼이 아니므로 거부한다.
REQUIRED_KEYS = (
    "n4LeagueId",
    "n4TeamId",
    "n1History",
    "teamcolorid",
    "n4SalaryMin",
    "n4SalaryMax",
    "n4PageNo",
    "n1Strong",
    *(f"strSkill{i}" for i in range(1, 5)),
)
BONUSES = (0, 1, 2, 4, 6, 8, 11, 15, 17, 19, 21, 24, 27)
# 가격만 갱신하는 실행(2026-10-26 사용자 결정)의 가공 파일. 능력치·강화 파일은 없고,
# 기존 완료 배치와 합칠 때 쓰는 목록 급여(5강)를 따로 남긴다.
PRICE_FILES = ("card_price", "team_color", "catalog_salary")
# 가격 실행이 변화 감지용으로 남기는 5강 목록 값. 없는 옛 실행도 그대로 검증한다.
LIST_VALUE_FILE = "catalog_card"
PRICES_COLLECTED = "prices_collected"


class CatalogStopped(RuntimeError):
    """요청 상한·차단·구조 변경 등으로 실행을 멈춘다. 재개하지 않는다."""

    def __init__(self, kind, message=""):
        self.failure = dict(kind=kind, message=message)
        super().__init__(f"{kind}: {message}" if message else kind)


class CannotSplit(ValueError):
    pass


@dataclass(frozen=True)
class ClubSpec:
    name: str
    league_id: int
    team_id: int

    def __post_init__(self):
        if (
            not isinstance(self.name, str)
            or not self.name.strip()
            or type(self.league_id) is not int
            or type(self.team_id) is not int
            or self.league_id <= 0
            or self.team_id <= 0
        ):
            raise ValueError(
                "클럽 이름과 리그·클럽 ID는 확인한 값으로 명시해야 합니다."
            )

    kind = "club"

    def form_ids(self):
        return dict(n4LeagueId=str(self.league_id), n4TeamId=str(self.team_id))


@dataclass(frozen=True)
class NationSpec:
    """국가 팀컬러 대상. 리그·클럽 없이 국적 ID로만 목록을 거른다."""

    name: str
    nation_id: int

    def __post_init__(self):
        if (
            not isinstance(self.name, str)
            or not self.name.strip()
            or type(self.nation_id) is not int
            or self.nation_id <= 0
        ):
            raise ValueError("국가 이름과 국적 ID는 확인한 값으로 명시해야 합니다.")

    kind = "nation"

    def form_ids(self):
        return dict(n4LeagueId="0", n4TeamId="0", n4NationId=str(self.nation_id))


@dataclass(frozen=True)
class TeamColorSpec:
    """팀컬러 ID로 명단을 거른다. 클럽 항목이 없는 소속과 특성 팀컬러에 쓴다."""

    name: str
    team_color_id: int
    category: str

    def __post_init__(self):
        if (
            not isinstance(self.name, str)
            or not self.name.strip()
            or type(self.team_color_id) is not int
            or self.team_color_id <= 0
            or self.category not in ("affiliation", "feature")
        ):
            raise ValueError("팀컬러 이름, ID, 종류는 확인한 값으로 명시해야 합니다.")

    kind = "team_color"

    def form_ids(self):
        return dict(
            n4LeagueId="0",
            n4TeamId="0",
            teamcolorid=str(self.team_color_id),
            strTeamColorCategory=self.category,
        )


@dataclass(frozen=True)
class SeasonSpec:
    """시즌 필터 대상. `extra_ids`는 여러 시즌을 한 번에 검색할 때만 쓴다."""

    name: str
    season_id: int
    extra_ids: tuple[int, ...] = ()

    def __post_init__(self):
        ids = self.season_ids
        if (
            not isinstance(self.name, str)
            or not self.name.strip()
            or any(type(value) is not int or value <= 0 for value in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("시즌 이름과 시즌 ID는 확인한 값으로 명시해야 합니다.")

    kind = "season"

    @property
    def season_ids(self):
        return (self.season_id, *self.extra_ids)

    def form_ids(self):
        return dict(
            n4LeagueId="0",
            n4TeamId="0",
            n4NationId="0",
            strSeason=f",{','.join(map(str, self.season_ids))},",
        )


def catalog_index(entries):
    """공식 `spid.json` 목록을 시즌별 카드 번호 집합으로 바꾼다."""
    if not isinstance(entries, list) or not entries:
        raise ValueError("공식 카드 목록이 비었거나 형식이 다릅니다.")
    seasons = {}
    for entry in entries:
        spid = entry.get("id") if isinstance(entry, dict) else None
        if type(spid) is not int or not 1_000_000 <= spid <= 999_999_999:
            raise ValueError("공식 카드 목록의 카드 번호 형식이 다릅니다.")
        cards = seasons.setdefault(spid // 1_000_000, set())
        if spid in cards:
            raise ValueError("공식 카드 목록에 같은 카드가 두 번 있습니다.")
        cards.add(spid)
    return seasons


def season_coverage(official, spids, *, partial=False):
    """시즌마다 공식 카드와 받은 카드를 대조한다. 부분 요청은 누락을 판단하지 않는다."""
    result = {}
    for season_id, known in sorted(official.items()):
        collected = {spid for spid in spids if spid // 1_000_000 == season_id}
        entry = dict(official=len(known), collected=len(collected))
        if not partial:
            entry["missing"] = sorted(known - collected)
        entry["unlisted"] = sorted(collected - known)
        result[str(season_id)] = entry
    return result


def eligibility_basis(teams):
    teams = tuple(teams)
    if any(team.kind == "season" for team in teams):
        return SEASON_ELIGIBILITY_BASIS
    if any(team.kind == "nation" for team in teams):
        return MIXED_ELIGIBILITY_BASIS
    return ELIGIBILITY_BASIS


def is_empty_list(body):
    """행이 없고 결과 없음 구조가 정확히 한 번 있는 목록 응답인지 본다."""
    return b"area_playerunit_" not in body and len(EMPTY_LIST.findall(body)) == 1


def nation_flag(body):
    """능력치 상세 카드 머리의 국기 이미지 번호(=국적 ID)를 읽는다."""
    found = NATION_FLAG.findall(body)
    if len(found) != 1:
        return None
    return int(found[0])


@dataclass(frozen=True)
class Cell:
    club: ClubSpec | NationSpec | SeasonSpec
    low: int
    high: int
    position: str | None = None
    ovr: tuple[int, int] | None = None
    birth: tuple[int, int] | None = None
    height: tuple[int, int] | None = None

    def key(self):
        return (*self.group(), self.ovr, self.birth, self.height)

    def group(self):
        """OVR로 나눈 칸끼리 묶는 키(같은 팀·급여·포지션)."""
        return (self.club.name, self.low, self.high, self.position)

    def describe(self):
        described = dict(
            club=self.club.name, low=self.low, high=self.high, position=self.position
        )
        if self.ovr is not None:
            # OVR 분할 전 실행의 기록 형식을 바꾸지 않도록 범위 칸에만 남긴다.
            described.update(ovr_low=self.ovr[0], ovr_high=self.ovr[1])
        for name in DETAIL_FIELDS:
            span = getattr(self, name)
            if span is not None:
                described.update({f"{name}_low": span[0], f"{name}_high": span[1]})
        return described

    def range_views(self, detail):
        """범위 조건마다 (이름, 같은 조건끼리 묶는 키, 이 칸의 범위)를 낸다."""
        yield "ovr", self.group(), self.ovr or (OVR_MIN, OVR_MAX)
        if detail:
            outer = (*self.group(), self.ovr)
            yield "birth", outer, self.birth or DETAIL_FIELDS["birth"][2]
            yield (
                "height",
                (*outer, self.birth),
                self.height or DETAIL_FIELDS["height"][2],
            )


def initial_cells(clubs, *, official=None, salary_range=None, single=False):
    """대상마다 급여 5칸으로 시작한다.

    공식 카드 수가 200장 미만인 시즌(또는 `single`)은 급여 전체 한 칸으로 시작해 빈 요청을
    줄인다. `salary_range`가 있으면 5칸 가운데 그 범위에 걸친 부분만 쓴다.
    """
    clubs = tuple(clubs)
    if not clubs or len({c.name for c in clubs}) != len(clubs):
        raise ValueError("서로 다른 클럽·국가·시즌을 하나 이상 명시해야 합니다.")
    seasons = [c for c in clubs if c.kind == "season"]
    if seasons:
        ids = [value for season in seasons for value in season.season_ids]
        if len(seasons) != len(clubs) or len(set(ids)) != len(ids):
            raise ValueError("시즌은 클럽·국가와 섞지 않고 겹치지 않게 명시합니다.")
    cells = []
    for club in clubs:
        spans = BANDS
        if salary_range is not None:
            low, high = salary_range
            spans = tuple(
                (max(a, low), min(b, high)) for a, b in BANDS if a <= high and low <= b
            )
        elif single or (
            club.kind == "season"
            and official is not None
            and sum(len(official[i]) for i in club.season_ids) < LIST_CAP
        ):
            spans = ((SALARY_MIN, SALARY_MAX),)
        cells += [Cell(club, low, high) for low, high in spans]
    return tuple(cells)


def check_season_options(teams, *, catalog_only, official, salary_range, trait):
    """시즌 실행 옵션의 조합을 요청 전에 거른다."""
    seasons = [team for team in teams if team.kind == "season"]
    if not seasons:
        if official is not None or salary_range is not None or trait is not None:
            raise ValueError("공식 목록·급여 범위·특성은 시즌 실행에서만 씁니다.")
        return
    if official is None:
        raise ValueError("시즌 실행에는 저장한 공식 카드 목록이 필요합니다.")
    unknown = [i for s in seasons for i in s.season_ids if not official.get(i)]
    if unknown:
        raise ValueError(f"공식 카드 목록에 없는 시즌입니다: {unknown}")
    if trait is not None and not catalog_only:
        raise ValueError("특성 확인은 --catalog-only에서만 씁니다.")
    if salary_range is not None and not (
        len(salary_range) == 2
        and all(type(v) is int for v in salary_range)
        and SALARY_MIN <= salary_range[0] <= salary_range[1] <= SALARY_MAX
    ):
        raise ValueError(f"급여 범위는 {SALARY_MIN}~{SALARY_MAX} 안이어야 합니다.")
    if trait is not None and (not isinstance(trait, str) or not trait.strip()):
        raise ValueError("특성 이름이 필요합니다.")


def team_ids(form):
    """목록 폼의 검색 대상 조건. 같은 값이면 같은 클럽·국가·시즌이다."""
    # 국적 조건이 생기기 전 실행의 폼에도 n4NationId=0이 들어 있다.
    return (
        form["n4LeagueId"],
        form["n4TeamId"],
        form.get("n4NationId", "0"),
        form.get("strSeason", ""),
    )


def _team_from_form(name, form):
    league, team, nation, season = team_ids(form)
    if season.strip(","):
        first, *rest = (int(i) for i in season.strip(",").split(","))
        return SeasonSpec(name, first, tuple(rest))
    if league == team == "0":
        return NationSpec(name, int(nation))
    return ClubSpec(name, int(league), int(team))


def cell_from_description(item, teams):
    """`Cell.describe`로 남긴 기록을 칸으로 되돌린다."""
    ranges = {
        name: (item[f"{name}_low"], item[f"{name}_high"])
        for name in ("ovr", *DETAIL_FIELDS)
        if f"{name}_low" in item
    }
    return Cell(
        teams[item["club"]], item["low"], item["high"], item["position"], **ranges
    )


def leaf_cells(manifest, position_field):
    """끝난 실행의 manifest에서 마지막까지 나눈 칸을 복원한다. 빈 칸도 포함한다.

    포지션 칸은 나누기 전 칸으로 되돌린다. 그 칸이 다시 200장이면 수집기가 같은
    방식으로 나누고 카드가 빠지지 않았는지 확인한다.
    """
    if manifest.get("status") not in ("completed", PRICES_COLLECTED):
        raise ValueError("완료한 실행의 칸만 다시 씁니다.")
    if manifest.get("truncated_cells"):
        raise ValueError("잘린 칸이 있는 실행의 칸은 다시 쓰지 않습니다.")
    lists = [
        entry["form"]
        for entry in manifest["responses"]
        if entry["resource"] == "player_list" and entry["form"]["n1Strong"] == "5"
    ]
    names = dict(
        zip(
            dict.fromkeys(team_ids(form) for form in lists),
            manifest["clubs"],
            strict=True,
        )
    )
    teams = {}
    for form in lists:
        name = names[team_ids(form)]
        teams.setdefault(name, _team_from_form(name, form))
    split = {cell_from_description(item, teams).key() for item in manifest["split_log"]}
    # 첫 요청은 나누기 전 칸이라 그 포지션 값이 조건 없음이다.
    blank = lists[0].get(position_field)
    ranges = []
    if manifest.get("split_ovr"):
        ranges.append(("ovr", "n4OvrMin", "n4OvrMax", (OVR_MIN, OVR_MAX)))
    if manifest.get("split_detail"):
        ranges += [
            (name, low, high, full)
            for name, (low, high, full, _) in DETAIL_FIELDS.items()
        ]
    leaves = {}
    for form in lists:
        value = form.get(position_field)
        cell = Cell(
            teams[names[team_ids(form)]],
            int(form["n4SalaryMin"]),
            int(form["n4SalaryMax"]),
            None if value == blank else value.strip(","),
        )
        for name, low, high, full in ranges:
            span = (int(form[low]), int(form[high]))
            if span != full:
                cell = replace(cell, **{name: span})
        if cell.key() not in split:
            cell = replace(cell, position=None)
            leaves[cell.key()] = cell
    return tuple(leaves.values())


def _volume(cell):
    """칸이 덮는 급여 × OVR × 출생 연도 × 키 조합의 수."""
    spans = (
        (cell.low, cell.high),
        cell.ovr or (OVR_MIN, OVR_MAX),
        cell.birth or DETAIL_FIELDS["birth"][2],
        cell.height or DETAIL_FIELDS["height"][2],
    )
    return math.prod(high - low + 1 for low, high in spans)


def previous_cells(manifests, position_field):
    """여러 실행의 마지막 칸을 대상별로 모은다.

    한 대상이 여러 실행에 있으면 급여 범위가 겹치지 않아야 하고, 합쳐서 전체 급여를
    덮어야 한다. 요청 전에 거른다.
    """
    teams, cells, spans = {}, {}, {}
    for manifest in manifests:
        found = {}
        for cell in leaf_cells(manifest, position_field):
            name = cell.club.name
            if teams.setdefault(name, cell.club) != cell.club:
                raise ValueError(f"{name}: 실행마다 검색 조건이 다릅니다.")
            cells.setdefault(name, []).append(cell)
            found.setdefault(name, []).append(cell)
        for name, own in found.items():
            low, high = min(c.low for c in own), max(c.high for c in own)
            # 복원에서 칸이 하나라도 빠지면 그 조건의 카드를 조용히 놓친다.
            if sum(map(_volume, own)) != _volume(Cell(teams[name], low, high)):
                raise ValueError(
                    f"{name}: 복원한 칸이 검색 범위를 다 덮지 않습니다. "
                    "포지션 필드를 확인하세요."
                )
            spans.setdefault(name, []).append((low, high))
    for name, ranges in spans.items():
        edge = SALARY_MIN
        for low, high in sorted(ranges):
            if low != edge:
                raise ValueError(f"{name}: 고른 실행의 급여 범위가 비었거나 겹칩니다.")
            edge = high + 1
        if edge != SALARY_MAX + 1:
            raise ValueError(f"{name}: 고른 실행이 전체 급여를 덮지 않습니다.")

    def order(cell):
        return (
            cell.low,
            cell.high,
            cell.ovr or (),
            cell.birth or (),
            cell.height or (),
        )

    return tuple(cell for own in cells.values() for cell in sorted(own, key=order))


def check_seed_cells(clubs, cells, *, salary_range, trait, split_ovr, split_detail):
    """지난 실행의 칸으로 시작하는 실행의 조건을 요청 전에 확인한다."""
    if salary_range is not None or trait is not None:
        raise ValueError("지난 칸을 쓸 때는 급여 범위와 특성을 지정하지 않습니다.")
    if not cells or list(dict.fromkeys(c.club for c in cells)) != list(clubs):
        raise ValueError("칸의 대상과 실행 대상이 다릅니다.")
    if len({club.name for club in clubs}) != len(clubs):
        raise ValueError("대상 이름이 겹칩니다.")
    seasons = [i for c in clubs if c.kind == "season" for i in c.season_ids]
    if len(set(seasons)) != len(seasons):
        raise ValueError("시즌이 겹칩니다.")
    if len({c.key() for c in cells}) != len(cells):
        raise ValueError("같은 칸이 두 번 있습니다.")
    if not split_ovr and any(c.ovr is not None for c in cells):
        raise ValueError("OVR로 나눈 칸에는 --split-ovr가 필요합니다.")
    if not split_detail and any(c.birth or c.height for c in cells):
        raise ValueError("출생 연도·키로 나눈 칸에는 --split-detail이 필요합니다.")


def _midpoint(low, high, dense):
    """카드가 몰린 구간 안에서 자른다. 빈 반쪽을 나누는 요청을 줄인다."""
    start, end = max(low, dense[0]), min(high, dense[1])
    mid = (start + end) // 2 if start <= end else (low + high) // 2
    return min(max(mid, low), high - 1)


def _position_key(cell):
    """포지션을 뺀 칸. 같은 키의 포지션 칸은 나누기 전 칸 하나를 덮는다."""
    return (cell.club.name, cell.low, cell.ovr, cell.birth, cell.height)


def split_cell(cell, positions=(), *, split_ovr=False, split_detail=False):
    """정확히 200장이라 잘렸을 수 있는 칸만 나눈다. 더 나눌 수 없으면 CannotSplit.

    순서: 급여 범위 → 급여 한 값의 OVR 범위(`split_ovr`) → OVR 한 값의 출생 연도, 키
    (`split_detail`) → 포지션. 포지션은 한 카드가 여러 칸에 나와 요청이 겹치므로 마지막에
    쓴다(2026-12-31 사용자 결정).
    """
    if cell.position is not None:
        raise CannotSplit("포지션까지 나눈 칸은 더 나눌 수 없습니다.")
    if cell.low < cell.high:
        mid = (cell.low + cell.high) // 2
        return (
            Cell(cell.club, cell.low, mid),
            Cell(cell.club, mid + 1, cell.high),
        )
    if split_ovr:
        ranges = [("ovr", (OVR_MIN, OVR_MAX), OVR_DENSE)]
        if split_detail:
            ranges += [
                (name, full, dense)
                for name, (_, _, full, dense) in DETAIL_FIELDS.items()
            ]
        for name, full, dense in ranges:
            low, high = getattr(cell, name) or full
            if low < high:
                mid = _midpoint(low, high, dense)
                return tuple(
                    replace(cell, **{name: span})
                    for span in ((low, mid), (mid + 1, high))
                )
    if not positions:
        raise CannotSplit("급여 한 값 칸을 더 나눌 조건이 없습니다.")
    return tuple(replace(cell, position=p) for p in positions)


def validate_template(template):
    if not isinstance(template, dict) or any(
        not isinstance(k, str) or not isinstance(v, str) for k, v in template.items()
    ):
        raise ValueError("폼 템플릿은 문자열 키·값 사전이어야 합니다.")
    missing = [k for k in REQUIRED_KEYS if k not in template]
    if missing:
        raise ValueError(f"저장된 공식 폼에 필요한 키가 없습니다: {missing}")
    if template["teamcolorid"] != "0" or template["n1History"] != "0":
        raise ValueError(
            "클럽 경력 검색 폼(n1History=0, teamcolorid=0)이 아닙니다. 소속 팀컬러 폼은 쓰지 않습니다."
        )
    if template.get("n4NationId", "0") != "0":
        raise ValueError(
            "클럽 칸에 국적 조건이 섞이지 않도록 n4NationId=0 폼이어야 합니다."
        )
    if sorted(template[f"strSkill{i}"] for i in range(1, 5)) != sorted(SKILLS):
        raise ValueError("선택 능력치 열이 확인된 네 열과 다릅니다.")
    return dict(template)


def list_context(run_id, entry, form, level):
    """목록 응답 한 건을 읽는 조건. 수집기와 검증기의 선행 파싱이 같이 쓴다."""
    return PlayerListContext(
        batch_id=run_id,
        source="nexon_web",
        observed_at=entry["observed_at"],
        delete_after=None,
        version=entry["sha256"],
        reinforce_level=level,
        skill_fields=tuple(form[f"strSkill{i}"] for i in range(1, 5)),
    )


def build_form(template, cell, *, level=5, position_field=None):
    form = dict(template)
    form.update(
        **cell.club.form_ids(),
        n4SalaryMin=str(cell.low),
        n4SalaryMax=str(cell.high),
        n4PageNo="1",
        n1Strong=str(level),
    )
    if cell.position is not None:
        if not position_field:
            raise ValueError(
                "확인된 포지션 필터 필드 없이 포지션으로 나눌 수 없습니다."
            )
        if position_field not in template:
            raise ValueError("포지션 필드가 저장된 공식 폼에 없습니다.")
        # 사이트는 `strSeason`처럼 앞뒤에 쉼표를 둔 목록으로 읽는다. 쉼표 없이 보내면
        # 첫 값과 끝 값이 빠진다(2026-12-31 `full-a-s04`에서 확인).
        form[position_field] = f",{cell.position},"
    if cell.ovr is not None:
        if (template.get("n4OvrMin"), template.get("n4OvrMax")) != (
            str(OVR_MIN),
            str(OVR_MAX),
        ):
            raise ValueError(
                "OVR 분할에는 n4OvrMin=0·n4OvrMax=200인 저장된 폼이 필요합니다."
            )
        form.update(n4OvrMin=str(cell.ovr[0]), n4OvrMax=str(cell.ovr[1]))
    for name, (low_key, high_key, full, _) in DETAIL_FIELDS.items():
        span = getattr(cell, name)
        if span is None:
            continue
        if (template.get(low_key), template.get(high_key)) != tuple(map(str, full)):
            raise ValueError(
                f"{name} 분할에는 {low_key}={full[0]}·{high_key}={full[1]}인 "
                "저장된 폼이 필요합니다."
            )
        form.update({low_key: str(span[0]), high_key: str(span[1])})
    return form


def ability_form(spid, level):
    return {
        "spid": spid,
        "n1Strong": level,
        "n1Grow": 0,
        "n4TeamColorId": 0,
        "n4TeamColorLv": 0,
        "n4TeamColorId_Enhance": 0,
        "n4TeamColorLv_Enhance": 0,
        "n4TeamColorId_Feature": 0,
        "n1Change": 0,
        "strPlayerImg": "",
    }


def bonus_delta(level):
    return BONUSES[level - 1] - BONUSES[4]


def graded_records(card, salary):
    """5강 카드와 급여에서 (5~11강 급여, 6~11강 능력치)를 만든다.

    급여는 강화와 무관하고 능력치와 OVR은 강화 보너스의 차이만큼 오른다.
    """
    salaries, reinforcements = [], []
    for level in SUPPORTED_REINFORCEMENTS:
        salaries.append(
            salary
            if level == 5
            else CardSalary.model_validate(
                {
                    **salary.model_dump(),
                    "reinforce_level": level,
                    "version": f"{salary.version}-same-salary-{level}",
                }
            )
        )
        if level == 5:
            continue
        delta = bonus_delta(level)
        reinforcements.append(
            ReinforceStats(
                **card.model_dump(
                    include={
                        "batch_id",
                        "source",
                        "observed_at",
                        "delete_after",
                        "spid",
                        "status",
                        "valid_until",
                    }
                ),
                version=f"{card.version}-derived-{level}",
                reinforce_level=level,
                baseline_reinforce_level=5,
                baseline_card_version=card.version,
                stats_delta={name: delta for name in card.stats},
                position_ovr={
                    position: value + delta
                    for position, value in card.position_ovr.items()
                },
            )
        )
    return salaries, reinforcements


def _identity(row):
    """회차·칸이 달라도 같아야 하는 목록 값."""
    return (
        row.name,
        row.salary,
        row.primary_position,
        row.listed_position_ovr,
        row.left_foot,
        row.right_foot,
    )


def validate_run_id(value):
    if (
        not isinstance(value, str)
        or len(value) > 80
        or re.fullmatch(RUN_ID_PATTERN, value) is None
    ):
        raise CatalogStopped("invalid_run", "실행 ID는 real-data-로 시작해야 합니다.")


def _now():
    return datetime.now(timezone.utc)


def _write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )
    temporary.replace(path)


class RealDataRun:
    """목록 → 급여 대조 → 능력치 순서로 한 번 실행한다.

    `fetch(url, form, resource)`는 응답 본문(bytes)을 돌려주거나 `CatalogStopped`를
    일으킨다. 요청 상한은 요청 전에 예약하므로 실패·중단도 상한에 포함된다.
    """

    def __init__(
        self,
        raw_path,
        processed_path,
        fetch,
        *,
        run_id,
        clubs,
        template,
        max_attempts,
        positions=(),
        position_field=None,
        allow_empty_cells=False,
        catalog_only=False,
        prices_only=False,
        split_ovr=False,
        split_detail=False,
        list_stats=False,
        clock=_now,
        timing_version=1,
        season_policy=None,
        catalog=None,
        salary_range=None,
        trait=None,
        parse_list=None,
        cells=None,
        cells_from=(),
        list_values=False,
    ):
        validate_run_id(run_id)
        if catalog_only and prices_only:
            raise ValueError("측정 실행과 가격 갱신 실행은 함께 쓸 수 없습니다.")
        if list_stats and (catalog_only or prices_only):
            raise ValueError("능력치 목록 수집은 측정·가격 갱신과 함께 쓸 수 없습니다.")
        if list_values and not prices_only:
            raise ValueError("목록 값 저장은 가격 갱신 실행에서만 씁니다.")
        if type(timing_version) is not int or timing_version not in (1, 2):
            raise ValueError("지원하는 요청 시각 형식은 1 또는 2입니다.")
        self.timing_version = timing_version
        # 없으면 2026-10-19의 7일 규칙이다. 끝난 실행의 재생이 그대로 통과해야 한다.
        self.season_policy = season_policy
        if type(max_attempts) is not int or not 1 <= max_attempts <= MAX_ATTEMPTS_LIMIT:
            raise CatalogStopped(
                "invalid_run", f"요청 상한은 1~{MAX_ATTEMPTS_LIMIT}의 정수여야 합니다."
            )
        clubs = tuple(clubs)
        check_season_options(
            clubs,
            catalog_only=catalog_only,
            official=catalog,
            salary_range=salary_range,
            trait=trait,
        )
        self.salary_range = None if salary_range is None else tuple(salary_range)
        self.trait = trait
        if cells is None:
            self.cells = initial_cells(
                clubs,
                official=catalog,
                salary_range=self.salary_range,
                single=trait is not None,
            )
        else:
            self.cells = tuple(cells)
            check_seed_cells(
                clubs,
                self.cells,
                salary_range=self.salary_range,
                trait=trait,
                split_ovr=split_ovr,
                split_detail=split_detail,
            )
        self.teams = {cell.club.name: cell.club for cell in self.cells}
        # 요청한 시즌의 공식 카드만 남긴다. 시즌 실행이 아니면 비어 있다.
        self.official = {
            season_id: set(catalog[season_id])
            for team in self.teams.values()
            if team.kind == "season"
            for season_id in team.season_ids
        }
        if self.official:
            missing = [k for k in ("strSeason", TRAIT_FIELD) if k not in template]
            if "strSeason" in missing or (trait is not None and missing):
                raise ValueError(f"저장된 공식 폼에 필요한 키가 없습니다: {missing}")
        if (
            any(team.kind == "nation" for team in self.teams.values())
            and "n4NationId" not in template
        ):
            raise ValueError(
                "국적 검색에는 n4NationId가 있는 저장된 공식 폼이 필요합니다."
            )
        if list_stats and any(team.kind == "nation" for team in self.teams.values()):
            raise ValueError(
                "국적은 상세 응답으로 확인하므로 능력치 목록 수집에서 쓸 수 없습니다."
            )
        self.template = validate_template(template)
        if trait is not None:
            self.template[TRAIT_FIELD] = trait
        self.positions = tuple(positions)
        self.position_field = position_field
        if self.positions and not position_field:
            raise ValueError("포지션 목록에는 확인된 필드 이름이 필요합니다.")
        self.allow_empty_cells = allow_empty_cells
        self.catalog_only = catalog_only
        self.prices_only = prices_only
        self.split_ovr = split_ovr
        self.split_detail = split_detail
        self.list_stats = list_stats
        self.list_values = list_values
        self.card_stats = {}  # spid -> {저장 이름: 값}
        self.card_entries = {}  # spid -> 회차 순서의 응답 기록
        if split_ovr:
            build_form(
                self.template,
                Cell(self.cells[0].club, 1, 1, ovr=(OVR_MIN, OVR_MAX)),
            )
        if self.positions:
            build_form(
                self.template,
                Cell(self.cells[0].club, 1, 1, self.positions[0]),
                position_field=position_field,
            )
        if split_detail:
            if not split_ovr:
                raise ValueError(
                    "출생 연도·키 분할은 OVR 분할 다음 단계라 OVR 분할이 필요합니다."
                )
            full = {name: spec[2] for name, spec in DETAIL_FIELDS.items()}
            build_form(self.template, Cell(self.cells[0].club, 1, 1, **full))
        # 범위 조건마다 요청한 범위와 받은 카드
        self.range_seen = {}  # (조건, 묶음) -> [(범위, spid 집합)]
        self.position_parents = {}  # (묶음, 급여) -> 나누기 전 칸의 spid
        self.position_seen = {}  # (묶음, 급여) -> 포지션 칸의 spid
        self.run_id, self.max_attempts = run_id, max_attempts
        self.fetch_body, self.clock = fetch, clock
        # 검증기가 미리 읽은 결과를 넘길 때만 쓴다. 없으면 주 파서를 바로 부른다.
        self.parse_list = parse_list
        raw_path.mkdir(parents=True, exist_ok=False)
        processed_path.mkdir(parents=True, exist_ok=False)
        self.raw_path, self.processed_path = raw_path, processed_path
        self.rows = {}  # spid -> 5강 목록 행
        # 여러 클럽 경력 카드는 클럽마다 자격 관측을 따로 남긴다.
        self.memberships = {}  # (spid, 클럽 이름) -> TeamColor
        self.prices = {}  # (spid, level) -> CardPrice
        # 같은 가격 키가 다른 값으로 관측되면 최신값을 고르지 않고 unknown으로 둔다.
        self.price_conflicts = {}  # (spid, level) -> 관측한 가격 목록
        self.accepted = []  # (Cell, rows)
        self.split_log, self.truncated = [], []
        self.records = {
            k: []
            for k in (
                "player_card",
                "card_salary",
                "card_price",
                "reinforce_stats",
                "team_color",
            )
        }
        self.state = dict(
            run_id=run_id,
            status="running",
            attempts=0,
            max_attempts=max_attempts,
            retries=0,
            min_request_interval_seconds=1,
            eligibility_basis=eligibility_basis(self.teams.values()),
            provider_permission="unconfirmed",
            user_decisions=["RD-1", "RD-2"],
            clubs=list(self.teams),
            responses=[],
            started_at=clock().isoformat(),
        )
        nations = [t.name for t in self.teams.values() if t.kind == "nation"]
        if nations:
            self.state["nations"] = nations
        if split_ovr:
            self.state["split_ovr"] = True
        if split_detail:
            self.state["split_detail"] = True
        if cells is not None:
            # 검증기가 같은 칸에서 다시 시작한다.
            self.state["cells_from"] = list(cells_from)
            self.state["seed_cells"] = [cell.describe() for cell in self.cells]
        if self.official:
            record = json.dumps(
                {str(k): sorted(v) for k, v in sorted(self.official.items())},
                separators=(",", ":"),
            ).encode()
            (raw_path / CATALOG_INDEX_FILE).write_bytes(record)
            self.state["seasons"] = {
                team.name: list(team.season_ids) for team in self.teams.values()
            }
            self.state["catalog_index_sha256"] = hashlib.sha256(record).hexdigest()
            if self.salary_range is not None:
                self.state["salary_range"] = list(self.salary_range)
            if trait is not None:
                self.state["trait"] = trait
        if prices_only:
            self.state["mode"] = "prices_only"
        if list_stats:
            self.state["mode"] = LIST_STATS
        if list_values:
            self.state["list_values"] = True
        if timing_version == 2:
            self.state["timing_version"] = 2
        if season_policy is not None:
            self.state["freshness_policy"] = dict(
                version=2,
                season_policy=season_policy.to_dict(),
                policy_hash=specification(season_policy)["policy_hash"],
            )
        self.flush()

    def flush(self):
        _write_json(self.raw_path / "manifest.json", self.state)

    def request(self, url, form, resource, spid=None, level=None):
        if self.state["status"] != "running":
            raise CatalogStopped("finished", "종료한 실행은 요청할 수 없습니다.")
        if self.state["attempts"] >= self.max_attempts:
            raise CatalogStopped("budget_exhausted", "승인된 요청 상한에 도달했습니다.")
        self.state["attempts"] += 1
        attempt = self.state["attempts"]
        self.state["pending"] = dict(
            attempt=attempt, resource=resource, url=url, form=form
        )
        self.flush()  # 요청 전에 예약해 중단·예외도 상한에 포함한다.
        observed = self.clock()
        body = self.fetch_body(url, form, resource)
        timing = {}
        if self.timing_version == 2:
            if not isinstance(body, TimedBody):
                raise CatalogStopped("timing", "새 형식의 전송 시각이 없습니다.")
            stamp = body.stamp
            previous = self.state["responses"]
            if previous and (
                stamp.started_ns - previous[-1]["send_started_ns"] < SECOND_NS
            ):
                raise CatalogStopped("timing", "전송 시작 간격이 1초보다 짧습니다.")
            observed = stamp.sent_at
            timing = dict(
                sent_at=observed.isoformat(), send_started_ns=stamp.started_ns
            )
            body = body.body
        if not isinstance(body, bytes) or not body.strip():
            raise CatalogStopped("unexpected_response", "빈 응답 또는 잘못된 형식")
        name = f"{attempt:04d}-{resource}-{spid or 0}-{level or 0}.body"
        (self.raw_path / name).write_bytes(body)
        entry = dict(
            attempt=attempt,
            resource=resource,
            url=url,
            method="POST",
            form=form,
            path=name,
            observed_at=observed.isoformat(),
            status_code=200,
            sha256=hashlib.sha256(body).hexdigest(),
            **timing,
        )
        self.state["responses"].append(entry)
        self.state.pop("pending", None)
        self.flush()
        return body, entry

    def list_rows(self, form, level):
        body, entry = self.request(CATALOG_URL, form, "player_list", level=level)
        context = list_context(self.run_id, entry, form, level)
        if b"area_playerunit_" not in body:
            if not (is_empty_list(body) or self.allow_empty_cells):
                raise CatalogStopped(
                    "empty_list_unverified",
                    "행도 확인된 결과 없음 구조도 없는 목록 응답입니다.",
                )
            return (), entry
        try:
            rows = (self.parse_list or parse_player_list)(body, context)
        except ParseError as error:
            raise CatalogStopped("parsing", str(error)) from None
        if self.list_stats and any(
            row.left_foot is None or row.right_foot is None for row in rows
        ):
            raise CatalogStopped("foot", "목록에서 양발 수치를 읽을 수 없습니다.")
        return rows, entry

    def collect_catalog(self):
        queue = list(self.cells)
        seen = set()
        while queue:
            cell = queue.pop(0)
            if cell.key() in seen:
                raise CatalogStopped(
                    "duplicate_cell", "같은 칸을 두 번 요청할 수 없습니다."
                )
            seen.add(cell.key())
            form = build_form(self.template, cell, position_field=self.position_field)
            rows, entry = self.list_rows(form, 5)
            if len(rows) > LIST_CAP:
                raise CatalogStopped("over_cap", f"{len(rows)}장은 상한을 넘습니다.")
            if any(not cell.low <= row.salary <= cell.high for row in rows):
                raise CatalogStopped(
                    "salary_range", "요청 급여 구간과 응답이 다릅니다."
                )
            if cell.club.kind == "season" and any(
                row.spid // 1_000_000 not in cell.club.season_ids for row in rows
            ):
                raise CatalogStopped(
                    "season_filter", "요청하지 않은 시즌의 카드가 응답에 있습니다."
                )
            self.check_range_cell(cell, rows)
            if cell.position is not None:
                self.position_seen.setdefault(_position_key(cell), set()).update(
                    row.spid for row in rows
                )
            if len(rows) == LIST_CAP:
                try:
                    children = split_cell(
                        cell,
                        self.positions,
                        split_ovr=self.split_ovr,
                        split_detail=self.split_detail,
                    )
                except CannotSplit as error:
                    # 잘림 가능 칸은 버리지 않고 표시해 둔다(설계 §10).
                    self.truncated.append(dict(cell.describe(), reason=str(error)))
                    self.accept(cell, rows, entry)
                    continue
                self.split_log.append(
                    dict(cell.describe(), rows=len(rows), into=len(children))
                )
                if cell.position is None and children[0].position is not None:
                    self.position_parents[_position_key(cell)] = {
                        row.spid for row in rows
                    }
                queue[0:0] = children
                continue
            self.accept(cell, rows, entry)
        self.check_range_coverage()
        self.check_position_coverage()
        self.check_grouped_seasons()
        self.state["split_log"] = self.split_log
        self.state["truncated_cells"] = self.truncated
        self.state["price_conflicts"] = [
            dict(spid=spid, reinforce_level=level, prices=prices)
            for (spid, level), prices in sorted(self.price_conflicts.items())
        ]
        self.flush()

    def check_position_coverage(self):
        """급여 한 값을 포지션으로 나누면, 나누기 전 칸의 카드가 모두 다시 보여야 한다."""
        for key, parent in self.position_parents.items():
            absent = parent - self.position_seen.get(key, set())
            if absent:
                name, salary = key[:2]
                raise CatalogStopped(
                    "position_filter",
                    f"{name} 급여 {salary}: 나누기 전 칸의 카드 {len(absent)}장이 "
                    "포지션 칸에 없습니다.",
                )

    def check_grouped_seasons(self):
        """함께 검색한 시즌 가운데 카드가 하나도 없는 시즌이 있으면 멈춘다.

        급여 범위나 특성을 걸면 시즌이 비어도 정상이라 보지 않는다. 능력치를 받기 전에
        멈춰 요청을 아낀다.
        """
        if self.salary_range is not None or self.trait is not None:
            return
        collected = {spid // 1_000_000 for spid in self.rows}
        for team in self.teams.values():
            if team.kind == "season" and len(team.season_ids) > 1:
                absent = sorted(set(team.season_ids) - collected)
                if absent:
                    raise CatalogStopped(
                        "season_filter",
                        f"함께 검색한 시즌 {absent}의 카드가 응답에 없습니다.",
                    )

    def check_range_cell(self, cell, rows):
        """겹치지 않는 범위 칸이 같은 카드를 돌려주면 서버가 조건을 무시한 것이다."""
        if not self.split_ovr:
            return
        spids = {row.spid for row in rows}
        for name, group, span in cell.range_views(self.split_detail):
            seen = self.range_seen.setdefault((name, group), [])
            for (low, high), known in seen:
                if (high < span[0] or span[1] < low) and known & spids:
                    raise CatalogStopped(
                        f"{name}_filter",
                        f"서로 다른 {name} 범위 칸이 같은 카드를 돌려줬습니다.",
                    )
            seen.append((span, spids))

    def check_range_coverage(self):
        """나눈 범위 칸의 카드는 모두 그 안의 더 좁은 범위 칸에서 다시 보여야 한다."""
        for (name, group), seen in self.range_seen.items():
            for (low, high), spids in seen:
                narrower = [
                    known
                    for (a, b), known in seen
                    if low <= a and b <= high and (a, b) != (low, high)
                ]
                if narrower and not spids <= set().union(*narrower):
                    raise CatalogStopped(
                        f"{name}_filter",
                        f"{group}: {name} {low}~{high} 칸의 카드가 나눈 칸에 없습니다.",
                    )

    def accept(self, cell, rows, entry):
        self.accepted.append((cell, rows))
        at = self.clock()
        for row in rows:
            first = self.rows.setdefault(row.spid, row)
            if first.salary != row.salary:
                raise CatalogStopped("conflict", "같은 카드의 급여 관측이 충돌합니다.")
            if self.list_stats or self.list_values:
                if _identity(first) != _identity(row):
                    raise CatalogStopped(
                        "conflict", f"{row.spid}: 칸마다 목록 값이 다릅니다."
                    )
                self.merge_stats(row)
                self.card_entries.setdefault(row.spid, [entry])
            if cell.club.kind != "season":
                self.memberships.setdefault(
                    (row.spid, cell.club.name),
                    TeamColor(
                        batch_id=self.run_id,
                        source="nexon_web",
                        observed_at=entry["observed_at"],
                        delete_after=None,
                        spid=row.spid,
                        version=entry["sha256"],
                        type=cell.club.kind,
                        name=cell.club.name,
                        **_policy_values(
                            Resource.TEAM_COLOR,
                            row.observed_at,
                            at,
                            season=self.season_policy,
                        ),
                    ),
                )
            for price in row.prices:
                key = (price.spid, price.reinforce_level)
                values = {**price.model_dump(), "price_type": "reference"}
                values.update(_policy_values(Resource.PRICE, price.observed_at, at))
                if price.price is None:
                    values.update(status=DataStatus.UNKNOWN, valid_until=None)
                fresh = CardPrice.model_validate(values)
                known = self.prices.get(key)
                if known is None:
                    self.prices[key] = fresh
                elif key in self.price_conflicts:
                    self.price_conflicts[key].append(fresh.price)
                elif known.price != fresh.price:
                    # 사용자 결정(2026-10-21): 이 카드·강화의 가격만 unknown으로 둔다.
                    self.price_conflicts[key] = [known.price, fresh.price]
                    self.prices[key] = CardPrice.model_validate(
                        {
                            **known.model_dump(),
                            "price": None,
                            "status": DataStatus.UNKNOWN,
                            "valid_until": None,
                        }
                    )

    def check_salary_parity(self):
        """대상마다 11강 목록을 1회 받아 5강과 급여가 같은지 확인한다."""
        for club in dict.fromkeys(cell.club for cell, _ in self.accepted):
            filled = [
                (cell, rows)
                for cell, rows in self.accepted
                if cell.club == club and rows
            ]
            # 포지션으로 나누지 않은 칸, 다음으로 OVR로 나누지 않은 칸을 우선한다. 큰
            # 시즌에는 둘 다 없을 수 있다.
            candidates = (
                [c for c in filled if c[0].ovr is None and c[0].position is None]
                or [c for c in filled if c[0].ovr is None]
                or [c for c in filled if c[0].position is None]
                or filled
            )
            if not candidates:
                raise CatalogStopped("parity", f"{club.name}: 대조할 칸이 없습니다.")
            cell, rows = max(candidates, key=lambda item: len(item[1]))
            form = build_form(
                self.template, cell, level=11, position_field=self.position_field
            )
            if cell.ovr is not None:
                # OVR 필터는 선택한 강화의 OVR에 걸린다(2026-12-31 실측). 같은 카드를
                # 받으려면 범위를 강화 보너스 차이만큼 옮긴다.
                low, high = (min(v + bonus_delta(11), OVR_MAX) for v in cell.ovr)
                form.update(n4OvrMin=str(low), n4OvrMax=str(high))
            high_rows, _ = self.list_rows(form, 11)
            low = {row.spid: row.salary for row in rows}
            high = {row.spid: row.salary for row in high_rows}
            if low != high:
                raise CatalogStopped(
                    "parity",
                    f"{club.name}: 5강과 11강의 카드·급여가 다릅니다. "
                    "강화별 급여 수집으로 설계를 바꿔야 합니다.",
                )
        self.state["salary_parity"] = "confirmed_per_club"
        self.flush()

    def collect_abilities(self):
        for spid in sorted(self.rows):
            body, entry = self.request(
                ABILITY_URL, ability_form(spid, 5), "ability", spid=spid, level=5
            )
            context = ParseContext(
                batch_id=self.run_id,
                source="nexon_web",
                observed_at=entry["observed_at"],
                delete_after=None,
                spid=spid,
                reinforce_level=5,
                version=entry["sha256"],
            )
            try:
                parsed = adopt_ability(
                    parse_ability(body, context),
                    at=self.clock(),
                    season=self.season_policy,
                )
            except ParseError as error:
                raise CatalogStopped("parsing", f"{spid}: {error}") from None
            if parsed.salary.salary != self.rows[spid].salary:
                raise CatalogStopped(
                    "conflict", f"{spid}: 목록과 상세 급여가 다릅니다."
                )
            self.check_nationality(spid, body)
            self.add_card(parsed)

    def merge_stats(self, row):
        known = self.card_stats.setdefault(row.spid, {})
        for name, value in row.displayed_stats.items():
            if known.setdefault(name, value) != value:
                raise CatalogStopped(
                    "stat_mismatch", f"{row.spid}: {name} 값이 응답마다 다릅니다."
                )

    def collect_stat_rounds(self):
        """1회차에서 확정한 칸을 열만 바꿔 다시 받는다. 새로 분할하지 않는다."""
        if self.truncated:
            raise CatalogStopped(
                "truncated", "1회차에 잘린 칸이 있어 다음 회차로 넘어가지 않습니다."
            )
        changed_prices = set()
        for number, skills in enumerate(STAT_ROUNDS[1:], 2):
            for cell, base in self.accepted:
                form = build_form(
                    self.template, cell, position_field=self.position_field
                )
                form.update({f"strSkill{i}": s for i, s in enumerate(skills, 1)})
                rows, entry = self.list_rows(form, 5)
                where = f"{number}회차 {cell.describe()}"
                if len(rows) >= LIST_CAP:
                    raise CatalogStopped("over_cap", f"{where}: {len(rows)}장입니다.")
                if {r.spid: _identity(r) for r in rows} != {
                    r.spid: _identity(r) for r in base
                }:
                    raise CatalogStopped(
                        "round_mismatch",
                        f"{where}: 카드·급여·포지션·OVR·양발이 1회차와 다릅니다.",
                    )
                for row in rows:
                    self.merge_stats(row)
                    used = self.card_entries[row.spid]
                    if len(used) < number:
                        used.append(entry)
                    # 가격은 1회차 관측만 쓴다. 달라진 키는 건수만 남긴다.
                    changed_prices.update(
                        (row.spid, old.reinforce_level)
                        for old, new in zip(
                            self.rows[row.spid].prices, row.prices, strict=True
                        )
                        if old.price != new.price
                    )
        self.state["later_price_changes"] = len(changed_prices)
        self.flush()

    def build_list_cards(self):
        """대조를 마친 목록 값만으로 카드를 만든다. 확인하지 않은 값은 비워 둔다."""
        for spid, row in sorted(self.rows.items()):
            entries = self.card_entries[spid]
            meta = dict(
                batch_id=self.run_id,
                source="nexon_web",
                # 회차 중 가장 이른 시각부터 기한을 센다.
                observed_at=min(
                    (e["observed_at"] for e in entries), key=datetime.fromisoformat
                ),
                delete_after=None,
                spid=spid,
                version=hashlib.sha256(
                    "\n".join(e["sha256"] for e in entries).encode()
                ).hexdigest(),
                status=DataStatus.UNKNOWN,
                valid_until=None,
            )
            try:
                card = PlayerCard(
                    **meta,
                    season_id=spid // 1_000_000,
                    person_id=spid % 1_000_000,
                    name=row.name,
                    base_reinforce_level=5,
                    positions=tuple(row.listed_position_ovr),
                    position_ovr=row.listed_position_ovr,
                    stats={n: self.card_stats[spid][n] for n in LIST_STAT_NAMES},
                    left_foot=row.left_foot,
                    right_foot=row.right_foot,
                )
                salary = CardSalary(**meta, reinforce_level=5, salary=row.salary)
                parsed = adopt_ability(
                    ParsedAbility(card, salary, None),
                    at=self.clock(),
                    season=self.season_policy,
                )
            except (ParseError, ValidationError) as error:
                raise CatalogStopped("parsing", f"{spid}: {error}") from None
            self.add_card(parsed)

    def check_nationality(self, spid, body):
        """국적 칸에서 받은 카드는 상세의 국기 번호가 그 국적 ID와 같아야 한다."""
        expected = {
            self.teams[name].nation_id
            for card, name in self.memberships
            if card == spid and self.teams[name].kind == "nation"
        }
        if not expected:
            return
        if {nation_flag(body)} != expected:
            raise CatalogStopped(
                "nationality", f"{spid}: 상세 국적이 국적 검색 조건과 다릅니다."
            )

    def add_card(self, parsed):
        card = parsed.card
        salaries, reinforcements = graded_records(card, parsed.salary)
        self.records["player_card"].append(card)
        self.records["card_salary"].extend(salaries)
        self.records["reinforce_stats"].extend(reinforcements)

    def catalog_salaries(self):
        """목록의 5강 급여를 관측 그대로 남긴다. 합칠 때 기존 배치 급여와 대조한다."""
        at = self.clock()
        return [
            CardSalary(
                batch_id=self.run_id,
                source="nexon_web",
                observed_at=row.observed_at,
                delete_after=None,
                spid=spid,
                version=row.version,
                reinforce_level=5,
                salary=row.salary,
                **_policy_values(
                    Resource.SALARY,
                    row.observed_at,
                    at,
                    spid=spid,
                    season=self.season_policy,
                ),
            )
            for spid, row in sorted(self.rows.items())
        ]

    def save_prices(self):
        records = dict(
            card_price=list(self.prices.values()),
            team_color=list(self.memberships.values()),
            catalog_salary=self.catalog_salaries(),
        )
        names = PRICE_FILES
        if self.list_values:
            names += (LIST_VALUE_FILE,)
            # 가격은 card_price에 있으므로 빼고 남긴다.
            records[LIST_VALUE_FILE] = [
                row.model_copy(update={"prices": ()})
                for _, row in sorted(self.rows.items())
            ]
        for name in names:
            path = self.processed_path / f"{name}.jsonl"
            path.write_text(
                "".join(row.model_dump_json() + "\n" for row in records[name]),
                encoding="utf-8",
                newline="\n",
            )

    def save(self):
        self.records["card_price"] = list(self.prices.values())
        self.records["team_color"] = list(self.memberships.values())
        for name, rows in self.records.items():
            path = self.processed_path / f"{name}.jsonl"
            path.write_text(
                "".join(row.model_dump_json() + "\n" for row in rows),
                encoding="utf-8",
                newline="\n",
            )

    def execute(self):
        try:
            self.collect_catalog()
            self.check_salary_parity()
            if self.catalog_only:
                # 측정 실행: 목록·급여 대조까지만 하고 능력치·가공 파일은 만들지 않는다.
                self.state["status"] = "catalog_measured"
            elif self.prices_only:
                # 가격 갱신 실행: 능력치 요청 없이 가격·자격·목록 급여만 남긴다. 이 결과만으로는
                # 공급기가 읽지 않으며, 기존 완료 배치와 합친 파생 배치로만 쓴다.
                self.save_prices()
                self.state["status"] = PRICES_COLLECTED
            elif self.list_stats:
                self.collect_stat_rounds()
                self.build_list_cards()
                self.save()
                self.state["status"] = "completed"
            else:
                self.collect_abilities()
                self.save()
                self.state["status"] = "completed"
        except KeyboardInterrupt:
            self.state.update(
                status="interrupted", stop_reason={"kind": "process_interrupted"}
            )
        except CatalogStopped as error:
            self.state.update(status="stopped", stop_reason=error.failure)
        finally:
            self.state["finished_at"] = self.clock().isoformat()
            self.flush()
        report = dict(
            run_id=self.run_id,
            status=self.state["status"],
            stop_reason=self.state.get("stop_reason"),
            attempts=self.state["attempts"],
            max_attempts=self.max_attempts,
            eligibility_basis=self.state["eligibility_basis"],
            catalog_cards=len(self.rows),
            cards_by_club=dict(
                Counter(color.name for color in self.memberships.values())
            ),
            profile_cards=len(self.records["player_card"]),
            split_cells=len(self.split_log),
            empty_cells=sum(1 for _, rows in self.accepted if not rows),
            truncated_cells=self.truncated,
            salary_parity=self.state.get("salary_parity"),
            price_conflicts=len(self.price_conflicts),
            auto_activation=False,
            processed_hashes={
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(self.processed_path.glob("*.jsonl"))
            },
        )
        if self.timing_version == 2:
            report["timing_version"] = 2
        if self.season_policy is not None:
            recorded = self.state["freshness_policy"]
            report.update(
                freshness_policy_version=recorded["version"],
                freshness_policy_hash=recorded["policy_hash"],
            )
        if self.prices_only:
            report["mode"] = "prices_only"
        if "cells_from" in self.state:
            report["cells_from"] = self.state["cells_from"]
        if self.list_stats:
            report.update(
                mode=LIST_STATS,
                list_stat_names=list(LIST_STAT_NAMES),
                later_price_changes=self.state.get("later_price_changes"),
            )
        if self.official:
            partial = self.salary_range is not None or self.trait is not None
            report.update(
                coverage="partial" if partial else "full",
                seasons=season_coverage(self.official, self.rows, partial=partial),
            )
            if self.trait is not None:
                report.update(trait=self.trait, trait_spids=sorted(self.rows))
        _write_json(self.processed_path / "report.json", report)
        return report


def plan(
    clubs,
    *,
    max_attempts=None,
    catalog_only=False,
    prices_only=False,
    split_ovr=False,
    split_detail=False,
    list_stats=False,
    catalog=None,
    salary_range=None,
    trait=None,
    cells=None,
    cells_from=(),
):
    clubs = tuple(clubs)
    if split_detail and not split_ovr:
        raise ValueError("--split-detail은 --split-ovr와 함께 씁니다.")
    check_season_options(
        clubs,
        catalog_only=catalog_only,
        official=catalog,
        salary_range=salary_range,
        trait=trait,
    )
    if cells is None:
        cells = initial_cells(
            clubs,
            official=catalog,
            salary_range=salary_range,
            single=trait is not None,
        )
    else:
        check_seed_cells(
            clubs,
            cells,
            salary_range=salary_range,
            trait=trait,
            split_ovr=split_ovr,
            split_detail=split_detail,
        )
    if catalog_only and prices_only:
        raise ValueError("측정 실행과 가격 갱신 실행은 함께 쓸 수 없습니다.")
    mode = "catalog_only" if catalog_only else "prices_only" if prices_only else "full"
    result = dict(
        scope="real_data_branch_single_run",
        mode=mode,
        eligibility_basis=eligibility_basis(c.club for c in cells),
        initial_list_requests=len(cells),
        split_rule="only_when_exactly_200_rows",
        split_order=[
            "salary",
            *(["ovr"] if split_ovr else []),
            *(["birth_year", "height"] if split_detail else []),
            "position",
        ],
        parity_requests=len(tuple(dict.fromkeys(c.club for c in cells))),
        ability_requests=0
        if catalog_only or prices_only
        else "one_per_unique_card_at_reinforce_5",
        price_conflict="mark_key_unknown_and_report",
        retries=0,
        min_request_interval_seconds=1,
        max_attempts=max_attempts,
        approval_required="exact run-id and max-attempts before --run",
    )
    if cells_from:
        result.update(cells_from=list(cells_from))
        if catalog is not None:
            # 지난 실행에 없던 시즌은 이 실행이 받지 않는다. 눈에 띄게 남긴다.
            requested = {i for c in clubs if c.kind == "season" for i in c.season_ids}
            result["uncovered_seasons"] = sorted(set(catalog) - requested)
    if list_stats:
        result.update(
            mode=LIST_STATS,
            ability_requests=0,
            stat_rounds=[list(skills) for skills in STAT_ROUNDS],
            extra_list_requests="4_per_final_cell",
        )
    if catalog is not None:
        result["season_cards"] = {
            str(i): len(catalog[i]) for club in clubs for i in club.season_ids
        }
    return result


def _club(value):
    parts = value.split(":")
    if len(parts) != 3:
        raise argparse.ArgumentTypeError("클럽은 이름:리그ID:클럽ID 형식이어야 합니다.")
    try:
        return ClubSpec(parts[0], int(parts[1]), int(parts[2]))
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _nation(value):
    parts = value.split(":")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError("국가는 이름:국적ID 형식이어야 합니다.")
    try:
        return NationSpec(parts[0], int(parts[1]))
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _season(value):
    parts = value.split(":")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError("시즌은 이름:시즌ID[,시즌ID] 형식입니다.")
    try:
        first, *rest = (int(i) for i in parts[1].split(","))
        return SeasonSpec(parts[0], first, tuple(rest))
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _salary_range(value):
    parts = value.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise argparse.ArgumentTypeError("급여 범위는 최저:최고 형식입니다.")
    return int(parts[0]), int(parts[1])


def live_fetch(session, *, pacer=None):
    """기본 UA, 리디렉션 금지, 재시도 0회, 초당 1회로 전송한다."""
    from FRS.utils.crawling.get_response import (
        CollectionStopped,
        RequestPolicy,
        fetch_url,
    )

    pacer = pacer or SendStartPacer()

    def send(url, form, resource):
        # 폼이 없으면 GET이다(팀컬러 목록).
        stamp = None

        def transport(method, target, **options):
            nonlocal stamp
            # 실제 세션 호출 경계에서 기록한다. 응답/파일 기록 시간은 다음 대기에 흡수된다.
            stamp = pacer.mark_started()
            return session.request(method, target, **options)

        try:
            result = fetch_url(
                (url, None, None),
                policy=RequestPolicy(max_retries=0),
                method="GET" if form is None else "POST",
                data=form,
                transport=transport,
                wait_before_attempt=pacer.wait,
            )
        except CollectionStopped as error:
            raise CatalogStopped(error.failure["kind"], str(error.failure)) from None
        except ValueError as error:
            raise CatalogStopped("timing", str(error)) from None
        if result[0] is None:
            raise CatalogStopped(result[1]["kind"], "요청 실패")
        response = result[0]
        try:
            return TimedBody(response.content, stamp)
        finally:
            response.close()

    return send


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--club", action="append", type=_club, default=[])
    parser.add_argument(
        "--nation", action="append", type=_nation, default=[], help="이름:국적ID"
    )
    parser.add_argument(
        "--season",
        action="append",
        type=_season,
        default=[],
        help="이름:시즌ID[,시즌ID]",
    )
    parser.add_argument("--catalog-index", type=Path, help="저장한 공식 spid.json")
    parser.add_argument(
        "--cells-from",
        action="append",
        default=[],
        help="지난 완료 실행 ID. 그 실행의 마지막 칸에서 시작한다(--prices-only)",
    )
    parser.add_argument(
        "--salary-range", type=_salary_range, help="조각의 급여 범위(저:고)"
    )
    parser.add_argument("--trait", help="확인용 특성 이름(strTrait1)")
    parser.add_argument(
        "--run", action="store_true", help="별도 승인된 범위에서만 실행"
    )
    parser.add_argument("--run-id")
    parser.add_argument("--max-attempts", type=int)
    parser.add_argument("--template", type=Path, help="저장된 공식 검색 폼(JSON)")
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--position-field", help="확인된 포지션 필터 필드 이름")
    parser.add_argument(
        "--position",
        action="append",
        default=[],
        help="확인된 포지션 필터 값. 급여 한 값 칸이 200장일 때만 사용",
    )
    parser.add_argument(
        "--allow-empty-cells",
        action="store_true",
        help="합성 시험용. 확인된 결과 없음 구조는 이 옵션 없이도 빈 칸으로 인정한다",
    )
    parser.add_argument(
        "--catalog-only",
        action="store_true",
        help="목록·급여 대조만 요청해 카드 수를 잰다. 능력치·가공 파일 없음",
    )
    parser.add_argument(
        "--prices-only",
        action="store_true",
        help="목록·급여 대조만 요청해 가격·자격·목록 급여를 남긴다. 기존 배치와 합쳐 쓴다",
    )
    parser.add_argument(
        "--list-stats",
        action="store_true",
        help="목록 열을 바꿔 18개 능력치를 받는다. 능력치 상세 요청 없음",
    )
    parser.add_argument(
        "--split-ovr",
        action="store_true",
        help="포지션까지 나눠도 200장인 칸을 OVR 범위로 더 나눈다",
    )
    parser.add_argument(
        "--split-detail",
        action="store_true",
        help="OVR 한 값까지 200장인 칸을 출생 연도, 키로 더 나눈다",
    )
    args = parser.parse_args(argv)
    teams = [*args.club, *args.nation, *args.season]
    if args.cells_from:
        if teams or not args.prices_only:
            parser.error("--cells-from은 --prices-only에서 대상 옵션 없이 씁니다.")
        if not args.position_field or not args.position:
            parser.error("--cells-from에는 --position-field, --position이 필요합니다.")
    elif not teams:
        parser.error("--club, --nation, --season 중 하나 이상 명시해야 합니다.")
    if args.list_stats and (args.catalog_only or args.prices_only or args.nation):
        parser.error(
            "--list-stats는 --catalog-only, --prices-only, --nation과 함께 쓸 수 없습니다."
        )
    try:
        catalog = (
            None
            if args.catalog_index is None
            else catalog_index(
                json.loads(args.catalog_index.read_text(encoding="utf-8"))
            )
        )
        options = dict(
            catalog=catalog, salary_range=args.salary_range, trait=args.trait
        )
        if args.cells_from:
            manifests = []
            for run_id in args.cells_from:
                validate_run_id(run_id)
                path = args.root / "data/raw" / run_id / "manifest.json"
                manifests.append(json.loads(path.read_text(encoding="utf-8")))
            cells = previous_cells(manifests, args.position_field)
            teams = list(dict.fromkeys(cell.club for cell in cells))
            options.update(cells=cells, cells_from=args.cells_from)
        # 계획 계산이 옵션 조합을 요청 전에 검사한다.
        planned = plan(
            teams,
            max_attempts=args.max_attempts,
            catalog_only=args.catalog_only,
            prices_only=args.prices_only,
            split_ovr=args.split_ovr,
            split_detail=args.split_detail,
            list_stats=args.list_stats,
            **options,
        )
    except (OSError, ValueError, KeyError, CatalogStopped) as error:
        parser.error(str(error))
    if not args.run:
        print(
            json.dumps(
                planned,
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if not args.run_id or args.max_attempts is None or not args.template:
        parser.error(
            "--run은 --run-id, --max-attempts, --template을 모두 명시해야 합니다."
        )
    import requests

    template = json.loads(args.template.read_text(encoding="utf-8"))
    with requests.Session() as session:
        session.trust_env = False
        run = RealDataRun(
            args.root / "data/raw" / args.run_id,
            args.root / "data/processed" / args.run_id,
            live_fetch(session),
            run_id=args.run_id,
            clubs=teams,
            template=template,
            max_attempts=args.max_attempts,
            positions=args.position,
            position_field=args.position_field,
            allow_empty_cells=args.allow_empty_cells,
            catalog_only=args.catalog_only,
            prices_only=args.prices_only,
            list_values=args.prices_only,
            split_ovr=args.split_ovr,
            split_detail=args.split_detail,
            list_stats=args.list_stats,
            timing_version=2,
            season_policy=load_season_policy(),
            **options,
        )
        report = run.execute()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return (
        0
        if report["status"] in ("completed", "catalog_measured", PRICES_COLLECTED)
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
