"""The real recorder against a real JetStream and database."""

import asyncio
import os
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import asyncpg
import pytest
from google.protobuf.message import Message
from nats.aio.client import Client
from nats.js import JetStreamContext
from nats.js.api import AckPolicy, ConsumerConfig
from nats.js.errors import NotFoundError

from orderflow.common import subjects
from orderflow.common.config import MetricsSettings
from orderflow.recorder import service
from orderflow.recorder.config import RecorderSettings
from orderflow.recorder.tables import TABLES
from orderflow.v1 import orderflow_pb2 as pb

from .conftest import DatabaseServer, NatsServer

pytestmark = pytest.mark.integration

# Production waits 60 seconds before it sends an unacked message again.
ACK_WAIT_S = 2
EXCHANGE = "test"
SYMBOL = "BTC-PERPETUAL"
QUOTE_SUBJECT = subjects.quote(EXCHANGE, SYMBOL)
NOW_MS = time.time_ns() // 1_000_000


@pytest.fixture(autouse=True)
async def consumers(js: JetStreamContext) -> None:
    """New positions for every test. The recorder uses a consumer that exists as it is."""
    for table in TABLES:
        await _new_consumer(js, table.name)


async def _new_consumer(js: JetStreamContext, name: str) -> None:
    table = next(table for table in TABLES if table.name == name)
    with suppress(NotFoundError):
        await js.delete_consumer(table.stream, table.durable)
    config = ConsumerConfig(
        durable_name=table.durable,
        filter_subject=table.subject,
        ack_policy=AckPolicy.EXPLICIT,
        ack_wait=ACK_WAIT_S,
        max_ack_pending=5000,
    )
    await js.add_consumer(table.stream, config)


@pytest.fixture
def settings(nats_server: NatsServer, database_server: DatabaseServer) -> RecorderSettings:
    return RecorderSettings(
        nats=nats_server.svc,
        database=database_server.settings,
        metrics=MetricsSettings(port=0),  # any free port
    )


@asynccontextmanager
async def recording(settings: RecorderSettings) -> AsyncIterator[None]:
    """The recorder inside this process."""
    task = asyncio.create_task(service.run(settings))
    try:
        yield
        assert not task.done()
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@pytest.fixture
def start_process(settings: RecorderSettings) -> Iterator[Callable[[], subprocess.Popen]]:
    """Starts `orderflow run recorder` as a process of its own, which can be killed."""
    env = {
        **os.environ,
        "NATS_URL": settings.nats.url,
        "NATS_SVC_PASSWORD": settings.nats.password,
        "DATABASE_URL": settings.database.url,
        "METRICS_PORT": "0",
    }
    processes = []

    def start() -> subprocess.Popen:
        command = [Path(sys.executable).with_name("orderflow"), "run", "recorder"]
        processes.append(subprocess.Popen(command, env=env))
        return processes[-1]

    yield start
    for process in processes:
        process.kill()
        process.wait()


def _quote(seq: int, **meta: object) -> pb.Quote:
    source = {"exchange": EXCHANGE, "symbol": SYMBOL, "exchange_ts_ms": NOW_MS + seq, "run_id": 1}
    return pb.Quote(meta=pb.Meta(**{**source, "seq": seq, **meta}), bid_px=100, bid_sz=1)


def _trade(number: int, **fields: object) -> pb.Trade:
    return pb.Trade(
        meta=_quote(number).meta,
        **{"trade_id": f"t{number}", "price": 100, "amount": 10, "side": pb.SIDE_BUY, **fields},
    )


async def _publish(nc: Client, subject: str, *messages: Message) -> None:
    """The same plain publish that ingestion uses."""
    for message in messages:
        await nc.publish(subject, message.SerializeToString())
    await nc.flush()


async def _until(condition: Callable[[], Awaitable[bool]]) -> None:
    async with asyncio.timeout(30):
        while not await condition():  # noqa: ASYNC110 - the condition is on a server
            await asyncio.sleep(0.05)


async def _all_acked(js: JetStreamContext, name: str = "quotes") -> bool:
    table = next(table for table in TABLES if table.name == name)
    info = await js.consumer_info(table.stream, table.durable)
    return info.num_pending == 0 and info.num_ack_pending == 0


