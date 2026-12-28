"""운영자용 한 줄 JSON 로그. 외부 응답에는 영향을 주지 않는다.

허용한 필드만 쓴다. 요청 원문, 예외 메시지 본문, 자격 증명, 로컬 절대 경로,
선수별 결과는 인자로 받지 않는다. 예외는 종류와 발생 위치만 남긴다.
"""

import json
import logging
import sys
from pathlib import Path

from FRS.schema.scope import ROOT

LOGGER_NAME = "frs.api"


class _StderrHandler(logging.StreamHandler):
    """기록 시점의 표준 오류를 쓴다. 나중에 바뀌거나 닫힌 스트림을 붙잡지 않는다."""

    def __init__(self):
        logging.Handler.__init__(self)

    @property
    def stream(self):
        return sys.stderr


def _configure():
    # uvicorn은 루트 로거를 설정하지 않으므로 처리기를 직접 붙여야 INFO가 출력된다.
    logger = logging.getLogger(LOGGER_NAME)
    if not logger.handlers:
        handler = _StderrHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False
    return logger


_logger = _configure()


def log_event(event, *, level=logging.INFO, **fields):
    _logger.log(level, json.dumps(dict(event=event, **fields), separators=(",", ":")))


def error_location(exc):
    """저장소 안의 가장 깊은 프레임. 없으면 마지막 프레임의 파일 이름만 쓴다."""
    fallback = None
    inside = None
    trace = exc.__traceback__
    while trace is not None:
        path = Path(trace.tb_frame.f_code.co_filename)
        fallback = f"{path.name}:{trace.tb_lineno}"
        if path.is_relative_to(ROOT) and "site-packages" not in path.parts:
            inside = f"{path.relative_to(ROOT).as_posix()}:{trace.tb_lineno}"
        trace = trace.tb_next
    return inside or fallback


def log_failure(event, exc, **fields):
    log_event(
        event,
        level=logging.ERROR,
        **fields,
        error_type=type(exc).__name__,
        location=error_location(exc),
    )
