from datetime import UTC, datetime

import pytest

from orderflow.common.streams import STREAMS
from orderflow.recorder.tables import TABLES
from orderflow.v1 import orderflow_pb2 as pb

BY_NAME = {table.name: table for table in TABLES}
META = pb.Meta(
    exchange="deribit",
    symbol="BTC-PERPETUAL",
    exchange_ts_ms=1_700_000_000_123,
    recv_ts_ns=5,
    run_id=7,
    seq=9,
)
TIME = datetime(2023, 11, 14, 22, 13, 20, 123_000, tzinfo=UTC)


def columns(name, message):
    table = BY_NAME[name]
    return dict(zip(table.columns, table.row(message), strict=True))


def test_there_is_one_durable_consumer_per_kind_of_message():
    assert [table.durable for table in TABLES] == [
        "recorder-quotes",
        "recorder-trades",
        "recorder-tickers",
        "recorder-candles",
        "recorder-alerts",
        "recorder-signals",
    ]


@pytest.mark.parametrize("table", TABLES, ids=lambda table: table.name)
def test_each_table_reads_a_stream_that_exists(table):
    assert table.stream in {stream.name for stream in STREAMS}


@pytest.mark.parametrize("table", TABLES, ids=lambda table: table.name)
def test_an_empty_message_is_refused(table):
    """Zero bytes are a valid protobuf message with every field unset."""
    with pytest.raises(ValueError, match="no time"):
        table.row(table.message())


@pytest.mark.parametrize("table", TABLES, ids=lambda table: table.name)
def test_only_market_data_is_numbered(table):
    assert table.numbered == ("meta" in table.message.DESCRIPTOR.fields_by_name)


def test_quote():
    quote = pb.Quote(meta=META, bid_px=100, bid_sz=1, ask_px=101, ask_sz=2)

    assert columns("quotes", quote) == {
        "time": TIME,
        "exchange": "deribit",
        "symbol": "BTC-PERPETUAL",
        "run_id": 7,
        "seq": 9,
        "recv_ns": 5,
        "bid_px": 100,
        "bid_sz": 1,
        "ask_px": 101,
        "ask_sz": 2,
    }


def test_an_empty_side_of_the_book_is_null():
    row = columns("quotes", pb.Quote(meta=META, ask_px=101, ask_sz=2))

    assert (row["bid_px"], row["bid_sz"]) == (None, None)
    assert (row["ask_px"], row["ask_sz"]) == (101, 2)


def test_trade():
    trade = pb.Trade(meta=META, trade_id="t1", price=100, amount=10, side=pb.SIDE_SELL, trade_seq=3)

    assert columns("trades", trade) == {
        "time": TIME,
        "exchange": "deribit",
        "symbol": "BTC-PERPETUAL",
        "trade_id": "t1",
        "trade_seq": 3,
        "price": 100,
        "amount": 10,
        "side": 2,
    }


def test_a_ticker_without_prices_keeps_a_funding_rate_of_zero():
    row = columns("tickers", pb.Ticker(meta=META, open_interest=5))

    assert row["mark_price"] is None
    assert row["index_price"] is None
    assert row["current_funding"] == 0
    assert row["open_interest"] == 5


def test_candle():
    candle = pb.Candle(
        exchange="deribit",
        symbol="BTC-PERPETUAL",
        interval="1m",
        open_time_us=1_700_000_000_123_000,
        open=1,
        high=4,
        low=0.5,
        close=2,
        volume=30,
        trades=6,
        closed=True,
    )

    assert columns("candles", candle) == {
        "open_time": TIME,
        "exchange": "deribit",
        "symbol": "BTC-PERPETUAL",
        "timeframe": "1m",
        "open": 1,
        "high": 4,
        "low": 0.5,
        "close": 2,
        "volume": 30,
        "trades": 6,
    }


def test_alert():
    alert = pb.AlertTriggered(
        alert_id="a1",
        rule_id=4,
        exchange="deribit",
        symbol="BTC-PERPETUAL",
        value=101,
        threshold=100,
        triggered_ns=1_700_000_000_123_000_999,
        kind="price_above",
    )

    assert columns("alerts", alert) == {
        "alert_id": "a1",
        "time": TIME,
        "rule_id": 4,
        "kind": "price_above",
        "exchange": "deribit",
        "symbol": "BTC-PERPETUAL",
        "value": 101,
        "threshold": 100,
    }


def test_signal():
    signal = pb.Signal(
        signal_id="s1",
        strategy="imbalance",
        exchange="deribit",
        symbol="BTC-PERPETUAL",
        side=pb.SIDE_BUY,
        amount=10,
        ref_price=100,
        source_recv_ns=1,
        created_ns=1_700_000_000_123_000_000,
        expires_ns=2,
    )

    assert columns("signals", signal) == {
        "signal_id": "s1",
        "time": TIME,
        "strategy": "imbalance",
        "exchange": "deribit",
        "symbol": "BTC-PERPETUAL",
        "side": 1,
        "amount": 10,
        "ref_price": 100,
        "source_recv_ns": 1,
        "expires_ns": 2,
    }


@pytest.mark.parametrize("milliseconds", [0, -1])
def test_a_time_before_1970_is_refused(milliseconds):
    with pytest.raises(ValueError):
        BY_NAME["quotes"].row(pb.Quote(meta=pb.Meta(exchange_ts_ms=milliseconds)))


def test_a_time_after_the_year_9999_is_refused():
    with pytest.raises(OverflowError):
        BY_NAME["quotes"].row(pb.Quote(meta=pb.Meta(exchange_ts_ms=2**62)))