async def _saved_numbers(db: asyncpg.Pool) -> list[int]:
    return [row["seq"] for row in await db.fetch("SELECT seq FROM quotes ORDER BY seq")]


async def test_every_kind_of_message_is_saved(
    nc: Client, js: JetStreamContext, db: asyncpg.Pool, settings: RecorderSettings
) -> None:
    source = {"exchange": EXCHANGE, "symbol": SYMBOL}
    now_ns = NOW_MS * 1_000_000
    await _publish(nc, QUOTE_SUBJECT, _quote(1))
    await _publish(nc, subjects.trade(EXCHANGE, SYMBOL), _trade(1, side=pb.SIDE_SELL))
    await _publish(
        nc, subjects.ticker(EXCHANGE, SYMBOL), pb.Ticker(meta=_quote(1).meta, mark_price=100.5)
    )
    await _publish(
        nc,
        subjects.candle_closed("1m", EXCHANGE, SYMBOL),
        pb.Candle(**source, interval="1m", open_time_us=NOW_MS * 1000, close=5, closed=True),
    )
    await _publish(
        nc,
        subjects.alert(7),
        pb.AlertTriggered(
            **source, alert_id="a1", rule_id=7, kind="price_above", triggered_ns=now_ns
        ),
    )
    await _publish(
        nc,
        subjects.signal("imbalance", EXCHANGE, SYMBOL),
        pb.Signal(
            **source, signal_id="s1", strategy="imbalance", side=pb.SIDE_BUY, created_ns=now_ns
        ),
    )

    async def everything_acked() -> bool:
        return all([await _all_acked(js, table.name) for table in TABLES])

    async with recording(settings):
        await _until(everything_acked)

    quote = await db.fetchrow("SELECT * FROM quotes")
    assert (quote["bid_px"], quote["ask_px"], quote["ask_sz"]) == (100, None, None)
    assert quote["time"].timestamp() == pytest.approx((NOW_MS + 1) / 1000)
    trade = await db.fetchrow("SELECT trade_id, side FROM trades")
    assert tuple(trade) == ("t1", pb.SIDE_SELL)
    assert await db.fetchval("SELECT mark_price FROM tickers") == 100.5
    assert tuple(await db.fetchrow("SELECT timeframe, close FROM candles")) == ("1m", 5)
    alert = await db.fetchrow("SELECT alert_id, rule_id, kind FROM alert_events")
    assert tuple(alert) == ("a1", 7, "price_above")
    assert tuple(await db.fetchrow("SELECT signal_id, side FROM signals")) == ("s1", 1)


async def test_killing_the_process_loses_and_repeats_nothing(
    nc: Client,
    js: JetStreamContext,
    db: asyncpg.Pool,
    start_process: Callable[[], subprocess.Popen],
) -> None:
    sent = 0
    stop = asyncio.Event()

    async def feed() -> None:
        nonlocal sent
        while not stop.is_set():
            batch = [_quote(sent + number) for number in range(1, 21)]
            await _publish(nc, QUOTE_SUBJECT, *batch)
            sent += len(batch)
            await asyncio.sleep(0.01)

    async def saved_more_than(count: int) -> bool:
        return await db.fetchval("SELECT count(*) FROM quotes") > count

    async def holds_unsaved_messages() -> bool:
        return (await js.consumer_info("MARKETDATA", "recorder-quotes")).num_ack_pending > 0

    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(feed())
        for _ in range(3):  # at any moment
            process = start_process()
            before = await db.fetchval("SELECT count(*) FROM quotes")
            await _until(lambda before=before: saved_more_than(before))
            process.kill()
            process.wait()

        # And for certain while it holds a batch: the lock keeps it from saving.
        process = start_process()
        before = await db.fetchval("SELECT count(*) FROM quotes")
        await _until(lambda: saved_more_than(before))
        async with db.acquire() as connection, connection.transaction():
            await connection.execute("LOCK TABLE quotes IN ACCESS EXCLUSIVE MODE")
            await _until(holds_unsaved_messages)
            process.kill()
            process.wait()
            assert await holds_unsaved_messages()

        start_process()
        await asyncio.sleep(1)
        stop.set()
    await _until(lambda: _all_acked(js))

    stored = (await js.stream_info("MARKETDATA")).state.messages
    assert stored == sent
    # The primary key includes the time, so a list also shows a number saved twice.
    assert await _saved_numbers(db) == list(range(1, stored + 1))


