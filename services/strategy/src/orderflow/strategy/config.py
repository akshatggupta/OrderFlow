"""Settings for the strategy service."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Self

from orderflow.common.config import MetricsSettings, NatsSettings, SettingError, optional

# In the contract's own unit: USD for inverse contracts, the base coin for linear ones.
DEFAULT_AMOUNTS = "BTC-PERPETUAL=100,ETH-PERPETUAL=100,SOL_USDC-PERPETUAL=1"
DEFAULT_MAX_AGE_MS = 50
DEFAULT_COOLDOWN_S = 600


@dataclass(frozen=True, slots=True)
class StrategySettings:
    nats: NatsSettings
    metrics: MetricsSettings
    amounts: Mapping[str, float]  # by symbol. Other symbols are not traded.
    max_age_ms: float = DEFAULT_MAX_AGE_MS  # an older message is not acted on
    cooldown_s: float = DEFAULT_COOLDOWN_S  # least time between two signals of one symbol

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(
            nats=NatsSettings.from_env(env),
            metrics=MetricsSettings.from_env(env),
            amounts=_amounts(env),
            max_age_ms=_positive(env, "STRATEGY_MAX_AGE_MS", DEFAULT_MAX_AGE_MS),
            cooldown_s=_positive(env, "STRATEGY_COOLDOWN_S", DEFAULT_COOLDOWN_S),
        )


def _amounts(env: Mapping[str, str]) -> dict[str, float]:
    amounts = {}
    for entry in optional(env, "STRATEGY_AMOUNTS", DEFAULT_AMOUNTS).split(","):
        symbol, _, amount = (part.strip() for part in entry.partition("="))
        if not symbol or not _is_positive(amount):
            raise SettingError("STRATEGY_AMOUNTS", f"must look like {DEFAULT_AMOUNTS}")
        amounts[symbol] = float(amount)
    return amounts


def _positive(env: Mapping[str, str], name: str, default: float) -> float:
    value = optional(env, name, str(default))
    if not _is_positive(value):
        raise SettingError(name, f"must be a number above 0, not {value!r}")
    return float(value)


def _is_positive(text: str) -> bool:
    try:
        return 0 < float(text) < math.inf
    except ValueError:
        return False
