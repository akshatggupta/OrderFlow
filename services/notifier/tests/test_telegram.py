import asyncio
import logging
import traceback

import pytest

from orderflow.notifier import telegram
from orderflow.notifier.telegram import RateLimited, Refused, Telegram, Unavailable

TOKEN = "123456:SECRET-token"


async def send(fake_telegram, text="hello"):
    async with Telegram(fake_telegram.settings) as channel:
        await channel.send(text)


async def test_a_message_is_posted_to_the_chat(fake_telegram):
    await send(fake_telegram, "50 < 60 & *rising*")

    assert fake_telegram.paths == [f"/bot{TOKEN}/sendMessage"]
    assert fake_telegram.messages == [{"chat_id": "42", "text": "50 < 60 & *rising*"}]


@pytest.mark.parametrize(
    ("status", "description"),
    [(400, "Bad Request: chat not found"), (401, "Unauthorized"), (403, "Forbidden")],
)
async def test_errors_that_cannot_succeed_are_refused(fake_telegram, status, description):
    fake_telegram.answers = [(status, {"ok": False, "description": description})]

    with pytest.raises(Refused, match=f"{status} {description}"):
        await send(fake_telegram)


@pytest.mark.parametrize(
    "answer",
    [
        (500, {"ok": False, "description": "Internal"}),
        (502, b"<html>Bad gateway</html>"),
        (200, b"<html>Please log in to this network</html>"),
        (200, {"ok": False}),
        (200, []),
    ],
)
async def test_other_errors_can_succeed_later(fake_telegram, answer):
    fake_telegram.answers = [answer]

    with pytest.raises(Unavailable):
        await send(fake_telegram)


@pytest.mark.parametrize(
    ("body", "wait"),
    [
        ({"ok": False, "parameters": {"retry_after": 7}}, 7),
        ({"ok": False, "parameters": {}}, 30),
        ({"ok": False, "parameters": {"retry_after": "soon"}}, 30),
        (b"slow down", 30),
    ],
)
async def test_a_rate_limit_says_how_long_to_wait(fake_telegram, body, wait):
    fake_telegram.answers = [(429, body)]

    with pytest.raises(RateLimited) as error:
        await send(fake_telegram)
    assert error.value.retry_after_s == wait


async def test_a_silent_server_does_not_block_for_long(fake_telegram, monkeypatch):
    monkeypatch.setattr(telegram, "_TIMEOUT_S", 0.2)
    fake_telegram.answers = [None]

    async with asyncio.timeout(2):
        with pytest.raises(Unavailable, match="Timeout"):
            await send(fake_telegram)


@pytest.mark.parametrize("answer", [(200, {"ok": True}), (401, {}), (500, {}), None, "refused"])
async def test_the_token_is_never_logged_or_raised(fake_telegram, monkeypatch, caplog, answer):
    caplog.set_level(logging.DEBUG)  # the root logger, so every library may speak
    fake_telegram.answers = [answer]
    if answer is None:
        monkeypatch.setattr(telegram, "_TIMEOUT_S", 0.2)
    if answer == "refused":
        fake_telegram.url = "http://127.0.0.1:1"

    error_text = ""
    try:
        await send(fake_telegram)
    except (Refused, Unavailable):
        error_text = traceback.format_exc()

    assert bool(error_text) == (answer != (200, {"ok": True}))
    assert "SECRET" not in error_text
    assert "SECRET" not in caplog.text
