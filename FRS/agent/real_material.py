"""관측 자료 공급기. 명시한 실행의 가공 결과만 읽는다.

최신 실행을 자동으로 고르지 않는다. 완료 보고서의 해시와 출처·배치 계약이 맞지
않으면 거절한다. 합성 경로(`FRS.agent.material`)는 바꾸지 않는다.
"""

import hashlib
import json
import re
from pathlib import Path

from FRS.agent.release import (
    RESOURCE_NAMES,
    ReleaseError,
    is_release_id,
    read_release,
    release_path,
)
from FRS.core.candidate_search.search import BatchSelection
from FRS.core.freshness import apply_roster_patch
from FRS.schema.models import (
    CardPrice,
    CardSalary,
    PlayerCard,
    ReinforceStats,
    SourceKind,
    TeamColor,
    TeamColorType,
)

RUN_ID_PATTERN = r"real-data-[a-z0-9]+(?:-[a-z0-9]+)*"
TEAM_COLOR_FILE = "team_color.jsonl"
# 소속 실행 여럿의 소속만 합친 파생 배치다. 팀컬러 자료로만 쓴다.
MEMBERSHIP_DERIVATION = "merge_memberships"
_FILES = {
    "cards": (PlayerCard, "player_card"),
    "salaries": (CardSalary, "card_salary"),
    "prices": (CardPrice, "card_price"),
    "reinforcements": (ReinforceStats, "reinforce_stats"),
    "team_colors": (TeamColor, "team_color"),
}


class RealMaterialError(ValueError):
    pass


def expire_patched(records, season_policy):
    """로스터 패치 전 관측의 기한을 줄인 사본. 정책이 없으면 그대로 돌려준다."""
    if season_policy is None:
        return records
    return {
        key: tuple(apply_roster_patch(row, season_policy) for row in rows)
        for key, rows in records.items()
    }


class CardIndex:
    """카드 번호별 행과 클럽별 소속 카드. 요청한 카드의 행만 꺼낸다."""

    def __init__(self, rows):
        self.by_spid = {key: {} for key in rows}
        for key, records in rows.items():
            for row in records:
                self.by_spid[key].setdefault(row.spid, []).append(row)
        # 만료·unknown 소속도 소속 카드로 둔다. 후보 검색이 사유와 함께 제외한다.
        self.members = {}
        for row in rows["team_colors"]:
            if row.type == TeamColorType.CLUB:
                self.members.setdefault(row.name, set()).add(row.spid)

    def spids(self, names):
        return set().union(*(self.members.get(name, ()) for name in names))

    def pick(self, spids):
        ordered = sorted(spids)
        return {
            key: tuple(row for spid in ordered for row in found.get(spid, ()))
            for key, found in self.by_spid.items()
        }


def _completed_report(path, run_id):
    report_path = path / "report.json"
    if not report_path.is_file():
        raise RealMaterialError("완료 보고서가 없습니다.")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if (
        report.get("status") != "completed"
        or report.get("run_id") != run_id
        or report.get("auto_activation") is not False
    ):
        raise RealMaterialError("완료된 실행의 보고서가 아닙니다.")
    hashes = report.get("processed_hashes")
    if not isinstance(hashes, dict) or set(hashes) != {
        f"{name}.jsonl" for _, name in _FILES.values()
    }:
        raise RealMaterialError("보고서의 가공 파일 해시 목록이 다릅니다.")
    return report


def team_color_report(path, run_id):
    """팀컬러 자료로 쓸 수 있는 실행의 보고서.

    완료 실행이거나, 클럽 검색으로 소속을 받은 가격 실행(`--prices-only`)이거나, 그런
    실행의 소속을 합친 파생 배치다. 시즌 검색에는 소속이 없어 받지 않는다.
    """
    report_path = path / "report.json"
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report.get("derivation") == MEMBERSHIP_DERIVATION:
            if (
                report.get("status") != "completed"
                or report.get("source_mode") != "derived"
                or report.get("run_id") != run_id
                or report.get("auto_activation") is not False
                or report.get("eligibility_basis") != "club_career_search"
                or TEAM_COLOR_FILE not in (report.get("processed_hashes") or {})
            ):
                raise RealMaterialError("소속을 합친 배치의 보고서가 아닙니다.")
            return report
        if report.get("mode") == "prices_only":
            if (
                report.get("status") != "prices_collected"
                or report.get("run_id") != run_id
                or report.get("auto_activation") is not False
                or report.get("eligibility_basis") != "club_career_search"
                or TEAM_COLOR_FILE not in (report.get("processed_hashes") or {})
            ):
                raise RealMaterialError(
                    "팀컬러로 쓸 수 있는 소속 실행의 보고서가 아닙니다."
                )
            return report
    return _completed_report(path, run_id)


def parse_rows(text, model, batch_id):
    rows = tuple(
        model.model_validate(json.loads(line)) for line in text.splitlines() if line
    )
    if any(row.source != SourceKind.WEB or row.batch_id != batch_id for row in rows):
        raise RealMaterialError("관측 출처/배치 계약과 일치하지 않습니다.")
    return rows


def read_team_colors(processed_root, run_id):
    """보고서 해시를 확인한 소속 행과 보고서."""
    if not isinstance(run_id, str) or not re.fullmatch(RUN_ID_PATTERN, run_id):
        raise RealMaterialError("실행 ID가 실데이터 실행 형식이 아닙니다.")
    path = Path(processed_root) / run_id
    report = team_color_report(path, run_id)
    data = (path / TEAM_COLOR_FILE).read_bytes()
    if hashlib.sha256(data).hexdigest() != report["processed_hashes"][TEAM_COLOR_FILE]:
        raise RealMaterialError(f"{TEAM_COLOR_FILE}의 해시가 보고서와 다릅니다.")
    return parse_rows(data.decode("utf-8"), TeamColor, run_id), report


