"""Sends every fired alert to Telegram, or to the log when Telegram is not set up."""

import asyncio
import logging
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Protocol

from google.protobuf.message import DecodeError
from nats.aio.msg import Msg
from prometheus_client import Counter

from orderflow.common import subjects
from orderflow.common.consumer import read_batches
from orderflow.common.metrics import start_metrics
from orderflow.common.natsio import nats_connection
from orderflow.notifier.config import NotifierSettings, TelegramSettings
from orderflow.notifier.message import alert_text
from orderflow.notifier.telegram import RateLimited, Refused, Telegram, Unavailable
from orderflow.v1 import orderflow_pb2 as pb

# The wait after each failed try. After the last try the alert is given up.
RETRY_WAITS_S = (5, 30, 120, 600)
MAX_TRIES = len(RETRY_WAITS_S) + 1
# After a long stop, or if NATS lost our position, old alerts arrive again. Nobody can act on them.
MAX_AGE_NS = 24 * 3600 * 1_000_000_000
# Enough to recognise an alert that was published or delivered twice.
_REMEMBERED = 1000

_ALERTS = Counter("orderflow_notifier_alerts_total", "Alerts by what became of them", ("result",))

log = logging.getLogger(__name__)


class Channel(Protocol):
    async def send(self, text: str) -> None:
        """Returns once the message is delivered. Raises Refused or Unavailable."""


class LogChannel:
    async def send(self, text: str) -> None:
        log.info("Alert: %s", text)


class Notifier:
    """Handles one alert at a time.

    A failed alert goes back to JetStream, which delivers it again after the wait. So a retry
    never holds up the other alerts, and it survives a restart.
    """

    def __init__(self, channel: Channel) -> None:
        self._channel = channel
        self._sent: deque[str] = deque(maxlen=_REMEMBERED)

    async def handle(self, msg: Msg) -> None:
        alert = _parse(msg.data)
        if alert is None:
            log.error("Skipped an unreadable alert on %s", msg.subject)
            await msg.term()
            _ALERTS.labels("invalid").inc()
            return
        if alert.alert_id in self._sent:
            await msg.ack()
            _ALERTS.labels("duplicate").inc()
            return
        now_ns = time.time_ns()
        text = alert_text(alert, now_ns)
        if now_ns - alert.triggered_ns > MAX_AGE_NS:
            log.warning("Not sent, too old: %s", text)
            await msg.ack()
            _ALERTS.labels("expired").inc()
            return
        try:
            await self._channel.send(text)
        except Refused as error:
            await _give_up(msg, text, error)
        except Unavailable as error:
            await _retry(msg, text, error)
        else:
            self._sent.append(alert.alert_id)
            await msg.ack()
            _ALERTS.labels("sent").inc()


async def _retry(msg: Msg, text: str, error: Unavailable) -> None:
    tries = msg.metadata.num_delivered
    if tries >= MAX_TRIES:
        await _give_up(msg, text, error)
    else:
        wait_s = RETRY_WAITS_S[tries - 1]
        if isinstance(error, RateLimited):
            wait_s = error.retry_after_s
        log.warning("Alert not sent, try %d of %d: %s", tries, MAX_TRIES, error)
        await msg.nak(delay=wait_s)
        _ALERTS.labels("retried").inc()
    if isinstance(error, RateLimited):
        # The limit is for the whole chat, so another alert would only use up one of its tries.
        await asyncio.sleep(error.retry_after_s)


async def _give_up(msg: Msg, text: str, error: Exception) -> None:
    log.error("Alert given up: %s. The alert was: %s", error, text)
    await msg.term()
    _ALERTS.labels("failed").inc()


def _parse(data: bytes) -> pb.AlertTriggered | None:
    try:
        alert = pb.AlertTriggered.FromString(data)
    except DecodeError:
        return None
    return alert if alert.alert_id and alert.symbol else None


@asynccontextmanager
async def _open_channel(settings: TelegramSettings | None) -> AsyncIterator[Channel]:
    if settings is None:
        log.info("Telegram is not set up, so alerts are only written to this log")
        yield LogChannel()
    else:
        async with Telegram(settings) as telegram:
            yield telegram


async def run(settings: NotifierSettings) -> None:
    """Send alerts until cancelled."""
    start_metrics(settings.metrics)
    async with (
        _open_channel(settings.telegram) as channel,
        nats_connection(settings.nats, "notifier") as nc,
    ):
        notifier = Notifier(channel)
        # One at a time, so that no alert waits here unacked while another one is slow.
        batches = read_batches(
            nc.jetstream(),
            stream="ALERTS",
            subject=subjects.ALL_ALERTS,
            durable="notifier",
            max_messages=1,
        )
        async for batch in batches:
            for msg in batch:
                await notifier.handle(msg)


async def main() -> None:
    """Entry point for `orderflow run notifier`."""
    await run(NotifierSettings.from_env())
