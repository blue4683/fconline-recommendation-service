"""자동 크롤링 설정. 기본값은 요청을 보내지 않는다."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from FRS.schema.scope import ROOT

_INTEGERS = {
    "CRAWL_DAILY_LIMIT": "daily_limit",
    "CRAWL_BACKGROUND_RESERVE": "background_reserve",
    "CRAWL_WAIT_SECONDS": "wait_seconds",
    "CRAWL_DETAIL_LIMIT": "detail_limit",
}


@dataclass(frozen=True)
class CrawlSettings:
    auto: bool = False
    # KST 하루 요청 상한. 실패와 결과 미상도 센다.
    daily_limit: int = 4500
    # 남은 횟수가 이보다 적으면 백그라운드 작업을 멈춘다.
    background_reserve: int = 500
    # 추천 요청 하나가 수집을 기다리는 최대 시간
    wait_seconds: int = 240
    # 추천 요청 하나가 받는 상세 카드 수
    detail_limit: int = 90
    # 저장해 둔 공식 검색 폼
    template_path: Path = ROOT / "data/templates/club_career_form.json"
    raw_root: Path = ROOT / "data/raw/live"

    @classmethod
    def from_env(cls, environ=None):
        if environ is None:
            load_dotenv(ROOT / ".env", override=False)
            environ = os.environ
        values = {}
        auto = environ.get("CRAWL_AUTO", "").strip()
        if auto not in ("", "0", "1"):
            raise ValueError("CRAWL_AUTO는 0 또는 1이어야 합니다.")
        values["auto"] = auto == "1"
        for name, field in _INTEGERS.items():
            text = environ.get(name, "").strip()
            if not text:
                continue
            if not text.isdigit():
                raise ValueError(f"{name}은 0 이상의 정수여야 합니다.")
            values[field] = int(text)
        return cls(**values)
