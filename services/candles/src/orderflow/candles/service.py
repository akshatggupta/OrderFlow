"""Reads trades from JetStream and publishes candles."""

import asyncio
import logging
import math
import time
from datetime import UTC, datetime
from itertools import batched

import nats.errors
from google.protobuf.message import DecodeError
from nats.aio.client import Client
from nats.aio.msg import Msg
from nats.js import JetStreamContext
from nats.js.api import ConsumerConfig, DeliverPolicy, Header
from prometheus_client import Counter, Gauge

from orderflow.candles.aggregator import LIVE_INTERVAL_MS, Aggregator
from orderflow.candles.config import CandlesSettings
from orderflow.common import subjects
from orderflow.common.metrics import start_metrics
from orderflow.common.natsio import nats_connection
from orderflow.common.timeframes import SECONDS
from orderflow.v1 import orderflow_pb2 as pb

_HOUR_MS = SECONDS["1h"] * 1000
# Read a little more than that. The exchange's clock can be ahead of ours, and an
# earlier trade gives the price of the candles before the first trade.
_LEAD_IN_MS = 60_000
# JetStream stamps a trade slightly before it can be read, so time follows this far behind.
_SETTLE_MS = 100
# A trade from further ahead than this has a broken timestamp.
_MAX_AHEAD_MS = _HOUR_MS
# Silence of two heartbeats makes nats-py ask for a new consumer, as after a NATS restart.
_HEARTBEAT_S = 1
_MAX_UNCONFIRMED = 500
_RETRY_S = 1

_CLOSED = Counter("orderflow_candles_closed_total", "Closed candles published", ("interval",))
_INVALID = Counter("orderflow_candles_invalid_trades_total", "Trades skipped as unusable")
_READ_UNTIL = Gauge(
    "orderflow_candles_read_until_seconds", "Unix time up to which every trade was read"
)

log = logging.getLogger(__name__)


class CandleBuilder:
    def __init__(self, nc: Client, now_ms: int) -> None:
        # The previous hour too, so that a stop across the full hour loses no candle.
        start_ms = (now_ms // _HOUR_MS - 1) * _HOUR_MS
        self._nc = nc
        self._js = nc.jetstream()
        self._aggregator = Aggregator(start_ms)
        self._read_from_ms = start_ms - _LEAD_IN_MS
        self._last_read: Msg.Metadata | None = None

    async def run(self) -> None:
        """Read trades in the background, and let time pass once they have all been read."""
        subscription = await self._subscribe()
        while True:
            await asyncio.sleep(LIVE_INTERVAL_MS / 1000)
            now_ms = time.time_ns() // 1_000_000 - _SETTLE_MS
            if await self._has_read_everything(subscription):
                _READ_UNTIL.set(now_ms / 1000)
                await self._publish(self._aggregator.on_time(now_ms))

    async def _subscribe(self) -> JetStreamContext.PushSubscription:
        config = ConsumerConfig(
            deliver_policy=DeliverPolicy.BY_START_TIME,
            opt_start_time=datetime.fromtimestamp(self._read_from_ms / 1000, UTC),
        )
        subscription = await self._js.subscribe(
            subjects.ALL_TRADES,
            stream="MARKETDATA",
            cb=self._on_message,
            ordered_consumer=True,
            idle_heartbeat=_HEARTBEAT_S,
            config=config,
        )
        # nats-py reuses this object to continue from a sequence number after an interruption, and
        # NATS rejects a request that has both a start time and a start sequence.
        config.opt_start_time = None
        return subscription

    async def _has_read_everything(self, subscription: JetStreamContext.PushSubscription) -> bool:
        """Whether every trade stored before this call was read.

        Our clock alone cannot tell: after a restart or an outage it is ahead of the trades.
        """
        try:
            consumer = await subscription.consumer_info()
        except nats.errors.ConnectionClosedError:
            raise
        except nats.errors.Error:  # NATS is away, or the consumer is being replaced
            return False
        if consumer.delivered is None or consumer.num_pending or subscription.pending_msgs:
            return False
        delivered = consumer.delivered.consumer_seq
        last = self._last_read
        return delivered == 0 or (
            last is not None
            and last.consumer == consumer.name
            and last.sequence.consumer >= delivered
        )

    async def _on_message(self, msg: Msg) -> None:
        self._last_read = msg.metadata
        stored_ms = int(msg.metadata.timestamp.timestamp() * 1000)
        if stored_ms < self._read_from_ms:
            return  # nats-py starts from the oldest trade if it is interrupted before the first
        trade = _parse(msg, stored_ms)
        if trade is None:
            _INVALID.inc()
            return
        await self._publish(self._aggregator.on_trade(trade, stored_ms))

    async def _publish(self, candles: list[pb.Candle]) -> None:
        for batch in batched((c for c in candles if c.closed), _MAX_UNCONFIRMED):
            await asyncio.gather(*(self._publish_closed(candle) for candle in batch))
        for candle in candles:
            if not candle.closed:
                subject = subjects.candle_live(candle.interval, candle.exchange, candle.symbol)
                await self._nc.publish(subject, candle.SerializeToString())

    async def _publish_closed(self, candle: pb.Candle) -> None:
        """Publish until the stream confirms it: a closed candle is sent only once.

        The message id makes the stream keep one copy if only the confirmation was lost.
        """
        subject = subjects.candle_closed(candle.interval, candle.exchange, candle.symbol)
        headers = {Header.MSG_ID.value: f"{subject}.{candle.open_time_us}"}
        while True:
            try:
                await self._js.publish(subject, candle.SerializeToString(), headers=headers)
            except nats.errors.ConnectionClosedError:
                raise
            except nats.errors.Error as error:
                log.warning("Cannot store a candle, trying again: %r", error)
                await asyncio.sleep(_RETRY_S)
            else:
                _CLOSED.labels(candle.interval).inc()
                return


def _parse(msg: Msg, stored_ms: int) -> pb.Trade | None:
    """The trade, or None if it cannot be used."""
    try:
        trade = pb.Trade.FromString(msg.data)
        subject = subjects.trade(trade.meta.exchange, trade.meta.symbol)
    except (DecodeError, ValueError):
        return None
    usable = (
        msg.subject == subject
        and trade.trade_id
        and 0 < trade.price < math.inf
        and 0 <= trade.amount < math.inf
        and 0 < trade.meta.exchange_ts_ms <= stored_ms + _MAX_AHEAD_MS
    )
    return trade if usable else None


async def run(settings: CandlesSettings) -> None:
    """Build candles until cancelled."""
    start_metrics(settings.metrics)
    async with nats_connection(settings.nats, "candles") as nc:
        await CandleBuilder(nc, time.time_ns() // 1_000_000).run()


async def main() -> None:
    """Entry point for `orderflow run candles`."""
    await run(CandlesSettings.from_env())
