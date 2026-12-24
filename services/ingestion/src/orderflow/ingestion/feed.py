"""The boundary between an exchange and the rest of the service.

A Feed knows one exchange protocol and nothing about NATS. A Sink receives protobuf messages
and knows nothing about the exchange. Adding an exchange means adding a Feed.
"""

from typing import Protocol

from orderflow.v1 import orderflow_pb2 as pb


class Sink(Protocol):
    """Receives feed events. The feed fills in every `meta` field except those the sink owns:
    `pub_ts_ns`, `run_id` and `seq`."""

    async def on_quote(self, quote: pb.Quote) -> None: ...

    async def on_trade(self, trade: pb.Trade) -> None: ...

    async def on_ticker(self, ticker: pb.Ticker) -> None: ...

    def on_connected(self, raw_trades: bool) -> None:
        """Subscribed and receiving. `raw_trades` is False when trades come in 100 ms batches."""

    def on_disconnected(self) -> None: ...


class Feed(Protocol):
    exchange: str
    test_exchange: bool  # not the real market

    async def run(self, sink: Sink) -> None:
        """Deliver events until cancelled, reconnecting as needed."""
