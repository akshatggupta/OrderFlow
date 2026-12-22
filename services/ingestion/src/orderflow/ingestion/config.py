"""Settings for the ingestion service."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Self

from orderflow.common.config import (
    MetricsSettings,
    NatsSettings,
    SettingError,
    optional,
    require,
)

DEFAULT_WS_URL = "wss://www.deribit.com/ws/api/v2"
DEFAULT_SYMBOLS = "BTC-PERPETUAL,ETH-PERPETUAL,SOL_USDC-PERPETUAL"


@dataclass(frozen=True, slots=True)
class Credentials:
    client_id: str
    client_secret: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class DeribitSettings:
    url: str
    symbols: tuple[str, ...]
    credentials: Credentials | None  # without them, trades arrive in 100 ms batches

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        url = optional(env, "DERIBIT_WS_URL", DEFAULT_WS_URL)
        if not url.startswith(("wss://", "ws://")):
            raise SettingError("DERIBIT_WS_URL", "must start with wss://")
        return cls(url=url, symbols=_symbols(env), credentials=_credentials(env))


@dataclass(frozen=True, slots=True)
class IngestionSettings:
    nats: NatsSettings
    deribit: DeribitSettings
    metrics: MetricsSettings

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(
            nats=NatsSettings.from_env(env),
            deribit=DeribitSettings.from_env(env),
            metrics=MetricsSettings.from_env(env),
        )


def _symbols(env: Mapping[str, str]) -> tuple[str, ...]:
    names = (name.strip() for name in optional(env, "SYMBOLS", DEFAULT_SYMBOLS).split(","))
    symbols = tuple(name for name in names if name)
    if not symbols:
        raise SettingError("SYMBOLS", "must name at least one instrument")
    return symbols


def _credentials(env: Mapping[str, str]) -> Credentials | None:
    """None when neither part is set. One part alone is a mistake, so it is an error."""
    names = ("DERIBIT_CLIENT_ID", "DERIBIT_CLIENT_SECRET")
    if not any(optional(env, name, "") for name in names):
        return None
    return Credentials(*(require(env, name) for name in names))
