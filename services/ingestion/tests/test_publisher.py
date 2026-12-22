import time

import pytest
from nats.errors import ConnectionClosedError, OutboundBufferLimitError
from orderflow.common.natsio import MAX_PENDING_BYTES
from orderflow.ingestion.publisher import NatsPublisher
from orderflow.v1 import orderflow_pb2 as pb
from prometheus_client import REGISTRY

BTC, ETH = "BTC-PERPETUAL", "ETH-PERPETUAL"
DROPPED = "orderflow_ingestion_dropped_total"


class FakeNats:
    """Records core publishes. It has no jetstream(), so using JetStream would fail the test."""

    def __init__(self):
        self.pending_data_size = 0
        self.error = None
        self.sent = []

    async def publish(self, subject, payload):
        if self.error:
            raise self.error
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
    recv_ns = message.meta.recv_ts_ns
    count = metric("orderflow_ingestion_messages_total", type=kind, symbol=BTC)

    await getattr(publisher, method)(message)

    [(subject, payload)] = nc.sent
    assert subject == f"marketdata.{kind}.deribit.{BTC}"
    sent = type(message).FromString(payload)
    assert sent == message
    assert sent.meta.seq == 1
    assert sent.meta.run_id > 0
    assert recv_ns <= sent.meta.pub_ts_ns <= time.time_ns()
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


@pytest.mark.parametrize("error", [OutboundBufferLimitError(), ConnectionResetError()])
async def test_an_outage_drops_messages_and_leaves_a_sequence_gap(nc, publisher, error):
    dropped = metric(DROPPED)

    nc.error = error
    await publisher.on_quote(pb.Quote(meta=meta()))
    await publisher.publish_status()
    nc.error = None
    await publisher.on_quote(pb.Quote(meta=meta()))

    assert metric(DROPPED) == dropped + 2
    [(_, payload)] = nc.sent
    assert pb.Quote.FromString(payload).meta.seq == 2


async def test_nothing_is_buffered_once_nats_stops_reading(nc, publisher):
    dropped = metric(DROPPED)
    nc.pending_data_size = MAX_PENDING_BYTES + 1

    await publisher.on_quote(pb.Quote(meta=meta()))

    assert nc.sent == []
    assert metric(DROPPED) == dropped + 1


async def test_a_permanently_closed_client_is_not_hidden(nc, publisher):
    nc.error = ConnectionClosedError()

    with pytest.raises(ConnectionClosedError):
        await publisher.on_quote(pb.Quote(meta=meta()))
