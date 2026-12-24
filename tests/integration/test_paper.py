"""The real paper trading service with a real NATS and database, and a fake Deribit."""

import asyncio
import contextlib
import os
import random
import signal as signals
import sys
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import asyncpg
import pytest
from nats.aio.client import Client
from nats.js import JetStreamContext
from nats.js.errors import NotFoundError
from prometheus_client import REGISTRY

from orderflow.common import consumer, subjects
from orderflow.common.config import MetricsSettings
from orderflow.paper import service
from orderflow.paper.config import PaperSettings
from orderflow.paper.risk import Limits
from orderflow.v1 import orderflow_pb2 as pb

from .conftest import REPO, DatabaseServer, NatsServer

pytestmark = pytest.mark.integration

FIXTURES = REPO / "services" / "paper" / "tests" / "fixtures" / "deribit"
STRATEGY = "imbalance"
BTC = "BTC-PERPETUAL"
SOL = "SOL_USDC-PERPETUAL"
QUOTES = {BTC: (50_000.0, 50_010.0), SOL: (100.0, 100.5)}
SHOWN = {BTC: 1_000.0, SOL: 20.0}
FEE = Decimal("0.00035")
ACK_WAIT_S = 2

# Runs the real service in a process of its own, which dies for real, with no chance to clean up,
# when it reaches the named step.
DIE_AT = """
import os, signal, sys
import nats.aio.msg, nats.js
from orderflow.common import consumer
from orderflow.common.runtime import run_service
from orderflow.paper.service import main

async def die(*args, **kwargs):
    os.kill(os.getpid(), signal.SIGKILL)

owner = {"publish": nats.js.JetStreamContext, "ack": nats.aio.msg.Msg}[sys.argv[1]]
setattr(owner, sys.argv[1], die)
consumer.ACK_WAIT_S = int(sys.argv[2])
run_service(main)
"""

Start = Callable[..., Awaitable[asyncio.Task[None]]]


class FakeDeribit(ThreadingHTTPServer):
    """Answers get_instrument with the recorded replies and remembers what was asked."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        super().__init__(("127.0.0.1", 0), _Handler)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}/api/v2"


class _Handler(BaseHTTPRequestHandler):
    server: FakeDeribit

    def do_GET(self) -> None:
        symbol = parse_qs(urlsplit(self.path).query)["instrument_name"][0]
        self.server.asked.append(symbol)
        name = "inverse" if symbol == BTC else "linear"
        body = Path(FIXTURES / f"get_instrument_{name}.json").read_bytes()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def deribit() -> Iterator[FakeDeribit]:
    with FakeDeribit() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()


@pytest.fixture
async def start(
    nats_server: NatsServer,
    database_server: DatabaseServer,
    db: asyncpg.Pool,
    js: JetStreamContext,
    deribit: FakeDeribit,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[Start]:
    """Starts the service, with a consumer that has never read anything."""
    monkeypatch.setattr(consumer, "ACK_WAIT_S", ACK_WAIT_S)
    with contextlib.suppress(NotFoundError):
        await js.delete_consumer("SIGNALS", service.DURABLE)
    running = []

    async def run(max_position: int = 100_000, daily_loss: int = 100_000) -> asyncio.Task[None]:
        settings = PaperSettings(
            nats=nats_server.svc,
            database=database_server.settings,
            metrics=MetricsSettings(port=0),
            api_url=deribit.url,
            fill_delay_ms=100,
            limits=Limits(Decimal(max_position), Decimal(daily_loss)),
        )
        running.append(asyncio.create_task(service.run(settings)))
        return running[-1]

    yield run
    for task in running:
        await _stop(task)


@pytest.fixture
async def prices(nc: Client) -> AsyncIterator[dict[str, tuple[float, float]]]:
    """A live market. Change or remove a symbol's (bid, ask) to change the market."""
    market = dict(QUOTES)

    async def publish() -> None:
        while True:
            for symbol, (bid, ask) in market.items():
                await _quote(nc, symbol, bid, ask, time.time_ns())
            await asyncio.sleep(0.02)

    task = asyncio.create_task(publish())
    yield market
    await _stop(task)


async def _stop(task: asyncio.Task[None]) -> None:
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def _quote(nc: Client, symbol: str, bid: float, ask: float, recv_ns: int) -> None:
    quote = pb.Quote(
        meta=pb.Meta(exchange="deribit", symbol=symbol, recv_ts_ns=recv_ns),
        bid_px=bid,
        bid_sz=SHOWN[symbol],
        ask_px=ask,
        ask_sz=SHOWN[symbol],
    )
    await nc.publish(subjects.quote("deribit", symbol), quote.SerializeToString())


