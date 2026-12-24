"""The newest prices, and who waits for the next one. No I/O and no clock."""

import asyncio
import math
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from orderflow.paper.position import to_decimal
from orderflow.v1 import orderflow_pb2 as pb

MAX_AGE_NS = 1_000_000_000

Instrument = tuple[str, str]  # exchange and symbol


class StalePrice(Exception):
    """The price took too long to reach us, so the market may have moved since."""


@dataclass(frozen=True, slots=True)
class Offer:
    """A price somebody was willing to trade at, and how much of it."""

    price: Decimal
    amount: Decimal
    seen_ns: int


@dataclass(frozen=True, slots=True, eq=False)
class _Waiter:
    side: pb.Side
    after_ns: int
    offer: asyncio.Future[Offer]


class Market:
    def __init__(self) -> None:
        self._marks: dict[Instrument, Decimal] = {}
        self._mids: dict[Instrument, Decimal] = {}
        self._waiters: defaultdict[Instrument, set[_Waiter]] = defaultdict(set)

    def on_quote(self, quote: pb.Quote, now_ns: int) -> None:
        _require_fresh(quote.meta, now_ns)
        instrument = (quote.meta.exchange, quote.meta.symbol)
        if _is_usable(quote.bid_px) and _is_usable(quote.ask_px):
            self._mids[instrument] = (to_decimal(quote.bid_px) + to_decimal(quote.ask_px)) / 2
        for waiter in self._waiters.get(instrument, ()):
            offer = _offer(quote, waiter.side)
            if offer and offer.seen_ns >= waiter.after_ns and not waiter.offer.done():
                waiter.offer.set_result(offer)

    def on_ticker(self, ticker: pb.Ticker, now_ns: int) -> None:
        _require_fresh(ticker.meta, now_ns)
        if _is_usable(ticker.mark_price):
            instrument = (ticker.meta.exchange, ticker.meta.symbol)
            self._marks[instrument] = to_decimal(ticker.mark_price)

    def mark(self, instrument: Instrument) -> Decimal | None:
        """The exchange's mark price, or the middle of bid and ask if it never sent one."""
        return self._marks.get(instrument) or self._mids.get(instrument)

    async def next_offer(self, instrument: Instrument, side: pb.Side, after_ns: int) -> Offer:
        """The first offer an order on `side` could take that was seen at or after `after_ns`."""
        waiter = _Waiter(side, after_ns, asyncio.get_running_loop().create_future())
        waiters = self._waiters[instrument]
        waiters.add(waiter)
        try:
            return await waiter.offer
        finally:
            waiters.discard(waiter)


def _offer(quote: pb.Quote, side: pb.Side) -> Offer | None:
    buying = side == pb.SIDE_BUY
    price, amount = (quote.ask_px, quote.ask_sz) if buying else (quote.bid_px, quote.bid_sz)
    if not (_is_usable(price) and _is_usable(amount)):
        return None
    return Offer(to_decimal(price), to_decimal(amount), quote.meta.recv_ts_ns)


def _is_usable(value: float) -> bool:
    return math.isfinite(value) and value > 0


def _require_fresh(meta: pb.Meta, now_ns: int) -> None:
    if now_ns - meta.recv_ts_ns > MAX_AGE_NS:
        raise StalePrice
