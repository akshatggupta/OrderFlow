"""Stores fired alerts in JetStream without making the price checks wait."""

import asyncio
import logging
import time

import nats.errors
from nats.aio.client import Client
from nats.js.api import Header
from prometheus_client import Counter

from orderflow.common import subjects
from orderflow.common.metrics import latency_histogram
from orderflow.v1 import orderflow_pb2 as pb

_ACK_TIMEOUT_S = 2.0
_FIRST_RETRY_S = 0.5
_LONGEST_RETRY_S = 5.0
_NS_PER_S = 1_000_000_000

_STORED = Counter("orderflow_alerts_stored_total", "Alerts confirmed by JetStream", ["kind"])
_RETRIES = Counter(
    "orderflow_alerts_send_retries_total", "Times an alert was sent again because of an error"
)
_LATENCY = latency_histogram(
    "orderflow_alerts_receive_to_stored_seconds",
    "Ingestion receiving a price to its alert being confirmed by JetStream",
)

log = logging.getLogger(__name__)


class AlertSender:
    """Sends one alert at a time, in order, and repeats each until JetStream confirms it.

    A lost confirmation makes us send an alert that is already stored. JetStream drops the second
    copy, because both have the same `Nats-Msg-Id`.
    """

    def __init__(self, nc: Client) -> None:
        self._js = nc.jetstream()
        self._queue: asyncio.Queue[pb.AlertTriggered | None] = asyncio.Queue()

    def send(self, alert: pb.AlertTriggered) -> None:
        self._queue.put_nowait(alert)

    def finish(self) -> None:
        """Let run() return once everything sent so far is stored."""
        self._queue.put_nowait(None)

    async def run(self) -> None:
        while (alert := await self._queue.get()) is not None:
            await self._store(alert)
            _STORED.labels(alert.kind).inc()
            _LATENCY.observe((time.time_ns() - alert.triggered_ns) / _NS_PER_S)

    async def _store(self, alert: pb.AlertTriggered) -> None:
        subject = subjects.alert(alert.rule_id)
        payload = alert.SerializeToString()
        headers = {Header.MSG_ID.value: alert.alert_id}
        wait_s = _FIRST_RETRY_S
        while True:
            try:
                await self._js.publish(subject, payload, timeout=_ACK_TIMEOUT_S, headers=headers)
                return
            except nats.errors.ConnectionClosedError:
                raise  # for good, so the service must restart
            except nats.errors.Error as error:
                _RETRIES.inc()
                log.warning("Alert %s is not stored yet, trying again: %r", alert.alert_id, error)
            await asyncio.sleep(wait_s)
            wait_s = min(wait_s * 2, _LONGEST_RETRY_S)
