"""The orderflow command line, the only entry point to every service."""

from importlib.metadata import entry_points

import click

from orderflow.cli.probe import probe as measure_latency
from orderflow.common.config import NatsSettings, SettingError
from orderflow.common.natsio import nats_connection
from orderflow.common.runtime import run_service
from orderflow.common.streams import STREAMS, ensure_streams

SERVICE_GROUP = "orderflow.services"
COMMAND_GROUP = "orderflow.commands"


class _Cli(click.Group):
    """Adds the commands that installed packages register, so we never import a service."""

    def list_commands(self, ctx: click.Context) -> list[str]:
        return sorted({*super().list_commands(ctx), *entry_points(group=COMMAND_GROUP).names})

    def get_command(self, ctx: click.Context, name: str) -> click.Command | None:
        registered = entry_points(group=COMMAND_GROUP)
        if name in registered.names:
            return registered[name].load()
        return super().get_command(ctx, name)

    def invoke(self, ctx: click.Context) -> object:
        try:
            return super().invoke(ctx)
        except SettingError as error:
            raise click.ClickException(str(error)) from None


@click.group(cls=_Cli)
def main() -> None:
    """OrderFlow: live market data on NATS."""


@main.command()
def setup() -> None:
    """Create or update the NATS streams. Run it before the services."""
    run_service(_setup)


@main.command()
@click.argument("service")
def run(service: str) -> None:
    """Run SERVICE until it is stopped."""
    services = entry_points(group=SERVICE_GROUP)
    if service not in services.names:
        available = ", ".join(sorted(services.names)) or "none installed"
        raise click.UsageError(f"Unknown service {service!r}. Available: {available}")
    run_service(services[service].load())


@main.command()
@click.option("--count", default=1000, show_default=True, help="Messages to measure.")
@click.option("--timeout", default=60.0, show_default=True, help="Seconds to wait for them.")
def probe(count: int, timeout: float) -> None:
    """Measure the latency from ingestion receiving a message to a subscriber getting it."""

    async def report() -> None:
        click.echo(await measure_latency(NatsSettings.from_env(), count, timeout))

    run_service(report)


async def _setup() -> None:
    async with nats_connection(NatsSettings.from_env(), "setup") as nc:
        await ensure_streams(nc.jetstream())
    click.echo(f"Streams ready: {', '.join(stream.name for stream in STREAMS)}")
