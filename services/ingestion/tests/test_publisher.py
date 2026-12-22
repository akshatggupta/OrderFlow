import asyncio
import time

import pytest
from nats.aio.client import DEFAULT_PENDING_SIZE
from nats.errors import ConnectionClosedError
from prometheus_client import REGISTRY

from orderflow.ingestion.publisher import _MAX_UNSENT_BYTES, NatsPublisher
from orderflow.v1 import orderflow_pb2 as pb

BTC, ETH = "BTC-PERPETUAL", "ETH-PERPETUAL"
DROPPED = "orderflow_ingestion_dropped_total"


class FakeNats:
    """Records core publishes. It has no jetstream(), so using JetStream would fail the test."""

    def __init__(self):
        self.is_connected = True
        self.is_closed = False
        self.pending_data_size = 0
        self.sent = []

    async def publish(self, subject, payload):
        if self.is_closed:
            raise ConnectionClosedError
        self.sent.append((subject, payload))


@pytest.fixture
def nc():
    return FakeNats()


@pytest.fixture
def publisher(nc):
    return NatsPublisher(nc, "deribit")


def meta(symbol=BTC, age_ms=0):
    now_ns = time.time_ns()
    return pb.Meta(
        exchange="deribit",
        symbol=symbol,
        exchange_ts_ms=now_ns // 1_000_000 - age_ms,
        recv_ts_ns=now_ns,
    )


def metric(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0


@pytest.mark.parametrize(
    ("method", "message", "kind"),
    [
        ("on_quote", pb.Quote(meta=meta(), bid_px=1.5), "quote"),
        ("on_trade", pb.Trade(meta=meta(), trade_id="7"), "trade"),
        ("on_ticker", pb.Ticker(meta=meta(), mark_price=2.5), "ticker"),
    ],
)
async def test_each_type_is_stamped_and_published_on_its_subject(
    nc, publisher, method, message, kind
):
    count = metric("orderflow_ingestion_messages_total", type=kind, symbol=BTC)
    before_ns = time.time_ns()

    await getattr(publisher, method)(message)

    [(subject, payload)] = nc.sent
    assert subject == f"marketdata.{kind}.deribit.{BTC}"
    sent = type(message).FromString(payload)
    assert sent == message
    assert sent.meta.seq == 1
    assert sent.meta.run_id > 0
    assert before_ns <= sent.meta.pub_ts_ns <= time.time_ns()
    assert metric("orderflow_ingestion_messages_total", type=kind, symbol=BTC) == count + 1


async def test_sequences_are_separate_per_subject_and_share_a_run_id(nc, publisher):
    for symbol in (BTC, BTC, ETH, BTC):
        await publisher.on_quote(pb.Quote(meta=meta(symbol)))
    await publisher.on_trade(pb.Trade(meta=meta(BTC)))

    metas = [pb.Quote.FromString(payload).meta for _, payload in nc.sent]  # meta is always field 1
    assert [(m.symbol, m.seq) for m in metas] == [(BTC, 1), (BTC, 2), (ETH, 1), (BTC, 3), (BTC, 1)]
    assert len({m.run_id for m in metas}) == 1


async def test_latencies_are_observed_in_seconds(publisher):
    labels = {"type": "quote", "symbol": "LATENCY"}
    await publisher.on_quote(pb.Quote(meta=meta("LATENCY", age_ms=100)))

    exchange = metric("orderflow_exchange_to_receive_seconds_sum", **labels)
    publish = metric("orderflow_receive_to_publish_seconds_sum", **labels)
    assert exchange == pytest.approx(0.1, abs=0.002)
    assert 0 <= publish < 1


async def test_status_follows_the_connection(nc, publisher):
    quote = pb.Quote(meta=meta())

    await publisher.publish_status()
    publisher.on_connected(raw_trades=True)
    await publisher.on_quote(quote)
    await publisher.publish_status()
    publisher.on_disconnected()
    await publisher.publish_status()

    statuses = [pb.FeedStatus.FromString(p) for s, p in nc.sent if s == "status.feed.deribit"]
    assert [s.connected for s in statuses] == [False, True, False]
    assert [s.raw_trades for s in statuses[:2]] == [False, True]
    assert [s.last_msg_ns for s in statuses] == [0, quote.meta.recv_ts_ns, quote.meta.recv_ts_ns]
    assert all(s.exchange == "deribit" and s.run_id == quote.meta.run_id for s in statuses)
    assert all(0 < s.sent_ns <= time.time_ns() for s in statuses)


async def test_an_outage_drops_messages_and_leaves_a_sequence_gap(nc, publisher):
    dropped = metric(DROPPED)
    published = metric("orderflow_ingestion_messages_total", type="quote", symbol=BTC)

    nc.is_connected = False
    await publisher.on_quote(pb.Quote(meta=meta()))
    await publisher.publish_status()
    nc.is_connected = True
    await publisher.on_quote(pb.Quote(meta=meta()))

    assert metric(DROPPED) == dropped + 2
    assert metric("orderflow_ingestion_messages_total", type="quote", symbol=BTC) == published + 1
    [(_, payload)] = nc.sent
    assert pb.Quote.FromString(payload).meta.seq == 2


async def test_nothing_is_buffered_once_nats_stops_reading(nc, publisher):
    dropped = metric(DROPPED)
    nc.pending_data_size = _MAX_UNSENT_BYTES + 1

    await publisher.on_quote(pb.Quote(meta=meta()))

    assert nc.sent == []
    assert metric(DROPPED) == dropped + 1


def test_we_drop_before_nats_py_starts_to_block():
    assert _MAX_UNSENT_BYTES < DEFAULT_PENDING_SIZE


async def test_a_long_burst_is_not_mistaken_for_a_stall(nc, publisher):
    dropped = metric(DROPPED)
    nc.pending_data_size = _MAX_UNSENT_BYTES + 1
    # Like nats-py's own flusher, this can run only while the publisher waits.
    asyncio.get_running_loop().call_soon(setattr, nc, "pending_data_size", 0)

    await publisher.on_quote(pb.Quote(meta=meta()))

    assert len(nc.sent) == 1
    assert metric(DROPPED) == dropped


async def test_a_permanently_closed_client_is_not_hidden(nc, publisher):
    nc.is_connected, nc.is_closed = False, True

    with pytest.raises(ConnectionClosedError):
        await publisher.on_quote(pb.Quote(meta=meta()))
