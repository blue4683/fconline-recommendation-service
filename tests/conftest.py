import hashlib
import pickle
import socket
import threading

import pytest
import requests

from FRS.utils.crawling import realdata_catalog, verify_realdata
from FRS.utils.crawling.player_list_parser import parse_player_list

# 차단 전의 원본을 한 번만 잡는다. 모듈·함수 범위 차단이 겹쳐도 원본으로 통과한다.
_REAL_CONNECT = socket.socket.connect
_REAL_SOCKETPAIR = socket.socketpair
_local = threading.local()


def _socketpair(*args, **kwargs):
    """Windows의 socketpair는 루프백 connect로 구현돼 있어 호출 중에만 허용한다."""
    previous = getattr(_local, "in_socketpair", False)
    _local.in_socketpair = True
    try:
        return _REAL_SOCKETPAIR(*args, **kwargs)
    finally:
        _local.in_socketpair = previous


def forbid_network(
    monkeypatch, message="단위 테스트에서는 네트워크를 사용할 수 없습니다."
):
    """소켓 연결을 막는다. asyncio 내부의 socketpair 연결만 예외다."""

    def blocked(*args, **kwargs):
        raise AssertionError(message)

    def connect(self, address):
        if getattr(_local, "in_socketpair", False):
            return _REAL_CONNECT(self, address)
        raise AssertionError(message)

    monkeypatch.setattr(socket, "socketpair", _socketpair)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    """기본 테스트에서 외부 요청과 실제 DB 접속을 금지한다."""
    forbid_network(monkeypatch)

    def blocked(*args, **kwargs):
        raise AssertionError("단위 테스트에서는 네트워크를 사용할 수 없습니다.")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked)


_parsed = {}


def _memo(function):
    """같은 본문·조건의 파싱 결과를 재사용한다. 매번 새 객체를 돌려준다."""

    def cached(body, *context):
        key = (
            function.__qualname__,
            hashlib.sha256(body).digest(),
            *(c.model_dump_json() for c in context),
        )
        if key not in _parsed:
            _parsed[key] = pickle.dumps(function(body, *context))
        return pickle.loads(_parsed[key])

    return cached


@pytest.fixture(scope="module")
def reuse_parsed_lists():
    with pytest.MonkeyPatch.context() as patch:
        for module in (realdata_catalog, verify_realdata):
            patch.setattr(module, "parse_player_list", _memo(parse_player_list))
        patch.setattr(verify_realdata, "_list_rows", _memo(verify_realdata._list_rows))
        yield
    _parsed.clear()
