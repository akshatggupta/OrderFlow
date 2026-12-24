"""Durable reading against a real JetStream."""

import asyncio
from contextlib import aclosing

import pytest
from nats.aio.client import Client
from nats.js import JetStreamContext
from nats.js.errors import NotFoundError

from orderflow.common import subjects
from orderflow.common.consumer import read_batches

from .conftest import NatsServer

pytestmark = pytest.mark.integration

SUBJECT = subjects.alert(1)


async def _read(js: JetStreamContext, count: int, *, durable: str, ack: bool = True) -> list[bytes]:
    received = []
    reader = read_batches(js, stream="ALERTS", subject=subjects.ALL_ALERTS, durable=durable)
    async with asyncio.timeout(20), aclosing(reader) as batches:
        async for batch in batches:
            received += [msg.data for msg in batch]
            if ack:
                await asyncio.gather(*(msg.ack_sync() for msg in batch))
            if len(received) >= count:
                break
    return received


async def test_a_restarted_reader_continues_where_it_stopped(
    nc: Client, js: JetStreamContext
) -> None:
    await js.publish(SUBJECT, b"1")
    await js.publish(SUBJECT, b"2")
    assert await _read(js, 2, durable="test-restart") == [b"1", b"2"]

    await js.publish(SUBJECT, b"3")
    assert await _read(js, 1, durable="test-restart") == [b"3"]


async def test_reading_survives_a_nats_restart(
    nats_server: NatsServer, nc: Client, js: JetStreamContext
) -> None:
    reading = asyncio.create_task(_read(js, 1, durable="test-outage"))
    await asyncio.sleep(1)
    await asyncio.to_thread(nats_server.restart)
    while not nc.is_connected:  # noqa: ASYNC110 - nats-py has no event for this
        await asyncio.sleep(0.1)
    await js.publish(SUBJECT, b"after", timeout=10)

    assert await reading == [b"after"]


async def test_one_message_arrives_without_waiting_for_a_full_batch(js: JetStreamContext) -> None:
    reading = asyncio.create_task(_read(js, 1, durable="test-prompt"))
    await asyncio.sleep(0.7)  # the reader is now waiting
    started = asyncio.get_running_loop().time()
    await js.publish(SUBJECT, b"now")
    await reading

    assert asyncio.get_running_loop().time() - started < 0.8


async def test_a_deleted_position_stops_the_reader(js: JetStreamContext) -> None:
    reading = asyncio.create_task(_read(js, 1, durable="test-deleted"))
    await asyncio.sleep(0.7)
    await js.delete_consumer("ALERTS", "test-deleted")

    with pytest.raises(NotFoundError):
        await reading
