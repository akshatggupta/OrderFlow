import logging
import time
from types import SimpleNamespace

import pytest

from orderflow.common.consumer import ACK_WAIT_S
from orderflow.notifier import service, telegram
from orderflow.notifier.service import MAX_AGE_NS, MAX_TRIES, RETRY_WAITS_S, LogChannel, Notifier
from orderflow.notifier.telegram import RateLimited, Refused, Unavailable
from orderflow.v1 import orderflow_pb2 as pb


class FakeMsg:
    """Records what the service answers to JetStream."""

    subject = "alerts.triggered.1"

    def __init__(self, data, tries=1):
        self.data = data
        self.metadata = SimpleNamespace(num_delivered=tries)
        self.answer = None

    async def ack(self):
        self.answer = "ack"

    async def term(self):
        self.answer = "term"

    async def nak(self, delay):
        self.answer = ("nak", delay)


class FakeChannel:
    def __init__(self, error=None):
        self.error = error
        self.sent = []

    async def send(self, text):
        if self.error:
            raise self.error
        self.sent.append(text)


@pytest.fixture
def pauses(monkeypatch):
    """The waits asked for, without waiting."""
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(service.asyncio, "sleep", sleep)
    return waits


def alert(alert_id="a1", **fields):
    return pb.AlertTriggered(
        alert_id=alert_id,
        symbol="BTC-PERPETUAL",
        kind="price_above",
        value=50_012.5,
        threshold=50_000,
        triggered_ns=time.time_ns(),
        **fields,
    ).SerializeToString()


async def test_an_alert_is_acked_after_it_was_sent():
    channel, msg = FakeChannel(), FakeMsg(alert())

    await Notifier(channel).handle(msg)

    assert channel.sent == ["BTC-PERPETUAL is above 50,000 (now 50,012.5)"]
    assert msg.answer == "ack"


async def test_the_same_alert_is_sent_once():
    channel, again = FakeChannel(), FakeMsg(alert())
    notifier = Notifier(channel)

    await notifier.handle(FakeMsg(alert()))
    await notifier.handle(again)
    await notifier.handle(FakeMsg(alert("a2")))

    assert len(channel.sent) == 2
    assert again.answer == "ack"


async def test_an_alert_from_days_ago_is_logged_but_not_sent(caplog):
    old = pb.AlertTriggered.FromString(alert())
    old.triggered_ns -= MAX_AGE_NS + 1
    channel, msg = FakeChannel(), FakeMsg(old.SerializeToString())

    await Notifier(channel).handle(msg)

    assert channel.sent == []
    assert msg.answer == "ack"
    assert "too old" in caplog.text


async def test_waits_grow_until_the_alert_is_given_up(pauses, caplog):
    notifier = Notifier(FakeChannel(Unavailable("ConnectError")))
    answers = []
    for tries in range(1, MAX_TRIES + 1):
        msg = FakeMsg(alert(), tries)
        await notifier.handle(msg)
        answers.append(msg.answer)

    assert MAX_TRIES == 5
    assert answers == [*(("nak", wait) for wait in RETRY_WAITS_S), "term"]
    assert list(RETRY_WAITS_S) == sorted(set(RETRY_WAITS_S))
    assert pauses == []  # other alerts go on at once
    assert "given up: ConnectError" in caplog.text
    assert "BTC-PERPETUAL is above 50,000" in caplog.text


async def test_a_retry_that_succeeds_is_sent():
    channel = FakeChannel(Unavailable("ConnectError"))
    notifier = Notifier(channel)
    await notifier.handle(FakeMsg(alert()))

    channel.error = None
    msg = FakeMsg(alert(), tries=2)
    await notifier.handle(msg)

    assert len(channel.sent) == 1
    assert msg.answer == "ack"


async def test_a_refused_alert_is_given_up_at_once(caplog):
    msg = FakeMsg(alert())

    await Notifier(FakeChannel(Refused("401 Unauthorized"))).handle(msg)

    assert msg.answer == "term"
    assert "401 Unauthorized" in caplog.text


@pytest.mark.parametrize(("tries", "answer"), [(1, ("nak", 7)), (MAX_TRIES, "term")])
async def test_a_rate_limit_pauses_every_alert(pauses, tries, answer):
    msg = FakeMsg(alert(), tries)

    await Notifier(FakeChannel(RateLimited(7))).handle(msg)

    assert msg.answer == answer
    assert pauses == [7]


@pytest.mark.parametrize(
    "data", [b"", b"\xff", pb.AlertTriggered(alert_id="a").SerializeToString()]
)
async def test_an_unreadable_alert_is_dropped(data):
    channel, msg = FakeChannel(), FakeMsg(data)

    await Notifier(channel).handle(msg)

    assert msg.answer == "term"
    assert channel.sent == []


async def test_without_telegram_the_alert_is_in_the_log(caplog):
    caplog.set_level(logging.INFO)
    msg = FakeMsg(alert())

    await Notifier(LogChannel()).handle(msg)

    assert "Alert: BTC-PERPETUAL is above 50,000 (now 50,012.5)" in caplog.text
    assert msg.answer == "ack"


def test_a_request_ends_long_before_jetstream_sends_the_alert_again():
    assert telegram._TIMEOUT_S * 2 < ACK_WAIT_S
