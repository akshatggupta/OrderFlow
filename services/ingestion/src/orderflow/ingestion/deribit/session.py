"""One Deribit connection: log in, subscribe, then deliver market data to the sink.

A session sends set_heartbeat, auth (only with credentials) and one subscribe, then one test per
test_request. Falling back from raw to batched trades adds one more subscribe. It never repeats
a request.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Iterable
from typing import Any, NoReturn

import msgspec
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed

from orderflow.ingestion.config import Credentials
from orderflow.ingestion.deribit.limits import Limits
from orderflow.ingestion.deribit.mapper import to_quote, to_ticker, to_trade
from orderflow.ingestion.deribit.messages import (
    AuthResult,
    Frame,
    Params,
    frame_decoder,
    quote_decoder,
    ticker_decoder,
    trades_decoder,
)
from orderflow.ingestion.deribit.metrics import DECODE_ERRORS, EXCHANGE_REQUESTS, TRADE_SEQ_JUMPS
from orderflow.ingestion.feed import Sink
from orderflow.v1 import orderflow_pb2 as pb

logger = logging.getLogger(__name__)

SET_HEARTBEAT = "public/set_heartbeat"
AUTH = "public/auth"
SUBSCRIBE = "public/subscribe"
TEST = "public/test"

# A session has at most one request of each kind in flight, so the id can name the method.
_METHODS = {1: SET_HEARTBEAT, 2: AUTH, 3: SUBSCRIBE, 4: TEST}
_REQUEST_IDS = {method: request_id for request_id, method in _METHODS.items()}

INVALID_CREDENTIALS = 13004
TOO_MANY_REQUESTS = 10028

RAW = "raw"  # one message per trade, only for logged-in connections
BATCHED = "100ms"


class SessionEnded(Exception):
    """The session cannot go on. The message says why, and a new session may work."""


class RateLimited(SessionEnded):
    """Deribit said we send too much, so wait longer than usual before the next session."""


class DeribitSession:
    def __init__(
        self,
        ws: ClientConnection,
        symbols: Iterable[str],
        credentials: Credentials | None,
        sink: Sink,
        limits: Limits,
    ) -> None:
        self.credentials_rejected = False
        self._ws = ws
        self._symbols = tuple(symbols)
        self._credentials = credentials
        self._sink = sink
        self._limits = limits
        self._requested: list[str] = []
        self._accepted: set[str] = set()
        self._subscribed_ns: int | None = None
        self._last_recv_ns = 0
        self._last_trade_seq: dict[str, int] = {}

    @property
    def was_healthy(self) -> bool:
        """Whether messages kept arriving for long enough to trust the connection again."""
        if self._subscribed_ns is None:
            return False
        return self._last_recv_ns - self._subscribed_ns >= self._limits.healthy_after_s * 1e9

    async def run(self) -> NoReturn:
        """Deliver events until the connection closes or a SessionEnded is raised."""
        await self._request(SET_HEARTBEAT, {"interval": self._limits.heartbeat_s})
        if self._credentials is None:
            await self._subscribe(self._channels(BATCHED))
        else:
            await self._log_in(self._credentials)
        while True:
            await self._handle(await self._receive())

    async def _receive(self) -> bytes:
        try:
            async with asyncio.timeout(self._limits.silence_s):
                raw = await self._ws.recv(decode=False)
                self._last_recv_ns = time.time_ns()
        except TimeoutError:
            raise SessionEnded(f"nothing received for {self._limits.silence_s} s") from None
        return raw

    async def _handle(self, raw: bytes) -> None:
        try:
            frame = frame_decoder.decode(raw)
        except ValueError:
            DECODE_ERRORS.inc()
            return
        if frame.method == "subscription":
            await self._on_data(frame.params)
        elif frame.method == "heartbeat":
            if frame.params.type == "test_request":
                await self._request(TEST, {})
        else:
            await self._on_reply(frame)

    # Market data

    async def _on_data(self, params: Params) -> None:
        recv_ns = self._last_recv_ns
        try:
            match params.channel.partition(".")[0]:
                case "quote":
                    events = [to_quote(quote_decoder.decode(params.data), recv_ns)]
                    deliver = self._sink.on_quote
                case "trades":
                    events = [to_trade(t, recv_ns) for t in trades_decoder.decode(params.data)]
                    deliver = self._deliver_trade
                case "ticker":
                    events = [to_ticker(ticker_decoder.decode(params.data), recv_ns)]
                    deliver = self._sink.on_ticker
                case _:
                    return
        except ValueError:  # from msgspec, or from protobuf for a number out of range
            DECODE_ERRORS.inc()
            return
        # Outside the try, so that an error in the sink is not mistaken for a bad message.
        for event in events:
            await deliver(event)

    async def _deliver_trade(self, trade: pb.Trade) -> None:
        symbol = trade.meta.symbol
        previous = self._last_trade_seq.get(symbol)
        if previous is not None and trade.trade_seq != previous + 1:
            TRADE_SEQ_JUMPS.labels(symbol).inc()
        self._last_trade_seq[symbol] = trade.trade_seq
        await self._sink.on_trade(trade)

    # Requests and replies

    async def _request(self, method: str, params: dict[str, Any]) -> None:
        request = {
            "jsonrpc": "2.0",
            "id": _REQUEST_IDS[method],
            "method": method,
            "params": params,
        }
        EXCHANGE_REQUESTS.labels(method).inc()
        # When closed, the next receive reports it, after any reason the server sent first.
        with contextlib.suppress(ConnectionClosed):
            await self._ws.send(msgspec.json.encode(request).decode())

    async def _log_in(self, credentials: Credentials) -> None:
        await self._request(
            AUTH,
            {
                "grant_type": "client_credentials",
                "client_id": credentials.client_id,
                "client_secret": credentials.client_secret,
                # Ties the login to this connection, so it uses none of the key's 16 sessions.
                "scope": "connection",
            },
        )

    def _channels(self, trade_interval: str) -> list[str]:
        return [
            channel
            for symbol in self._symbols
            for channel in (
                f"quote.{symbol}",
                f"trades.{symbol}.{trade_interval}",
                f"ticker.{symbol}.100ms",
            )
        ]

    async def _subscribe(self, channels: list[str]) -> None:
        self._requested = channels
        await self._request(SUBSCRIBE, {"channels": channels})

    async def _on_reply(self, frame: Frame) -> None:
        """Replies are matched by id here, because market data arrives in between."""
        if frame.error is not None and frame.error.code == TOO_MANY_REQUESTS:
            raise RateLimited(f"too many requests (error {TOO_MANY_REQUESTS})")
        method = _METHODS.get(frame.id)
        if method == AUTH:
            await self._on_auth_reply(frame)
        elif method == SUBSCRIBE:
            await self._on_subscribe_reply(frame)
        elif frame.error is not None:
            logger.warning("Deribit refused %s: error %d", method, frame.error.code)

    async def _on_auth_reply(self, frame: Frame) -> None:
        if frame.error is not None:
            self.credentials_rejected = frame.error.code == INVALID_CREDENTIALS
            logger.warning(
                "Deribit login failed: error %d. Using 100 ms trade batches.", frame.error.code
            )
            await self._subscribe(self._channels(BATCHED))
            return
        if isinstance(frame.result, AuthResult):
            logger.info("Logged in to Deribit. Token expires in %d s.", frame.result.expires_in)
        await self._subscribe(self._channels(RAW))

    async def _on_subscribe_reply(self, frame: Frame) -> None:
        asked_for_raw = any(_is_raw(channel) for channel in self._requested)
        if frame.error is not None:
            if not asked_for_raw:
                raise SessionEnded(f"subscribe refused: error {frame.error.code}")
            logger.warning("Deribit refused raw trades: error %d", frame.error.code)
        elif isinstance(frame.result, list):
            self._accepted.update(frame.result)

        missing = [channel for channel in self._requested if channel not in self._accepted]
        if any(_is_raw(channel) for channel in missing):
            # Only the missing channels: a symbol on both trade channels would count twice.
            logger.warning("Raw trades unavailable. Falling back to 100 ms batches.")
            await self._subscribe([_batched(channel) for channel in missing])
            return
        if not self._accepted:
            raise SessionEnded("Deribit accepted none of the channels")
        if missing:
            logger.warning("Deribit did not accept these channels: %s", ", ".join(missing))
        self._on_subscribed()

    def _on_subscribed(self) -> None:
        self._subscribed_ns = self._last_recv_ns
        trades = [channel for channel in self._accepted if channel.startswith("trades.")]
        raw_trades = bool(trades) and all(_is_raw(channel) for channel in trades)
        logger.info("Subscribed to %d channels, raw trades: %s", len(self._accepted), raw_trades)
        self._sink.on_connected(raw_trades)


def _is_raw(channel: str) -> bool:
    return channel.endswith(f".{RAW}")


def _batched(channel: str) -> str:
    return f"{channel.removesuffix(RAW)}{BATCHED}" if _is_raw(channel) else channel
