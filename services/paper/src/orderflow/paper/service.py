"""Fills each signal once at a price the market really showed, and reports the positions."""

import asyncio
import logging
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from decimal import Decimal

import asyncpg
import nats.errors
from google.protobuf.message import DecodeError
from nats.aio.client import Client
from nats.aio.msg import Msg
from nats.js import JetStreamContext
from nats.js.api import Header
from prometheus_client import Counter

from orderflow.common import subjects
from orderflow.common.consumer import ACK_WAIT_S, read_batches
from orderflow.common.metrics import start_metrics
from orderflow.common.natsio import nats_connection
from orderflow.database.connection import UNAVAILABLE, database, stop_if_cancelled
from orderflow.paper.config import PaperSettings
from orderflow.paper.instruments import Instruments
from orderflow.paper.market import Market, Offer, StalePrice
from orderflow.paper.position import ZERO, Contract
from orderflow.paper.risk import Breach
from orderflow.paper.store import OpenPosition, Saved, Store
from orderflow.v1 import orderflow_pb2 as pb

DURABLE = "paper"

# How long an order waits for a price once the simulated delay is over.
_OFFER_WAIT_S = 2
_POSITION_INTERVAL_S = 1
# An unchanged position is sent again this often, for listeners that joined late.
_POSITION_REPEAT_S = 30
_DATABASE_RETRY_S = 1
_REMIND_S = ACK_WAIT_S / 3
_NS_PER_MS = 1_000_000
_MAX_NAME_LENGTH = 200

_SIGNALS = Counter(
    "orderflow_paper_signals_total",
    "Signals by outcome: filled, duplicate, expired, no_contract, no_price, position_limit, "
    "loss_limit or invalid",
    ["outcome"],
)
_IGNORED_PRICES = Counter(
    "orderflow_paper_ignored_prices_total",
    "Quotes and tickers not used because they were stale or unreadable",
    ["reason"],
)

# The signal itself is at fault, so trying again cannot help: it is unreadable, or its numbers are
# too large for our arithmetic or for the database.
_BAD_SIGNAL = (ValueError, ArithmeticError, DecodeError, asyncpg.DataError)

log = logging.getLogger(__name__)


async def run(settings: PaperSettings) -> None:
    """Trade signals until cancelled. If one part fails, all stop."""
    start_metrics(settings.metrics)
    async with (
        database(settings.database) as pool,
        nats_connection(settings.nats, "paper") as nc,
        asyncio.TaskGroup() as tasks,
    ):
        market = Market()
        instruments = Instruments(pool, settings.api_url)
        await instruments.load()
        store = Store(pool, settings.limits)
        js = nc.jetstream()
        trader = Trader(js, store, market, instruments, settings.fill_delay_ms * _NS_PER_MS)
        await _follow_prices(nc, market, instruments)
        tasks.create_task(instruments.fetch_missing())
        tasks.create_task(_publish_positions(nc, store, market, instruments))
        # One message per read: a larger batch would hold the first signal back to fill itself up.
        async for batch in read_batches(
            js,
            stream="SIGNALS",
            subject=subjects.ALL_SIGNALS,
            durable=DURABLE,
            max_messages=1,
        ):
            for msg in batch:
                tasks.create_task(trader.handle(msg))


async def main() -> None:
    """Entry point for `orderflow run paper`."""
    await run(PaperSettings.from_env())


async def _follow_prices(nc: Client, market: Market, instruments: Instruments) -> None:
    async def on_quote(msg: Msg) -> None:
        quote = pb.Quote.FromString(msg.data)
        instruments.want((quote.meta.exchange, quote.meta.symbol))
        market.on_quote(quote, time.time_ns())

    async def on_ticker(msg: Msg) -> None:
        market.on_ticker(pb.Ticker.FromString(msg.data), time.time_ns())

    await nc.subscribe(subjects.ALL_QUOTES, cb=_counting_ignored(on_quote))
    await nc.subscribe(subjects.ALL_TICKERS, cb=_counting_ignored(on_ticker))


def _counting_ignored(handle: Callable[[Msg], Awaitable[None]]) -> Callable[[Msg], Awaitable[None]]:
    async def callback(msg: Msg) -> None:
        try:
            await handle(msg)
        except StalePrice:
            _IGNORED_PRICES.labels("stale").inc()
        except DecodeError:
            _IGNORED_PRICES.labels("unreadable").inc()

    return callback


