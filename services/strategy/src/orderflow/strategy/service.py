"""Runs the strategy on live market data from NATS. This is the fast path: no logging, disk or
database while handling a message."""

import asyncio
import time
from dataclasses import dataclass

from google.protobuf.message import DecodeError
from nats.aio.client import Client
from nats.aio.msg import Msg
from nats.errors import ConnectionClosedError
from prometheus_client import Counter

from orderflow.common import subjects
from orderflow.common.metrics import latency_histogram, start_metrics
from orderflow.common.natsio import nats_connection
from orderflow.strategy.config import StrategySettings
from orderflow.strategy.runner import LiveChecks, SymbolRunner
from orderflow.strategy.strategy import ImbalanceStrategy
from orderflow.v1 import orderflow_pb2 as pb

_NS_PER_S = 1_000_000_000
_MESSAGE_TYPES = {"quote": pb.Quote, "trade": pb.Trade}

_SIGNALS = Counter("orderflow_strategy_signals_total", "Signals sent", ["symbol"])
_SKIPPED = Counter(
    "orderflow_strategy_skipped_quotes_total",
    "Quotes skipped because a newer one was already waiting",
)
_DECODE_ERRORS = Counter(
    "orderflow_strategy_decode_errors_total", "Messages that could not be read and were skipped"
)
_HANDLE_LATENCY = latency_histogram(
    "orderflow_strategy_receive_to_handle_seconds",
    "Ingestion receiving a message to the strategy being done with it",
)
_SIGNAL_LATENCY = latency_histogram(
    "orderflow_strategy_receive_to_signal_seconds",
    "Ingestion receiving a message to its signal being sent",
)


@dataclass(frozen=True, slots=True)
class _Route:
    """What to do with the messages of one subject."""

    message_type: type[pb.Quote] | type[pb.Trade]
    runner: SymbolRunner


class LiveStrategy:
    """Feeds market data to one runner per symbol, in the order ingestion sent it.

    Quotes and trades come from a single subscription. nats-py gives every subscription its own
    queue and task, so with two of them a quote could overtake the trades sent before it, and a
    replay would then give other signals. The price is that tickers arrive too and are ignored.
    """

    def __init__(self, nc: Client, settings: StrategySettings) -> None:
        self._nc = nc
        self._settings = settings
        self._checks = LiveChecks(settings.max_age_ms)
        self._runners: dict[tuple[str, str], SymbolRunner] = {}
        self._routes: dict[str, _Route | None] = {}
        self._waiting: list[Msg] = []
        self._received = 0
        self._dropped = 0

    async def start(self) -> None:
        await self._nc.subscribe(subjects.ALL_FEED_STATUS, cb=self._on_status)
        self._subscription = await self._nc.subscribe(
            subjects.ALL_MARKET_DATA, cb=self._on_market_data
        )

    async def _on_status(self, msg: Msg) -> None:
        try:
            status = pb.FeedStatus.FromString(msg.data)
        except DecodeError:
            _DECODE_ERRORS.inc()
            return
        self._checks.on_status(status)
        if not status.connected:  # no message arrives now that would show the break
            for (exchange, _), runner in self._runners.items():
                if exchange == status.exchange:
                    runner.reset("feed_disconnected")

    async def _on_market_data(self, msg: Msg) -> None:
        """Collect everything that is already here, then handle it, so that a quote is only used
        if no newer one is waiting. With one message, the normal case, nothing is delayed."""
        self._received += 1
        self._waiting.append(msg)
        subscription = self._subscription
        if subscription.pending_msgs:
            return
        # nats-py counts a message it had to drop as delivered, but never hands it over.
        dropped = subscription.delivered - self._received
        if dropped != self._dropped:
            self._dropped = dropped
            for runner in self._runners.values():
                runner.reset("slow_consumer")
        messages, self._waiting = self._waiting, []
        await self._handle(messages)

    async def _handle(self, messages: list[Msg]) -> None:
        newest = {msg.subject: msg for msg in messages}
        for msg in messages:
            route = self._route(msg.subject)
            if route is None:
                continue
            if route.message_type is pb.Quote and newest[msg.subject] is not msg:
                _SKIPPED.inc()
                continue
            try:
                message = route.message_type.FromString(msg.data)
            except DecodeError:
                _DECODE_ERRORS.inc()
                continue
            meta = message.meta
            now_ns = time.time_ns()
            signal = route.runner.handle(message, self._checks.problem(meta, now_ns))
            if signal:
                await self._publish(signal)
            _HANDLE_LATENCY.observe((time.time_ns() - meta.recv_ts_ns) / _NS_PER_S)

    def _route(self, subject: str) -> _Route | None:
        """None for a subject that is not used: a ticker, or a symbol without an amount."""
        if subject in self._routes:
            return self._routes[subject]
        route = None
        match subject.split("."):
            case [_, "quote" | "trade" as kind, exchange, symbol] if (
                symbol in self._settings.amounts
            ):
                route = _Route(_MESSAGE_TYPES[kind], self._runner(exchange, symbol))
        self._routes[subject] = route
        return route

    def _runner(self, exchange: str, symbol: str) -> SymbolRunner:
        """Quotes and trades of one symbol share a runner."""
        key = (exchange, symbol)
        if key not in self._runners:
            strategy = ImbalanceStrategy(self._settings.amounts[symbol], self._settings.cooldown_s)
            self._runners[key] = SymbolRunner(strategy)
        return self._runners[key]

    async def _publish(self, signal: pb.Signal) -> None:
        signal.created_ns = time.time_ns()
        subject = subjects.signal(signal.strategy, signal.exchange, signal.symbol)
        await self._nc.publish(subject, signal.SerializeToString())
        _SIGNAL_LATENCY.observe((time.time_ns() - signal.source_recv_ns) / _NS_PER_S)
        _SIGNALS.labels(signal.symbol).inc()


async def run(settings: StrategySettings) -> None:
    """Send signals until cancelled. Raises if NATS refuses us for good, so we get restarted."""
    start_metrics(settings.metrics)
    async with nats_connection(settings.nats, "strategy") as nc:
        await LiveStrategy(nc, settings).start()
        while not nc.is_closed:  # noqa: ASYNC110 - nats-py has no event for this
            await asyncio.sleep(1)
        raise ConnectionClosedError


async def main() -> None:
    """Entry point for `orderflow run strategy`."""
    await run(StrategySettings.from_env())
