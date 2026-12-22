"""Settings for the ingestion service."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Self

from orderflow.common.config import NatsSettings, optional

DEFAULT_WS_URL = "wss://www.deribit.com/ws/api/v2"
DEFAULT_SYMBOLS = "BTC-PERPETUAL,ETH-PERPETUAL,SOL_USDC-PERPETUAL"
DEFAULT_METRICS_PORT = "9100"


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
        client_id = optional(env, "DERIBIT_CLIENT_ID", "")
        client_secret = optional(env, "DERIBIT_CLIENT_SECRET", "")
        symbols = optional(env, "SYMBOLS", DEFAULT_SYMBOLS).split(",")
        return cls(
            url=optional(env, "DERIBIT_WS_URL", DEFAULT_WS_URL),
            symbols=tuple(symbol.strip() for symbol in symbols if symbol.strip()),
            credentials=(
                Credentials(client_id, client_secret) if client_id and client_secret else None
            ),
        )


@dataclass(frozen=True, slots=True)
class IngestionSettings:
    nats: NatsSettings
    deribit: DeribitSettings
    metrics_port: int

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(
            nats=NatsSettings.from_env(env),
            deribit=DeribitSettings.from_env(env),
            metrics_port=int(optional(env, "METRICS_PORT", DEFAULT_METRICS_PORT)),
        )
