"""Checks requests from the browser and turns rows into replies. No I/O.

The text of a `BadRequest` goes back to the browser, so it never repeats what was sent.
"""

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta

from orderflow.common.subjects import TOKEN_PATTERN
from orderflow.common.timeframes import SECONDS
from orderflow.v1 import orderflow_pb2 as pb

Row = Mapping[str, object]

MAX_CANDLES = 1000
MAX_ACTIVITY = 200
_DEFAULT_CANDLES = 500
_DEFAULT_ACTIVITY = 50
_MAX_NAME_LENGTH = 64

_NAME = re.compile(TOKEN_PATTERN)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_END_OF_TIME = datetime.max.replace(tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)

CANDLES_SQL = """
    SELECT open_time, open, high, low, close, volume, trades FROM candles
    WHERE exchange = $1 AND symbol = $2 AND timeframe = $3 AND open_time < $4
    ORDER BY open_time DESC LIMIT $5
"""
# One per list in ActivityReply. The id makes the order of rows with the same time stable.
ALERTS_SQL = "SELECT * FROM alert_events ORDER BY time DESC, alert_id LIMIT $1"
SIGNALS_SQL = "SELECT * FROM signals ORDER BY time DESC, signal_id LIMIT $1"
FILLS_SQL = "SELECT * FROM paper_fills ORDER BY time DESC, signal_id LIMIT $1"
POSITIONS_SQL = """
    SELECT * FROM paper_positions ORDER BY updated_at DESC, strategy, exchange, symbol LIMIT $1
"""


class BadRequest(ValueError):
    """The request cannot be answered. The text is safe to show."""


def candle_arguments(request: pb.HistoryRequest) -> tuple[str, str, str, datetime, int]:
    """The arguments of CANDLES_SQL."""
    for field in ("exchange", "symbol"):
        value = getattr(request, field)
        if len(value) > _MAX_NAME_LENGTH or not value.isprintable() or not _NAME.match(value):
            raise BadRequest(f"{field} is missing or not valid")
    if request.interval not in SECONDS:
        raise BadRequest(f"interval must be one of {', '.join(SECONDS)}")
    return (
        request.exchange,
        request.symbol,
        request.interval,
        _before(request.before_us),
        _limit(request.limit, _DEFAULT_CANDLES, MAX_CANDLES),
    )


def activity_limit(request: pb.ActivityRequest) -> int:
    """The argument of each activity query."""
    return _limit(request.limit, _DEFAULT_ACTIVITY, MAX_ACTIVITY)


def candles_reply(request: pb.HistoryRequest, newest_first: Sequence[Row]) -> pb.HistoryReply:
    return pb.HistoryReply(
        candles=(
            pb.Candle(
                exchange=request.exchange,
                symbol=request.symbol,
                interval=request.interval,
                open_time_us=_microseconds(row["open_time"]),
                open=row["open"],
                high=row["high"],
                low=row["low"],
                close=row["close"],
                volume=row["volume"],
                trades=row["trades"],
                closed=True,  # only closed candles are stored
            )
            for row in reversed(newest_first)
        )
    )


def activity_reply(
    alerts: Sequence[Row], signals: Sequence[Row], fills: Sequence[Row], positions: Sequence[Row]
) -> pb.ActivityReply:
    return pb.ActivityReply(
        alerts=(_alert(row) for row in alerts),
        signals=(_signal(row) for row in signals),
        fills=(_fill(row) for row in fills),
        positions=(_position(row) for row in positions),
    )


def _limit(requested: int, default: int, most: int) -> int:
    if requested > most:
        raise BadRequest(f"limit must be between 1 and {most}")
    return requested or default


def _before(before_us: int) -> datetime:
    if before_us < 0:
        raise BadRequest("before_us must not be negative")
    if before_us == 0:
        return _END_OF_TIME
    try:
        return _EPOCH + timedelta(microseconds=before_us)
    except OverflowError:
        raise BadRequest("before_us is too large") from None


def _microseconds(moment: datetime) -> int:
    return (moment - _EPOCH) // _MICROSECOND


def _nanoseconds(moment: datetime) -> int:
    return _microseconds(moment) * 1000


def _alert(row: Row) -> pb.AlertTriggered:
    return pb.AlertTriggered(
        alert_id=row["alert_id"],
        rule_id=row["rule_id"],
        exchange=row["exchange"],
        symbol=row["symbol"],
        value=row["value"],
        threshold=row["threshold"],
        triggered_ns=_nanoseconds(row["time"]),
        kind=row["kind"],
    )


def _signal(row: Row) -> pb.Signal:
    return pb.Signal(
        signal_id=row["signal_id"],
        strategy=row["strategy"],
        exchange=row["exchange"],
        symbol=row["symbol"],
        side=row["side"],
        amount=row["amount"],
        ref_price=row["ref_price"],
        source_recv_ns=row["source_recv_ns"],
        created_ns=_nanoseconds(row["time"]),
        expires_ns=row["expires_ns"],
    )


def _fill(row: Row) -> pb.PaperFill:
    return pb.PaperFill(
        signal_id=row["signal_id"],
        strategy=row["strategy"],
        exchange=row["exchange"],
        symbol=row["symbol"],
        side=row["side"],
        amount=float(row["amount"]),
        price=float(row["price"]),
        fee=float(row["fee"]),
        realized_pnl=float(row["realized_pnl"]),
        currency=row["currency"],
        filled_ns=_nanoseconds(row["time"]),
    )


def _position(row: Row) -> pb.PaperPosition:
    """Without `mark_price` and `unrealized_pnl`: they change with the market, so none is stored."""
    return pb.PaperPosition(
        strategy=row["strategy"],
        exchange=row["exchange"],
        symbol=row["symbol"],
        amount=float(row["amount"]),
        avg_price=float(row["avg_price"]),
        realized_pnl=float(row["realized_pnl"]),
        currency=row["currency"],
        updated_ns=_nanoseconds(row["updated_at"]),
    )
