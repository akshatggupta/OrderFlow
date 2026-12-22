"""Publishes feed events to NATS. This is the fast path: no logging, disk or database."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from nats.aio.client import Client
from nats.errors import OutboundBufferLimitError
from orderflow.common import subjects
from orderflow.common.metrics import latency_histogram
from orderflow.common.natsio import MAX_PENDING_BYTES
from orderflow.ingestion.feed import Sink
from orderflow.v1 import orderflow_pb2 as pb
from prometheus_client import Counter, Histogram

_LABELS = ("type", "symbol")

_PUBLISHED = Counter("orderflow_ingestion_messages_total", "Messages sent to NATS", _LABELS)
_DROPPED = Counter(
    "orderflow_ingestion_dropped_total",
    "Messages dropped because NATS was unreachable and the buffer was full",
)
# Mostly network distance, so it needs wider buckets than latency inside the pipeline.
_EXCHANGE_LATENCY = Histogram(
    "orderflow_exchange_to_receive_seconds",
    "Exchange timestamp to receipt. Approximate: it includes clock error",
    _LABELS,
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.15, 0.2, 0.3, 0.5, 1, 5),
)
_PUBLISH_LATENCY = latency_histogram(
    "orderflow_receive_to_publish_seconds", "Receipt to publish inside ingestion", _LABELS
)

_NS_PER_MS = 1_000_000
_NS_PER_S = 1_000_000_000


@dataclass(slots=True)
class _Route:
    """What publishing one message type for one symbol needs, looked up once."""

    subject: str
    published: Counter
    exchange_latency: Histogram
    publish_latency: Histogram
    seq: int = 0


class _Routes(dict[str, _Route]):
    """Routes of one message type by symbol, each built the first time it is used."""

    def __init__(self, kind: str, subject_for: Callable[[str, str], str], exchange: str) -> None:
        super().__init__()
        self._kind = kind
        self._subject_for = subject_for
        self._exchange = exchange

    def __missing__(self, symbol: str) -> _Route:
        labels = (self._kind, symbol)
        route = self[symbol] = _Route(
            subject=self._subject_for(self._exchange, symbol),
            published=_PUBLISHED.labels(*labels),
            exchange_latency=_EXCHANGE_LATENCY.labels(*labels),
            publish_latency=_PUBLISH_LATENCY.labels(*labels),
        )
        return route


class NatsPublisher(Sink):
    """Numbers, timestamps and publishes every message with a plain core publish.

    A dropped message still uses up its sequence number, so consumers see the gap.
    """

    def __init__(self, nc: Client, exchange: str) -> None:
        self._nc = nc
        self._exchange = exchange
        self._status_subject = subjects.feed_status(exchange)
        self._run_id = time.time_ns()
        self._quotes = _Routes("quote", subjects.quote, exchange)
        self._trades = _Routes("trade", subjects.trade, exchange)
        self._tickers = _Routes("ticker", subjects.ticker, exchange)
        self._connected = False
        self._raw_trades = False
        self._last_msg_ns = 0

    async def on_quote(self, quote: pb.Quote) -> None:
        await self._publish(quote, self._quotes)

    async def on_trade(self, trade: pb.Trade) -> None:
        await self._publish(trade, self._trades)

    async def on_ticker(self, ticker: pb.Ticker) -> None:
        await self._publish(ticker, self._tickers)

    def on_connected(self, raw_trades: bool) -> None:
        self._connected = True
        self._raw_trades = raw_trades

    def on_disconnected(self) -> None:
        self._connected = False

    async def publish_status(self) -> None:
        """Publish the feed's health, whether or not the exchange is connected."""
        status = pb.FeedStatus(
            exchange=self._exchange,
            connected=self._connected,
            last_msg_ns=self._last_msg_ns,
            sent_ns=time.time_ns(),
            run_id=self._run_id,
            raw_trades=self._raw_trades,
        )
        await self._send(self._status_subject, status.SerializeToString())

    async def _publish(self, message: pb.Quote | pb.Trade | pb.Ticker, routes: _Routes) -> None:
        meta = message.meta
        route = routes[meta.symbol]
        route.seq += 1
        recv_ns = meta.recv_ts_ns
        pub_ns = time.time_ns()
        meta.seq = route.seq
        meta.run_id = self._run_id
        meta.pub_ts_ns = pub_ns
        self._last_msg_ns = recv_ns

        if await self._send(route.subject, message.SerializeToString()):
            route.published.inc()
        route.exchange_latency.observe((recv_ns - meta.exchange_ts_ms * _NS_PER_MS) / _NS_PER_S)
        route.publish_latency.observe((pub_ns - recv_ns) / _NS_PER_S)

    async def _send(self, subject: str, payload: bytes) -> bool:
        """Hand a message to the NATS client. Returns False if an outage forced a drop.

        A permanently closed client still raises, so that the service restarts.
        """
        # nats-py empties its buffer before publish returns, unless NATS stopped reading.
        # Without this check it would block on every message and keep buffering.
        if self._nc.pending_data_size <= MAX_PENDING_BYTES:
            try:
                await self._nc.publish(subject, payload)
                return True
            except (OutboundBufferLimitError, OSError):
                # The feed must not see an OSError: it means "exchange disconnected" there.
                pass
        _DROPPED.inc()
        return False
