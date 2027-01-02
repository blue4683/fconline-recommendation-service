"""테스트의 네트워크 차단이 socketpair만 통과시키는지 확인한다."""

import asyncio
import socket

import pytest

pytestmark = pytest.mark.windows

LOCAL_SERVICES = [11434, 27017]  # Ollama, MongoDB


@pytest.mark.parametrize("port", LOCAL_SERVICES)
@pytest.mark.parametrize("after_socketpair", [False, True])
def test_local_services_stay_blocked(port, after_socketpair):
    if after_socketpair:
        for end in socket.socketpair():
            end.close()
    address = ("127.0.0.1", port)
    with socket.socket() as client:
        with pytest.raises(AssertionError, match="네트워크"):
            client.connect(address)
        with pytest.raises(AssertionError, match="네트워크"):
            client.connect_ex(address)
    with pytest.raises(AssertionError, match="네트워크"):
        socket.create_connection(address, timeout=1)


def test_socketpair_and_event_loop_still_work():
    left, right = socket.socketpair()
    with left, right:
        left.sendall(b"ok")
        assert right.recv(2) == b"ok"

    async def noop():
        return 1

    assert asyncio.run(noop()) == 1
