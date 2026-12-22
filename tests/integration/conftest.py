"""A throwaway NATS, started from the real docker-compose.yml and nats.conf."""

import os
import socket
import subprocess
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from nats.aio.client import Client
from nats.js import JetStreamContext
from orderflow.common.config import NatsSettings
from orderflow.common.natsio import close_nats, connect_nats
from orderflow.common.streams import STREAMS, ensure_streams

REPO = Path(__file__).parents[2]
SVC_PASSWORD = "0123456789"  # all digits, to prove NATS does not read it as a number
WEB_PASSWORD = "web-password"


@dataclass(frozen=True, slots=True)
class NatsServer:
    svc: NatsSettings
    web: NatsSettings
    restart: Callable[[], None]


def _free_port() -> int:
    """Chosen here, not by Docker, because Docker would pick a new one after a restart."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="session")
def nats_server() -> Iterator[NatsServer]:
    # The project name keeps this apart from the developer's own containers and data.
    project = f"orderflow-test-{uuid.uuid4().hex[:8]}"
    port = _free_port()
    env = {
        **os.environ,
        "NATS_SVC_PASSWORD": SVC_PASSWORD,
        "NATS_WEB_PASSWORD": WEB_PASSWORD,
        "NATS_PORT": str(port),
        "NATS_MONITOR_PORT": str(_free_port()),
        "NATS_WEBSOCKET_PORT": str(_free_port()),
    }

    def compose(*args: str) -> None:
        subprocess.run(
            ["docker", "compose", "--project-name", project, *args], cwd=REPO, env=env, check=True
        )

    url = f"nats://127.0.0.1:{port}"
    try:
        compose("up", "--detach", "--wait", "nats")
        yield NatsServer(
            svc=NatsSettings(url, SVC_PASSWORD),
            web=NatsSettings(url, WEB_PASSWORD, user="web"),
            restart=lambda: compose("restart", "nats"),
        )
    finally:
        compose("down", "--volumes")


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
