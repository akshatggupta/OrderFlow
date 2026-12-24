"""Applies the numbered SQL files in this folder, each once and in its own transaction."""

from importlib.resources import files

import asyncpg
import click

from orderflow.common.runtime import run_service
from orderflow.database.connection import DatabaseSettings, database

# Any fixed number. It stops two migrations from running at the same time.
_LOCK = 7_231_905
# Changing a large table is slow, and so is waiting for another migration.
_TIMEOUT_S = 3600


async def migrate(pool: asyncpg.Pool) -> list[str]:
    """Bring the schema up to date and return the versions that were applied."""
    scripts = sorted(
        (file for file in files(__package__).iterdir() if file.name.endswith(".sql")),
        key=lambda file: file.name,
    )
    applied = []
    async with pool.acquire() as connection:
        await connection.execute("SELECT pg_advisory_lock($1)", _LOCK, timeout=_TIMEOUT_S)
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        rows = await connection.fetch("SELECT version FROM schema_migrations")
        done = {row["version"] for row in rows}
        for script in scripts:
            version = script.name.removesuffix(".sql")
            if version in done:
                continue
            async with connection.transaction():
                await connection.execute(script.read_text(), timeout=_TIMEOUT_S)
                await connection.execute(
                    "INSERT INTO schema_migrations (version) VALUES ($1)", version
                )
            applied.append(version)
        await connection.execute("SELECT pg_advisory_unlock($1)", _LOCK)
    return applied


@click.command("migrate")
def migrate_command() -> None:
    """Create or update the database tables. Run it before the services."""

    async def run() -> None:
        async with database(DatabaseSettings.from_env(), max_connections=1) as pool:
            applied = await migrate(pool)
        click.echo(f"Applied: {', '.join(applied)}" if applied else "The schema is up to date.")

    run_service(run)
