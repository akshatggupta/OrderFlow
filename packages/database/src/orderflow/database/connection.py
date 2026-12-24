"""Database settings and connection. Never use it while handling a fast-path message."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Self

import asyncpg

from orderflow.common.config import SettingError, url

DEFAULT_DATABASE_URL = "postgresql://orderflow:orderflow@127.0.0.1:5432/orderflow"

# The database is away or restarting, so the same work can succeed later. Code that catches this
# and goes on must call `stop_if_cancelled` first.
UNAVAILABLE = (
    OSError,  # includes TimeoutError
    asyncpg.PostgresConnectionError,
    asyncpg.OperatorInterventionError,
    asyncpg.InsufficientResourcesError,
    asyncpg.InterfaceError,  # the connection closed under a query
    asyncpg.InternalClientError,  # the same, at a moment asyncpg does not expect
)

_RETRY_S = 1
_COMMAND_TIMEOUT_S = 30

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    url: str = field(repr=False)  # holds the password

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(url(env, "DATABASE_URL", DEFAULT_DATABASE_URL, schemes=("postgresql",)))


def stop_if_cancelled() -> None:
    """Raise CancelledError if the current task was told to stop.

    A connection that breaks while a task is being cancelled raises its own error instead of the
    cancellation. Without this check the task would never stop, and its service would hang.
    """
    task = asyncio.current_task()
    if task is not None and task.cancelling():
        raise asyncio.CancelledError


@asynccontextmanager
async def database(
    settings: DatabaseSettings, max_connections: int = 4
) -> AsyncIterator[asyncpg.Pool]:
    """A connection pool, waiting as long as it takes for the database to accept us."""
    pool = await _connect(settings, max_connections)
    try:
        yield pool
    finally:
        pool.terminate()  # finished work is committed, and unfinished work must not block a stop


async def _connect(settings: DatabaseSettings, max_connections: int) -> asyncpg.Pool:
    while True:
        try:
            return await asyncpg.create_pool(
                settings.url,
                min_size=1,
                max_size=max_connections,
                command_timeout=_COMMAND_TIMEOUT_S,
            )
        except asyncpg.ClientConfigurationError:  # also an InterfaceError, but waiting cannot help
            raise SettingError("DATABASE_URL", "has an option that is not valid") from None
        except UNAVAILABLE as error:
            stop_if_cancelled()
            log.warning("Database is not ready, trying again: %s", type(error).__name__)
            await asyncio.sleep(_RETRY_S)
