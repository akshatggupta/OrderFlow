"""The orderflow command line, the only entry point to every service."""

from collections.abc import Awaitable, Callable
from importlib.metadata import entry_points

import click
from orderflow.cli.probe import probe as measure_latency
from orderflow.common.config import MissingSettingError, NatsSettings
from orderflow.common.natsio import close_nats, connect_nats
from orderflow.common.runtime import run_service
from orderflow.common.streams import STREAMS, ensure_streams

SERVICE_GROUP = "orderflow.services"


@click.group()
def main() -> None:
    """OrderFlow: live market data on NATS."""


@main.command()
def setup() -> None:
    """Create or update the NATS streams. Run it before the services."""
    _run(_setup)


@main.command()
@click.argument("service")
def run(service: str) -> None:
    """Run SERVICE until it is stopped."""
    services = entry_points(group=SERVICE_GROUP)
    if service not in services.names:
        available = ", ".join(sorted(services.names)) or "none installed"
        raise click.UsageError(f"Unknown service {service!r}. Available: {available}")
    _run(services[service].load())


@main.command()
@click.option("--count", default=1000, show_default=True, help="Messages to measure.")
@click.option("--timeout", default=60.0, show_default=True, help="Seconds to wait for them.")
def probe(count: int, timeout: float) -> None:
    """Measure the latency from ingestion receiving a message to a subscriber getting it."""

    async def report() -> None:
        click.echo(await measure_latency(NatsSettings.from_env(), count, timeout))

    _run(report)


async def _setup() -> None:
    nc = await connect_nats(NatsSettings.from_env(), "setup")
    try:
        await ensure_streams(nc.jetstream())
    finally:
        await close_nats(nc)
    click.echo(f"Streams ready: {', '.join(stream.name for stream in STREAMS)}")


def _run(action: Callable[[], Awaitable[None]]) -> None:
    try:
        run_service(action)
    except MissingSettingError as error:
        raise click.ClickException(str(error)) from None
