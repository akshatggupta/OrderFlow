import time
from collections.abc import Awaitable, Callable
from types import SimpleNamespace

import pytest
from orderflow.cli import probe as probe_module
from orderflow.cli.probe import LatencyReport, probe
from orderflow.common.config import NatsSettings
from orderflow.v1 import orderflow_pb2 as pb

SETTINGS = NatsSettings(url="nats://unused", password="unused")
MS = 1_000_000


class FakeClient:
    """Delivers its messages as soon as someone subscribes."""

    def __init__(self, messages: list[bytes]) -> None:
        self._messages = messages
        self.closed = False

    async def subscribe(self, subject: str, cb: Callable[[SimpleNamespace], Awaitable[None]]):
        for data in self._messages:
            await cb(SimpleNamespace(data=data))


@pytest.fixture
def connect_to(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[bytes]], FakeClient]:
    def use(messages: list[bytes]) -> FakeClient:
        client = FakeClient(messages)

        async def connect(settings: NatsSettings, name: str) -> FakeClient:
            return client

        async def close(nc: FakeClient) -> None:
            nc.closed = True

        monkeypatch.setattr(probe_module, "connect_nats", connect)
        monkeypatch.setattr(probe_module, "close_nats", close)
        return client

    return use


def received_ago(message_type: type, ms: float, **fields: object) -> bytes:
    meta = pb.Meta(recv_ts_ns=time.time_ns() - int(ms * MS))
    return message_type(meta=meta, **fields).SerializeToString()


def test_report_uses_the_nearest_rank() -> None:
    report = LatencyReport.from_samples([n * MS for n in range(200, 0, -1)])

    assert report == LatencyReport(count=200, p50=100, p99=198, max=200)
    assert str(report) == "200 messages: p50 100.000 ms, p99 198.000 ms, max 200.000 ms"


def test_report_of_one_sample() -> None:
    assert LatencyReport.from_samples([5 * MS]) == LatencyReport(count=1, p50=5, p99=5, max=5)


async def test_measures_every_message_type(connect_to) -> None:
    client = connect_to(
        [
            received_ago(pb.Quote, 100, bid_px=1.5),
            received_ago(pb.Trade, 200, trade_id="ETH-1", trade_seq=7, side=pb.SIDE_SELL),
            received_ago(pb.Ticker, 300, mark_price=2.5),
        ]
    )

    report = await probe(SETTINGS, count=3, timeout=5)

    assert report.count == 3
    assert report.p50 == pytest.approx(200, abs=50)
    assert report.max == pytest.approx(300, abs=50)
    assert client.closed


async def test_stops_at_count(connect_to) -> None:
    connect_to([received_ago(pb.Quote, 1)] * 5)

    assert (await probe(SETTINGS, count=2, timeout=5)).count == 2


async def test_timeout_reports_what_arrived(connect_to) -> None:
    client = connect_to([received_ago(pb.Quote, 1)])

    assert (await probe(SETTINGS, count=2, timeout=0.05)).count == 1
    assert client.closed


async def test_says_so_when_nothing_arrives(connect_to) -> None:
    connect_to([])

    report = await probe(SETTINGS, count=1, timeout=0.05)

    assert report.count == 0
    assert "No market data arrived" in str(report)
