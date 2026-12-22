import asyncio
import logging

import pytest
from nats.errors import SlowConsumerError
from prometheus_client import REGISTRY

from orderflow.common import natsio
from orderflow.common.config import NatsSettings

DROPS = "orderflow_nats_slow_consumer_drops_total"
CONNECTED = "orderflow_nats_connected"


class FakeClient:
    def __init__(self, is_connected=True, close_error=None):
        self.is_connected = is_connected
        self.close_error = close_error
        self.calls = []

    async def drain(self):
        self.calls.append("drain")

    async def close(self):
        self.calls.append("close")
        if self.close_error:
            raise self.close_error


async def nats_handshake(reader, writer):
    """Just enough of a NATS server for the real client to connect."""
    writer.write(b'INFO {"max_payload": 1048576}\r\n')
    while line := await reader.readline():
        if line == b"PING\r\n":
            writer.write(b"PONG\r\n")
    writer.close()


async def test_connect_logs_in_and_never_gives_up(monkeypatch):
    calls = []

    async def connect(url, **options):
        calls.append((url, options))

    monkeypatch.setattr(natsio.nats, "connect", connect)

    await natsio.connect_nats(NatsSettings(url="nats://x", password="pw"), "test")

    [(url, options)] = calls
    assert url == "nats://x"
    assert (options["user"], options["password"]) == ("svc", "pw")
    assert options["max_reconnect_attempts"] == -1
    assert options["ping_interval"] <= 10


async def test_connect_waits_for_a_server_that_starts_late(unused_tcp_port, caplog):
    """Uses the real client, because waiting on the first connection is its behaviour."""
    settings = NatsSettings(url=f"nats://127.0.0.1:{unused_tcp_port}", password="hunter2")
    connecting = asyncio.create_task(natsio.connect_nats(settings, "test"))
    await asyncio.sleep(0.2)
    assert not connecting.done()

    async with await asyncio.start_server(nats_handshake, "127.0.0.1", unused_tcp_port):
        nc = await asyncio.wait_for(connecting, timeout=5)
        assert nc.is_connected
        assert REGISTRY.get_sample_value(CONNECTED) == 1
        await natsio.close_nats(nc)

    assert nc.is_closed
    assert REGISTRY.get_sample_value(CONNECTED) == 0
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


async def test_the_connected_metric_follows_an_outage():
    await natsio._on_disconnected()
    assert REGISTRY.get_sample_value(CONNECTED) == 0
    await natsio._on_reconnected()
    assert REGISTRY.get_sample_value(CONNECTED) == 1


def test_closing_fits_in_the_ten_seconds_docker_allows():
    assert natsio._CLOSE_TIMEOUT_S <= 8  # the feed needs about a second of its own


async def test_close_drains_a_connected_client():
    nc = FakeClient()

    await natsio.close_nats(nc)

    assert nc.calls == ["drain"]


@pytest.mark.parametrize("close_error", [None, ConnectionResetError(), RuntimeError(), TypeError()])
async def test_close_does_not_raise_while_nats_is_down(close_error):
    nc = FakeClient(is_connected=False, close_error=close_error)

    await natsio.close_nats(nc)

    assert nc.calls == ["close"]


async def test_close_does_not_raise_when_nats_has_just_died(unused_tcp_port):
    """Uses the real client, which fails in its own ways when it still holds unsent data."""
    writers = []

    async def handshake(reader, writer):
        writers.append(writer)
        await nats_handshake(reader, writer)

    server = await asyncio.start_server(handshake, "127.0.0.1", unused_tcp_port)
    settings = NatsSettings(url=f"nats://127.0.0.1:{unused_tcp_port}", password="pw")
    nc = await natsio.connect_nats(settings, "test")
    server.close()
    writers[0].transport.abort()
    while nc.is_connected:  # noqa: ASYNC110 - the client offers no event for this
        await asyncio.sleep(0.001)
    await nc.publish("a", b"unsent")

    await natsio.close_nats(nc)

    assert nc.is_closed


async def test_close_gives_up_on_a_server_that_does_not_answer(monkeypatch, caplog):
    monkeypatch.setattr(natsio, "_CLOSE_TIMEOUT_S", 0.01)
    nc = FakeClient()
    nc.drain = asyncio.Event().wait

    with caplog.at_level(logging.WARNING):
        await natsio.close_nats(nc)

    assert "did not close cleanly" in caplog.text
