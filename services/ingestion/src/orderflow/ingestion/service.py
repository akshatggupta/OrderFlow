"""Wires a feed to NATS and reports the feed's health."""

import asyncio

from orderflow.common.metrics import start_metrics
from orderflow.common.natsio import nats_connection
from orderflow.ingestion.config import IngestionSettings
from orderflow.ingestion.deribit.feed import DeribitFeed
from orderflow.ingestion.feed import Feed
from orderflow.ingestion.publisher import NatsPublisher

_STATUS_INTERVAL_S = 1.0


async def run(settings: IngestionSettings, feed: Feed | None = None) -> None:
    """Publish the feed until cancelled. If the feed or the status loop fails, both stop."""
    feed = feed or DeribitFeed(settings.deribit)
    start_metrics(settings.metrics)
    async with nats_connection(settings.nats, "ingestion") as nc:
        publisher = NatsPublisher(nc, feed.exchange, test_exchange=feed.test_exchange)
        async with asyncio.TaskGroup() as tasks:
            status = tasks.create_task(_publish_status(publisher))
            await feed.run(publisher)
            status.cancel()  # a finite feed, such as a replay, has ended


async def main() -> None:
    """Entry point for `orderflow run ingestion`."""
    await run(IngestionSettings.from_env())


async def _publish_status(publisher: NatsPublisher) -> None:
    """Publish on a fixed schedule, and at once when the exchange connects or disconnects.

    A short disconnect would otherwise fall between two ticks, and no consumer would know of it.
    """
    clock = asyncio.get_running_loop().time
    due = clock()
    while True:
        publisher.status_changed.clear()
        await publisher.publish_status()
        due = max(due + _STATUS_INTERVAL_S, clock())  # after a stall, do not send a burst
        try:
            async with asyncio.timeout_at(due):
                await publisher.status_changed.wait()
        except TimeoutError:
            continue
        due = clock()
