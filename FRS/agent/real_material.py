"""관측 자료 공급기. 명시한 실행의 가공 결과만 읽는다.

최신 실행을 자동으로 고르지 않는다. 완료 보고서의 해시와 출처·배치 계약이 맞지
않으면 거절한다. 합성 경로(`FRS.agent.material`)는 바꾸지 않는다.
"""

import hashlib
import json
import re
from pathlib import Path

from FRS.core.candidate_search.search import BatchSelection
from FRS.core.freshness import apply_roster_patch
from FRS.schema.models import (
    CardPrice,
    CardSalary,
    PlayerCard,
    ReinforceStats,
    SourceKind,
    TeamColor,
)

RUN_ID_PATTERN = r"real-data-[a-z0-9]+(?:-[a-z0-9]+)*"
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


class ObservedMaterial:
    """`MaterialProvider` 프로토콜을 따른다. 읽기 전용이며 네트워크를 쓰지 않는다."""

    data_mode = "observed"

    def __init__(self, processed_root, run_id, *, season_policy=None):
        """`season_policy`는 서비스 공급에만 준다. 병합·적재는 원본 기한을 그대로 쓴다."""
        self.season_policy = season_policy
        if not isinstance(run_id, str) or re.fullmatch(RUN_ID_PATTERN, run_id) is None:
            raise RealMaterialError("실행 ID가 실데이터 실행 형식이 아닙니다.")
        self.run_id = run_id
        self.path = Path(processed_root) / run_id
        report_path = self.path / "report.json"
        if not report_path.is_file():
            raise RealMaterialError("완료 보고서가 없습니다.")
        self.report = json.loads(report_path.read_text(encoding="utf-8"))
        if (
            self.report.get("status") != "completed"
            or self.report.get("run_id") != run_id
            or self.report.get("auto_activation") is not False
        ):
            raise RealMaterialError("완료된 실행의 보고서가 아닙니다.")
        self._rows = None
        self.verify_hashes()

    @property
    def batches(self):
        return BatchSelection(**{name: self.run_id for _, name in _FILES.values()})

    @property
    def material_id(self):
        return hashlib.sha256(
            json.dumps(self.report["processed_hashes"], sort_keys=True).encode()
        ).hexdigest()

    def verify_hashes(self):
        self._read_verified(keep=False)

    def _read_verified(self, *, keep):
        """해시가 보고서와 같은지 확인한다. keep이면 검사한 bytes를 반환한다."""
        expected = self.report.get("processed_hashes")
        if not isinstance(expected, dict) or set(expected) != {
            f"{name}.jsonl" for _, name in _FILES.values()
        }:
            raise RealMaterialError("보고서의 가공 파일 해시 목록이 다릅니다.")
        contents = {}
        for name, digest in expected.items():
            data = (self.path / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise RealMaterialError(f"{name}의 해시가 보고서와 다릅니다.")
            if keep:
                contents[name] = data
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

    def _parse(self, contents):
        result = {}
        for key, (model, name) in _FILES.items():
            lines = contents[f"{name}.jsonl"].decode("utf-8")
            rows = tuple(
                model.model_validate(json.loads(line))
                for line in lines.splitlines()
                if line
            )
            if any(
                row.source != SourceKind.WEB or row.batch_id != self.run_id
                for row in rows
            ):
                raise RealMaterialError("관측 출처/배치 계약과 일치하지 않습니다.")
            result[key] = rows
        return result
