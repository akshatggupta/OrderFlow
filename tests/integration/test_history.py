"""The real history service, called with the browser's read-only NATS user."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from google.protobuf.message import Message
from nats.aio.client import Client
from nats.errors import NoRespondersError
from nats.js import JetStreamContext

from orderflow.common import subjects
from orderflow.common.config import MetricsSettings
from orderflow.history import service
from orderflow.history.config import HistorySettings
from orderflow.v1 import orderflow_pb2 as pb

from .conftest import DatabaseServer, NatsServer

pytestmark = pytest.mark.integration

SYMBOL = "BTC-PERPETUAL"
START = datetime(2026, 1, 1, tzinfo=UTC)
START_US = 1_767_225_600_000_000
MINUTE_US = 60_000_000


@pytest.fixture(autouse=True)
async def history(
    nats_server: NatsServer, database_server: DatabaseServer, db: asyncpg.Pool, web: Client
) -> AsyncIterator[None]:
    settings = HistorySettings(
        nats=nats_server.svc,
        database=database_server.settings,
        metrics=MetricsSettings(port=0),  # any free port
    )
    task = asyncio.create_task(service.run(settings))
    for subject in (subjects.HISTORY_CANDLES, subjects.HISTORY_ACTIVITY):
        await _wait_for_answers(web, subject)
    yield
    assert not task.done()
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def _wait_for_answers(web: Client, subject: str) -> None:
    async with asyncio.timeout(10):
        while True:
            try:
                await web.request(subject, b"")
                return
            except NoRespondersError:
                await asyncio.sleep(0.05)


async def _save_candles(db: asyncpg.Pool, count: int, symbol: str = SYMBOL) -> None:
    """One a minute. The close is the candle's number."""
    await db.executemany(
        "INSERT INTO candles VALUES ($1, 'deribit', $2, '1m', 1, 2, 0.5, $3, 10, 3)",
        [(START + timedelta(minutes=number), symbol, number) for number in range(count)],
    )


async def _candles(web: Client, **changes: object) -> pb.HistoryReply:
    fields = {"exchange": "deribit", "symbol": SYMBOL, "interval": "1m", **changes}
    return await _ask(web, pb.HistoryRequest(**fields))


async def _ask(web: Client, request: Message, timeout_s: float = 5) -> Message:
    if isinstance(request, pb.HistoryRequest):
        subject, reply = subjects.HISTORY_CANDLES, pb.HistoryReply
    else:
        subject, reply = subjects.HISTORY_ACTIVITY, pb.ActivityReply
    msg = await web.request(subject, request.SerializeToString(), timeout=timeout_s)
    return reply.FromString(msg.data)


def _numbers(reply: pb.HistoryReply) -> list[float]:
    return [candle.close for candle in reply.candles]


async def test_the_newest_candles_arrive_oldest_first(web: Client, db: asyncpg.Pool) -> None:
    await _save_candles(db, 5)
    await _save_candles(db, 9, symbol="ETH-PERPETUAL")

    reply = await _candles(web, limit=3)

    assert _numbers(reply) == [2, 3, 4]
    assert reply.candles[0] == pb.Candle(
        exchange="deribit",
        symbol=SYMBOL,
        interval="1m",
        open_time_us=START_US + 2 * MINUTE_US,
        open=1,
        high=2,
        low=0.5,
        close=2,
        volume=10,
        trades=3,
        closed=True,
    )


async def test_paging_back_reaches_every_candle_once(web: Client, db: asyncpg.Pool) -> None:
    await _save_candles(db, 7)

    pages = []
    before_us = 0
    while page := (await _candles(web, limit=3, before_us=before_us)).candles:
        pages.append([candle.close for candle in page])
        before_us = page[0].open_time_us

    assert pages == [[4, 5, 6], [1, 2, 3], [0]]


async def test_a_thousand_candles_fit_in_one_reply(web: Client, db: asyncpg.Pool) -> None:
    await _save_candles(db, 1200)

    assert _numbers(await _candles(web, limit=1000)) == list(range(200, 1200))
    assert len((await _candles(web)).candles) == 500


async def test_nothing_stored_is_an_empty_reply_and_not_an_error(web: Client) -> None:
    assert await _candles(web) == pb.HistoryReply()
    assert await _ask(web, pb.ActivityRequest()) == pb.ActivityReply()


