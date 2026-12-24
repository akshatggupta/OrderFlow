"""Runs a strategy on market data and decides when the data can be trusted. Time is an argument."""

from prometheus_client import Counter

from orderflow.strategy.strategy import Strategy
from orderflow.v1 import orderflow_pb2 as pb

_NS_PER_MS = 1_000_000
_SIGNAL_LIFETIME_NS = 1_000_000_000
_MAX_STATUS_AGE_NS = 3_000_000_000  # ingestion sends one every second

_RESETS = Counter(
    "orderflow_strategy_resets_total",
    "Times a strategy forgot its data and warmed up again",
    ["reason"],
)


class SymbolRunner:
    """One strategy on one symbol. Breaks in the data itself are found here, so that a replay
    resets at the same messages as the live run did."""

    def __init__(self, strategy: Strategy) -> None:
        self._strategy = strategy
        self._run_id = 0
        self._trade_seq = 0
        self._has_data = False

    def handle(self, message: pb.Quote | pb.Trade, problem: str | None = None) -> pb.Signal | None:
        """Pass one message to the strategy and complete the signal it may return.

        `problem` is what the live checks found wrong with this message. A replay has none.
        `created_ns` stays unset, because it needs a clock.
        """
        meta = message.meta
        is_trade = isinstance(message, pb.Trade)
        if meta.run_id != self._run_id:
            self.reset("new_run")
            self._run_id = meta.run_id
            self._trade_seq = 0
        if is_trade:
            if self._trade_seq and meta.seq != self._trade_seq + 1:
                self.reset("missed_trade")
            self._trade_seq = meta.seq
        if problem:
            self.reset(problem)
            return None

        self._has_data = True
        on_message = self._strategy.on_trade if is_trade else self._strategy.on_quote
        signal = on_message(message)
        if signal:
            self._complete(signal, meta, "trade" if is_trade else "quote")
        return signal

    def reset(self, reason: str) -> None:
        """Does nothing, and counts nothing, when there is no data to forget."""
        if self._has_data:
            self._has_data = False
            self._strategy.reset()
            _RESETS.labels(reason).inc()

    def _complete(self, signal: pb.Signal, meta: pb.Meta, kind: str) -> None:
        """The id names the message that caused the signal, so a replay gives the same id."""
        name = self._strategy.name
        signal.signal_id = f"{name}:{meta.exchange}:{meta.symbol}:{kind}:{meta.run_id}:{meta.seq}"
        signal.strategy = name
        signal.exchange = meta.exchange
        signal.symbol = meta.symbol
        signal.source_recv_ns = meta.recv_ts_ns
        signal.expires_ns = meta.recv_ts_ns + _SIGNAL_LIFETIME_NS


class LiveChecks:
    """The checks that need a clock or the feed status. A replay skips them."""

    def __init__(self, max_age_ms: float) -> None:
        self._max_age_ns = int(max_age_ms * _NS_PER_MS)
        self._statuses: dict[str, pb.FeedStatus] = {}

    def on_status(self, status: pb.FeedStatus) -> None:
        self._statuses[status.exchange] = status

    def problem(self, meta: pb.Meta, now_ns: int) -> str | None:
        """Why this message must not cause a signal, or None if it may."""
        status = self._statuses.get(meta.exchange)
        if status is None or now_ns - status.sent_ns >= _MAX_STATUS_AGE_NS:
            return "no_feed_status"
        if not status.connected:
            return "feed_disconnected"
        if status.run_id != meta.run_id:
            return "feed_restarted"
        if now_ns - meta.recv_ts_ns >= self._max_age_ns:
            return "late_message"
        return None
