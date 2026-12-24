"""Which web pages may connect to NATS from a browser, set in docker-compose.yml."""

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from .conftest import NatsServer

pytestmark = pytest.mark.integration


@pytest.fixture
def websocket_url(nats_server: NatsServer, ports: dict[str, str]) -> str:
    return f"ws://127.0.0.1:{ports['NATS_WEBSOCKET_PORT']}"


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
async def test_our_page_may_connect(websocket_url: str, ports: dict[str, str], host: str) -> None:
    async with connect(websocket_url, origin=f"http://{host}:{ports['WEB_PORT']}") as browser:
        assert (await browser.recv()).startswith(b"INFO")


async def test_other_pages_may_not(websocket_url: str) -> None:
    with pytest.raises(InvalidStatus) as refused:
        async with connect(websocket_url, origin="http://other-page.example"):
            pass
    assert refused.value.response.status_code == 403