def _signal(
    signal_id: str,
    symbol: str = BTC,
    side: pb.Side = pb.SIDE_BUY,
    amount: float = 100,
    valid_s: float = 1,
) -> pb.Signal:
    now_ns = time.time_ns()
    return pb.Signal(
        signal_id=signal_id,
        strategy=STRATEGY,
        exchange="deribit",
        symbol=symbol,
        side=side,
        amount=amount,
        created_ns=now_ns,
        expires_ns=now_ns + int(valid_s * 1e9),
    )


async def _send(js: JetStreamContext, *batch: pb.Signal) -> None:
    for signal in batch:
        subject = subjects.signal(signal.strategy, signal.exchange, signal.symbol)
        await js.publish(subject, signal.SerializeToString())


async def _until[T](check: Callable[[], Awaitable[T]]) -> T:
    async with asyncio.timeout(20):
        while not (result := await check()):  # noqa: ASYNC110 - it asks a server
            await asyncio.sleep(0.05)
    return result


async def _ready(db: asyncpg.Pool, *symbols: str) -> None:
    """The contract details are the last thing the service needs before it can trade."""
    wanted = symbols or (BTC, SOL)

    async def known() -> bool:
        return await db.fetchval("SELECT count(*) FROM instruments") == len(wanted)

    await _until(known)
    await asyncio.sleep(0.2)


async def _fills(db: asyncpg.Pool, count: int) -> list[asyncpg.Record]:
    async def enough() -> list[asyncpg.Record] | None:
        rows = await db.fetch("SELECT * FROM paper_fills ORDER BY time, signal_id")
        return rows if len(rows) >= count else None

    rows = await _until(enough)
    assert len(rows) == count
    return rows


async def _all_acked(js: JetStreamContext) -> None:
    async def done() -> bool:
        info = await js.consumer_info("SIGNALS", service.DURABLE)
        return info.num_pending == 0 and info.num_ack_pending == 0

    await _until(done)


async def _assert_positions_equal_the_sum_of_the_fills(db: asyncpg.Pool) -> None:
    summed = await db.fetch(
        "SELECT strategy, exchange, symbol, currency, "
        "sum(CASE side WHEN 1 THEN amount ELSE -amount END) AS amount, "
        "sum(realized_pnl - fee) AS realized_pnl "
        "FROM paper_fills GROUP BY 1, 2, 3, 4 ORDER BY symbol"
    )
    positions = await db.fetch(
        "SELECT strategy, exchange, symbol, currency, amount, realized_pnl "
        "FROM paper_positions ORDER BY symbol"
    )
    assert summed
    assert [tuple(row) for row in positions] == [tuple(row) for row in summed]


async def _published_fills(js: JetStreamContext) -> list[str]:
    """The signal ids in the PAPER stream, oldest first."""
    subject = subjects.paper_fill(STRATEGY, "deribit", BTC)
    subscription = await js.subscribe(subject, stream="PAPER", ordered_consumer=True)
    ids = []
    with contextlib.suppress(TimeoutError):
        while True:
            msg = await subscription.next_msg(timeout=1)
            ids.append(pb.PaperFill.FromString(msg.data).signal_id)
    await subscription.unsubscribe()
    return ids


def _outcomes(outcome: str) -> float:
    return REGISTRY.get_sample_value("orderflow_paper_signals_total", {"outcome": outcome}) or 0


async def _counted(outcome: str, before: float, more: int = 1) -> None:
    async def reached() -> bool:
        return _outcomes(outcome) >= before + more

    await _until(reached)


