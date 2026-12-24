"""The real notifier with a real NATS and a fake Telegram."""

import asyncio
import contextlib
import json
import threading
import time
from collections.abc import AsyncIterator, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from nats.js import JetStreamContext

from orderflow.common import subjects
from orderflow.common.config import MetricsSettings
from orderflow.notifier import service
from orderflow.notifier.config import NotifierSettings, TelegramSettings
from orderflow.v1 import orderflow_pb2 as pb

from .conftest import NatsServer

pytestmark = pytest.mark.integration


class FakeTelegram(ThreadingHTTPServer):
    """Accepts every message, except that `failures` holds the answers to give first."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.texts: list[str] = []
        self.failures: list[tuple[int, dict]] = []


class _Handler(BaseHTTPRequestHandler):
    server: FakeTelegram

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        status, answer = 200, {"ok": True}
        if self.server.failures:
            status, answer = self.server.failures.pop(0)
        else:
            self.server.texts.append(body["text"])
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())

    def log_message(self, *args: object) -> None:
        """Keep the test output clean."""


@pytest.fixture
def telegram() -> Iterator[FakeTelegram]:
    with FakeTelegram() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


@pytest.fixture
def settings(nats_server: NatsServer, telegram: FakeTelegram) -> NotifierSettings:
    return NotifierSettings(
        nats=nats_server.svc,
        telegram=TelegramSettings("1:token", "42", f"http://127.0.0.1:{telegram.server_port}"),
        metrics=MetricsSettings(port=0),
    )


@contextlib.asynccontextmanager
async def _running(settings: NotifierSettings) -> AsyncIterator[None]:
    task = asyncio.create_task(service.run(settings))
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def _fire(js: JetStreamContext, symbol: str, *, age_s: int = 0) -> None:
    alert = pb.AlertTriggered(
        alert_id=f"{symbol}-{time.time_ns()}",
        rule_id=1,
        symbol=symbol,
        kind="price_above",
        value=50_012.5,
        threshold=50_000,
        triggered_ns=time.time_ns() - age_s * 1_000_000_000,
    )
    await js.publish(subjects.alert(1), alert.SerializeToString())


async def _settled(js: JetStreamContext) -> None:
    """Wait until every alert is delivered and acked."""
    async with asyncio.timeout(20):
        while True:
            info = await js.consumer_info("ALERTS", "notifier")
            if not info.num_pending and not info.num_ack_pending:
                return
            await asyncio.sleep(0.1)


def _text(symbol: str) -> str:
    return f"{symbol} is above 50,000 (now 50,012.5)"


async def test_each_alert_is_sent_once_across_a_restart(
    js: JetStreamContext, settings: NotifierSettings, telegram: FakeTelegram
) -> None:
    async with _running(settings):
        await _fire(js, "FIRST")
        await _until_sent(telegram, 1)
        await _settled(js)

    await _fire(js, "MISSED", age_s=600)
    async with _running(settings):
        await _settled(js)

    assert telegram.texts == [
        _text("FIRST"),
        f"{_text('MISSED')}. This happened 10 minutes ago.",
    ]


async def test_a_failing_alert_is_sent_later_without_delaying_the_next(
    js: JetStreamContext,
    settings: NotifierSettings,
    telegram: FakeTelegram,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(service, "RETRY_WAITS_S", (2, 2, 2, 2))
    telegram.failures = [(500, {"ok": False})]
    await _fire(js, "STUCK")
    await _fire(js, "NEXT")

    async with _running(settings):
        await _until_sent(telegram, 2)
        await _settled(js)

    assert telegram.texts == [_text("NEXT"), _text("STUCK")]


async def test_a_rate_limit_is_waited_out(
    js: JetStreamContext, settings: NotifierSettings, telegram: FakeTelegram
) -> None:
    telegram.failures = [(429, {"ok": False, "parameters": {"retry_after": 1}})]
    await _fire(js, "FIRST")
    await _fire(js, "SECOND")

    started = time.monotonic()
    async with _running(settings):
        await _until_sent(telegram, 2)
        await _settled(js)

    assert time.monotonic() - started >= 1
    assert sorted(telegram.texts) == [_text("FIRST"), _text("SECOND")]


async def _until_sent(telegram: FakeTelegram, count: int) -> None:
    async with asyncio.timeout(20):
        while len(telegram.texts) < count:  # noqa: ASYNC110 - filled by another thread
            await asyncio.sleep(0.05)
