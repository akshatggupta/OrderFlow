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


class MissingSettingError(RuntimeError):
    """A required environment variable is unset or empty."""

    def __init__(self, name: str) -> None:
        super().__init__(f"Environment variable {name} is required. See .env.example.")


def require(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise MissingSettingError(name)
    return value


def optional(env: Mapping[str, str], name: str, default: str) -> str:
    return env.get(name, "").strip() or default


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
