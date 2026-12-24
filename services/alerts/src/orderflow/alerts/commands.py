"""The `orderflow alerts` commands, which manage the rules."""

import asyncio
import math
from collections.abc import Awaitable, Callable, Sequence

import asyncpg
import click

from orderflow.alerts.engine import Kind
from orderflow.alerts.service import RELOAD_INTERVAL_S
from orderflow.common import subjects
from orderflow.common.config import NatsSettings
from orderflow.common.natsio import nats_connection
from orderflow.common.runtime import run_service
from orderflow.database.connection import DatabaseSettings, database

_TIMEOUT_S = 10
_MAX_S = 7 * 24 * 3600
_HEADINGS = ("ID", "STATUS", "EXCHANGE", "SYMBOL", "RULE", "COOLDOWN")

_rule_id = click.argument("rule_id", metavar="ID", type=click.IntRange(1, 2**63 - 1))


@click.group()
def alerts() -> None:
    """Manage the alert rules."""


@alerts.command()
@click.argument("symbol")
@click.argument("kind", type=click.Choice([kind.value for kind in Kind]))
@click.argument("threshold", type=float)
@click.option("--window", type=click.IntRange(1, _MAX_S), help="Seconds. Only for pct_move.")
@click.option(
    "--cooldown",
    type=click.IntRange(0, _MAX_S),
    default=300,
    show_default=True,
    help="Least number of seconds between two alerts of this rule.",
)
@click.option("--exchange", default="deribit", show_default=True)
def add(
    symbol: str, kind: str, threshold: float, window: int | None, cooldown: int, exchange: str
) -> None:
    """Add a rule for SYMBOL, written as in the SYMBOLS setting.

    \b
    price_above   THRESHOLD is a price
    price_below   THRESHOLD is a price
    spread_above  THRESHOLD is best ask minus best bid, in the price's unit
    pct_move      THRESHOLD is a percentage, up or down, within --window seconds

    \b
    Examples:
      orderflow alerts add BTC-PERPETUAL price_above 50000
      orderflow alerts add ETH-PERPETUAL pct_move 2 --window 300
    """
    if not 0 < threshold < math.inf:
        raise click.BadParameter("must be a number above 0", param_hint="THRESHOLD")
    if (kind == Kind.PCT_MOVE) != (window is not None):
        raise click.UsageError("pct_move needs --window, and the other kinds do not take it.")
    try:
        subjects.quote(exchange, symbol)
    except ValueError as error:
        raise click.BadParameter(str(error), param_hint="SYMBOL or --exchange") from None

    async def insert(pool: asyncpg.Pool) -> str:
        rule_id = await pool.fetchval(
            "INSERT INTO alert_rules (exchange, symbol, kind, threshold, window_s, cooldown_s) "
            "VALUES ($1, $2, $3, $4, $5, $6) RETURNING id",
            exchange,
            symbol,
            kind,
            threshold,
            window,
            cooldown,
        )
        return f"Added rule {rule_id}: {symbol} {_describe(kind, threshold, window)}"

    _change(insert)


@alerts.command("list")
def list_rules() -> None:
    """Show every rule."""

    async def show(pool: asyncpg.Pool) -> str:
        rows = await pool.fetch("SELECT * FROM alert_rules ORDER BY id")
        if not rows:
            return "There are no rules yet. Add one with: orderflow alerts add"
        return _table(
            [
                (
                    str(row["id"]),
                    "enabled" if row["enabled"] else "disabled",
                    row["exchange"],
                    row["symbol"],
                    _describe(row["kind"], row["threshold"], row["window_s"]),
                    f"{row['cooldown_s']} s",
                )
                for row in rows
            ]
        )

    run_service(lambda: _in_database(show))


@alerts.command()
@_rule_id
def remove(rule_id: int) -> None:
    """Delete the rule with this ID."""
    _change_rule("DELETE FROM alert_rules WHERE id = $1", rule_id, "Removed")


@alerts.command()
@_rule_id
def enable(rule_id: int) -> None:
    """Turn the rule with this ID on."""
    _change_rule("UPDATE alert_rules SET enabled = true WHERE id = $1", rule_id, "Enabled")


@alerts.command()
@_rule_id
def disable(rule_id: int) -> None:
    """Turn the rule with this ID off, without deleting it."""
    _change_rule("UPDATE alert_rules SET enabled = false WHERE id = $1", rule_id, "Disabled")


def _change_rule(query: str, rule_id: int, done: str) -> None:
    async def change(pool: asyncpg.Pool) -> str:
        if await pool.fetchval(f"{query} RETURNING id", rule_id) is None:
            raise click.ClickException(
                f"There is no rule {rule_id}. See them with: orderflow alerts list"
            )
        return f"{done} rule {rule_id}"

    _change(change)


def _change(change: Callable[[asyncpg.Pool], Awaitable[str]]) -> None:
    """Save a change, then tell the running service about it."""
    nats_settings = NatsSettings.from_env()  # first, so that a missing setting changes nothing

    async def run() -> None:
        await _in_database(change)
        try:
            async with (
                asyncio.timeout(_TIMEOUT_S),
                nats_connection(nats_settings, "alerts-command") as nc,
            ):
                await nc.publish(subjects.ALERTS_RELOAD)
                await nc.flush()
        except TimeoutError:
            click.echo(
                f"The change is saved, but NATS does not answer. A running alerts service will "
                f"notice it within {RELOAD_INTERVAL_S} seconds."
            )

    run_service(run)


async def _in_database(work: Callable[[asyncpg.Pool], Awaitable[str]]) -> None:
    """Do the work and print the text it returns."""
    settings = DatabaseSettings.from_env()
    try:
        async with asyncio.timeout(_TIMEOUT_S), database(settings, max_connections=1) as pool:
            click.echo(await work(pool))
    except TimeoutError:
        raise click.ClickException("The database does not answer. Is it running?") from None
    except asyncpg.UndefinedTableError:
        raise click.ClickException("There are no tables yet. Run: orderflow migrate") from None
    except (ValueError, asyncpg.DataError) as error:  # found by the client, or by the server
        raise click.ClickException(f"The database cannot hold this value: {error}") from None


def _describe(kind: str, threshold: float, window_s: int | None) -> str:
    amount = f"{threshold:.12g}"
    return f"{kind} {amount}%, {window_s} s" if window_s else f"{kind} {amount}"


def _table(rows: Sequence[Sequence[str]]) -> str:
    lines = [_HEADINGS, *rows]
    widths = [max(len(line[column]) for line in lines) for column in range(len(_HEADINGS))]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(line, widths, strict=True)).rstrip()
        for line in lines
    )
