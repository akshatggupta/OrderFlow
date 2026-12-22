"""What the recorder saves: which messages go into which table, and how one becomes a row."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from google.protobuf.message import Message

from orderflow.common import subjects
from orderflow.v1 import orderflow_pb2 as pb

Row = tuple[object, ...]

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class Table[M: Message]:
    name: str  # names the durable consumer and the metrics
    stream: str
    subject: str
    message: type[M]
    table: str
    columns: Mapping[str, str]  # column name to SQL type, in the order of `row`
    row: Callable[[M], Row]  # raises ValueError or OverflowError when the message is unusable
    numbered: bool = False  # carries `meta.run_id` and `meta.seq`

    @property
    def durable(self) -> str:
        return f"recorder-{self.name}"

    @property
    def insert(self) -> str:
        """One statement for a whole batch, given one array per column.

        It is atomic on its own, and it reports how many rows were new.
        """
        arrays = ", ".join(f"${i}::{kind}[]" for i, kind in enumerate(self.columns.values(), 1))
        return (
            f"INSERT INTO {self.table} ({', '.join(self.columns)}) "
            f"SELECT * FROM unnest({arrays}) ON CONFLICT DO NOTHING"
        )


def _time(microseconds: int) -> datetime:
    """Whole numbers only, so that a repeated message always gets exactly the same key."""
    if microseconds <= 0:  # also what an empty or foreign message decodes to
        raise ValueError("the message has no time")
    return _EPOCH + timedelta(microseconds=microseconds)


def _book_side(price: float, size: float) -> tuple[float | None, float | None]:
    """An empty side has price 0 in the message. NULL keeps it out of averages and spreads."""
    return (price, size) if price else (None, None)


def _quote(quote: pb.Quote) -> Row:
    meta = quote.meta
    return (
        _time(meta.exchange_ts_ms * 1000),
        meta.exchange,
        meta.symbol,
        meta.run_id,
        meta.seq,
        meta.recv_ts_ns,
        *_book_side(quote.bid_px, quote.bid_sz),
        *_book_side(quote.ask_px, quote.ask_sz),
    )


def _trade(trade: pb.Trade) -> Row:
    meta = trade.meta
    return (
        _time(meta.exchange_ts_ms * 1000),
        meta.exchange,
        meta.symbol,
        trade.trade_id,
        trade.trade_seq,
        trade.price,
        trade.amount,
        trade.side,
    )


def _ticker(ticker: pb.Ticker) -> Row:
    meta = ticker.meta
    return (
        _time(meta.exchange_ts_ms * 1000),
        meta.exchange,
        meta.symbol,
        meta.run_id,
        meta.seq,
        ticker.mark_price or None,  # a price of 0 means the exchange sent none
        ticker.index_price or None,
        ticker.open_interest,
        ticker.current_funding,
        ticker.volume_24h,
        ticker.volume_24h_usd,
    )


def _candle(candle: pb.Candle) -> Row:
    return (
        _time(candle.open_time_us),
        candle.exchange,
        candle.symbol,
        candle.interval,
        candle.open,
        candle.high,
        candle.low,
        candle.close,
        candle.volume,
        candle.trades,
    )


def _alert(alert: pb.AlertTriggered) -> Row:
    return (
        alert.alert_id,
        _time(alert.triggered_ns // 1000),
        alert.rule_id,
        alert.kind,
        alert.exchange,
        alert.symbol,
        alert.value,
        alert.threshold,
    )


def _signal(signal: pb.Signal) -> Row:
    return (
        signal.signal_id,
        _time(signal.created_ns // 1000),
        signal.strategy,
        signal.exchange,
        signal.symbol,
        signal.side,
        signal.amount,
        signal.ref_price,
        signal.source_recv_ns,
        signal.expires_ns,
    )


_PRICE = "double precision"
_SOURCE = {"time": "timestamptz", "exchange": "text", "symbol": "text"}
_NUMBERED = {**_SOURCE, "run_id": "bigint", "seq": "bigint"}

TABLES: tuple[Table, ...] = (
    Table(
        name="quotes",
        stream="MARKETDATA",
        subject=subjects.ALL_QUOTES,
        message=pb.Quote,
        table="quotes",
        columns={
            **_NUMBERED,
            "recv_ns": "bigint",
            "bid_px": _PRICE,
            "bid_sz": _PRICE,
            "ask_px": _PRICE,
            "ask_sz": _PRICE,
        },
        row=_quote,
        numbered=True,
    ),
    Table(
        name="trades",
        stream="MARKETDATA",
        subject=subjects.ALL_TRADES,
        message=pb.Trade,
        table="trades",
        columns={
            **_SOURCE,
            "trade_id": "text",
            "trade_seq": "bigint",
            "price": _PRICE,
            "amount": _PRICE,
            "side": "smallint",
        },
        row=_trade,
        numbered=True,
    ),
    Table(
        name="tickers",
        stream="MARKETDATA",
        subject=subjects.ALL_TICKERS,
        message=pb.Ticker,
        table="tickers",
        columns={
            **_NUMBERED,
            "mark_price": _PRICE,
            "index_price": _PRICE,
            "open_interest": _PRICE,
            "current_funding": _PRICE,
            "volume_24h": _PRICE,
            "volume_24h_usd": _PRICE,
        },
        row=_ticker,
        numbered=True,
    ),
    Table(
        name="candles",
        stream="CANDLES",
        subject=subjects.ALL_CLOSED_CANDLES,
        message=pb.Candle,
        table="candles",
        columns={
            "open_time": "timestamptz",
            "exchange": "text",
            "symbol": "text",
            "timeframe": "text",
            "open": _PRICE,
            "high": _PRICE,
            "low": _PRICE,
            "close": _PRICE,
            "volume": _PRICE,
            "trades": "integer",
        },
        row=_candle,
    ),
    Table(
        name="alerts",
        stream="ALERTS",
        subject=subjects.ALL_ALERTS,
        message=pb.AlertTriggered,
        table="alert_events",
        columns={
            "alert_id": "text",
            "time": "timestamptz",
            "rule_id": "bigint",
            "kind": "text",
            "exchange": "text",
            "symbol": "text",
            "value": _PRICE,
            "threshold": _PRICE,
        },
        row=_alert,
    ),
    Table(
        name="signals",
        stream="SIGNALS",
        subject=subjects.ALL_SIGNALS,
        message=pb.Signal,
        table="signals",
        columns={
            "signal_id": "text",
            "time": "timestamptz",
            "strategy": "text",
            "exchange": "text",
            "symbol": "text",
            "side": "smallint",
            "amount": _PRICE,
            "ref_price": _PRICE,
            "source_recv_ns": "bigint",
            "expires_ns": "bigint",
        },
        row=_signal,
    ),
)
