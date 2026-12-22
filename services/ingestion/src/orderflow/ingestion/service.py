"""Wires a feed to NATS and reports the feed's health."""

import asyncio

from orderflow.common.metrics import start_metrics
from orderflow.common.natsio import close_nats, connect_nats
from orderflow.ingestion.config import IngestionSettings
from orderflow.ingestion.deribit.feed import DeribitFeed
from orderflow.ingestion.feed import Feed
from orderflow.ingestion.publisher import NatsPublisher

_STATUS_INTERVAL_S = 1.0


async def run(settings: IngestionSettings, feed: Feed | None = None) -> None:
    """Publish the feed until cancelled. If the feed or the status loop fails, both stop."""
    feed = feed or DeribitFeed(settings.deribit)
    start_metrics(settings.metrics_port)
    nc = await connect_nats(settings.nats, "ingestion")
    try:
        publisher = NatsPublisher(nc, feed.exchange)
        async with asyncio.TaskGroup() as tasks:
            status = tasks.create_task(_publish_status(publisher))
            await feed.run(publisher)
            status.cancel()  # a finite feed, such as a replay, has ended
    finally:
        await close_nats(nc)


async def main() -> None:
    """Entry point for `orderflow run ingestion`."""
    await run(IngestionSettings.from_env())


async def _publish_status(publisher: NatsPublisher) -> None:
    """Publish on a fixed schedule, so the time spent publishing does not add up as drift."""
    clock = asyncio.get_running_loop().time
    due = clock()
    while True:
        await publisher.publish_status()
        due = max(due + _STATUS_INTERVAL_S, clock())  # after a stall, do not send a burst
        await asyncio.sleep(due - clock())