class Trader:
    """Takes one signal from arrival to ack. Several can be on their way at once."""

    def __init__(
        self,
        js: JetStreamContext,
        store: Store,
        market: Market,
        instruments: Instruments,
        fill_delay_ns: int,
    ) -> None:
        self._js = js
        self._store = store
        self._market = market
        self._instruments = instruments
        self._fill_delay_ns = fill_delay_ns
        # First come, first served, so fills that wait for the database keep their order.
        self._saving = asyncio.Lock()

    async def handle(self, msg: Msg) -> None:
        try:
            outcome, fill = await self._trade(parse_signal(msg.data), msg)
        except _BAD_SIGNAL as error:
            _SIGNALS.labels("invalid").inc()
            log.warning("Skipped a signal on %s: %r", msg.subject, error)
            await msg.term()
            return
        _SIGNALS.labels(outcome).inc()
        # The ack comes last. After a crash the signal arrives again, and a fill that was saved
        # but not sent is found and sent then.
        if fill is None or await self._publish(fill):
            await msg.ack()

    async def _trade(self, signal: pb.Signal, msg: Msg) -> tuple[str, pb.PaperFill | None]:
        contract = self._instruments.get((signal.exchange, signal.symbol))
        offer = None
        if time.time_ns() >= signal.expires_ns:
            missed = "expired"
        elif contract is None:
            missed = "no_contract"
        else:
            missed = "no_price"
            offer = await self._next_offer(signal)

        async with _kept_from_others(msg):
            if offer is None:
                result = await _until_saved(lambda: self._store.find(signal.signal_id))
            else:
                async with self._saving:
                    result = await _until_saved(lambda: self._store.fill(signal, offer, contract))
        match result:
            case Saved(fill, new):
                return "filled" if new else "duplicate", fill
            case Breach():
                return result, None
        return missed, None

    async def _next_offer(self, signal: pb.Signal) -> Offer | None:
        try:
            async with asyncio.timeout(self._fill_delay_ns / 1e9 + _OFFER_WAIT_S):
                return await self._market.next_offer(
                    (signal.exchange, signal.symbol),
                    signal.side,
                    after_ns=signal.created_ns + self._fill_delay_ns,
                )
        except TimeoutError:
            return None

    async def _publish(self, fill: pb.PaperFill) -> bool:
        try:
            await self._js.publish(
                subjects.paper_fill(fill.strategy, fill.exchange, fill.symbol),
                fill.SerializeToString(),
                # NATS drops a second copy that follows within two minutes.
                headers={Header.MSG_ID.value: fill.signal_id},
            )
        except (nats.errors.Error, TimeoutError) as error:
            log.warning("Fill %s is saved but not sent, will retry: %r", fill.signal_id, error)
            return False
        return True


@asynccontextmanager
async def _kept_from_others(msg: Msg) -> AsyncIterator[None]:
    """However long the database is away, NATS does not send the signal a second time."""

    async def remind() -> None:
        while True:
            await asyncio.sleep(_REMIND_S)
            await msg.in_progress()

    reminder = asyncio.create_task(remind())
    try:
        yield
    finally:
        reminder.cancel()


async def _until_saved[T](work: Callable[[], Awaitable[T]]) -> T:
    """Repeat database work until the database accepts it."""
    while True:
        try:
            return await work()
        except ValueError:
            raise  # asyncpg's error for a value that does not fit is also an InterfaceError
        except UNAVAILABLE as error:
            stop_if_cancelled()
            log.warning("Database is away, trying again: %s", type(error).__name__)
            await asyncio.sleep(_DATABASE_RETRY_S)


def parse_signal(data: bytes) -> pb.Signal:
    """Raises ValueError or DecodeError for a signal that can never be traded."""
    signal = pb.Signal.FromString(data)
    names = (signal.signal_id, signal.strategy, signal.exchange, signal.symbol)
    # Postgres refuses a NUL, and a text too long for an index.
    if not all(name.isprintable() and 0 < len(name) <= _MAX_NAME_LENGTH for name in names):
        raise ValueError("a name is empty, too long or has control characters")
    subjects.paper_fill(*names[1:])  # rejects what cannot be part of a subject
    if signal.side not in (pb.SIDE_BUY, pb.SIDE_SELL):
        raise ValueError(f"unknown side {signal.side}")
    if not (math.isfinite(signal.amount) and signal.amount > 0):
        raise ValueError(f"unusable amount {signal.amount}")
    if signal.created_ns <= 0:
        raise ValueError("no created_ns")
    return signal


async def _publish_positions(
    nc: Client, store: Store, market: Market, instruments: Instruments
) -> None:
    """Send each position when it or its price changed, at most once a second.

    Positions are read from the database every time, so nothing is lost or wrong after a crash.
    """
    clock = asyncio.get_running_loop().time
    sent: dict[str, tuple[pb.PaperPosition, float]] = {}
    while True:
        try:
            positions = await store.positions()
        except UNAVAILABLE as error:
            stop_if_cancelled()
            log.warning("Cannot read the positions: %s", type(error).__name__)
            positions = []
        for held in positions if nc.is_connected else ():
            contract = instruments.get(held.instrument)
            if contract is None:
                continue
            message = position_message(held, contract, market.mark(held.instrument))
            subject = subjects.paper_position(held.strategy, *held.instrument)
            previous, sent_at = sent.get(subject, (None, 0.0))
            if message == previous and clock() - sent_at < _POSITION_REPEAT_S:
                continue
            sent[subject] = (message, clock())
            stamped = pb.PaperPosition(updated_ns=time.time_ns())
            stamped.MergeFrom(message)
            await nc.publish(subject, stamped.SerializeToString())
        await asyncio.sleep(_POSITION_INTERVAL_S)


def position_message(
    held: OpenPosition, contract: Contract, mark: Decimal | None
) -> pb.PaperPosition:
    """`mark_price` is 0 while there is no price, or no position to value."""
    exchange, symbol = held.instrument
    position = held.position
    if mark is None or not position.amount:
        mark = unrealized = ZERO
    else:
        unrealized = contract.pnl(position.amount, position.avg_price, mark)
    return pb.PaperPosition(
        strategy=held.strategy,
        exchange=exchange,
        symbol=symbol,
        amount=float(position.amount),
        avg_price=float(position.avg_price),
        realized_pnl=float(position.realized_pnl),
        unrealized_pnl=float(unrealized),
        mark_price=float(mark),
        currency=contract.currency,
    )
