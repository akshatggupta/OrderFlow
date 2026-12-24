import asyncio
import itertools

import pytest

from orderflow.common import natsio
from orderflow.common.config import MetricsSettings, NatsSettings
from orderflow.ingestion import service
from orderflow.ingestion.config import DeribitSettings, IngestionSettings
from orderflow.v1 import orderflow_pb2 as pb

SETTINGS = IngestionSettings(
    nats=NatsSettings(url="nats://unused", password="pw"),
    deribit=DeribitSettings(url="ws://unused", symbols=("BTC-PERPETUAL",), credentials=None),
    metrics=MetricsSettings(port=0),
)


class FakeNats:
    is_connected = True
    is_closed = False
    pending_data_size = 0

    def __init__(self):
        self.sent = []
        self.error = None
        self.drained = False

    async def publish(self, subject, payload):
        if self.error:
            raise self.error
        self.sent.append((subject, payload))

    async def drain(self):
        self.drained = True


class FakeFeed:
    """Runs `script`, then waits like a real feed unless told to end."""

    exchange = "fake"
    test_exchange = True

    def __init__(self, script=None, ends=False):
        self.script = script
        self.ends = ends
        self.cancelled = False

    async def run(self, sink):
        if self.script:
            await self.script(sink)
        if self.ends:
            return
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


@pytest.fixture
def nc(monkeypatch):
    client = FakeNats()

    async def connect(settings, name):
        return client

    monkeypatch.setattr(natsio, "connect_nats", connect)
    monkeypatch.setattr(service, "start_metrics", lambda settings: None)
    monkeypatch.setattr(service, "_STATUS_INTERVAL_S", 0.02)
    return client


async def test_status_is_published_while_the_exchange_is_disconnected(nc):
    feed = FakeFeed()
    running = asyncio.create_task(service.run(SETTINGS, feed))
    await asyncio.sleep(0.1)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert 3 <= len(nc.sent) <= 6
    assert {subject for subject, _ in nc.sent} == {"status.feed.fake"}
    statuses = [pb.FeedStatus.FromString(payload) for _, payload in nc.sent]
    assert not any(status.connected for status in statuses)
    assert all(status.test_exchange for status in statuses)
    assert feed.cancelled
    assert nc.drained


async def test_a_feed_crash_stops_the_service(nc):
    async def crash(sink):
        raise ValueError("boom")

    with pytest.RaisesGroup(pytest.RaisesExc(ValueError, match="boom")):
        await asyncio.wait_for(service.run(SETTINGS, FakeFeed(crash)), timeout=1)

    assert nc.drained


async def test_a_status_crash_stops_the_feed(nc):
    nc.error = RuntimeError("client closed")
    feed = FakeFeed()

    with pytest.RaisesGroup(pytest.RaisesExc(RuntimeError, match="client closed")):
        await asyncio.wait_for(service.run(SETTINGS, feed), timeout=1)

    assert feed.cancelled
    assert nc.drained


async def test_a_feed_that_ends_stops_the_service_cleanly(nc):
    async def one_quote(sink):
        await sink.on_quote(pb.Quote(meta=pb.Meta(symbol="A")))

    await asyncio.wait_for(service.run(SETTINGS, FakeFeed(one_quote, ends=True)), timeout=1)

    assert nc.sent[0][0] == "marketdata.quote.fake.A"
    assert nc.drained


async def test_the_status_schedule_absorbs_publish_time_and_skips_missed_ticks():
    starts = []
    clock = asyncio.get_running_loop().time

    class SlowPublisher:
        status_changed = asyncio.Event()

        async def publish_status(self):
            starts.append(clock())
            await asyncio.sleep(1.2 if len(starts) == 2 else 0.3)

    task = asyncio.create_task(service._publish_status(SlowPublisher()))
    await asyncio.sleep(3.4)
    task.cancel()

    gaps = [later - earlier for earlier, later in itertools.pairwise(starts)]
    assert gaps == pytest.approx([1.0, 1.2, 1.0], abs=0.1)


async def test_a_short_disconnect_is_reported_although_it_falls_between_two_ticks(nc, monkeypatch):
    monkeypatch.setattr(service, "_STATUS_INTERVAL_S", 60)

    async def reconnect(sink):
        for change in (lambda: sink.on_connected(raw_trades=True), sink.on_disconnected):
            change()
            await asyncio.sleep(0.02)
        sink.on_connected(raw_trades=True)
        await asyncio.sleep(0.02)

    await asyncio.wait_for(service.run(SETTINGS, FakeFeed(reconnect, ends=True)), timeout=2)

    states = [pb.FeedStatus.FromString(payload).connected for _, payload in nc.sent]
    assert states[-3:] == [True, False, True]
