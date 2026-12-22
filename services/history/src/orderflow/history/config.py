"""Settings for the history service."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

from orderflow.common.config import MetricsSettings, NatsSettings
from orderflow.database.connection import DatabaseSettings


@dataclass(frozen=True, slots=True)
class HistorySettings:
    nats: NatsSettings
    database: DatabaseSettings
    metrics: MetricsSettings

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(
            nats=NatsSettings.from_env(env),
            database=DatabaseSettings.from_env(env),
            metrics=MetricsSettings.from_env(env),
        )
