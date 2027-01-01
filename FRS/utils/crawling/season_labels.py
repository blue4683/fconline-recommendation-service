"""저장해 둔 목록 응답에서 시즌 코드를 뽑는다. 네트워크를 쓰지 않는다.

시즌 ID는 spid의 앞자리이고 코드는 시즌 아이콘 파일 이름(예: 21UCL)이다. 한 시즌 ID에
코드가 둘이면 추정하지 않고 뺀다. 결과는 가공 파일 해시에 들어가지 않는 별도 파일이다.
"""

import argparse
import json
import re
from pathlib import Path

from FRS.api.agent_cards import SEASON_LABEL_FILE

_ROW = re.compile(
    r'<div class="season"><img src="[^"]*/season/([A-Za-z0-9_-]{1,24})\.png"'
    r'(?:(?!<div class="season">).){0,600}?name="Strong([0-9]{7,9})"',
    re.DOTALL,
)


def season_codes(bodies):
    found = {}
    for body in bodies:
        for code, spid in _ROW.findall(body):
            found.setdefault(int(spid) // 1_000_000, set()).add(code)
    return {
        season: next(iter(codes))
        for season, codes in sorted(found.items())
        if len(codes) == 1
    }


def run_season_codes(data_root, run_id):
    """저장해 둔 실행 응답의 시즌 코드. 원본이 없으면 비어 있다."""
    return season_codes(
        path.read_text(encoding="utf-8", errors="replace")
        for path in sorted((Path(data_root) / "raw" / run_id).glob("*.body"))
    )


def write_season_labels(processed, run_id, seasons):
    (Path(processed) / SEASON_LABEL_FILE).write_text(
        json.dumps(dict(run_id=run_id, seasons=seasons), ensure_ascii=False),
        encoding="utf-8",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    processed = args.root / "data/processed" / args.run_id
    if not (processed / "report.json").is_file():
        raise SystemExit("완료된 실행의 보고서가 없습니다.")
    seasons = run_season_codes(args.root / "data", args.run_id)
    if not seasons:
        raise SystemExit("시즌 코드를 찾지 못했습니다.")
    write_season_labels(processed, args.run_id, seasons)
    print(f"{args.run_id}: 시즌 {len(seasons)}개")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
