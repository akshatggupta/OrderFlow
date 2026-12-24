"""Settings for the paper trading service."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Self

from orderflow.common.config import MetricsSettings, NatsSettings, SettingError, optional, url
from orderflow.database.connection import DatabaseSettings
from orderflow.paper.risk import Limits

DEFAULT_API_URL = "https://www.deribit.com/api/v2"
DEFAULT_FILL_DELAY_MS = 100
MAX_FILL_DELAY_MS = 10_000
DEFAULT_MAX_POSITION_USD = "10000"
DEFAULT_DAILY_LOSS_LIMIT_USD = "500"


@dataclass(frozen=True, slots=True)
class PaperSettings:
    nats: NatsSettings
    database: DatabaseSettings
    metrics: MetricsSettings
    api_url: str
    fill_delay_ms: int
    limits: Limits

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(
            nats=NatsSettings.from_env(env),
            database=DatabaseSettings.from_env(env),
            metrics=MetricsSettings.from_env(env),
            api_url=url(env, "DERIBIT_API_URL", DEFAULT_API_URL, ("https", "http")).rstrip("/"),
            fill_delay_ms=_fill_delay_ms(env),
            limits=Limits(
                max_position_usd=_amount(env, "PAPER_MAX_POSITION_USD", DEFAULT_MAX_POSITION_USD),
                daily_loss_usd=_amount(
                    env, "PAPER_DAILY_LOSS_LIMIT_USD", DEFAULT_DAILY_LOSS_LIMIT_USD
                ),
            ),
        )


def _fill_delay_ms(env: Mapping[str, str]) -> int:
    name = "PAPER_FILL_DELAY_MS"
    value = optional(env, name, str(DEFAULT_FILL_DELAY_MS))
    if not value.isdecimal() or int(value) > MAX_FILL_DELAY_MS:
        raise SettingError(
            name, f"must be a whole number from 0 to {MAX_FILL_DELAY_MS}, not {value!r}"
        )
    return int(value)


def _amount(env: Mapping[str, str], name: str, default: str) -> Decimal:
    value = optional(env, name, default)
    try:
        amount = Decimal(value)
    except InvalidOperation:
        amount = Decimal("NaN")
    if not amount.is_finite() or amount <= 0:
        raise SettingError(name, f"must be a number above 0, not {value!r}")
    return amount