class ObservedMaterial:
    """`MaterialProvider` 프로토콜을 따른다. 읽기 전용이며 네트워크를 쓰지 않는다.

    `run_id`에는 완료 실행 ID나 공개 묶음 ID를 준다. 묶음은 자료마다 다른 실행을 쓴다.
    """

    data_mode = "observed"

    def __init__(self, processed_root, run_id, *, season_policy=None):
        """`season_policy`는 서비스 공급에만 준다. 병합·적재는 원본 기한을 그대로 쓴다."""
        self.season_policy = season_policy
        processed_root = Path(processed_root)
        if is_release_id(run_id):
            self._open_release(processed_root, run_id)
        elif isinstance(run_id, str) and re.fullmatch(RUN_ID_PATTERN, run_id):
            self.run_id = run_id
            self.path = processed_root / run_id
            self.report = _completed_report(self.path, run_id)
            self.manifest_path = self.path / "report.json"
            # 자료별 (실행 ID, 파일, 해시). 단일 실행은 모두 같은 실행이다.
            self.sources = {
                name: (run_id, self.path, self.report["processed_hashes"][name_file])
                for _, name in _FILES.values()
                for name_file in (f"{name}.jsonl",)
            }
        else:
            raise RealMaterialError("실행 ID가 실데이터 실행 형식이 아닙니다.")
        self._rows = self._index = None
        self.verify_hashes()

    def _open_release(self, processed_root, release_id):
        releases = processed_root.parent / "releases"
        try:
            release = read_release(releases, release_id)
        except ReleaseError as error:
            raise RealMaterialError(str(error)) from None
        self.run_id = release_id
        self.manifest_path = release_path(releases, release_id)
        reports, self.sources = {}, {}
        for name in RESOURCE_NAMES:
            run_id = release["resources"][name]["run_id"]
            digest = release["resources"][name]["sha256"]
            if re.fullmatch(RUN_ID_PATTERN, run_id) is None:
                raise RealMaterialError("묶음의 실행 ID 형식이 다릅니다.")
            path = processed_root / run_id
            # 소속만 받은 실행은 팀컬러에만 쓸 수 있다.
            read = team_color_report if name == "team_color" else _completed_report
            reports[name] = read(path, run_id)
            if reports[name]["processed_hashes"][f"{name}.jsonl"] != digest:
                raise RealMaterialError(f"{name}의 해시가 묶음과 다릅니다.")
            self.sources[name] = (run_id, path, digest)
        # 시즌 코드 파일 같은 카드 부속 자료는 카드 실행에서 읽는다.
        self.path = self.sources["player_card"][1]
        self.report = dict(
            run_id=release_id,
            status="completed",
            source_mode="release",
            auto_activation=False,
            eligibility_basis=reports["team_color"].get("eligibility_basis"),
            processed_hashes={
                f"{name}.jsonl": self.sources[name][2] for name in RESOURCE_NAMES
            },
        )

    @property
    def batches(self):
        return BatchSelection(
            **{name: run_id for name, (run_id, *_) in self.sources.items()}
        )

    @property
    def material_id(self):
        return hashlib.sha256(
            json.dumps(self.report["processed_hashes"], sort_keys=True).encode()
        ).hexdigest()

    def verify_hashes(self):
        self._read_verified(keep=False)

    def _read_verified(self, *, keep):
        """해시가 보고서(묶음)와 같은지 확인한다. keep이면 검사한 bytes를 반환한다."""
        contents = {}
        for name, (_, path, digest) in self.sources.items():
            data = (path / f"{name}.jsonl").read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise RealMaterialError(f"{name}.jsonl의 해시가 보고서와 다릅니다.")
            if keep:
                contents[f"{name}.jsonl"] = data
        return contents

    def load(self, batches: BatchSelection) -> dict:
        """검증한 행을 메모리에 두고, 이후에는 파일 해시만 다시 확인한다.

        반환하는 사전은 요청마다 새로 만들지만 행 객체는 공유한다. 읽기 전용이다.
        """
        if not isinstance(batches, BatchSelection):
            raise TypeError("자료 종류별 BatchSelection을 명시해야 합니다.")
        if BatchSelection.model_validate(batches.model_dump()) != self.batches:
            raise RealMaterialError("명시한 배치가 이 실행과 일치하지 않습니다.")
        if self._rows is None:
            # 해시를 확인한 bytes를 그대로 해석해 확인 뒤 교체된 파일을 읽지 않는다.
            rows = self._parse(self._read_verified(keep=True))
            self._rows = expire_patched(rows, self.season_policy)
        else:
            self.verify_hashes()
        return dict(self._rows)

    def forget_rows(self):
        """읽어 둔 행을 버린다. 해시 확인은 계속 할 수 있다."""
        self._rows = self._index = None

    def load_teams(self, batches: BatchSelection, names) -> dict:
        """이 클럽들에 소속 관측이 있는 카드의 행만 돌려준다."""
        index = self._indexed(batches)
        return index.pick(index.spids(names))

    def load_cards(self, batches: BatchSelection, spids) -> dict:
        return self._indexed(batches).pick(set(spids))

    def _indexed(self, batches):
        rows = self.load(batches)
        if self._index is None:
            self._index = CardIndex(rows)
        return self._index

    def _parse(self, contents):
        result = {}
        for key, (model, name) in _FILES.items():
            lines = contents[f"{name}.jsonl"].decode("utf-8")
            result[key] = parse_rows(lines, model, self.sources[name][0])
        return result
