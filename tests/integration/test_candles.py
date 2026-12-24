"""The real candles service with a real NATS and database."""

import asyncio
import contextlib
import random
import time
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from nats.aio.client import Client
from nats.aio.msg import Msg
from nats.js import JetStreamContext
from prometheus_client import REGISTRY

from orderflow.candles import service
from orderflow.candles.config import CandlesSettings
from orderflow.common import subjects
from orderflow.common.config import MetricsSettings
from orderflow.common.timeframes import SECONDS
from orderflow.v1 import orderflow_pb2 as pb

from .conftest import NatsServer

pytestmark = pytest.mark.integration

SYMBOLS = ("BTC-PERPETUAL", "ETH-PERPETUAL")

# Every candle that differs from a plain calculation over the same trades, without the late ones.
DIFFERENCES = """
WITH expected AS (
  SELECT time_bucket($2, time) AS open_time, symbol,
         (array_agg(price ORDER BY time, trade_seq))[1] AS open,
         max(price) AS high, min(price) AS low,
         (array_agg(price ORDER BY time DESC, trade_seq DESC))[1] AS close,
         sum(amount) AS volume, count(*) AS trades
  FROM trades WHERE trade_id <> ALL($4) GROUP BY 1, 2
), actual AS (
  SELECT open_time, symbol, open, high, low, close, volume, trades
  FROM candles WHERE timeframe = $1 AND trades > 0
)
(SELECT * FROM expected WHERE open_time < $3 EXCEPT SELECT * FROM actual)
UNION ALL
(SELECT * FROM actual EXCEPT SELECT * FROM expected)
"""


class TradeFeed:
    """Publishes trades and remembers them. Some come twice, late or in the wrong order."""

    def __init__(self, nc: Client) -> None:
        self._nc = nc
        self._random = random.Random(7)
        self.trades: list[pb.Trade] = []

    async def publish(self, symbol: str, price: float, age_ms: int = 0) -> pb.Trade:
        seq = len(self.trades) + 1
        now_ns = time.time_ns()
        trade = pb.Trade(
            meta=pb.Meta(
                exchange="deribit",
                symbol=symbol,
                exchange_ts_ms=now_ns // 1_000_000 - age_ms,
                recv_ts_ns=now_ns,
            ),
            trade_id=str(seq),
            trade_seq=seq,
            price=price,
            amount=seq % 8 / 2,  # sums of halves are exact in every order
        )
        self.trades.append(trade)
        await self._send(trade)
        return trade

    async def _send(self, trade: pb.Trade) -> None:
        subject = subjects.trade(trade.meta.exchange, trade.meta.symbol)
        await self._nc.publish(subject, trade.SerializeToString())

    async def run(self) -> None:
        while True:
            symbol = self._random.choice(SYMBOLS)
            price = self._random.randrange(9_000, 11_000) / 2
            age_ms = 2500 if self._random.random() < 0.02 else self._random.randrange(200)
            trade = await self.publish(symbol, price, age_ms)
            if self._random.random() < 0.1:
                await self._send(trade)
            await asyncio.sleep(0.01)


@pytest.fixture
def settings(nats_server: NatsServer) -> CandlesSettings:
    return CandlesSettings(nats=nats_server.svc, metrics=MetricsSettings(port=0))


@contextlib.asynccontextmanager
async def _running(work: asyncio.Future) -> AsyncIterator[asyncio.Future]:
    yield work
    work.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await work


def _service(settings: CandlesSettings) -> contextlib.AbstractAsyncContextManager:
    return _running(asyncio.create_task(service.run(settings)))


@pytest.fixture
async def published(nc: Client) -> list[tuple[str, pb.Candle]]:
    """Every candle message sent on core NATS, with those a restart repeats."""
    candles = []

    async def on_candle(msg: Msg) -> None:
        candles.append((msg.subject, pb.Candle.FromString(msg.data)))

    await nc.subscribe("candles.>", cb=on_candle)
    await nc.flush()
    return candles


async def _until(condition: Callable[[], bool], within_s: float = 15) -> None:
    async with asyncio.timeout(within_s):
        while not condition():  # noqa: ASYNC110 - polls plain data
            await asyncio.sleep(0.05)


async def _stored(js: JetStreamContext, stream: str) -> list[Msg]:
    """Every message of a stream."""
    info = await js.stream_info(stream)
    if not info.state.messages:
        return []
    [subject] = info.config.subjects
    subscription = await js.subscribe(subject, stream=stream, ordered_consumer=True)
    messages = [await subscription.next_msg(timeout=5) for _ in range(info.state.messages)]
    await subscription.unsubscribe()
    return messages


async def _stored_candles(js: JetStreamContext) -> list[pb.Candle]:
    return [pb.Candle.FromString(msg.data) for msg in await _stored(js, "CANDLES")]


