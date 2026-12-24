"""The parts of Deribit's JSON that we read. Unknown fields are ignored."""

from typing import Annotated, Literal

import msgspec

from orderflow.common.subjects import TOKEN_PATTERN


class Params(msgspec.Struct):
    channel: str = ""  # set on subscription messages
    data: msgspec.Raw = msgspec.Raw()  # decoded later, by channel
    type: str = ""  # set on heartbeat messages


class RpcError(msgspec.Struct):
    code: int


class AuthResult(msgspec.Struct):
    """Leaves out the access token on purpose, so it can never reach a log."""

    expires_in: int = 0


class Frame(msgspec.Struct):
    """Any message from the server: market data, a heartbeat, or a reply to a request."""

    method: str = ""
    params: Params = msgspec.field(default_factory=Params)
    id: int | None = None
    result: str | list[str] | AuthResult | None = None
    error: RpcError | None = None


# Becomes part of a NATS subject. An unusable name is a decode error, not a crash in the sink.
InstrumentName = Annotated[str, msgspec.Meta(pattern=TOKEN_PATTERN)]


class Quote(msgspec.Struct):
    instrument_name: InstrumentName
    timestamp: int
    best_bid_price: float | None = None  # null when that side of the book is empty
    best_bid_amount: float | None = None
    best_ask_price: float | None = None
    best_ask_amount: float | None = None


class Trade(msgspec.Struct):
    instrument_name: InstrumentName
    timestamp: int
    trade_id: str
    trade_seq: int
    price: float
    amount: float
    direction: Literal["buy", "sell"]
    starbase_timestamp: int = 0


class TickerStats(msgspec.Struct):
    volume: float = 0.0
    volume_usd: float = 0.0


class Ticker(msgspec.Struct):
    instrument_name: InstrumentName
    timestamp: int
    mark_price: float
    index_price: float = 0.0
    open_interest: float = 0.0
    current_funding: float = 0.0
    stats: TickerStats = msgspec.field(default_factory=TickerStats)


frame_decoder = msgspec.json.Decoder(Frame)
quote_decoder = msgspec.json.Decoder(Quote)
trades_decoder = msgspec.json.Decoder(list[Trade])
ticker_decoder = msgspec.json.Decoder(Ticker)
