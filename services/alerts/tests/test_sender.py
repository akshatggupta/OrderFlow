import asyncio

import pytest
from nats.errors import ConnectionClosedError, TimeoutError
from nats.js.errors import NoStreamResponseError

from orderflow.alerts import sender as module
from orderflow.alerts.sender import AlertSender
from orderflow.v1 import orderflow_pb2 as pb


class FakeJetStream:
    """Fails with each of `errors` in turn, then accepts everything."""

    def __init__(self, *errors):
        self.errors = list(errors)
        self.attempts = []

    def jetstream(self):
        return self

    async def publish(self, subject, payload, timeout, headers):  # noqa: ASYNC109
        self.attempts.append((subject, payload, headers))
        if self.errors:
            raise self.errors.pop(0)


@pytest.fixture(autouse=True)
def quick_retries(monkeypatch):
    monkeypatch.setattr(module, "_FIRST_RETRY_S", 0.001)


def alert(number=1):
    return pb.AlertTriggered(alert_id=f"{number}:7:1", rule_id=number, kind="price_above")


async def test_a_failed_alert_is_repeated_with_the_same_id():
    js = FakeJetStream(TimeoutError(), NoStreamResponseError())
    sender = AlertSender(js)
    sender.send(alert())
    sender.finish()

    await asyncio.wait_for(sender.run(), 1)

    attempt = ("alerts.triggered.1", alert().SerializeToString(), {"Nats-Msg-Id": "1:7:1"})
    assert js.attempts == [attempt] * 3


async def test_finishing_first_stores_everything_already_sent_in_order():
    js = FakeJetStream()
    sender = AlertSender(js)
    for number in (1, 2, 3):
        sender.send(alert(number))
    sender.finish()

    await asyncio.wait_for(sender.run(), 1)

    assert [headers["Nats-Msg-Id"] for _, _, headers in js.attempts] == ["1:7:1", "2:7:1", "3:7:1"]


async def test_a_connection_closed_for_good_stops_the_service():
    sender = AlertSender(FakeJetStream(ConnectionClosedError()))
    sender.send(alert())

    with pytest.raises(ConnectionClosedError):
        await asyncio.wait_for(sender.run(), 1)
