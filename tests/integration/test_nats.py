"""The streams and the permissions in infra/nats/nats.conf."""

import pytest
from nats.aio.client import Client
from nats.js import JetStreamContext

from orderflow.common import subjects
from orderflow.common.streams import STREAMS, ensure_streams

pytestmark = pytest.mark.integration

SUBJECT = subjects.quote("test", "BTC-PERPETUAL")


async def test_ensure_streams_is_idempotent(js: JetStreamContext) -> None:
    await js.publish(SUBJECT, b"kept")  # `js` already ran ensure_streams once

    await ensure_streams(js)

    streams = {info.config.name: info for info in await js.streams_info()}
    assert streams.keys() == {config.name for config in STREAMS}
    assert streams["MARKETDATA"].state.messages == 1


async def test_web_user_cannot_publish_market_data(nc: Client, web: Client) -> None:
    received = await nc.subscribe(subjects.ALL_MARKET_DATA)
    await nc.flush()

    await web.publish(SUBJECT, b"forged")
    await web.flush()
    await nc.publish(SUBJECT, b"real")

    assert (await received.next_msg(timeout=5)).data == b"real"


async def test_web_user_can_fetch_the_last_value(js: JetStreamContext, web: Client) -> None:
    await js.publish(SUBJECT, b"old")
    await js.publish(SUBJECT, b"newest")

    reply = await web.request(f"$JS.API.DIRECT.GET.MARKETDATA.{SUBJECT}", timeout=5)

    assert reply.data == b"newest"
