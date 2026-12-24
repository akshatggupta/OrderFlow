from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from orderflow.history import queries
from orderflow.history.queries import BadRequest
from orderflow.v1 import orderflow_pb2 as pb

TIME = datetime(2023, 11, 14, 22, 13, 20, 123_456, tzinfo=UTC)
TIME_US = 1_700_000_000_123_456
TIME_NS = TIME_US * 1000
NATS_MAX_PAYLOAD = 1024 * 1024


def request(**changes):
    fields = {"exchange": "deribit", "symbol": "BTC-PERPETUAL", "interval": "1m", **changes}
    return pb.HistoryRequest(**fields)


def candle_row(**changes):
    row = {"open_time": TIME, "open": 1.0, "high": 4.0, "low": 0.5, "close": 2.0, "volume": 30.0}
    return {**row, "trades": 6, **changes}


def test_defaults_are_the_newest_500_candles():
    assert queries.candle_arguments(request()) == (
        "deribit",
        "BTC-PERPETUAL",
        "1m",
        datetime.max.replace(tzinfo=UTC),
        500,
    )


def test_before_and_limit_are_used():
    arguments = queries.candle_arguments(request(before_us=TIME_US, limit=1000))

    assert arguments[-2:] == (TIME, 1000)


@pytest.mark.parametrize("symbol", ["SOL_USDC-PERPETUAL", "XRP_USDC-30AUG24-0d55-C", "BTC/USDT"])
def test_real_names_are_accepted(symbol):
    assert queries.candle_arguments(request(symbol=symbol))[1] == symbol


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"exchange": ""}, "exchange"),
        ({"symbol": ""}, "symbol"),
        ({"symbol": "BTC\x00"}, "symbol"),  # Postgres cannot take a zero byte
        ({"symbol": "a b"}, "symbol"),
        ({"symbol": "BTC\n"}, "symbol"),
        ({"symbol": "x" * 65}, "symbol"),
        ({"exchange": "x" * 900_000}, "exchange"),
        ({"interval": ""}, "interval"),
        ({"interval": "2m"}, "interval"),
        ({"limit": 1001}, "limit"),
        ({"limit": 2**32 - 1}, "limit"),
        ({"before_us": -1}, "before_us"),
        ({"before_us": 2**63 - 1}, "before_us"),
    ],
)
def test_a_bad_request_gets_a_short_explanation(changes, problem):
    with pytest.raises(BadRequest, match=problem) as error:
        queries.candle_arguments(request(**changes))
    assert len(str(error.value)) < 80


def test_candles_come_back_oldest_first_and_closed():
    newest_first = [candle_row(), candle_row(open_time=TIME - timedelta(minutes=1), trades=1)]

    reply = queries.candles_reply(request(), newest_first)

    assert [candle.trades for candle in reply.candles] == [1, 6]
    assert reply.candles[1] == pb.Candle(
        exchange="deribit",
        symbol="BTC-PERPETUAL",
        interval="1m",
        open_time_us=TIME_US,
        open=1,
        high=4,
        low=0.5,
        close=2,
        volume=30,
        trades=6,
        closed=True,
    )
    assert not reply.error


def test_the_largest_candle_reply_fits_in_one_message():
    longest = request(exchange="x" * 64, symbol="y" * 64)
    row = candle_row(trades=2**31 - 1)

    reply = queries.candles_reply(longest, [row] * queries.MAX_CANDLES)

    assert reply.ByteSize() < NATS_MAX_PAYLOAD / 2


@pytest.mark.parametrize(("asked", "used"), [(0, 50), (1, 1), (200, 200)])
def test_activity_limit(asked, used):
    assert queries.activity_limit(pb.ActivityRequest(limit=asked)) == used


def test_too_much_activity_is_refused():
    with pytest.raises(BadRequest, match="between 1 and 200"):
        queries.activity_limit(pb.ActivityRequest(limit=201))


def test_activity_rows_become_messages():
    source = {"exchange": "deribit", "symbol": "X", "time": TIME}
    alert = {**source, "alert_id": "a", "rule_id": 4, "kind": "pct_move", "value": 2.0}
    signal = {**source, "signal_id": "s", "strategy": "imbalance", "side": 1, "amount": 10.0}
    fill = {
        **source,
        "signal_id": "s",
        "strategy": "imbalance",
        "side": 2,
        "amount": Decimal(10),
        "price": Decimal("100.5"),
        "fee": Decimal("0.00000005"),
        "realized_pnl": Decimal("-0.001"),
        "currency": "BTC",
    }
    position = {
        "strategy": "imbalance",
        "exchange": "deribit",
        "symbol": "X",
        "amount": Decimal(-10),
        "avg_price": Decimal("100.5"),
        "realized_pnl": Decimal("0.25"),
        "currency": "BTC",
        "updated_at": TIME,
    }

    reply = queries.activity_reply(
        alerts=[{**alert, "threshold": 1.0}],
        signals=[{**signal, "ref_price": 100.0, "source_recv_ns": 1, "expires_ns": 2}],
        fills=[fill],
        positions=[position],
    )

    where = {"exchange": "deribit", "symbol": "X"}
    assert reply == pb.ActivityReply(
        alerts=[
            pb.AlertTriggered(
                **where,
                alert_id="a",
                rule_id=4,
                kind="pct_move",
                value=2,
                threshold=1,
                triggered_ns=TIME_NS,
            )
        ],
        signals=[
            pb.Signal(
                **where,
                signal_id="s",
                strategy="imbalance",
                side=pb.SIDE_BUY,
                amount=10,
                ref_price=100,
                source_recv_ns=1,
                created_ns=TIME_NS,
                expires_ns=2,
            )
        ],
        fills=[
            pb.PaperFill(
                **where,
                signal_id="s",
                strategy="imbalance",
                side=pb.SIDE_SELL,
                amount=10,
                price=100.5,
                fee=0.00000005,
                realized_pnl=-0.001,
                currency="BTC",
                filled_ns=TIME_NS,
            )
        ],
        positions=[
            pb.PaperPosition(
                **where,
                strategy="imbalance",
                amount=-10,
                avg_price=100.5,
                realized_pnl=0.25,
                currency="BTC",
                updated_ns=TIME_NS,
            )
        ],
    )
