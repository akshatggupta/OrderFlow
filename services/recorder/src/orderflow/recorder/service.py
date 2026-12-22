"""Saves everything on NATS to the database, one task per kind of message."""

import asyncio

from orderflow.common.metrics import start_metrics
from orderflow.common.natsio import nats_connection
from orderflow.database.connection import database
from orderflow.recorder.config import RecorderSettings
from orderflow.recorder.tables import TABLES
from orderflow.recorder.writer import TableWriter


async def run(settings: RecorderSettings) -> None:
    """Record until cancelled. If one task fails, all of them stop."""
    start_metrics(settings.metrics)
    async with (
        nats_connection(settings.nats, "recorder") as nc,
        database(settings.database, max_connections=len(TABLES)) as pool,
        asyncio.TaskGroup() as tasks,
    ):
        js = nc.jetstream()
        for table in TABLES:
            tasks.create_task(TableWriter(pool, table).run(js), name=table.durable)


async def main() -> None:
    """Entry point for `orderflow run recorder`."""
    await run(RecorderSettings.from_env())
