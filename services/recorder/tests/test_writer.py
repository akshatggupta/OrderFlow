"""The writer with a fake database and fake messages."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import asyncpg
import pytest
from prometheus_client import REGISTRY

from orderflow.recorder import writer
from orderflow.recorder.tables import TABLES
from orderflow.v1 import orderflow_pb2 as pb

QUOTES = next(table for table in TABLES if table.name == "quotes")
SUBJECT = "marketdata.quote.deribit.X"
SEQ = list(QUOTES.columns).index("seq")


class FakeMsg:
    def __init__(self, data, pending=0, age_s=0.0):
        self.subject = SUBJECT
        self.data = data
        self.result = None
        self.metadata = SimpleNamespace(
            num_pending=pending,
            timestamp=datetime.now(UTC) - timedelta(seconds=age_s),
            sequence=SimpleNamespace(stream=1),
        )

    async def ack(self):
        assert self.result is None
        self.result = "ack"

    async def term(self):
        assert self.result is None
        self.result = "term"


class FakePool:
    """Raises `errors` one by one, then refuses every batch that holds a number in `refused`."""

    def __init__(self, errors=(), refused=()):
        self.errors = list(errors)
        self.refused = set(refused)
        self.saved = []

    @asynccontextmanager
    async def acquire(self, **kwargs):
        yield self

    async def execute(self, query, *columns):
        if self.errors:
            raise self.errors.pop(0)
        numbers = columns[SEQ]
        if self.refused.intersection(numbers):
            raise asyncpg.CheckViolationError("refused")
        self.saved += numbers
        return f"INSERT 0 {len(numbers)}"


def quote(seq, **kwargs):
    meta = pb.Meta(exchange="deribit", symbol="X", exchange_ts_ms=1, run_id=1, seq=seq)
    return FakeMsg(pb.Quote(meta=meta).SerializeToString(), **kwargs)


def metric(name, **labels):
    return REGISTRY.get_sample_value(f"orderflow_recorder_{name}", labels or {"type": "quotes"})


async def handle(monkeypatch, pool, *batches):
    async def read_batches(*args, **kwargs):
        for batch in batches:
            yield batch

    monkeypatch.setattr(writer, "read_batches", read_batches)
    monkeypatch.setattr(writer, "_RETRY_S", 0)
    await writer.TableWriter(pool, QUOTES).run(None)


async def test_saved_messages_are_acked_and_counted(monkeypatch):
    pool = FakePool()
    batch = [quote(1), quote(2)]
    before = metric("rows_total") or 0

    await handle(monkeypatch, pool, batch)

    assert pool.saved == [1, 2]
    assert [msg.result for msg in batch] == ["ack", "ack"]
    assert metric("rows_total") == before + 2


async def test_refused_rows_are_dropped_and_the_rest_is_saved_in_order(monkeypatch):
    pool = FakePool(refused={3, 4, 9})
    batch = [quote(seq) for seq in range(1, 11)]
    before = metric("bad_messages_total") or 0

    await handle(monkeypatch, pool, batch)

    assert pool.saved == [1, 2, 5, 6, 7, 8, 10]
    assert [seq for seq, msg in enumerate(batch, 1) if msg.result == "term"] == [3, 4, 9]
    assert metric("bad_messages_total") == before + 3


async def test_a_batch_of_only_unreadable_messages_never_reaches_the_database(monkeypatch):
    batch = [FakeMsg(b"\xff\xff"), FakeMsg(b"")]
    pool = FakePool(errors=[AssertionError("must not be used")])

    await handle(monkeypatch, pool, batch)

    assert [msg.result for msg in batch] == ["term", "term"]


@pytest.mark.parametrize(
    "error",
    [
        ConnectionRefusedError(),
        TimeoutError(),
        asyncpg.CannotConnectNowError("starting up"),
        asyncpg.InterfaceError("connection is closed"),
        asyncpg.DeadlockDetectedError("deadlock"),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_the_same_batch_is_tried_again_while_the_database_is_away(monkeypatch, error):
    pool = FakePool(errors=[error, error])
    batch = [quote(1)]

    await handle(monkeypatch, pool, batch)

    assert pool.saved == [1]
    assert batch[0].result == "ack"


async def test_a_missing_table_stops_the_service_and_loses_nothing(monkeypatch):
    """It is not the fault of the messages, so none may be given up."""
    batch = [quote(1), quote(2)]

    with pytest.raises(asyncpg.UndefinedTableError):
        await handle(monkeypatch, FakePool(errors=[asyncpg.UndefinedTableError("quotes")]), batch)

    assert [msg.result for msg in batch] == [None, None]


async def test_waiting_and_age_are_visible_while_the_database_is_away(monkeypatch):
    seen = []

    class SlowPool(FakePool):
        async def execute(self, query, *columns):
            seen.append((metric("waiting_messages"), metric("behind_seconds")))
            return await super().execute(query, *columns)

    await handle(monkeypatch, SlowPool(), [quote(1, pending=5, age_s=90)], [quote(2)])

    assert seen[0][0] == 6
    assert seen[0][1] == pytest.approx(90, abs=5)
    assert (metric("waiting_messages"), metric("behind_seconds")) == (0, 0)


async def test_a_number_that_never_arrives_is_reported(monkeypatch):
    monkeypatch.setattr(writer, "ACK_WAIT_S", 0)
    before = metric("missing_messages_total", subject=SUBJECT) or 0

    await handle(monkeypatch, FakePool(), [quote(1), quote(4)])

    assert metric("missing_messages_total", subject=SUBJECT) == before + 2


async def test_a_connection_that_breaks_during_a_stop_does_not_hide_the_stop(monkeypatch):
    class BreakingPool(FakePool):
        async def execute(self, query, *columns):
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                raise asyncpg.InternalClientError("cannot switch to state 12") from None

    task = asyncio.create_task(handle(monkeypatch, BreakingPool(), [quote(1)]))
    await asyncio.sleep(0.01)
    task.cancel()
    await asyncio.wait([task], timeout=1)

    assert task.cancelled()
