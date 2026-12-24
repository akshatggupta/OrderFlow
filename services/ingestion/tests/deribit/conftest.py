"""A local fake Deribit server, a sink that records, and the recorded frames."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from websockets.asyncio.server import Server, ServerConnection, serve

from orderflow.ingestion.config import Credentials, DeribitSettings
from orderflow.ingestion.deribit.feed import DeribitFeed
from orderflow.ingestion.deribit.limits import Limits
from orderflow.v1 import orderflow_pb2 as pb

FIXTURES = Path(__file__).parent.parent / "fixtures" / "deribit"
CREDENTIALS = Credentials("test-client-id", "test-client-secret")

FAST = Limits(
    silence_s=5,
    first_wait_s=0.01,
    longest_wait_s=0.02,
    jitter=0,
    rate_limited_wait_s=0.01,
    close_s=0.2,
)

Reply = dict[str, Any]


def read_frames(name: str) -> list[bytes]:
    return (FIXTURES / f"{name}.jsonl").read_bytes().splitlines()


def error(code: int) -> Reply:
    return {"error": {"code": code, "message": "synthetic"}}


class FakeDeribit:
    """Accepts every login and channel. Tests change `replies`, `frames` or `drops` to differ."""

    def __init__(self) -> None:
        self.replies: dict[str, Callable[[dict[str, Any]], Reply]] = {
            "public/set_heartbeat": lambda params: {"result": "ok"},
            "public/auth": lambda params: {"result": {"access_token": "token", "expires_in": 900}},
            "public/subscribe": lambda params: {"result": params["channels"]},
            "public/test": lambda params: {"result": {"version": "1.2.26"}},
        }
        self.frames = [
            read_frames("quote")[0],
            read_frames("trades")[0],
            read_frames("ticker")[0],
        ]
        self.drops = 0  # how many more sessions to close right after sending the frames
        self.reject_with: int | None = None  # HTTP status for the handshake
        self.handshakes: list[float] = []  # when each one arrived
        self.sessions: list[list[tuple[str, dict[str, Any]]]] = []  # requests, per connection
        self._server: Server

    @property
    def url(self) -> str:
        host, port = next(iter(self._server.sockets)).getsockname()[:2]
        return f"ws://{host}:{port}"

    @property
    def methods(self) -> list[list[str]]:
        return [[method for method, _ in session] for session in self.sessions]

    @property
    def gaps(self) -> list[float]:
        return [b - a for a, b in zip(self.handshakes, self.handshakes[1:], strict=False)]

    def subscriptions(self, session: int = 0) -> list[list[str]]:
        requests = self.sessions[session]
        return [params["channels"] for method, params in requests if method == "public/subscribe"]

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        # The server's own debug log would show the login, so keep it out of the log checks.
        quiet = logging.getLogger("fake-deribit")
        quiet.setLevel(logging.INFO)
        async with serve(
            self._serve, "127.0.0.1", 0, process_request=self._handshake, logger=quiet
        ) as self._server:
            yield

    def _handshake(self, connection: ServerConnection, request: Any) -> Any:
        self.handshakes.append(time.monotonic())
        if self.reject_with is not None:
            return connection.respond(self.reject_with, "")
        return None

    async def _serve(self, ws: ServerConnection) -> None:
        requests: list[tuple[str, dict[str, Any]]] = []
        self.sessions.append(requests)
        async for text in ws:
            assert isinstance(text, str), "Deribit expects text frames"
            request = json.loads(text)
            method, params = request["method"], request["params"]
            requests.append((method, params))
            reply = self.replies[method](params)
            await ws.send(json.dumps({"jsonrpc": "2.0", "id": request["id"], **reply}))
            if method == "public/subscribe" and reply.get("result"):
                for frame in self.frames:
                    await ws.send(frame.decode())
                if self.drops > 0:
                    self.drops -= 1
                    return


class RecordingSink:
    def __init__(self) -> None:
        self.quotes: list[pb.Quote] = []
        self.trades: list[pb.Trade] = []
        self.tickers: list[pb.Ticker] = []
        self.states: list[str] = []

    async def on_quote(self, quote: pb.Quote) -> None:
        self.quotes.append(quote)

    async def on_trade(self, trade: pb.Trade) -> None:
        self.trades.append(trade)

    async def on_ticker(self, ticker: pb.Ticker) -> None:
        self.tickers.append(ticker)

    def on_connected(self, raw_trades: bool) -> None:
        self.states.append("raw" if raw_trades else "batched")

    def on_disconnected(self) -> None:
        self.states.append("disconnected")


class Harness:
    """Runs a feed against the fake server."""

    def __init__(self) -> None:
        self.server = FakeDeribit()
        self.sink = RecordingSink()

    @asynccontextmanager
    async def running(
        self, credentials: Credentials | None = None, limits: Limits = FAST
    ) -> AsyncIterator[asyncio.Task[None]]:
        async with self.server.running():
            feed = DeribitFeed(
                DeribitSettings(self.server.url, ("BTC-PERPETUAL", "ETH-PERPETUAL"), credentials)
            )
            feed.limits = limits
            task = asyncio.create_task(feed.run(self.sink))
            try:
                yield task
            finally:
                task.cancel()
                await asyncio.wait([task])

    async def until(self, condition: Callable[[], object]) -> None:
        async with asyncio.timeout(10):
            while not condition():  # noqa: ASYNC110 - conditions span server and sink
                await asyncio.sleep(0.002)


@pytest.fixture
def harness() -> Harness:
    return Harness()


@pytest.fixture
def frames() -> Callable[[str], list[bytes]]:
    return read_frames


@pytest.fixture
def credentials() -> Credentials:
    return CREDENTIALS


@pytest.fixture
def fast() -> Limits:
    return FAST


@pytest.fixture
def refuse() -> Callable[[int], Reply]:
    return error
