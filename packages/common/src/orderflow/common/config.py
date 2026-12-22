"""Settings read from the environment.

Each service declares its own settings and builds them from these helpers, so a service only
asks for the variables it uses.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Self

DEFAULT_NATS_URL = "nats://127.0.0.1:4222"
SERVICE_USER = "svc"
DEFAULT_METRICS_HOST = "127.0.0.1"
DEFAULT_METRICS_PORT = 9100


class SettingError(RuntimeError):
    """An environment variable is missing or has an unusable value."""

    def __init__(self, name: str, problem: str) -> None:
        super().__init__(f"Environment variable {name} {problem}. See .env.example.")


def require(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise SettingError(name, "is required")
    return value


def optional(env: Mapping[str, str], name: str, default: str) -> str:
    return env.get(name, "").strip() or default


def integer(env: Mapping[str, str], name: str, default: int) -> int:
    value = optional(env, name, str(default))
    try:
        return int(value)
    except ValueError:
        raise SettingError(name, f"must be a whole number, not {value!r}") from None


@dataclass(frozen=True, slots=True)
class NatsSettings:
    url: str
    password: str = field(repr=False)
    user: str = SERVICE_USER

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(
            url=optional(env, "NATS_URL", DEFAULT_NATS_URL),
            password=require(env, "NATS_SVC_PASSWORD"),
        )


@dataclass(frozen=True, slots=True)
class MetricsSettings:
    """Where a service answers Prometheus. A container has to listen on all its interfaces."""

    host: str = DEFAULT_METRICS_HOST
    port: int = DEFAULT_METRICS_PORT

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(
            host=optional(env, "METRICS_HOST", DEFAULT_METRICS_HOST),
            port=integer(env, "METRICS_PORT", DEFAULT_METRICS_PORT),
        )
