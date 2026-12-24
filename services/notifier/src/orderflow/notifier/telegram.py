"""Sends messages through a Telegram bot.

The bot token is part of every request URL. An httpx error or log line can contain the URL, so
neither may leave this module.
"""

import asyncio
import logging
from typing import Self

import httpx

from orderflow.notifier.config import TelegramSettings

# For the whole request. Other alerts wait behind this one.
_TIMEOUT_S = 10
# If Telegram limits us without saying for how long.
_DEFAULT_RETRY_AFTER_S = 30

# httpx logs the URL of every request at INFO.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)


class Refused(Exception):
    """Telegram will never accept this request."""


class Unavailable(Exception):
    """The same request can succeed later."""


class RateLimited(Unavailable):
    """No message can be sent for `retry_after_s` seconds."""

    def __init__(self, retry_after_s: float) -> None:
        super().__init__(f"Telegram asked to wait {retry_after_s:g} s")
        self.retry_after_s = retry_after_s


class Telegram:
    def __init__(self, settings: TelegramSettings) -> None:
        self._url = f"{settings.url}/bot{settings.bot_token}/sendMessage"
        self._chat_id = settings.chat_id
        self._http = httpx.AsyncClient(timeout=_TIMEOUT_S)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self._http.aclose()

    async def send(self, text: str) -> None:
        """Returns once Telegram has accepted the message. Raises Refused or Unavailable."""
        try:
            async with asyncio.timeout(_TIMEOUT_S):
                response = await self._http.post(
                    self._url, json={"chat_id": self._chat_id, "text": text}
                )
        except (httpx.RequestError, TimeoutError) as error:
            raise Unavailable(type(error).__name__) from None
        _check(response)


def _check(response: httpx.Response) -> None:
    status = response.status_code
    answer = _answer(response)
    if status == httpx.codes.OK and answer.get("ok") is True:
        return
    problem = f"{status} {answer.get('description', 'without a description')}"
    if status == httpx.codes.TOO_MANY_REQUESTS:
        raise RateLimited(_retry_after(answer))
    if response.is_client_error:
        raise Refused(f"{problem}. Check TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID")
    raise Unavailable(problem)


def _answer(response: httpx.Response) -> dict:
    """Telegram always answers with a JSON object. A proxy in between may not."""
    try:
        answer = response.json()
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def _retry_after(answer: dict) -> float:
    match answer:
        case {"parameters": {"retry_after": int() | float() as seconds}} if seconds > 0:
            return seconds
    return _DEFAULT_RETRY_AFTER_S
