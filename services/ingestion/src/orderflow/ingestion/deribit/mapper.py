"""Pure functions from Deribit structs to protobuf.

`pub_ts_ns`, `run_id` and `seq` stay unset: the sink owns them.
"""

from orderflow.ingestion.deribit import messages
from orderflow.v1 import orderflow_pb2 as pb

EXCHANGE = "deribit"

_SIDES = {"buy": pb.SIDE_BUY, "sell": pb.SIDE_SELL}


def _meta(source: messages.Quote | messages.Trade | messages.Ticker, recv_ts_ns: int) -> pb.Meta:
    return pb.Meta(
        exchange=EXCHANGE,
        symbol=source.instrument_name,
        exchange_ts_ms=source.timestamp,
        recv_ts_ns=recv_ts_ns,
    )


def to_quote(quote: messages.Quote, recv_ts_ns: int) -> pb.Quote:
    return pb.Quote(
        meta=_meta(quote, recv_ts_ns),
        bid_px=quote.best_bid_price or 0.0,
        bid_sz=quote.best_bid_amount or 0.0,
        ask_px=quote.best_ask_price or 0.0,
        ask_sz=quote.best_ask_amount or 0.0,
    )


def to_trade(trade: messages.Trade, recv_ts_ns: int) -> pb.Trade:
    return pb.Trade(
        meta=_meta(trade, recv_ts_ns),
        trade_id=trade.trade_id,
        price=trade.price,
        amount=trade.amount,
        side=_SIDES[trade.direction],
        trade_seq=trade.trade_seq,
        match_ts_ns=trade.starbase_timestamp,
    )


def to_ticker(ticker: messages.Ticker, recv_ts_ns: int) -> pb.Ticker:
    return pb.Ticker(
        meta=_meta(ticker, recv_ts_ns),
        mark_price=ticker.mark_price,
        index_price=ticker.index_price,
        open_interest=ticker.open_interest,
        current_funding=ticker.current_funding,
        volume_24h=ticker.stats.volume,
        volume_24h_usd=ticker.stats.volume_usd,
    )
