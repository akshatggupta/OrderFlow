"""The real ingestion service with a fake exchange and a real NATS."""

import asyncio
import contextlib
import time
from collections import defaultdict
from collections.abc import AsyncIterator

import pytest
from nats.aio.client import Client
from nats.aio.subscription import Subscription
from nats.js import JetStreamContext

from orderflow.cli.probe import probe
from orderflow.common import subjects
from orderflow.common.config import MetricsSettings
from orderflow.ingestion import service
from orderflow.ingestion.config import DeribitSettings, IngestionSettings
from orderflow.ingestion.feed import Feed, Sink
from orderflow.v1 import orderflow_pb2 as pb

from .conftest import NatsServer

pytestmark = pytest.mark.integration

MESSAGES = 10_000
SYMBOLS = ("BTC-PERPETUAL", "ETH-PERPETUAL")


def _meta(symbol: str) -> pb.Meta:
    now_ns = time.time_ns()
    return pb.Meta(
        exchange="fake", symbol=symbol, exchange_ts_ms=now_ns // 1_000_000, recv_ts_ns=now_ns
    )


class BurstFeed(Feed):
    """Sends MESSAGES quotes and trades as fast as it can, then ends."""

    exchange = "fake"
    test_exchange = True

    async def run(self, sink: Sink) -> None:
        for number in range(MESSAGES):
            meta = _meta(SYMBOLS[number % 2])
            if number % 4 < 2:
                await sink.on_quote(pb.Quote(meta=meta, bid_px=number))
            else:
                await sink.on_trade(pb.Trade(meta=meta, price=number))


class SteadyFeed(Feed):
    """Connects, then sends a quote every 10 ms until cancelled."""

    exchange = "fake"
    test_exchange = True

    async def run(self, sink: Sink) -> None:
        sink.on_connected(raw_trades=True)
        while True:
            await sink.on_quote(pb.Quote(meta=_meta(SYMBOLS[0])))
            await asyncio.sleep(0.01)


@pytest.fixture
def settings(nats_server: NatsServer) -> IngestionSettings:
    return IngestionSettings(
        nats=nats_server.svc,
        deribit=DeribitSettings(url="unused", symbols=(), credentials=None),
        metrics=MetricsSettings(port=0),  # any free port
    )


@pytest.fixture
async def steady_service(settings: IngestionSettings) -> AsyncIterator[asyncio.Task[None]]:
    task = asyncio.create_task(service.run(settings, SteadyFeed()))
    yield task
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def _next_quote(subscription: Subscription) -> pb.Quote:
    return pb.Quote.FromString((await subscription.next_msg(timeout=15)).data)


async def test_every_message_arrives_in_order_and_is_stored(
    nc: Client, js: JetStreamContext, settings: IngestionSettings
) -> None:
    subscription = await nc.subscribe(subjects.ALL_MARKET_DATA)
    await nc.flush()

    await service.run(settings, BurstFeed())
    received = [await subscription.next_msg(timeout=5) for _ in range(MESSAGES)]

    numbers = []
    sequences = defaultdict(list)
    for msg in received:
        is_quote = msg.subject.startswith("marketdata.quote.")
        message = (pb.Quote if is_quote else pb.Trade).FromString(msg.data)
        numbers.append(message.bid_px if is_quote else message.price)
        sequences[msg.subject].append(message.meta.seq)
    assert numbers == list(range(MESSAGES))
    assert sequences == {
        build("fake", symbol): list(range(1, MESSAGES // 4 + 1))
        for build in (subjects.quote, subjects.trade)
        for symbol in SYMBOLS
    }

    # JetStream stores plain publishes in the background, so give it a moment.
    async with asyncio.timeout(10):
        while (await js.stream_info("MARKETDATA")).state.messages < MESSAGES:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    assert (await js.stream_info("MARKETDATA")).state.messages == MESSAGES


async def test_feed_status_arrives(nc: Client, steady_service: asyncio.Task[None]) -> None:
    subscription = await nc.subscribe(subjects.feed_status("fake"))

    status = pb.FeedStatus.FromString((await subscription.next_msg(timeout=5)).data)

    assert status.exchange == "fake"
    assert status.connected
    assert status.raw_trades
    assert 0 < status.last_msg_ns <= status.sent_ns


async def test_probe_measures_the_running_service(
    settings: IngestionSettings, steady_service: asyncio.Task[None]
) -> None:
    report = await probe(settings.nats, count=100, timeout=10)

    assert report.count == 100
    assert 0 < report.p50 <= report.p99 <= report.max


async def test_service_survives_a_nats_restart(
    nc: Client, nats_server: NatsServer, steady_service: asyncio.Task[None]
) -> None:
    subscription = await nc.subscribe(subjects.ALL_MARKET_DATA)
    before = await _next_quote(subscription)

    await asyncio.to_thread(nats_server.restart)
    restarted_ns = time.time_ns()
    after = await _next_quote(subscription)
    while after.meta.recv_ts_ns < restarted_ns:  # skip what was queued before the restart
        after = await _next_quote(subscription)

    assert not steady_service.done()
    assert after.meta.run_id == before.meta.run_id  # the same process kept going
    assert after.meta.seq > before.meta.seq
