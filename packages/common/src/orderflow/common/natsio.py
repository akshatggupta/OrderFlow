"""NATS connection shared by every service."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import nats
from nats.aio.client import Client
from nats.errors import SlowConsumerError
from prometheus_client import Counter, Gauge

from orderflow.common.config import NatsSettings

_RECONNECT_WAIT_S = 1
# nats-py gives up when a third ping is due with two unanswered: 30 s here, 6 minutes by default.
_PING_INTERVAL_S = 10
# Shorter than the 10 seconds Docker waits before killing a container.
_CLOSE_TIMEOUT_S = 5.0

_CONNECTED = Gauge("orderflow_nats_connected", "1 while connected to NATS, otherwise 0")
_SLOW_CONSUMER_DROPS = Counter(
    "orderflow_nats_slow_consumer_drops_total",
    "Messages NATS delivered but this service was too slow to accept",
)

log = logging.getLogger(__name__)


@asynccontextmanager
async def nats_connection(settings: NatsSettings, name: str) -> AsyncIterator[Client]:
    """A connection for as long as a service runs."""
    nc = await connect_nats(settings, name)
    try:
        yield nc
    finally:
        await close_nats(nc)


async def connect_nats(settings: NatsSettings, name: str) -> Client:
    """Connect, waiting as long as it takes: a container may start before NATS does.

    Each failed attempt is logged, so a wrong address or password is visible.
    """
    nc = await nats.connect(
        settings.url,
        user=settings.user,
        password=settings.password,
        name=name,
        max_reconnect_attempts=-1,
        reconnect_time_wait=_RECONNECT_WAIT_S,
        ping_interval=_PING_INTERVAL_S,
        error_cb=_on_error,
        disconnected_cb=_on_disconnected,
        reconnected_cb=_on_reconnected,
        closed_cb=_on_closed,
    )
    _CONNECTED.set(1)
    return nc


async def close_nats(nc: Client) -> None:
    """Send what is buffered, then close. Never blocks shutdown for long and never raises."""
    try:
        async with asyncio.timeout(_CLOSE_TIMEOUT_S):
            await (nc.drain() if nc.is_connected else nc.close())
    except Exception as error:  # nats-py raises many types when the connection is already gone
        log.warning("NATS did not close cleanly: %r", error)


async def _on_error(error: Exception) -> None:
    if isinstance(error, SlowConsumerError):  # raised once per dropped message: too many to log
        _SLOW_CONSUMER_DROPS.inc()
    else:
        log.error("NATS error: %r", error)


async def _on_disconnected() -> None:
    _CONNECTED.set(0)
    log.warning("NATS disconnected")


async def _on_reconnected() -> None:
    _CONNECTED.set(1)
    log.info("NATS reconnected")


async def _on_closed() -> None:
    _CONNECTED.set(0)
    log.info("NATS connection closed")
