"""Moves one kind of message from its stream to its table."""

import asyncio
import logging
import time
from collections.abc import Sequence
from typing import NamedTuple

import asyncpg
from google.protobuf.message import DecodeError, Message
from nats.aio.msg import Msg
from nats.js import JetStreamContext
from prometheus_client import Counter, Gauge, Histogram

from orderflow.common.consumer import ACK_WAIT_S, read_batches
from orderflow.database.connection import UNAVAILABLE, stop_if_cancelled
from orderflow.recorder.gaps import GapTracker
from orderflow.recorder.tables import Row, Table

_ROWS = Counter("orderflow_recorder_rows_total", "New rows written to the database", ["type"])
_BAD = Counter(
    "orderflow_recorder_bad_messages_total",
    "Messages given up on: unreadable, or refused by the database",
    ["type"],
)
_MISSING = Counter(
    "orderflow_recorder_missing_messages_total",
    "Sequence numbers that were never saved",
    ["subject"],
)
_WRITE = Histogram(
    "orderflow_recorder_write_seconds",
    "Time to save one batch",
    ["type"],
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 5, 30),
)
_WAITING = Gauge(
    "orderflow_recorder_waiting_messages",
    "Messages stored but not saved yet, counted when a batch arrives and when it is saved",
    ["type"],
)
_BEHIND = Gauge(
    "orderflow_recorder_behind_seconds",
    "Age of the oldest message that is not saved yet, 0 when there is none",
    ["type"],
)

# The row itself is at fault, so trying again cannot help. asyncpg raises ValueError for a value
# that does not fit the column type.
_REFUSED = (
    ValueError,
    asyncpg.DataError,
    asyncpg.IntegrityConstraintViolationError,
    asyncpg.ProgramLimitExceededError,  # a text too long for the primary key
)
_TRY_AGAIN = (*UNAVAILABLE, asyncpg.TransactionRollbackError)  # the second is a deadlock
_RETRY_S = 1
# Also limits giving the connection back, which can hang when the database stops responding.
_CONNECTION_TIMEOUT_S = 30

log = logging.getLogger(__name__)


class _Entry(NamedTuple):
    msg: Msg
    message: Message
    row: Row


class TableWriter:
    """Saves batches in order. It acks a message only after its row is committed."""

    def __init__(self, pool: asyncpg.Pool, table: Table) -> None:
        self._pool = pool
        self._table = table
        self._gaps = GapTracker(patience_s=2 * ACK_WAIT_S)
        self._oldest_unsaved: float | None = None  # Unix time
        self._rows = _ROWS.labels(table.name)
        self._bad = _BAD.labels(table.name)
        self._write = _WRITE.labels(table.name)
        self._waiting = _WAITING.labels(table.name)
        # Computed when Prometheus asks, so it keeps growing while the database is away.
        _BEHIND.labels(table.name).set_function(self._behind)

    async def run(self, js: JetStreamContext) -> None:
        table = self._table
        async for batch in read_batches(
            js, stream=table.stream, subject=table.subject, durable=table.durable
        ):
            await self._handle(batch)

    async def _handle(self, batch: list[Msg]) -> None:
        # Time stops for the gap tracker while a batch waits for the database, because messages
        # that could fill a gap wait too.
        arrived = asyncio.get_running_loop().time()
        undelivered = batch[-1].metadata.num_pending
        self._oldest_unsaved = batch[0].metadata.timestamp.timestamp()
        self._waiting.set(undelivered + len(batch))

        entries = []
        for msg in batch:
            try:
                message = self._table.message.FromString(msg.data)
                entries.append(_Entry(msg, message, self._table.row(message)))
            except (DecodeError, ValueError, OverflowError) as error:
                await self._give_up(msg, error)
        if entries:
            await self._save(entries, arrived)
        self._report_gaps(arrived)

        self._waiting.set(undelivered)
        if not undelivered:
            self._oldest_unsaved = None

    async def _save(self, entries: Sequence[_Entry], arrived: float) -> None:
        """Save and ack. A refused batch is halved until the bad row stands alone."""
        try:
            self._rows.inc(await self._insert([entry.row for entry in entries]))
        except _REFUSED as error:
            if len(entries) == 1:
                await self._give_up(entries[0].msg, error)
                return
            middle = len(entries) // 2
            await self._save(entries[:middle], arrived)
            await self._save(entries[middle:], arrived)
            return
        for msg, message, _ in entries:
            await msg.ack()
            if self._table.numbered:
                self._gaps.saved(msg.subject, message.meta.run_id, message.meta.seq, arrived)

    async def _insert(self, rows: Sequence[Row]) -> int:
        """Return how many rows were new. Waits as long as the database is away.

        JetStream keeps everything else meanwhile. It may send this batch again, which is
        harmless: the primary key makes the second copy a no-op.
        """
        columns = list(zip(*rows, strict=True))
        waiting = False
        while True:
            started = time.perf_counter()
            try:
                async with self._pool.acquire(timeout=_CONNECTION_TIMEOUT_S) as connection:
                    status = await connection.execute(self._table.insert, *columns)
            except _REFUSED:  # first, because asyncpg's own data error is also in UNAVAILABLE
                raise
            except _TRY_AGAIN as error:
                stop_if_cancelled()
                if not waiting:
                    log.warning("Cannot save %s, retrying: %r", self._table.name, error)
                waiting = True
                await asyncio.sleep(_RETRY_S)
            else:
                self._write.observe(time.perf_counter() - started)
                if waiting:
                    log.info("Saving %s again", self._table.name)
                return int(status.rpartition(" ")[2])  # "INSERT 0 <rows>"

    async def _give_up(self, msg: Msg, error: Exception) -> None:
        """Never deliver it again. It stays in the stream, so it can still be inspected."""
        self._bad.inc()
        log.error(
            "Skipped %s, stream sequence %d: %s", msg.subject, msg.metadata.sequence.stream, error
        )
        await msg.term()

    def _report_gaps(self, now: float) -> None:
        for gap in self._gaps.confirmed(now):
            _MISSING.labels(gap.subject).inc(gap.missing)
            log.warning(
                "%d messages were never saved: %s, run %d, between %d and %d",
                gap.missing,
                gap.subject,
                gap.run_id,
                gap.first,
                gap.last,
            )

    def _behind(self) -> float:
        return time.time() - self._oldest_unsaved if self._oldest_unsaved else 0.0
