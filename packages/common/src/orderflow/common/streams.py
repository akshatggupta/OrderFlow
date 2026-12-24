"""The JetStream streams. Only `orderflow setup` creates them, never a service."""

from nats.js import JetStreamContext
from nats.js.api import DiscardPolicy, RetentionPolicy, StorageType, StreamConfig
from nats.js.errors import NotFoundError

from orderflow.common import subjects

_DAY_S = 24 * 3600


def _stream(
    name: str,
    subject: str,
    *,
    keep_days: int,
    max_bytes: int | None = None,
    allow_direct: bool | None = None,
) -> StreamConfig:
    return StreamConfig(
        name=name,
        subjects=[subject],
        retention=RetentionPolicy.LIMITS,
        storage=StorageType.FILE,
        discard=DiscardPolicy.OLD,
        max_age=keep_days * _DAY_S,
        max_bytes=max_bytes,
        allow_direct=allow_direct,
        num_replicas=1,
    )


STREAMS: tuple[StreamConfig, ...] = (
    # Direct access lets the dashboard fetch the last value of each subject.
    _stream(
        "MARKETDATA",
        subjects.ALL_MARKET_DATA,
        keep_days=1,
        max_bytes=5 * 1024**3,
        allow_direct=True,
    ),
    _stream("CANDLES", subjects.ALL_CLOSED_CANDLES, keep_days=7),
    _stream("ALERTS", subjects.ALL_ALERTS, keep_days=7),
    _stream("SIGNALS", subjects.ALL_SIGNALS, keep_days=7),
    _stream("PAPER", subjects.ALL_PAPER, keep_days=30, max_bytes=1024**3),
)


async def ensure_streams(js: JetStreamContext) -> None:
    """Create each missing stream and update the ones that exist. Safe to run again."""
    for config in STREAMS:
        try:
            await js.stream_info(config.name)
        except NotFoundError:
            await js.add_stream(config=config)
        else:
            await js.update_stream(config=config)
