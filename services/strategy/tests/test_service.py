import time

import pytest
from nats.aio.msg import Msg
from prometheus_client import REGISTRY

from orderflow.common import subjects
from orderflow.common.config import MetricsSettings, NatsSettings
from orderflow.strategy.config import StrategySettings
from orderflow.strategy.service import LiveStrategy
from orderflow.v1 import orderflow_pb2 as pb

BTC = "BTC-PERPETUAL"
WARM_UP_TRADES = 50


class FakeSubscription:
    delivered = 0
    pending_msgs = 0


class FakeNats:
    """Hands over messages like nats-py: those that arrive together are all counted first."""

    def __init__(self):
        self.handlers = {}
        self.subscription = FakeSubscription()
        self.sent = []

    async def subscribe(self, subject, cb):
        self.handlers[subject] = cb
        return self.subscription

    async def publish(self, subject, payload):
        self.sent.append((subject, pb.Signal.FromString(payload)))

    async def deliver(self, *messages, dropped=0):
        self.subscription.delivered += len(messages) + dropped
        for left, (subject, message) in reversed(list(enumerate(reversed(messages)))):
            self.subscription.pending_msgs = left
            data = message if isinstance(message, bytes) else message.SerializeToString()
            await self.handlers[subjects.ALL_MARKET_DATA](Msg(None, subject, data=data))

    async def status(self, **changes):
        status = pb.FeedStatus(exchange="deribit", connected=True, run_id=7, sent_ns=time.time_ns())
        status.MergeFrom(pb.FeedStatus(**changes))
        await self.handlers[subjects.ALL_FEED_STATUS](
            Msg(None, subjects.feed_status("deribit"), data=status.SerializeToString())
        )


@pytest.fixture
async def nc():
    """A running strategy that has just been told the feed is healthy."""
    client = FakeNats()
    settings = StrategySettings(
        nats=NatsSettings("unused", "unused"),
        metrics=MetricsSettings(),
        amounts={BTC: 100},
        max_age_ms=1000,
        cooldown_s=0.000_001,
    )
    await LiveStrategy(client, settings).start()
    await client.status()
    return client


def meta(symbol, seq):
    return pb.Meta(exchange="deribit", symbol=symbol, run_id=7, seq=seq, recv_ts_ns=time.time_ns())


def trades(count=WARM_UP_TRADES, first=1, symbol=BTC):
    subject = subjects.trade("deribit", symbol)
    return [
        (subject, pb.Trade(meta=meta(symbol, first + number), price=100)) for number in range(count)
    ]


def quote(seq, symbol=BTC, bid=101.0):
    """One that asks for a buy."""
    message = pb.Quote(meta=meta(symbol, seq), bid_px=bid, bid_sz=9, ask_px=bid + 1, ask_sz=1)
    return subjects.quote("deribit", symbol), message


def metric(name):
    return REGISTRY.get_sample_value(name) or 0


async def test_a_signal_is_published_on_its_subject(nc):
    before_ns = time.time_ns()
    await nc.deliver(*trades(), quote(1))

    [(subject, signal)] = nc.sent
    assert subject == f"signals.imbalance.deribit.{BTC}"
    assert signal.signal_id == f"imbalance:deribit:{BTC}:quote:7:1"
    assert signal.amount == 100
    assert before_ns <= signal.source_recv_ns <= signal.created_ns <= time.time_ns()


async def test_only_the_newest_waiting_quote_is_used_and_every_trade_counts(nc):
    skipped = metric("orderflow_strategy_skipped_quotes_total")
    messages = trades()

    await nc.deliver(quote(1), *messages[:20], quote(2), *messages[20:], quote(3))

    assert [signal.signal_id[-1] for _, signal in nc.sent] == ["3"]
    assert metric("orderflow_strategy_skipped_quotes_total") == skipped + 2


async def test_a_quote_is_handled_in_order_with_the_trades_around_it(nc):
    """The last quote waiting comes before the last warm-up trade, so it must not cause a signal."""
    messages = trades()

    await nc.deliver(*messages[:-1], quote(1), messages[-1])

    assert nc.sent == []


async def test_a_message_the_client_dropped_resets(nc):
    await nc.deliver(*trades())
    await nc.deliver(quote(1), dropped=1)
    await nc.deliver(quote(2))
    assert nc.sent == []

    await nc.deliver(*trades(first=WARM_UP_TRADES + 1), quote(3))
    assert len(nc.sent) == 1


async def test_a_feed_problem_stops_signals_until_the_next_warm_up(nc):
    await nc.deliver(*trades())
    await nc.status(run_id=8)
    await nc.deliver(quote(1))
    await nc.status()
    await nc.deliver(quote(2))
    assert nc.sent == []

    await nc.deliver(*trades(first=WARM_UP_TRADES + 1), quote(3))
    assert len(nc.sent) == 1


async def test_other_messages_are_ignored_and_bad_ones_are_counted(nc):
    errors = metric("orderflow_strategy_decode_errors_total")

    await nc.deliver(
        *trades(symbol="XRP-PERPETUAL"),
        quote(1, symbol="XRP-PERPETUAL"),
        (subjects.ticker("deribit", BTC), b"\xff"),
        ("marketdata.old-format", b"{}"),
        *trades(),
        (subjects.trade("deribit", BTC), b"\xff"),
        quote(2),
    )

    assert len(nc.sent) == 1
    assert metric("orderflow_strategy_decode_errors_total") == errors + 1


async def test_symbols_do_not_share_their_data(nc):
    """The other exchange has the same symbol, but no trades of its own."""
    await nc.deliver(*trades())
    message = quote(1)[1]
    message.meta.exchange = "other"

    await nc.deliver((subjects.quote("other", BTC), message))

    assert nc.sent == []


async def test_an_exchange_outage_resets_although_no_message_shows_it(nc):
    await nc.deliver(*trades())
    disconnected = pb.FeedStatus(exchange="deribit", run_id=7, sent_ns=time.time_ns())
    await nc.handlers[subjects.ALL_FEED_STATUS](
        Msg(None, subjects.feed_status("deribit"), data=disconnected.SerializeToString())
    )
    await nc.status()
    await nc.deliver(quote(1))
    assert nc.sent == []

    await nc.deliver(*trades(first=WARM_UP_TRADES + 1), quote(2))
    assert len(nc.sent) == 1