async def _late_trades(js: JetStreamContext, interval: str) -> list[str]:
    """Trades that JetStream stored more than a second after their interval ended.

    Time never goes back, as in the service. The clock of a WSL2 machine does: Windows and Linux
    both correct it, and jumps of a second in both directions were seen while testing.
    """
    now_ms = 0.0
    length_ms = SECONDS[interval] * 1000
    first_copies: dict[str, bool] = {}
    for msg in await _stored(js, "MARKETDATA"):
        trade = pb.Trade.FromString(msg.data)
        closes_ms = (trade.meta.exchange_ts_ms // length_ms + 1) * length_ms + 1000
        now_ms = max(now_ms, msg.metadata.timestamp.timestamp() * 1000)
        first_copies.setdefault(trade.trade_id, now_ms >= closes_ms)
    return [trade_id for trade_id, late in first_copies.items() if late]


def _utc(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


async def _save(db: asyncpg.Pool, trades: list[pb.Trade], candles: list[pb.Candle]) -> None:
    await db.executemany(
        "INSERT INTO trades VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
        [
            (
                _utc(t.meta.exchange_ts_ms / 1000),
                *(t.meta.exchange, t.meta.symbol, t.trade_id, t.trade_seq),
                *(t.price, t.amount, t.side),
            )
            for t in trades
        ],
    )
    # A second copy of a candle would break the primary key.
    await db.executemany(
        "INSERT INTO candles VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
        [
            (
                _utc(c.open_time_us / 1_000_000),
                *(c.exchange, c.symbol, c.interval, c.open, c.high, c.low, c.close),
                *(c.volume, c.trades),
            )
            for c in candles
        ],
    )


async def test_closed_candles_equal_sql_over_the_trades_across_a_restart(
    nc: Client,
    js: JetStreamContext,
    db: asyncpg.Pool,
    settings: CandlesSettings,
    published: list[tuple[str, pb.Candle]],
) -> None:
    feed = TradeFeed(nc)
    async with _running(asyncio.create_task(feed.run())):
        if time.time() % 60 > 45:  # leave room for a restart inside the minute
            await asyncio.sleep(61 - time.time() % 60)
        minute_end = (time.time() // 60 + 1) * 60
        async with _service(settings):
            await asyncio.sleep(4)
        await asyncio.sleep(3)  # trades keep coming while the service is down
        async with _service(settings):
            await _until(
                lambda: any(c.closed and c.interval == "1m" for _, c in published), within_s=75
            )
            await asyncio.sleep(1)
    candles = await _stored_candles(js)
    await _save(db, feed.trades, candles)

    for interval in ("1s", "1m"):
        length = timedelta(seconds=SECONDS[interval])
        late = await _late_trades(js, interval)
        assert late or interval != "1s"
        assert await db.fetch(DIFFERENCES, interval, length, _utc(minute_end), late) == []
    assert {c.symbol for c in candles if c.interval == "1m"} == set(SYMBOLS)

    # The restarted service repeated some candles, always with the same values.
    copies = defaultdict(list)
    for subject, candle in published:
        if candle.closed:
            copies[subject, candle.open_time_us].append(candle.SerializeToString())
    assert max(map(len, copies.values())) == 2
    assert all(len(set(values)) == 1 for values in copies.values())

    live = Counter(
        (subject, candle.open_time_us) for subject, candle in published if not candle.closed
    )
    assert max(count for (subject, _), count in live.items() if ".1s." in subject) <= 5


def _forget_new_consumers(monkeypatch: pytest.MonkeyPatch) -> None:
    """After an outage, nats-py sometimes keeps the name of a consumer that is gone. Now always."""
    recreate = JetStreamContext._JSI.recreate_consumer

    async def recreate_and_forget(jsi: JetStreamContext._JSI) -> None:
        old_name = jsi._psub._consumer
        await recreate(jsi)
        jsi._psub._consumer = old_name

    monkeypatch.setattr(JetStreamContext._JSI, "recreate_consumer", recreate_and_forget)


async def test_a_nats_restart_loses_no_stored_trade(
    nc: Client,
    js: JetStreamContext,
    nats_server: NatsServer,
    settings: CandlesSettings,
    published: list[tuple[str, pb.Candle]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forget_new_consumers(monkeypatch)
    feed = TradeFeed(nc)
    async with _service(settings) as running:
        # Interrupted before the first trade, then again after some.
        for _ in range(2):
            await asyncio.to_thread(nats_server.restart)
            await _until(lambda: nc.is_connected)
            await js.publish("marketdata.quote.test.READY", b"")  # the stream is back
            trades = [await feed.publish(SYMBOLS[0], price) for price in (100, 102, 101)]
            opened_us = trades[-1].meta.exchange_ts_ms // 1000 * 1_000_000
            await _until(
                lambda opened_us=opened_us: any(
                    c.closed and c.interval == "1s" and c.open_time_us == opened_us
                    for _, c in published
                ),
                within_s=25,
            )
        assert not running.done()

    counted = sum(c.trades for c in await _stored_candles(js) if c.interval == "1s")
    assert counted == len(feed.trades)


async def test_bad_messages_are_skipped(
    nc: Client, settings: CandlesSettings, published: list[tuple[str, pb.Candle]]
) -> None:
    def invalid() -> float:
        return REGISTRY.get_sample_value("orderflow_candles_invalid_trades_total")

    before = invalid()
    subject = subjects.trade("deribit", SYMBOLS[0])
    good = await TradeFeed(nc).publish(SYMBOLS[0], 100)
    broken = [pb.Trade.FromString(good.SerializeToString()) for _ in range(5)]
    broken[0].price = float("nan")
    broken[1].price = 0
    broken[2].meta.symbol = "ETH PERPETUAL"
    broken[3].meta.exchange_ts_ms *= 1000
    broken[4].trade_id = ""
    for payload in (b"", b"\xff", *(trade.SerializeToString() for trade in broken)):
        await nc.publish(subject, payload)

    async with _service(settings) as running:
        await _until(lambda: any(c.closed for _, c in published))
        assert not running.done()

    assert invalid() - before == 7
    assert {c.trades for _, c in published if c.interval == "1m"} == {1}
