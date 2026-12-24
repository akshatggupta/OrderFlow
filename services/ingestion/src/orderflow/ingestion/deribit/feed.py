"""Keeps one Deribit session running, and waits longer each time it fails."""

import asyncio
import logging
import random
from http import HTTPStatus
from typing import NoReturn
from urllib.parse import urlsplit

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus, InvalidURI

from orderflow.ingestion.config import DeribitSettings
from orderflow.ingestion.deribit.limits import Limits
from orderflow.ingestion.deribit.mapper import EXCHANGE
from orderflow.ingestion.deribit.metrics import RECONNECTS
from orderflow.ingestion.deribit.session import DeribitSession, RateLimited, SessionEnded
from orderflow.ingestion.feed import Sink

logger = logging.getLogger(__name__)

# At DEBUG, websockets logs every frame, including the one that carries the client secret.
_websocket_logger = logging.getLogger(f"{__name__}.websocket")
_websocket_logger.setLevel(logging.INFO)

_TEST_HOST = "test.deribit.com"
_MAX_FRAME_BYTES = 4 * 1024 * 1024


class Backoff:
    """Waits that double after each call, up to a limit."""

    def __init__(self, limits: Limits) -> None:
        self._limits = limits
        self._next_s = limits.first_wait_s

    def reset(self) -> None:
        self._next_s = self._limits.first_wait_s

    def next_wait(self, at_least_s: float = 0) -> float:
        wait_s = max(self._next_s, at_least_s)
        self._next_s = min(self._next_s * 2, self._limits.longest_wait_s)
        return wait_s * random.uniform(1, 1 + self._limits.jitter)


class DeribitFeed:
    """Market data from Deribit over one WebSocket connection."""

    exchange = EXCHANGE
    limits = Limits()  # tests replace this with shorter waits

    def __init__(self, settings: DeribitSettings) -> None:
        self._url = settings.url
        self.test_exchange = urlsplit(settings.url).hostname == _TEST_HOST
        self._symbols = settings.symbols
        self._credentials = settings.credentials

    async def run(self, sink: Sink) -> None:
        if self._credentials is None:
            logger.warning("No Deribit credentials: trades arrive in 100 ms batches")
        backoff = Backoff(self.limits)
        while True:
            try:
                await self._run_session(sink, backoff)
            except SessionEnded as exc:
                rate_limited = isinstance(exc, RateLimited)
                wait_s = backoff.next_wait(self.limits.rate_limited_wait_s if rate_limited else 0)
                logger.warning("Deribit session ended: %s. Next try in %.1f s.", exc, wait_s)
            await asyncio.sleep(wait_s)
            RECONNECTS.inc()

    async def _run_session(self, sink: Sink, backoff: Backoff) -> NoReturn:
        """Open one connection and use it until it ends, which always raises."""
        ws = await self._connect()
        session = DeribitSession(ws, self._symbols, self._credentials, sink, self.limits)
        async with ws:
            try:
                await session.run()
            except ConnectionClosed as exc:
                raise SessionEnded(f"connection closed: {exc}") from exc
            finally:
                sink.on_disconnected()
                if session.was_healthy:
                    backoff.reset()
                if session.credentials_rejected:
                    # Repeating a known-bad login can get our IP address banned.
                    self._credentials = None

    async def _connect(self) -> ClientConnection:
        try:
            return await connect(
                self._url,
                compression=None,
                max_size=_MAX_FRAME_BYTES,
                ping_interval=None,  # Deribit's own heartbeat and the silence check cover this
                close_timeout=self.limits.close_s,
                logger=_websocket_logger,
            )
        except InvalidStatus as exc:
            if exc.response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
                raise RateLimited("too many connections (HTTP 429)") from exc
            raise SessionEnded(f"could not connect: {exc}") from exc
        # InvalidURI: a redirect to an ordinary web page, such as a maintenance notice.
        except (InvalidHandshake, InvalidURI, TimeoutError, OSError) as exc:
            raise SessionEnded(f"could not connect: {exc}") from exc
