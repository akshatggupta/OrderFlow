"""NATS connection shared by every service."""

import asyncio
import logging

import nats
from nats.aio.client import Client
from nats.errors import Error, SlowConsumerError
from orderflow.common.config import NatsSettings
from prometheus_client import Counter

# How much unsent data one client holds while NATS is unreachable.
MAX_PENDING_BYTES = 2 * 1024 * 1024

_RECONNECT_WAIT_S = 1
# Longest a publish may block when NATS is connected but not reading.
_FLUSH_TIMEOUT_S = 1.0
# Shorter than the 10 seconds Docker waits before killing a container.
_CLOSE_TIMEOUT_S = 5.0

_SLOW_CONSUMER_DROPS = Counter(
    "orderflow_nats_slow_consumer_drops_total",
    "Messages NATS delivered but this service was too slow to accept",
)

log = logging.getLogger(__name__)


async def connect_nats(settings: NatsSettings, name: str) -> Client:
    """Connect, waiting as long as it takes: a container may start before NATS does.

    Each failed attempt is logged, so a wrong address or password is visible.
    """
    return await nats.connect(
        settings.url,
        user=settings.user,
        password=settings.password,
        name=name,
        max_reconnect_attempts=-1,
        reconnect_time_wait=_RECONNECT_WAIT_S,
        pending_size=MAX_PENDING_BYTES,
        flush_timeout=_FLUSH_TIMEOUT_S,
        error_cb=_on_error,
        disconnected_cb=_on_disconnected,
        reconnected_cb=_on_reconnected,
        closed_cb=_on_closed,
    )


async def close_nats(nc: Client) -> None:
    """Send what is buffered, then close. Never blocks shutdown for long, and never raises
    because NATS is unreachable."""
    try:
        async with asyncio.timeout(_CLOSE_TIMEOUT_S):
            try:
                await nc.drain()
            except Error:  # not connected, so there is nowhere to send the buffer
                await nc.close()
    except OSError as error:  # includes TimeoutError
        log.warning("NATS did not close cleanly: %r", error)


async def _on_error(error: Exception) -> None:
    if isinstance(error, SlowConsumerError):  # raised once per dropped message: too many to log
        _SLOW_CONSUMER_DROPS.inc()
    else:
        log.error("NATS error: %r", error)


async def _on_disconnected() -> None:
    log.warning("NATS disconnected")


async def _on_reconnected() -> None:
    log.info("NATS reconnected")


async def _on_closed() -> None:
    log.info("NATS connection closed")