async def test_a_signal_is_filled_at_the_first_ask_after_the_delay(
    nc: Client, js: JetStreamContext, db: asyncpg.Pool, start: Start, prices: dict
) -> None:
    fills = await nc.subscribe(subjects.paper_fill(STRATEGY, "deribit", BTC))
    positions = await nc.subscribe(subjects.paper_position(STRATEGY, "deribit", BTC))
    await start()
    await _ready(db)
    signal = _signal("first", amount=5_000)
    await _send(js, signal)

    fill = pb.PaperFill.FromString((await fills.next_msg(timeout=10)).data)
    assert (fill.signal_id, fill.side, fill.price) == ("first", pb.SIDE_BUY, 50_010)
    assert fill.amount == SHOWN[BTC]  # no more than was on offer
    assert fill.currency == "BTC"
    assert fill.fee == pytest.approx(1_000 / 50_010 * 0.00035, abs=1e-12)
    assert 100e6 <= fill.filled_ns - signal.created_ns < 400e6

    position = pb.PaperPosition.FromString((await positions.next_msg(timeout=5)).data)
    assert (position.amount, position.avg_price) == (1_000, 50_010)
    assert position.mark_price == 50_005  # the middle, because no ticker was sent
    assert position.unrealized_pnl == pytest.approx(1_000 * (1 / 50_010 - 1 / 50_005), abs=1e-12)
    assert position.realized_pnl == pytest.approx(-fill.fee)

    prices[BTC] = (60_000.0, 60_010.0)
    moved_ns = time.time_ns()
    arrived = []
    while position.mark_price != 60_005:
        position = pb.PaperPosition.FromString((await positions.next_msg(timeout=5)).data)
        arrived.append(position.updated_ns)
    assert position.unrealized_pnl > 0
    assert arrived[-1] - moved_ns < 2.5e9
    await _assert_positions_equal_the_sum_of_the_fills(db)


async def test_the_same_signal_twice_is_filled_once(
    js: JetStreamContext, db: asyncpg.Pool, start: Start, prices: dict
) -> None:
    first = await start()
    await _ready(db)
    duplicates = _outcomes("duplicate")
    signal = _signal("twice", valid_s=60)
    await _send(js, signal, signal)
    await _counted("duplicate", duplicates)
    await _stop(first)

    await start()
    await _send(js, signal)
    await _counted("duplicate", duplicates, more=2)
    await _all_acked(js)

    await _fills(db, 1)
    await _assert_positions_equal_the_sum_of_the_fills(db)
    assert await _published_fills(js) == ["twice"]


@pytest.mark.parametrize("step", ["publish", "ack"])
async def test_a_kill_after_saving_still_gives_one_fill(
    js: JetStreamContext,
    db: asyncpg.Pool,
    start: Start,
    prices: dict,
    deribit: FakeDeribit,
    nats_server: NatsServer,
    database_server: DatabaseServer,
    step: str,
) -> None:
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        DIE_AT,
        step,
        str(ACK_WAIT_S),
        env=os.environ
        | {
            "NATS_URL": nats_server.svc.url,
            "NATS_SVC_PASSWORD": nats_server.svc.password,
            "DATABASE_URL": database_server.settings.url,
            "DERIBIT_API_URL": deribit.url,
            "METRICS_PORT": "0",
        },
    )
    await _ready(db)
    signal_id = f"killed-at-{step}"
    await _send(js, _signal(signal_id))
    assert await asyncio.wait_for(process.wait(), 20) == -signals.SIGKILL
    await _fills(db, 1)
    assert (await js.consumer_info("SIGNALS", service.DURABLE)).num_ack_pending == 1
    assert await _published_fills(js) == ([] if step == "publish" else [signal_id])

    duplicates = _outcomes("duplicate")
    await start()
    await _counted("duplicate", duplicates)
    await _all_acked(js)

    await _fills(db, 1)
    await _assert_positions_equal_the_sum_of_the_fills(db)
    assert await _published_fills(js) == [signal_id]


async def test_many_signals_at_once_add_up_and_deribit_is_asked_once_per_symbol(
    js: JetStreamContext, db: asyncpg.Pool, start: Start, prices: dict, deribit: FakeDeribit
) -> None:
    rng = random.Random(3)
    first = await start()
    await _ready(db)
    batch = [
        _signal(
            f"many-{number}",
            symbol := rng.choice([BTC, SOL]),
            rng.choice([pb.SIDE_BUY, pb.SIDE_SELL]),
            rng.randrange(10, 500, 10) if symbol == BTC else rng.randrange(1, 100) / 10,
            valid_s=30,
        )
        for number in range(200)
    ]
    await _send(js, *batch[:100])
    await _fills(db, 100)
    await _stop(first)
    await _send(js, *batch[100:])
    await start()

    await _fills(db, 200)
    await _all_acked(js)
    await _assert_positions_equal_the_sum_of_the_fills(db)
    assert sorted(deribit.asked) == [BTC, SOL]