async def test_a_batch_that_was_saved_but_not_acked_is_not_saved_twice(
    nc: Client, js: JetStreamContext, db: asyncpg.Pool, settings: RecorderSettings
) -> None:
    await _publish(nc, QUOTE_SUBJECT, *(_quote(seq) for seq in range(1, 2501)))
    async with recording(settings):
        await _until(lambda: _all_acked(js))
    assert len(await _saved_numbers(db)) == 2500

    await _new_consumer(js, "quotes")  # forgets every ack
    async with recording(settings):
        await _until(lambda: _all_acked(js))

    assert await _saved_numbers(db) == list(range(1, 2501))


async def test_nothing_is_missing_after_a_database_outage(
    nc: Client,
    js: JetStreamContext,
    db: asyncpg.Pool,
    database_server: DatabaseServer,
    settings: RecorderSettings,
) -> None:
    async def has_saved() -> bool:
        return bool(await db.fetchval("SELECT count(*) FROM quotes"))

    async with recording(settings):
        await _publish(nc, QUOTE_SUBJECT, *(_quote(seq) for seq in range(1, 101)))
        await _until(has_saved)

        await asyncio.to_thread(database_server.stop)
        for start in range(101, 2101, 100):  # for longer than the ack wait
            await _publish(nc, QUOTE_SUBJECT, *(_quote(seq) for seq in range(start, start + 100)))
            await asyncio.sleep(0.2)
        assert not await _all_acked(js)
        await asyncio.to_thread(database_server.start)

        await _until(lambda: _all_acked(js))

    assert await _saved_numbers(db) == list(range(1, 2101))


async def test_recording_continues_after_a_nats_restart(
    nc: Client,
    js: JetStreamContext,
    db: asyncpg.Pool,
    nats_server: NatsServer,
    settings: RecorderSettings,
) -> None:
    async def saved_everything() -> bool:
        return await _saved_numbers(db) == list(range(1, 201))

    async with recording(settings):
        await _publish(nc, QUOTE_SUBJECT, *(_quote(seq) for seq in range(1, 101)))
        await asyncio.to_thread(nats_server.restart)
        while not nc.is_connected:  # noqa: ASYNC110 - nats-py has no event for this
            await asyncio.sleep(0.1)
        await _publish(nc, QUOTE_SUBJECT, *(_quote(seq) for seq in range(101, 201)))
        await _until(saved_everything)


async def test_bad_messages_do_not_stop_the_good_ones(
    nc: Client, js: JetStreamContext, db: asyncpg.Pool, settings: RecorderSettings
) -> None:
    await _publish(nc, QUOTE_SUBJECT, _quote(1))
    await nc.publish(QUOTE_SUBJECT, b"\xff not protobuf")
    await nc.publish(QUOTE_SUBJECT, b"")
    await _publish(
        nc,
        QUOTE_SUBJECT,
        _quote(2**63, exchange_ts_ms=NOW_MS),  # does not fit in bigint
        _quote(2),
        _quote(3, symbol="zero \x00 byte"),
        _quote(4, symbol=os.urandom(5000).hex()),  # too long for the primary key
        _quote(5, exchange_ts_ms=2**62),
        _quote(6),
    )
    await _publish(
        nc, subjects.trade(EXCHANGE, SYMBOL), _trade(1), _trade(2, trade_seq=2**64 - 1), _trade(3)
    )

    async def quotes_and_trades_acked() -> bool:
        return await _all_acked(js, "quotes") and await _all_acked(js, "trades")

    async with recording(settings):
        await _until(quotes_and_trades_acked)

    assert await _saved_numbers(db) == [1, 2, 6]
    trades = await db.fetch("SELECT trade_id FROM trades ORDER BY trade_id")
    assert [row["trade_id"] for row in trades] == ["t1", "t3"]
