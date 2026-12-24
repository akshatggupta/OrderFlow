"""Recorded Deribit frames must decode and map to the right protobuf."""

import json

import msgspec
import pytest

from orderflow.ingestion.deribit.mapper import to_quote, to_ticker, to_trade
from orderflow.ingestion.deribit.messages import (
    frame_decoder,
    quote_decoder,
    ticker_decoder,
    trades_decoder,
)
from orderflow.v1 import orderflow_pb2 as pb

RECV_NS = 1_797_929_869_700_000_000


def meta(symbol: str, exchange_ts_ms: int) -> pb.Meta:
    """Equality with this also proves that pub_ts_ns, run_id and seq are left unset."""
    return pb.Meta(
        exchange="deribit", symbol=symbol, exchange_ts_ms=exchange_ts_ms, recv_ts_ns=RECV_NS
    )


def data_of(raw: bytes) -> msgspec.Raw:
    return frame_decoder.decode(raw).params.data


def test_quote_values(frames):
    assert to_quote(quote_decoder.decode(data_of(frames("quote")[0])), RECV_NS) == pb.Quote(
        meta=meta("SOL_USDC-PERPETUAL", 1797929869631),
        bid_px=57.602,
        bid_sz=1063.124,
        ask_px=57.603,
        ask_sz=248.374,
    )


def test_ticker_values(frames):
    assert to_ticker(ticker_decoder.decode(data_of(frames("ticker")[0])), RECV_NS) == pb.Ticker(
        meta=meta("SOL_USDC-PERPETUAL", 1797929869631),
        mark_price=57.5898,
        index_price=57.5914,
        open_interest=418539.675,
        current_funding=0.0,
        volume_24h=14525942.93000001,
        volume_24h_usd=834777727.11,
    )


def test_every_trade_in_a_frame_is_mapped(frames):
    trades = [to_trade(t, RECV_NS) for t in trades_decoder.decode(data_of(frames("trades")[0]))]

    assert [trade.trade_seq for trade in trades] == [346277666, 346277667, 346277668]
    assert trades[2] == pb.Trade(
        meta=meta("BTC-PERPETUAL", 1797929870610),
        trade_id="495404861",
        price=45558.0,
        amount=7000.0,
        side=pb.SIDE_BUY,
        trade_seq=346277668,
        match_ts_ns=1797929870610993012,
    )


def test_all_recorded_quotes(frames):
    recorded = frames("quote")
    assert len(recorded) >= 20
    for raw in recorded:
        source = json.loads(raw)["params"]["data"]
        quote = to_quote(quote_decoder.decode(data_of(raw)), RECV_NS)
        assert quote.meta == meta(source["instrument_name"], source["timestamp"])
        assert (quote.bid_px, quote.bid_sz) == (
            source["best_bid_price"],
            source["best_bid_amount"],
        )
        assert (quote.ask_px, quote.ask_sz) == (
            source["best_ask_price"],
            source["best_ask_amount"],
        )


def test_all_recorded_trades(frames):
    recorded = frames("trades")
    assert len(recorded) >= 20
    sides = set()
    for raw in recorded:
        sources = json.loads(raw)["params"]["data"]
        trades = [to_trade(t, RECV_NS) for t in trades_decoder.decode(data_of(raw))]
        assert len(trades) == len(sources)
        for source, trade in zip(sources, trades, strict=True):
            assert trade.meta == meta(source["instrument_name"], source["timestamp"])
            assert (trade.trade_id, trade.trade_seq) == (source["trade_id"], source["trade_seq"])
            assert (trade.price, trade.amount) == (source["price"], source["amount"])
            assert trade.match_ts_ns == source["starbase_timestamp"]
            assert pb.Side.Name(trade.side) == f"SIDE_{source['direction'].upper()}"
            sides.add(trade.side)
    assert sides == {pb.SIDE_BUY, pb.SIDE_SELL}


def test_all_recorded_tickers(frames):
    recorded = frames("ticker")
    assert len(recorded) >= 20
    for raw in recorded:
        source = json.loads(raw)["params"]["data"]
        ticker = to_ticker(ticker_decoder.decode(data_of(raw)), RECV_NS)
        assert ticker.meta == meta(source["instrument_name"], source["timestamp"])
        assert ticker.mark_price == source["mark_price"]
        assert ticker.index_price == source["index_price"]
        assert ticker.open_interest == source["open_interest"]
        assert ticker.current_funding == source["current_funding"]
        assert ticker.volume_24h == source["stats"]["volume"]
        assert ticker.volume_24h_usd == source["stats"]["volume_usd"]


def test_empty_side_of_the_book_becomes_zero(frames):
    no_ask, no_bid = (
        to_quote(quote_decoder.decode(data_of(raw)), RECV_NS)
        for raw in frames("synthetic_quote_empty_side")
    )
    assert (no_ask.bid_px, no_ask.ask_px, no_ask.ask_sz) == (45550.5, 0, 0)
    assert (no_bid.ask_px, no_bid.bid_px, no_bid.bid_sz) == (45551.0, 0, 0)


def test_missing_match_time_becomes_zero():
    trade = trades_decoder.decode(
        b'[{"instrument_name":"X","timestamp":1,"trade_id":"1","trade_seq":1,'
        b'"price":1,"amount":1,"direction":"sell"}]'
    )[0]
    assert to_trade(trade, RECV_NS).match_ts_ns == 0


def test_replies_and_heartbeats(frames):
    assert frame_decoder.decode(frames("test_request")[0]).params.type == "test_request"
    assert frame_decoder.decode(frames("raw_trades_refused")[0]).error.code == 13778
    assert len(frame_decoder.decode(frames("subscribe_result")[0]).result) == 9


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b'{"params":{"channel":1}}', b"\xff"])
def test_malformed_frame_raises_value_error(raw):
    with pytest.raises(ValueError):
        frame_decoder.decode(raw)


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_a_price_that_is_not_a_number_never_gets_in(frames, number):
    """The other services rely on this and do not check again."""
    raw = bytes(data_of(frames("quote")[0]))
    price = json.dumps(json.loads(raw)["best_bid_price"]).encode()

    with pytest.raises(ValueError):
        quote_decoder.decode(raw.replace(price, number.encode()))
