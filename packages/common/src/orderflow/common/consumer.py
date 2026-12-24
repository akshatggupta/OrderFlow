"""Reading a JetStream stream with a durable consumer, for services that must not lose messages."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator

import nats.errors
from nats.aio.msg import Msg
from nats.js import JetStreamContext
from nats.js.api import AckPolicy, ConsumerConfig
from nats.js.errors import APIError, FetchDisconnectedError, ServiceUnavailableError

# How long the server waits for an ack before it sends a message again.
ACK_WAIT_S = 60
# Unacked messages the server allows. It must stay well above the batch size.
_MAX_ACK_PENDING = 5000
_RETRY_S = 1

log = logging.getLogger(__name__)


async def read_batches(
    js: JetStreamContext,
    *,
    stream: str,
    subject: str,
    durable: str,
    max_messages: int = 1000,
    wait_s: float = 0.5,
) -> AsyncIterator[list[Msg]]:
    """Yield batches forever. The caller acks each message once its work is saved.

    `durable` names the position on the server, so a restart continues where it stopped.
    An empty batch is never yielded. Raises NotFoundError if the stream or the position is deleted.
    """
    config = ConsumerConfig(
        ack_policy=AckPolicy.EXPLICIT, ack_wait=ACK_WAIT_S, max_ack_pending=_MAX_ACK_PENDING
    )
    subscription = await js.pull_subscribe(subject, durable=durable, stream=stream, config=config)
    while True:
        try:
            batch = await subscription.fetch(max_messages, timeout=wait_s)
        except (FetchDisconnectedError, APIError) as error:
            log.warning("Cannot read %s, trying again: %r", stream, error)
            await asyncio.sleep(_RETRY_S)
            # NotFoundError means our position is gone: stop, so that a restart creates it again.
            with contextlib.suppress(ServiceUnavailableError, TimeoutError):
                await js.consumer_info(stream, durable)
        except (nats.errors.TimeoutError, TimeoutError):
            continue  # nothing new, which is normal
        else:
            if batch:
                yield batch
