"""The real strategy service with a real NATS, and a replay of what it saw."""

import asyncio
import contextlib
import random
import time
from collections.abc import AsyncIterator, Callable

import pytest
from nats.aio.client import Client
from nats.js import JetStreamContext
from prometheus_client import REGISTRY

from orderflow.common import subjects
from orderflow.common.config import MetricsSettings
from orderflow.ingestion.publisher import NatsPublisher
from orderflow.strategy import service
from orderflow.strategy.config import StrategySettings
from orderflow.strategy.runner import SymbolRunner
from orderflow.strategy.strategy import ImbalanceStrategy
from orderflow.v1 import orderflow_pb2 as pb

from .conftest import NatsServer

pytestmark = pytest.mark.integration

AMOUNTS = {"BTC-PERPETUAL": 100.0, "SOL_USDC-PERPETUAL": 1.0}
COOLDOWN_S = 0.05
HANDLED = "orderflow_strategy_receive_to_handle_seconds_count"
SKIPPED = "orderflow_strategy_skipped_quotes_total"


def _metric(name: str) -> float:
    return REGISTRY.get_sample_value(name) or 0


async def _until(condition: Callable[[], bool]) -> None:
    async with asyncio.timeout(20):
        while not condition():  # noqa: ASYNC110 - polls metrics and connection states
            await asyncio.sleep(0.001)


class Market:
    """A random market, sent by the real ingestion publisher."""

    def __init__(self, nc: Client) -> None:
        self._nc = nc
        self._rng = random.Random(1)
        self._prices = dict.fromkeys(AMOUNTS, 100.0)
        self.sent = 0

    async def start_ingestion(self) -> None:
        """A new run, whose status the strategy has seen before any price."""
        self.publisher = NatsPublisher(self._nc, "deribit")
        self.publisher.on_connected(raw_trades=True)
        await self.publisher.publish_status()
        await self._nc.flush()
        await asyncio.sleep(0.1)

    async def send(self, rounds: int) -> None:
        """Each round is a burst of trades and one quote per symbol. The strategy handles it
        before the next round, so that it never has to skip a quote."""
        for number in range(rounds):
            if number % 50 == 0:
                await self.publisher.publish_status()
            handled = _metric(HANDLED)
            before = self.sent
            for symbol in AMOUNTS:
                for _ in range(self._rng.randrange(6)):
                    self._prices[symbol] *= 1 + self._rng.gauss(0, 0.001)
                    await self._trade(symbol)
                await self._quote(symbol)
            await _until(lambda: _metric(HANDLED) == handled + self.sent - before)  # noqa: B023

    async def _trade(self, symbol: str) -> None:
        await self.publisher.on_trade(pb.Trade(meta=self._meta(symbol), price=self._prices[symbol]))
        self.sent += 1

    async def _quote(self, symbol: str) -> None:
        price = self._prices[symbol]
        quote = pb.Quote(
            meta=self._meta(symbol),
            bid_px=price - 0.01,
            bid_sz=self._rng.randrange(1, 100),
            ask_px=price + 0.01,
            ask_sz=self._rng.randrange(1, 100),
        )
        await self.publisher.on_quote(quote)
        self.sent += 1

    def _meta(self, symbol: str) -> pb.Meta:
        return pb.Meta(exchange="deribit", symbol=symbol, recv_ts_ns=time.time_ns())


@pytest.fixture
async def running(nats_server: NatsServer, nc: Client) -> AsyncIterator[asyncio.Task[None]]:
    settings = StrategySettings(
        nats=nats_server.svc,
        metrics=MetricsSettings(port=0),  # any free port
        amounts=AMOUNTS,
        max_age_ms=10_000,  # a slow test machine must not cause a reset
        cooldown_s=COOLDOWN_S,
    )
    task = asyncio.create_task(service.run(settings))
    probe = NatsPublisher(nc, "probe")
    handled = _metric(HANDLED)
    while _metric(HANDLED) == handled:  # until it has subscribed
        symbol = next(iter(AMOUNTS))
        await probe.on_quote(pb.Quote(meta=pb.Meta(exchange="probe", symbol=symbol)))
        await asyncio.sleep(0.05)
    yield task
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def _read(js: JetStreamContext, stream: str, subject: str) -> list[tuple[str, bytes]]:
    """Everything a stream holds."""
    count = (await js.stream_info(stream)).state.messages
    subscription = await js.subscribe(subject, stream=stream, ordered_consumer=True)
    messages = [await subscription.next_msg(timeout=5) for _ in range(count)]
    await subscription.unsubscribe()
    return [(msg.subject, msg.data) for msg in messages]


async def _live_signals(js: JetStreamContext) -> list[pb.Signal]:
    signals = []
    for _, data in await _read(js, "SIGNALS", subjects.ALL_SIGNALS):
        signal = pb.Signal.FromString(data)
        assert signal.created_ns >= signal.source_recv_ns
        signal.ClearField("created_ns")  # the only field that comes from a clock
        signals.append(signal)
    return signals


async def _replay(js: JetStreamContext) -> list[pb.Signal]:
    """Run the recorded market data through the same code, without a clock."""
    runners = {
        symbol: SymbolRunner(ImbalanceStrategy(amount, COOLDOWN_S))
        for symbol, amount in AMOUNTS.items()
    }
    signals = []
    for subject, data in await _read(js, "MARKETDATA", subjects.ALL_MARKET_DATA):
        _, kind, exchange, symbol = subject.split(".")
        if exchange == "deribit":
            message = (pb.Quote if kind == "quote" else pb.Trade).FromString(data)
            if signal := runners[symbol].handle(message):
                signals.append(signal)
    return signals


async def test_a_replay_gives_exactly_the_signals_of_the_live_run(
    nc: Client, js: JetStreamContext, running: asyncio.Task[None]
) -> None:
    skipped = _metric(SKIPPED)
    market = Market(nc)
    await market.start_ingestion()
    await market.send(150)
    market.publisher._trades["BTC-PERPETUAL"].seq += 1  # one trade is lost
    await market.send(150)
    await market.start_ingestion()  # it restarts
    await market.send(150)
    await nc.flush()

    live = await _live_signals(js)
    assert _metric(SKIPPED) == skipped
    assert len(live) > 10
    assert {signal.side for signal in live} == {pb.SIDE_BUY, pb.SIDE_SELL}
    assert {signal.symbol: signal.amount for signal in live} == AMOUNTS
    assert len({signal.signal_id for signal in live}) == len(live)
    assert await _replay(js) == live


async def test_signals_continue_after_a_nats_restart(
    nc: Client, js: JetStreamContext, running: asyncio.Task[None], nats_server: NatsServer
) -> None:
    market = Market(nc)
    await market.start_ingestion()
    await market.send(100)
    before = len(await _live_signals(js))
    assert before

    await asyncio.to_thread(nats_server.restart)
    await _until(lambda: nc.is_connected)
    await asyncio.sleep(3)  # until the strategy has reconnected too
    await market.start_ingestion()
    await market.send(100)

    assert not running.done()
    assert len(await _live_signals(js)) > before
