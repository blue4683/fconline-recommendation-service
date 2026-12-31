"""공개 묶음(release)의 형식과 읽기. 자료별로 어느 완료 실행을 쓸지 고정한다.

`data/releases/<release_id>.json`. 서비스는 사람이 지정한 묶음 ID만 읽고, 최신 묶음을
고르지 않는다. 되돌릴 때는 묶음의 `previous`를 지정한다. 만들기와 검사는
`python -m FRS.utils.release`가 한다.
"""

import json
import re
from pathlib import Path

RELEASE_VERSION = 1
RELEASE_ID_PATTERN = r"release-[a-z0-9]+(?:-[a-z0-9]+)*"
RESOURCE_NAMES = (
    "player_card",
    "card_salary",
    "card_price",
    "reinforce_stats",
    "team_color",
)
# 급여와 강화 차이는 카드 관측의 버전에 묶여 있어 같은 실행에서만 쓴다.
CARD_BOUND = ("player_card", "card_salary", "reinforce_stats")
CHECK_NAMES = ("missing_cards", "truncated_cells", "price_change", "team_color_cards")


class ReleaseError(ValueError):
    pass


def is_release_id(value):
    return (
        isinstance(value, str) and re.fullmatch(RELEASE_ID_PATTERN, value) is not None
    )


def release_path(releases_root, release_id):
    if not is_release_id(release_id):
        raise ReleaseError("묶음 ID가 release- 형식이 아닙니다.")
    return Path(releases_root) / f"{release_id}.json"


def read_release(releases_root, release_id):
    """형식이 맞고 모든 검사를 통과한 묶음만 돌려준다."""
    path = release_path(releases_root, release_id)
    try:
        release = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ReleaseError(f"{release_id}: 묶음 파일을 읽을 수 없습니다.") from None
    if (
        not isinstance(release, dict)
        or release.get("release_version") != RELEASE_VERSION
        or release.get("release_id") != release_id
        or not (
            release.get("previous") is None or is_release_id(release.get("previous"))
        )
    ):
        raise ReleaseError(f"{release_id}: 묶음 형식이 다릅니다.")
    resources = release.get("resources")
    if (
        not isinstance(resources, dict)
        or set(resources) != set(RESOURCE_NAMES)
        or any(
            not isinstance(item, dict)
            or set(item) != {"run_id", "sha256"}
            or not all(isinstance(value, str) for value in item.values())
            for item in resources.values()
        )
    ):
        raise ReleaseError(f"{release_id}: 자료 목록이 다릅니다.")
    if len({resources[name]["run_id"] for name in CARD_BOUND}) != 1:
        raise ReleaseError(f"{release_id}: 카드·급여·강화는 같은 실행이어야 합니다.")
    checks = release.get("checks")
    if (
        not isinstance(checks, dict)
        or set(checks) != set(CHECK_NAMES)
        or any(
            not isinstance(item, dict) or item.get("passed") is not True
            for item in checks.values()
        )
    ):
        raise ReleaseError(f"{release_id}: 검사를 통과하지 못한 묶음입니다.")
    return release
