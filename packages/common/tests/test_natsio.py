import asyncio
import logging

import pytest
from nats.errors import ConnectionReconnectingError, SlowConsumerError
from orderflow.common import natsio
from orderflow.common.config import NatsSettings
from prometheus_client import REGISTRY

DROPS = "orderflow_nats_slow_consumer_drops_total"


class FakeClient:
    def __init__(self, drain_error=None, close_error=None):
        self.drain_error = drain_error
        self.close_error = close_error
        self.calls = []

    async def drain(self):
        self.calls.append("drain")
        if self.drain_error:
            raise self.drain_error

    async def close(self):
        self.calls.append("close")
        if self.close_error:
            raise self.close_error


async def test_connect_waits_for_a_server_that_starts_late(unused_tcp_port, caplog):
    """Uses the real client, because waiting on the first connection is its behaviour."""

    async def nats_handshake(reader, writer):
        writer.write(b'INFO {"max_payload": 1048576}\r\n')
        while line := await reader.readline():
            if line == b"PING\r\n":
                writer.write(b"PONG\r\n")
        writer.close()

    settings = NatsSettings(url=f"nats://127.0.0.1:{unused_tcp_port}", password="hunter2")
    connecting = asyncio.create_task(natsio.connect_nats(settings, "test"))
    await asyncio.sleep(0.2)
    assert not connecting.done()

    async with await asyncio.start_server(nats_handshake, "127.0.0.1", unused_tcp_port):
        nc = await asyncio.wait_for(connecting, timeout=5)
        assert nc.is_connected
        await natsio.close_nats(nc)

    assert nc.is_closed
    assert "ConnectionRefusedError" in caplog.text
    assert "hunter2" not in caplog.text


async def test_slow_consumer_drops_are_counted_and_not_logged(caplog):
    before = REGISTRY.get_sample_value(DROPS)

    await natsio._on_error(SlowConsumerError(subject="a", reply="", sid=1, sub=None))

    assert REGISTRY.get_sample_value(DROPS) == before + 1
    assert not caplog.records


async def test_other_errors_are_logged(caplog):
    await natsio._on_error(OSError("boom"))

    assert "boom" in caplog.text


async def test_close_drains_a_connected_client():
    nc = FakeClient()

    await natsio.close_nats(nc)

    assert nc.calls == ["drain"]


@pytest.mark.parametrize("close_error", [None, ConnectionResetError()])
async def test_close_does_not_raise_while_nats_is_down(close_error):
    nc = FakeClient(drain_error=ConnectionReconnectingError(), close_error=close_error)

    await natsio.close_nats(nc)

    assert nc.calls == ["drain", "close"]


async def test_close_gives_up_on_a_server_that_does_not_answer(monkeypatch, caplog):
    monkeypatch.setattr(natsio, "_CLOSE_TIMEOUT_S", 0.01)
    nc = FakeClient()
    nc.drain = asyncio.Event().wait

    with caplog.at_level(logging.WARNING):
        await natsio.close_nats(nc)

    assert "did not close cleanly" in caplog.text
