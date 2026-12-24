"""Settings for the candles service."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

from orderflow.common.config import MetricsSettings, NatsSettings


@dataclass(frozen=True, slots=True)
class CandlesSettings:
    nats: NatsSettings
    metrics: MetricsSettings

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(nats=NatsSettings.from_env(env), metrics=MetricsSettings.from_env(env))
