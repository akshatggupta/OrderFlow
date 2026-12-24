"""Watches live prices and fires alerts. Rules come from the database, prices from NATS."""

import asyncio
import contextlib
import logging
import time

import asyncpg
from google.protobuf.message import DecodeError
from nats.aio.client import Client
from nats.aio.msg import Msg
from nats.errors import ConnectionClosedError
from prometheus_client import Counter, Gauge

from orderflow.alerts.config import AlertsSettings
from orderflow.alerts.engine import AlertEngine, Kind, Rule
from orderflow.alerts.sender import AlertSender
from orderflow.common import subjects
from orderflow.common.metrics import latency_histogram, start_metrics
from orderflow.common.natsio import nats_connection
from orderflow.database.connection import UNAVAILABLE, database, stop_if_cancelled
from orderflow.v1 import orderflow_pb2 as pb

# The rules are also loaded without being asked, in case a reload message was missed.
RELOAD_INTERVAL_S = 30
_DATABASE_RETRY_S = 5
# Time to store the last alerts on shutdown. Closing NATS can take 5 s more, and Docker kills a
# container after 10 s.
_FINISH_S = 4
_NS_PER_S = 1_000_000_000

_RULES = Gauge("orderflow_alerts_rules", "Rules being watched")
_DECODE_ERRORS = Counter(
    "orderflow_alerts_decode_errors_total", "Messages that could not be read and were skipped"
)
_CHECK_LATENCY = latency_histogram(
    "orderflow_alerts_receive_to_check_seconds",
    "Ingestion receiving a price to all its rules being checked",
)

log = logging.getLogger(__name__)


async def run(settings: AlertsSettings) -> None:
    """Fire alerts until cancelled, then store the ones that are still being sent."""
    start_metrics(settings.metrics)
    async with (
        database(settings.database, max_connections=1) as pool,
        nats_connection(settings.nats, "alerts") as nc,
        asyncio.TaskGroup() as tasks,
    ):
        sender = AlertSender(nc)
        sending = tasks.create_task(sender.run())
        try:
            await _watch(nc, pool, sender)
        finally:
            sender.finish()
            await asyncio.wait({sending}, timeout=_FINISH_S)
            if not sending.done():
                log.error("Stopped before every alert was stored, because NATS did not answer")
                sending.cancel()


async def main() -> None:
    """Entry point for `orderflow run alerts`."""
    await run(AlertsSettings.from_env())


async def _watch(nc: Client, pool: asyncpg.Pool, sender: AlertSender) -> None:
    """Check every quote, and keep the rules up to date. Only returns by raising."""
    engine = AlertEngine()
    rules_changed = asyncio.Event()

    async def on_quote(msg: Msg) -> None:
        try:
            quote = pb.Quote.FromString(msg.data)
        except DecodeError:
            _DECODE_ERRORS.inc()
            return
        for alert in engine.on_quote(quote, time.time_ns()):
            sender.send(alert)
        _CHECK_LATENCY.observe((time.time_ns() - quote.meta.recv_ts_ns) / _NS_PER_S)

    async def on_feed_status(msg: Msg) -> None:
        try:
            engine.on_feed_status(pb.FeedStatus.FromString(msg.data))
        except DecodeError:
            _DECODE_ERRORS.inc()

    async def on_reload(_: Msg) -> None:
        rules_changed.set()

    # Before the first load, so that a change made meanwhile is not missed.
    await nc.subscribe(subjects.ALERTS_RELOAD, cb=on_reload)
    await nc.subscribe(subjects.ALL_FEED_STATUS, cb=on_feed_status)
    await nc.subscribe(subjects.ALL_QUOTES, cb=on_quote)

    while not nc.is_closed:
        wait_s = RELOAD_INTERVAL_S
        try:
            rules = await _load_rules(pool)
        except UNAVAILABLE as error:
            stop_if_cancelled()
            log.warning("Cannot load the rules, keeping the old ones: %s", type(error).__name__)
            wait_s = _DATABASE_RETRY_S
        else:
            engine.set_rules(rules)
            _RULES.set(len(rules))
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(wait_s):
                await rules_changed.wait()
        rules_changed.clear()
    raise ConnectionClosedError


async def _load_rules(pool: asyncpg.Pool) -> list[Rule]:
    rows = await pool.fetch(
        "SELECT id, exchange, symbol, kind, threshold, window_s, cooldown_s "
        "FROM alert_rules WHERE enabled ORDER BY id"
    )
    return [Rule(**{**row, "kind": Kind(row["kind"])}) for row in rows]