async def test_signals_that_cannot_be_traded_are_counted_and_skipped(
    nc: Client, js: JetStreamContext, db: asyncpg.Pool, start: Start, prices: dict
) -> None:
    task = await start()
    await _ready(db)
    before = {name: _outcomes(name) for name in ("invalid", "expired", "no_contract", "no_price")}

    await js.publish(subjects.signal(STRATEGY, "deribit", BTC), b"\xff\xff\xff")
    await _send(js, _signal("nul\x00"), _signal("nan", amount=float("nan")))
    await _counted("invalid", before["invalid"], more=3)

    await _send(js, _signal("old", valid_s=-0.001))
    await _counted("expired", before["expired"])

    await _send(js, _signal("unknown", symbol="DOGE-PERPETUAL"))
    await _counted("no_contract", before["no_contract"])

    # Only old and empty quotes from now on.
    del prices[BTC]
    await asyncio.sleep(0.1)
    await _send(js, _signal("quiet"))
    for _ in range(20):
        await _quote(nc, BTC, 1.0, 1.0, time.time_ns() - 1_500_000_000)
        await _quote(nc, BTC, 1.0, 0.0, time.time_ns())
        await asyncio.sleep(0.05)
    await _counted("no_price", before["no_price"])

    await _send(js, _signal("good", symbol=SOL, amount=1))
    assert [row["signal_id"] for row in await _fills(db, 1)] == ["good"]
    await _all_acked(js)
    assert not task.done()


async def test_the_position_limit_stops_growth_but_not_the_way_out(
    js: JetStreamContext, db: asyncpg.Pool, start: Start, prices: dict
) -> None:
    await start(max_position=1_000)
    await _ready(db)
    refused = _outcomes("position_limit")

    await _send(js, _signal("a", amount=800))
    await _fills(db, 1)
    await _send(js, _signal("b", amount=800))
    await _counted("position_limit", refused)
    await _send(js, _signal("c", side=pb.SIDE_SELL, amount=800))
    await _fills(db, 2)

    assert await db.fetchval("SELECT amount FROM paper_positions") == 0
    await _all_acked(js)


async def test_the_daily_loss_limit_converts_currencies_and_forgets_yesterday(
    js: JetStreamContext, db: asyncpg.Pool, start: Start, prices: dict
) -> None:
    """0.001 BTC at 50000 is a loss of 50 USD, and with 40 USDC it makes 90."""
    now = datetime.now(UTC)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    async def lose(signal_id: str, at: datetime, symbol: str, currency: str, loss: str) -> None:
        await db.execute(
            "INSERT INTO paper_fills VALUES ($1, $2, 'other', 'deribit', $3, 2, 1, 50000, $4, $5, "
            "$6)",
            signal_id,
            at,
            symbol,
            Decimal(loss) / 2,  # half in fees, half in the trade
            -Decimal(loss) / 2,
            currency,
        )

    await start(daily_loss=91)
    await _ready(db)
    refused = _outcomes("loss_limit")
    await lose("yesterday", midnight - timedelta(microseconds=1), SOL, "USDC", "1000")
    await lose("btc", midnight, BTC, "BTC", "0.001")
    await lose("usdc", midnight, SOL, "USDC", "40")
    await _send(js, _signal("allowed", amount=10))
    await _fills(db, 4)

    await lose("last", midnight, SOL, "USDC", "1.5")
    await _send(js, _signal("refused", amount=10))
    await _counted("loss_limit", refused)
    await _send(js, _signal("closing", side=pb.SIDE_SELL, amount=10))
    rows = await _fills(db, 6)

    assert {row["signal_id"] for row in rows} >= {"allowed", "closing"}
    await _all_acked(js)


async def test_a_signal_survives_a_database_outage(
    js: JetStreamContext,
    db: asyncpg.Pool,
    database_server: DatabaseServer,
    start: Start,
    prices: dict,
) -> None:
    task = await start()
    await _ready(db)
    await asyncio.to_thread(database_server.stop)
    signal = _signal("outage")
    await _send(js, signal)
    await asyncio.sleep(ACK_WAIT_S + 1)  # longer than NATS waits for an ack without being told
    await asyncio.to_thread(database_server.start)

    (fill,) = await _fills(db, 1)
    await _all_acked(js)
    filled_ns = int(fill["time"].timestamp() * 1_000_000) * 1_000
    assert filled_ns - signal.created_ns < 400e6  # at the price of that moment, not of now
    assert not task.done()


async def test_the_service_survives_a_nats_restart(
    nc: Client,
    js: JetStreamContext,
    db: asyncpg.Pool,
    nats_server: NatsServer,
    start: Start,
    prices: dict,
) -> None:
    task = await start()
    await _ready(db)
    await asyncio.to_thread(nats_server.restart)
    while not nc.is_connected:  # noqa: ASYNC110 - nats-py has no event for this
        await asyncio.sleep(0.1)
    await asyncio.sleep(1.5)
    await _send(js, _signal("after", valid_s=10))

    await _fills(db, 1)
    assert not task.done()