async def test_bad_requests_are_answered(web: Client) -> None:
    assert "interval" in (await _candles(web, interval="2m")).error
    assert "limit" in (await _candles(web, limit=1001)).error
    assert "symbol" in (await _candles(web, symbol="' OR 1=1 --")).error
    assert "limit" in (await _ask(web, pb.ActivityRequest(limit=201))).error

    msg = await web.request(subjects.HISTORY_CANDLES, b"\xff not protobuf", timeout=5)
    assert pb.HistoryReply.FromString(msg.data).error == "the request is not readable"


async def test_recent_activity_arrives_newest_first(web: Client, db: asyncpg.Pool) -> None:
    rows = [(str(number), START + timedelta(seconds=number)) for number in range(60)]
    await db.executemany(
        "INSERT INTO alert_events VALUES ($1, $2, 7, 'price_above', 'deribit', 'X', 2, 1)", rows
    )
    await db.executemany(
        "INSERT INTO signals VALUES ($1, $2, 'imbalance', 'deribit', 'X', 1, 10, 100, 1, 2)", rows
    )
    await db.executemany(
        "INSERT INTO paper_fills "
        "VALUES ($1, $2, 'imbalance', 'deribit', 'X', 2, 10, 100.5, 0.01, -0.5, 'BTC')",
        rows,
    )
    await db.executemany(
        "INSERT INTO paper_positions VALUES ('imbalance', 'deribit', $1, -10, 100, 0.5, 'BTC', $2)",
        rows,
    )

    reply = await _ask(web, pb.ActivityRequest(limit=2))
    default = await _ask(web, pb.ActivityRequest())

    assert [alert.alert_id for alert in reply.alerts] == ["59", "58"]
    assert [signal.signal_id for signal in reply.signals] == ["59", "58"]
    assert [fill.signal_id for fill in reply.fills] == ["59", "58"]
    assert [position.symbol for position in reply.positions] == ["59", "58"]
    assert reply.alerts[0].triggered_ns == (START_US + 59_000_000) * 1000
    assert (reply.signals[0].side, reply.fills[0].side) == (pb.SIDE_BUY, pb.SIDE_SELL)
    assert (reply.fills[0].realized_pnl, reply.positions[0].amount) == (-0.5, -10)
    assert len(default.alerts) == len(default.positions) == 50


async def test_a_slow_query_is_stopped_and_answered(web: Client, db: asyncpg.Pool) -> None:
    await _save_candles(db, 1)
    async with db.acquire() as connection, connection.transaction():
        await connection.execute("LOCK TABLE candles IN ACCESS EXCLUSIVE MODE")
        started = asyncio.get_running_loop().time()
        reply = await _candles(web)
        assert asyncio.get_running_loop().time() - started < 2  # the dashboard's patience
        assert reply.error == "history is unavailable, try again"

    assert _numbers(await _candles(web)) == [0]


async def test_an_answer_too_large_for_nats_is_refused(web: Client, db: asyncpg.Pool) -> None:
    rows = [(str(number), START, "X" * 6000) for number in range(200)]
    await db.executemany(
        "INSERT INTO alert_events VALUES ($1, $2, 7, 'price_above', 'deribit', $3, 2, 1)", rows
    )

    assert (await _ask(web, pb.ActivityRequest(limit=200))).error
    assert len((await _ask(web, pb.ActivityRequest(limit=2))).alerts) == 2


async def test_requests_are_answered_while_the_database_is_down(
    web: Client, db: asyncpg.Pool, database_server: DatabaseServer
) -> None:
    await _save_candles(db, 1)
    await asyncio.to_thread(database_server.stop)
    try:
        assert (await _candles(web)).error == "history is unavailable, try again"
    finally:
        await asyncio.to_thread(database_server.start)

    assert _numbers(await _candles(web)) == [0]


async def test_the_browser_cannot_make_the_service_publish_elsewhere(
    web: Client, js: JetStreamContext
) -> None:
    """The service may publish prices and delete streams. The browser may not."""
    forged = pb.HistoryRequest().SerializeToString()
    before = (await js.stream_info("MARKETDATA")).state.last_seq
    for reply in (subjects.quote("deribit", SYMBOL), "$JS.API.STREAM.PURGE.MARKETDATA", ""):
        await web.publish(subjects.HISTORY_CANDLES, forged, reply=reply)
    await _candles(web)  # answered after the three above

    assert (await js.stream_info("MARKETDATA")).state.last_seq == before
