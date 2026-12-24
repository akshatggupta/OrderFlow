"""Turns trades into candles. No I/O and no clock: every time is an argument.

There are two kinds of time, and mixing them up gives wrong candles:

- Exchange time decides which interval a trade belongs to.
- Stream time, when JetStream stored the trade, decides when an interval closes and whether a
  trade is late. It is saved with the trade, so reading the same trades again after a restart
  gives exactly the same candles.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field

from prometheus_client import Counter

from orderflow.common.timeframes import SECONDS
from orderflow.v1 import orderflow_pb2 as pb

# How long an interval stays open after its end, for trades that are still on their way.
GRACE_MS = 1000
# At most 4 updates a second for a forming candle.
LIVE_INTERVAL_MS = 250
# After this long without a trade we take it that data is missing, not that nobody traded. The
# candles then have a hole, because flat ones would claim that the price stood still.
MAX_QUIET_MS = 3_600_000

_LATE = Counter(
    "orderflow_candles_late_trades_total",
    "Trades left out of a candle because it had already closed",
    ("interval",),
)


@dataclass(slots=True)
class _Bucket:
    """The trades of one interval."""

    open: float
    high: float
    low: float
    close: float
    first: tuple[int, int]
    last: tuple[int, int]
    volume: float = 0.0
    trade_ids: set[str] = field(default_factory=set)
    changed: bool = False  # since it was last published

    @classmethod
    def starting_with(cls, trade: pb.Trade) -> "_Bucket":
        price, position = trade.price, _position(trade)
        return cls(price, price, price, price, first=position, last=position)

    def add(self, trade: pb.Trade) -> None:
        """Trades may come in any order. One that is already here changes nothing."""
        if trade.trade_id in self.trade_ids:
            return
        self.trade_ids.add(trade.trade_id)
        price, position = trade.price, _position(trade)
        if position < self.first:
            self.first, self.open = position, price
        if position > self.last:
            self.last, self.close = position, price
        self.high = max(self.high, price)
        self.low = min(self.low, price)
        self.volume += trade.amount
        self.changed = True


def _position(trade: pb.Trade) -> tuple[int, int]:
    """Where a trade comes in the exchange's order. Several can share a millisecond."""
    return trade.meta.exchange_ts_ms, trade.trade_seq


class _Series:
    """The candles of one symbol and one timeframe."""

    def __init__(self, exchange: str, symbol: str, interval: str) -> None:
        self._exchange = exchange
        self._symbol = symbol
        self._interval = interval
        self._length_ms = SECONDS[interval] * 1000
        self._late = _LATE.labels(interval)
        # By opening time. Usually one, or two while the older one waits for late trades.
        self._buckets: dict[int, _Bucket] = {}
        self._next_ms: int | None = None  # the oldest interval not closed, once a trade is known
        self._last_close = 0.0
        self._quiet_since_ms = 0  # the end of the last interval with a trade

    def add(self, trade: pb.Trade, now_ms: int) -> None:
        open_ms = trade.meta.exchange_ts_ms // self._length_ms * self._length_ms
        if self._closes_at(open_ms) <= now_ms:
            self._late.inc()
            return
        if open_ms not in self._buckets:
            self._buckets[open_ms] = _Bucket.starting_with(trade)
        self._buckets[open_ms].add(trade)
        # A symbol's first two trades can arrive in the wrong order, so this may move back.
        self._next_ms = open_ms if self._next_ms is None else min(self._next_ms, open_ms)

    def close_until(self, now_ms: int) -> Iterator[pb.Candle]:
        """Close every interval that is due, oldest first."""
        while self._next_ms is not None and self._closes_at(self._next_ms) <= now_ms:
            open_ms = self._next_ms
            if not self._buckets and open_ms - self._quiet_since_ms >= MAX_QUIET_MS:
                self._next_ms = None
                return
            self._next_ms += self._length_ms
            if bucket := self._buckets.pop(open_ms, None):
                self._last_close = bucket.close
                self._quiet_since_ms = self._next_ms
                yield self._candle(open_ms, bucket, closed=True)
            else:
                yield self._flat_candle(open_ms)

    def forming(self) -> pb.Candle | None:
        """The newest candle, if it changed since the last call."""
        if not self._buckets:
            return None
        open_ms = max(self._buckets)
        bucket = self._buckets[open_ms]
        if not bucket.changed:
            return None
        bucket.changed = False
        return self._candle(open_ms, bucket, closed=False)

    def _closes_at(self, open_ms: int) -> int:
        return open_ms + self._length_ms + GRACE_MS

    def _candle(self, open_ms: int, bucket: _Bucket, *, closed: bool) -> pb.Candle:
        return pb.Candle(
            exchange=self._exchange,
            symbol=self._symbol,
            interval=self._interval,
            open_time_us=open_ms * 1000,
            open=bucket.open,
            high=bucket.high,
            low=bucket.low,
            close=bucket.close,
            volume=bucket.volume,
            trades=len(bucket.trade_ids),
            closed=closed,
        )

    def _flat_candle(self, open_ms: int) -> pb.Candle:
        price = self._last_close
        return pb.Candle(
            exchange=self._exchange,
            symbol=self._symbol,
            interval=self._interval,
            open_time_us=open_ms * 1000,
            open=price,
            high=price,
            low=price,
            close=price,
            closed=True,
        )


class Aggregator:
    """Builds the candles of every symbol and timeframe.

    `start_ms` is the time from which every trade will be read. An interval that opened before it
    may be incomplete, so it is never published as closed. It still gives the last price.
    """

    def __init__(self, start_ms: int) -> None:
        self._start_us = start_ms * 1000
        self._series: dict[tuple[str, str], list[_Series]] = {}
        self._now_ms = 0
        self._live_due_ms = 0

    def on_trade(self, trade: pb.Trade, stored_ms: int) -> list[pb.Candle]:
        """Add a trade that the stream stored at `stored_ms`.

        Trades are read in stored order, so this one proves that nothing older is missing. The
        intervals that were due by then close first, without it.
        """
        closed = self._advance(stored_ms)
        key = (trade.meta.exchange, trade.meta.symbol)
        if key not in self._series:
            self._series[key] = [_Series(*key, interval) for interval in SECONDS]
        for series in self._series[key]:
            series.add(trade, self._now_ms)
        return closed

    def on_time(self, now_ms: int) -> list[pb.Candle]:
        """Close what is due, then add the forming candles that changed.

        Call it only when every trade stored before `now_ms` has been given to `on_trade`.
        """
        candles = self._advance(now_ms)
        if self._now_ms >= self._live_due_ms:
            self._live_due_ms = self._now_ms + LIVE_INTERVAL_MS
            forming = (series.forming() for series in self._all_series())
            candles += [candle for candle in forming if candle]
        return candles

    def _advance(self, now_ms: int) -> list[pb.Candle]:
        self._now_ms = max(self._now_ms, now_ms)  # a clock can be set back
        return [
            candle
            for series in self._all_series()
            for candle in series.close_until(self._now_ms)
            if candle.open_time_us >= self._start_us
        ]

    def _all_series(self) -> Iterator[_Series]:
        for timeframes in self._series.values():
            yield from timeframes
