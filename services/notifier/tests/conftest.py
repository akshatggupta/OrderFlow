"""A small HTTP server that stands in for Telegram."""

import asyncio
import json
from collections.abc import AsyncIterator

import pytest

from orderflow.notifier.config import TelegramSettings

TOKEN = "123456:SECRET-token"


class FakeTelegram:
    def __init__(self) -> None:
        self.url = ""
        self.paths: list[str] = []
        self.messages: list[dict] = []
        # What to answer next: (status, body), or None to never answer. Then it is always ok.
        self.answers: list[tuple[int, object] | None] = []

    @property
    def settings(self) -> TelegramSettings:
        return TelegramSettings(TOKEN, "42", self.url)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while head := await self._read_head(reader):
                request_line, headers = head
                body = await reader.readexactly(int(headers["content-length"]))
                self.paths.append(request_line.split()[1])
                self.messages.append(json.loads(body))
                answer = self.answers.pop(0) if self.answers else (200, {"ok": True})
                if answer is None:
                    await asyncio.sleep(3600)
                status, content = answer
                payload = content if isinstance(content, bytes) else json.dumps(content).encode()
                writer.write(
                    f"HTTP/1.1 {status} Fake\r\nContent-Length: {len(payload)}\r\n\r\n".encode()
                    + payload
                )
        finally:
            writer.close()

    @staticmethod
    async def _read_head(reader: asyncio.StreamReader) -> tuple[str, dict[str, str]] | None:
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
        except (asyncio.IncompleteReadError, ConnectionError):
            return None  # the client closed the connection
        request_line, *lines = head.strip().split("\r\n")
        return request_line, {
            name.lower(): value for name, value in (line.split(": ", 1) for line in lines)
        }


@pytest.fixture
async def fake_telegram() -> AsyncIterator[FakeTelegram]:
    fake = FakeTelegram()
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    fake.url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    yield fake
    server.close()
