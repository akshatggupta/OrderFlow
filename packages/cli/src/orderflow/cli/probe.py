"""Measures how long market data takes to travel from ingestion to a NATS subscriber."""

import asyncio
import contextlib
import math
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Self

from nats.aio.msg import Msg
from orderflow.common import subjects
from orderflow.common.config import NatsSettings
from orderflow.common.natsio import close_nats, connect_nats
from orderflow.v1 import orderflow_pb2 as pb

_NS_PER_MS = 1_000_000


@dataclass(frozen=True, slots=True)
class LatencyReport:
    """Latencies in milliseconds. They are all 0 when `count` is 0."""

    count: int
    p50: float
    p99: float
    max: float

    @classmethod
    def from_samples(cls, samples_ns: Sequence[int]) -> Self:
        if not samples_ns:
            return cls(count=0, p50=0.0, p99=0.0, max=0.0)
        ordered = sorted(samples_ns)

        def percentile(fraction: float) -> float:
            """The smallest sample that at least this fraction of samples do not exceed."""
            return ordered[math.ceil(fraction * len(ordered)) - 1] / _NS_PER_MS

        return cls(count=len(ordered), p50=percentile(0.5), p99=percentile(0.99), max=percentile(1))

    def __str__(self) -> str:
        if not self.count:
            return "No market data arrived. Check that NATS and the ingestion service are running."
        return (
            f"{self.count} messages: "
            f"p50 {self.p50:.3f} ms, p99 {self.p99:.3f} ms, max {self.max:.3f} ms"
        )


async def probe(
    settings: NatsSettings,
    count: int,
    timeout: float,  # noqa: ASYNC109 - a timeout is a normal end here, not an error
) -> LatencyReport:
    """Measure up to `count` messages, stopping early after `timeout` seconds."""
    samples_ns: list[int] = []
    enough = asyncio.Event()

    async def on_message(msg: Msg) -> None:
        now_ns = time.time_ns()
        if enough.is_set():
            return
        # Every market data message has Meta as field 1, so Quote can read it from any of them.
        samples_ns.append(now_ns - pb.Quote.FromString(msg.data).meta.recv_ts_ns)
        if len(samples_ns) >= count:
            enough.set()

    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(timeout):
            nc = await connect_nats(settings, "probe")
            try:
                await nc.subscribe(subjects.ALL_MARKET_DATA, cb=on_message)
                await enough.wait()
            finally:
                await close_nats(nc)
    return LatencyReport.from_samples(samples_ns)
