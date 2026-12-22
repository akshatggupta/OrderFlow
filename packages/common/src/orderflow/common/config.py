"""Settings read from the environment.

Each service declares its own settings and builds them from these helpers, so a service only
asks for the variables it uses.
"""

import os
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Self
from urllib.parse import urlsplit

DEFAULT_NATS_URL = "nats://127.0.0.1:4222"
SERVICE_USER = "svc"
DEFAULT_METRICS_HOST = "127.0.0.1"
DEFAULT_METRICS_PORT = 9100
MAX_PORT = 65535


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


def port(env: Mapping[str, str], name: str, default: int) -> int:
    value = optional(env, name, str(default))
    if not value.isdecimal() or int(value) > MAX_PORT:
        raise SettingError(name, f"must be a port number, not {value!r}")
    return int(value)


def url(env: Mapping[str, str], name: str, default: str, schemes: Collection[str]) -> str:
    """The value is left out of the error, because a URL can contain a password."""
    value = optional(env, name, default)
    try:
        parts = urlsplit(value)
        usable = parts.scheme in schemes and parts.hostname and parts.port != 0
    except ValueError:  # the port is not a number, or out of range
        usable = False
    if not usable:
        raise SettingError(name, f"must be a URL such as {default}")
    return value


@dataclass(frozen=True, slots=True)
class NatsSettings:
    url: str
    password: str = field(repr=False)
    user: str = SERVICE_USER

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> Self:
        return cls(
            url=url(env, "NATS_URL", DEFAULT_NATS_URL, schemes=("nats", "tls")),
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
            port=port(env, "METRICS_PORT", DEFAULT_METRICS_PORT),
        )
