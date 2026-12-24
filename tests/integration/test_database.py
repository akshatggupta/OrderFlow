"""The schema and connection against a real TimescaleDB."""

import asyncio

import asyncpg
import pytest

from orderflow.database.connection import database
from orderflow.database.migrations import migrate

from .conftest import DatabaseServer

pytestmark = pytest.mark.integration


async def test_migrating_again_changes_nothing(db: asyncpg.Pool) -> None:
    assert await migrate(db) == []


async def test_two_migrations_at_once_do_not_clash(db: asyncpg.Pool) -> None:
    assert await asyncio.gather(migrate(db), migrate(db)) == [[], []]


async def test_market_data_is_compressed_and_only_quotes_and_tickers_expire(
    db: asyncpg.Pool,
) -> None:
    rows = await db.fetch(
        "SELECT hypertable_name, proc_name FROM timescaledb_information.jobs "
        "WHERE hypertable_name IS NOT NULL"
    )
    jobs = {(row["hypertable_name"], row["proc_name"]) for row in rows}

    assert jobs == {
        ("quotes", "policy_compression"),
        ("trades", "policy_compression"),
        ("tickers", "policy_compression"),
        ("candles", "policy_compression"),
        ("quotes", "policy_retention"),
        ("tickers", "policy_retention"),
    }


async def test_connecting_waits_for_the_database(database_server: DatabaseServer) -> None:
    await asyncio.to_thread(database_server.stop)

    async def query() -> int:
        async with database(database_server.settings) as pool:
            return await pool.fetchval("SELECT 1")

    waiting = asyncio.create_task(query())
    await asyncio.sleep(1.5)
    assert not waiting.done()

    await asyncio.to_thread(database_server.start)
    assert await asyncio.wait_for(waiting, timeout=10) == 1
