"""D2·D3의 확정값. 수집·디렉터리 생성·삭제를 실행하지 않는다."""

from pathlib import Path
from types import MappingProxyType

from FRS.schema.models import Position, TeamColorType

ROOT = Path(__file__).resolve().parents[2]
LOCAL_PATHS = MappingProxyType(
    {
        "raw": ROOT / "data/raw",
        "processed": ROOT / "data/processed",
        "backups": ROOT / "backups",
        "models": ROOT / "artifacts/models",
    }
)
# 합성 시연 자료와 기존 수집 도구의 클럽. 바꾸면 합성 자료 bytes가 달라진다.
PRIORITY_CLUBS = ("리버풀", "첼시", "바이에른 뮌헨")
# 추천·조회·묶음 검사가 받는 클럽. 이름은 공식 검색 화면 표기다.
SERVICE_CLUBS = PRIORITY_CLUBS + (
    "레알 마드리드",
    "FC 바르셀로나",
    "맨체스터 유나이티드",
    "맨체스터 시티",
    "아스널",
    "토트넘 홋스퍼",
    "파리 생제르맹",
    "유벤투스",
    "AS 로마",
    "피오렌티나",
    "코모 1907",
)
SUPPORTED_REINFORCEMENTS = tuple(range(5, 12))
# 게임에서 사용할 수 없어 추천·조회에서 빼는 시즌(2027-01-01 사용자 결정).
# 110은 ICONTM_B다. 수집·보관 자료는 그대로 둔다.
UNUSABLE_SEASONS = frozenset({110})
SUPPORTED_TEAM_COLOR_TYPES = frozenset({TeamColorType.CLUB})

FORMATION_SLOTS = MappingProxyType(
    {
        "4-2-3-1": tuple(
            Position(p)
            for p in (
                "GK",
                "RCB",
                "LCB",
                "RB",
                "LB",
                "RDM",
                "LDM",
                "CAM",
                "RAM",
                "LAM",
                "ST",
            )
        ),
        "4-1-2-3": tuple(
            Position(p)
            for p in (
                "GK",
                "RCB",
                "LCB",
                "RB",
                "LB",
                "CDM",
                "RCM",
                "LCM",
                "ST",
                "RW",
                "LW",
            )
        ),
        "4-2-2-2": tuple(
            Position(p)
            for p in (
                "GK",
                "RCB",
                "LCB",
                "RB",
                "LB",
                "RDM",
                "LDM",
                "RM",
                "LM",
                "RS",
                "LS",
            )
        ),
    }
)


def usable_card(spid: int) -> bool:
    """시즌 번호는 spid의 앞자리다."""
    return spid // 1_000_000 not in UNUSABLE_SEASONS


def formation_slots(formation: str) -> tuple[Position, ...]:
    try:
        return FORMATION_SLOTS[formation]
    except KeyError:
        raise ValueError("MVP에서 지원하지 않는 포메이션입니다.") from None


def supports_reinforcement(level: int) -> bool:
    return type(level) is int and level in SUPPORTED_REINFORCEMENTS


def supports_team_color(kind: TeamColorType) -> bool:
    return kind in SUPPORTED_TEAM_COLOR_TYPES
