"""A throwaway NATS and database, started from the real docker-compose.yml."""

import contextlib
import os
import random
import socket
import subprocess
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import asyncpg
import pytest
from nats.aio.client import Client
from nats.js import JetStreamContext

from orderflow.common.config import NatsSettings
from orderflow.common.natsio import close_nats, connect_nats
from orderflow.common.streams import STREAMS, ensure_streams
from orderflow.database.connection import DatabaseSettings, database
from orderflow.database.migrations import migrate

REPO = Path(__file__).parents[2]
SVC_PASSWORD = "0123456789"  # all digits, to prove NATS does not read it as a number
WEB_PASSWORD = "web-password"
POSTGRES_PASSWORD = "postgres"

Compose = Callable[..., None]


@dataclass(frozen=True, slots=True)
class NatsServer:
    svc: NatsSettings
    web: NatsSettings
    restart: Callable[[], None]


def _free_port() -> int:
    """Chosen here, not by Docker, because Docker would pick a new one after a restart.

    It is below the range that the system uses for outgoing connections. One of those could
    otherwise take the port before Docker does.
    """
    while True:
        port = random.randrange(20_000, 32_000)
        with socket.socket() as sock, contextlib.suppress(OSError):
            sock.bind(("127.0.0.1", port))
            return port


@dataclass(frozen=True, slots=True)
class DatabaseServer:
    settings: DatabaseSettings
    stop: Callable[[], None]
    start: Callable[[], None]


@pytest.fixture(scope="session")
def ports() -> dict[str, str]:
    names = ("NATS_PORT", "NATS_WEBSOCKET_PORT", "POSTGRES_PORT", "WEB_PORT")
    return {name: str(_free_port()) for name in names}


@pytest.fixture(scope="session")
def compose(ports: dict[str, str]) -> Iterator[Compose]:
    """Runs docker compose in a project of its own, away from the developer's data."""
    project = f"orderflow-test-{uuid.uuid4().hex[:8]}"
    env = {
        **os.environ,
        "NATS_SVC_PASSWORD": SVC_PASSWORD,
        "NATS_WEB_PASSWORD": WEB_PASSWORD,
        "POSTGRES_PASSWORD": POSTGRES_PASSWORD,
        **ports,
    }

    def run(*args: str) -> None:
        subprocess.run(
            ["docker", "compose", "--project-name", project, *args], cwd=REPO, env=env, check=True
        )

    try:
        yield run
    finally:
        run("down", "--volumes")


@pytest.fixture(scope="session")
def nats_server(compose: Compose, ports: dict[str, str]) -> NatsServer:
    compose("up", "--detach", "--wait", "nats")
    url = f"nats://127.0.0.1:{ports['NATS_PORT']}"
    return NatsServer(
        svc=NatsSettings(url, SVC_PASSWORD),
        web=NatsSettings(url, WEB_PASSWORD, user="web"),
        restart=lambda: compose("restart", "nats"),
    )


@pytest.fixture(scope="session")
def database_server(compose: Compose, ports: dict[str, str]) -> DatabaseServer:
    """An empty database. Use the `db` fixture for one with tables."""
    compose("up", "--detach", "--wait", "timescaledb")
    address = f"127.0.0.1:{ports['POSTGRES_PORT']}"
    return DatabaseServer(
        settings=DatabaseSettings(
            f"postgresql://orderflow:{POSTGRES_PASSWORD}@{address}/orderflow"
        ),
        stop=lambda: compose("stop", "timescaledb"),
        start=lambda: compose("up", "--detach", "--wait", "timescaledb"),
    )


@pytest.fixture
async def db(database_server: DatabaseServer) -> AsyncIterator[asyncpg.Pool]:
    """With every table created and empty."""
    async with database(database_server.settings) as pool:
        await migrate(pool)
        tables = await pool.fetchval(
            "SELECT string_agg(quote_ident(tablename), ', ') FROM pg_tables "
            "WHERE schemaname = 'public' AND tablename <> 'schema_migrations'"
        )
        await pool.execute(f"TRUNCATE {tables} RESTART IDENTITY")
        yield pool


@pytest.fixture
async def nc(nats_server: NatsServer) -> AsyncIterator[Client]:
    """Connected as a service, with every stream created and empty."""
    client = await connect_nats(nats_server.svc, "test")
    js = client.jetstream()
    await ensure_streams(js)
    for stream in STREAMS:
        await js.purge_stream(stream.name)
    yield client
    await close_nats(client)


@pytest.fixture
def js(nc: Client) -> JetStreamContext:
    return nc.jetstream()


@pytest.fixture
async def web(nats_server: NatsServer) -> AsyncIterator[Client]:
    """Connected as the dashboard."""
    client = await connect_nats(nats_server.web, "test-web")
    yield client
    await close_nats(client)
