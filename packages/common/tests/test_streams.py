from nats.js.api import DiscardPolicy, RetentionPolicy, StorageType
from nats.js.errors import NotFoundError

from orderflow.common.streams import STREAMS, ensure_streams

DAY_S = 24 * 3600


class FakeJetStream:
    def __init__(self, existing=()):
        self.existing = set(existing)
        self.added = []
        self.updated = []

    async def stream_info(self, name):
        if name not in self.existing:
            raise NotFoundError

    async def add_stream(self, config):
        self.existing.add(config.name)
        self.added.append(config.name)

    async def update_stream(self, config):
        self.updated.append(config.name)


def test_streams_match_the_architecture():
    assert {s.name: (s.subjects, s.max_age, s.max_bytes, s.allow_direct) for s in STREAMS} == {
        "MARKETDATA": (["marketdata.>"], 1 * DAY_S, 5 * 1024**3, True),
        "CANDLES": (["candles.closed.>"], 7 * DAY_S, None, None),
        "ALERTS": (["alerts.triggered.>"], 7 * DAY_S, None, None),
        "SIGNALS": (["signals.>"], 7 * DAY_S, None, None),
        "PAPER": (["paper.>"], 30 * DAY_S, 1024**3, None),
    }
    for stream in STREAMS:
        assert stream.retention == RetentionPolicy.LIMITS
        assert stream.storage == StorageType.FILE
        assert stream.discard == DiscardPolicy.OLD


async def test_missing_streams_are_added_and_existing_ones_updated():
    js = FakeJetStream(existing=["MARKETDATA"])

    await ensure_streams(js)

    assert js.updated == ["MARKETDATA"]
    assert js.added == ["CANDLES", "ALERTS", "SIGNALS", "PAPER"]


async def test_running_setup_twice_only_updates():
    js = FakeJetStream()
    await ensure_streams(js)
    js.added.clear()

    await ensure_streams(js)

    assert js.added == []
    assert js.updated == [stream.name for stream in STREAMS]
