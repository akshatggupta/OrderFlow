"""Contract details against recorded replies and a local fake exchange."""

import asyncio
import contextlib
from decimal import Decimal as D
from pathlib import Path

import asyncpg
import httpx
import pytest

from orderflow.paper import instruments as module
from orderflow.paper.instruments import Instruments, NoDetails, parse_instrument, retry_delay_s
from orderflow.paper.position import Contract

FIXTURES = Path(__file__).parent / "fixtures" / "deribit"
INVERSE = (FIXTURES / "get_instrument_inverse.json").read_text()
LINEAR = (FIXTURES / "get_instrument_linear.json").read_text()

BTC = ("deribit", "BTC-PERPETUAL")
SOL = ("deribit", "SOL_USDC-PERPETUAL")


def test_recorded_replies_are_read_exactly():
    assert parse_instrument(INVERSE) == Contract(True, "BTC", D("0.00035"))
    assert parse_instrument(LINEAR) == Contract(False, "USDC", D("0.00035"))


@pytest.mark.parametrize(
    "body",
    [
        "",
        "<html>502 Bad Gateway</html>",
        "[]",
        "null",
        "{}",
        '{"result": null}',
        '{"error": "no"}',
        '{"error": {"code": -32602, "message": "Invalid params"}}',
        INVERSE.replace('"reversed"', '"quanto"'),
        INVERSE.replace('"kind":"future"', '"kind":"option"'),
        INVERSE.replace("3.5e-4", "null"),
        INVERSE.replace("3.5e-4", "NaN"),
        INVERSE.replace("taker_commission", "gone"),
    ],
)
def test_anything_else_is_refused(body):
    with pytest.raises(NoDetails) as refused:
        parse_instrument(body)
    assert not refused.value.rate_limited


def test_a_rate_limit_inside_a_reply_is_noticed():
    with pytest.raises(NoDetails) as refused:
        parse_instrument('{"error": {"code": 10028, "message": "too_many_requests"}}')
    assert refused.value.rate_limited


def test_waits_grow_and_start_at_a_minute_after_a_rate_limit():
    assert [retry_delay_s(n, False) for n in range(4)] == [5, 10, 20, 40]
    assert retry_delay_s(0, True) == 60
    assert retry_delay_s(1, True) == 120
    assert retry_delay_s(10_000, True) == retry_delay_s(10_000, False) == 900


class FakePool:
    def __init__(self):
        self.rows = {}
        self.failures = 0

    async def fetch(self, query):
        return list(self.rows.values())

    async def execute(self, query, exchange, symbol, inverse, currency, taker_fee):
        if self.failures:
            self.failures -= 1
            raise asyncpg.CannotConnectNowError("starting up")
        self.rows[exchange, symbol] = {
            "exchange": exchange,
            "symbol": symbol,
            "inverse": inverse,
            "settlement_currency": currency,
            "taker_fee": taker_fee,
        }


class FakeExchange:
    """Answers from `script` first: a status code, a body, or an error to raise."""

    def __init__(self, *script):
        self.script = list(script)
        self.asked = []

    def __call__(self, request):
        assert request.url.path == "/api/v2/public/get_instrument"
        symbol = request.url.params["instrument_name"]
        self.asked.append(symbol)
        step = self.script.pop(0) if self.script else 200
        if isinstance(step, Exception):
            raise step
        if isinstance(step, str):
            return httpx.Response(400, text=step)
        return httpx.Response(step, text=INVERSE if symbol == BTC[1] else LINEAR)


@pytest.fixture
def waits(monkeypatch):
    """Records the waits instead of waiting."""
    recorded = []
    sleep = asyncio.sleep

    async def record(delay):
        if delay:
            recorded.append(delay)
        await sleep(0)

    monkeypatch.setattr(asyncio, "sleep", record)
    return recorded


async def fetch(monkeypatch, pool, exchange, *wanted):
    """Run a fresh service part until every wanted instrument is known."""
    transport = httpx.MockTransport(exchange)
    client = httpx.AsyncClient
    monkeypatch.setattr(
        module.httpx, "AsyncClient", lambda **options: client(transport=transport, **options)
    )
    instruments = Instruments(pool, "http://exchange/api/v2")
    await instruments.load()
    for instrument in wanted:
        instruments.want(instrument)
        instruments.want(instrument)  # every quote asks again
    task = asyncio.create_task(instruments.fetch_missing())
    async with asyncio.timeout(5):
        while not all(instruments.get(instrument) for instrument in wanted):  # noqa: ASYNC110
            await asyncio.sleep(0)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    monkeypatch.setattr(module.httpx, "AsyncClient", client)
    return instruments


async def test_each_symbol_is_asked_for_once_ever(monkeypatch):
    pool, exchange = FakePool(), FakeExchange()
    first = await fetch(monkeypatch, pool, exchange, BTC, SOL)
    restarted = await fetch(monkeypatch, pool, exchange, BTC, SOL)

    assert exchange.asked == [BTC[1], SOL[1]]
    assert first.get(BTC) == restarted.get(BTC) == Contract(True, "BTC", D("0.00035"))
    assert first.get(SOL) == restarted.get(SOL) == Contract(False, "USDC", D("0.00035"))


def test_other_exchanges_are_not_asked_about():
    instruments = Instruments(FakePool(), "http://exchange/api/v2")
    instruments.want(("fake", "BTC-PERPETUAL"))

    assert instruments._missing.empty()


async def test_failures_are_retried_slowly_and_others_get_their_turn(monkeypatch, waits):
    exchange = FakeExchange(httpx.ConnectError("refused"), "<html>bad gateway</html>", 429)
    await fetch(monkeypatch, FakePool(), exchange, BTC, SOL)

    assert exchange.asked == [BTC[1], SOL[1], BTC[1], SOL[1], BTC[1]]
    assert waits == [5, 10, 240]  # the third failure is a rate limit: 60 s, doubled twice


async def test_saving_waits_for_the_database_without_asking_again(monkeypatch, waits):
    pool, exchange = FakePool(), FakeExchange()
    pool.failures = 2
    await fetch(monkeypatch, pool, exchange, BTC)

    assert exchange.asked == [BTC[1]]
    assert BTC in pool.rows
