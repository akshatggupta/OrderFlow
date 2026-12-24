"""Settings for the notifier service."""

import os
import re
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

TELEGRAM_URL = "https://api.telegram.org"
# The token becomes part of a URL, so anything else must not get in.
_BOT_TOKEN = re.compile(r"\d+:[\w-]+", re.ASCII)


@dataclass(frozen=True, slots=True)
class TelegramSettings:
    bot_token: str = field(repr=False)
    chat_id: str
    url: str = TELEGRAM_URL

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self | None:
        """None when neither part is set. One part alone is a mistake, so it is an error."""
        names = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")
        if not any(optional(env, name, "") for name in names):
            return None
        token, chat_id = (require(env, name) for name in names)
        if not _BOT_TOKEN.fullmatch(token):
            raise SettingError(names[0], "must look like 123456:ABC-def, as BotFather gave it")
        return cls(token, chat_id)


@dataclass(frozen=True, slots=True)
class NotifierSettings:
    nats: NatsSettings
    telegram: TelegramSettings | None  # without it, alerts are written to the log
    metrics: MetricsSettings

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(
            nats=NatsSettings.from_env(env),
            telegram=TelegramSettings.from_env(env),
            metrics=MetricsSettings.from_env(env),
        )
