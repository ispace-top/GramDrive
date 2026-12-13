"""下载加速器与 Telegram 下载链接测试。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx
import pytest
import telegram

from app.services.download_accelerator import DownloadAccelerator
from app.services.telegram_service import TelegramService, reset_telegram_service

DATA = bytes(range(256)) * 2000  # 512000 字节


def _parse_range(headers: dict[bytes, bytes]) -> tuple[int, int] | None:
    raw = headers.get(b"range")
    if not raw:
        return None
    value = raw.decode()
    start_str, end_str = value.split("=", 1)[1].split("-", 1)
    start = int(start_str)
    end = int(end_str) if end_str else len(DATA) - 1
    return start, min(end, len(DATA) - 1)


class RangeApp:
    """最小 ASGI 应用：支持 Range，返回 206。"""

    async def __call__(self, scope, receive, send):
        start, end = _parse_range(dict(scope["headers"]))
        body = DATA[start : end + 1] if start is not None else DATA
        status = 206 if start is not None else 200
        headers = [(b"content-type", b"application/octet-stream")]
        if start is not None:
            headers.append((b"content-range", f"bytes {start}-{end}/{len(DATA)}".encode()))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})


class NoRangeApp(RangeApp):
    """始终返回 200，忽略 Range。"""

    async def __call__(self, scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/octet-stream")],
            }
        )
        await send({"type": "http.response.body", "body": DATA})


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app))


def test_accelerated_stream_matches_source():
    async def run():
        async with _client(RangeApp()) as client:
            accelerator = DownloadAccelerator(client, thread_count=4)
            assert await accelerator.probe("http://test/file", len(DATA)) == len(DATA)
            chunks = [chunk async for chunk in accelerator.stream("http://test/file", len(DATA))]
        return b"".join(chunks)

    assert asyncio.run(run()) == DATA


def test_probe_returns_none_without_range_support():
    async def run():
        async with _client(NoRangeApp()) as client:
            accelerator = DownloadAccelerator(client, thread_count=4)
            return await accelerator.probe("http://test/file", len(DATA))

    assert asyncio.run(run()) is None


def test_single_thread_falls_back_to_one_part():
    async def run():
        async with _client(RangeApp()) as client:
            accelerator = DownloadAccelerator(client, thread_count=1)
            chunks = [chunk async for chunk in accelerator.stream("http://test/file", len(DATA))]
        return b"".join(chunks)

    assert asyncio.run(run()) == DATA


@pytest.fixture
def fake_bot(monkeypatch):
    async def fake_get_file(self, file_id):
        return SimpleNamespace(file_path="documents/file_1.pdf")

    monkeypatch.setattr(telegram.Bot, "get_file", fake_get_file)


def test_download_url_is_absolute(fake_bot):
    reset_telegram_service()
    service = TelegramService(bot_token="123:token", channel_name="@channel")
    url = asyncio.run(service.get_download_url("file-id"))
    assert url == "https://api.telegram.org/file/bot123:token/documents/file_1.pdf"


def test_download_url_uses_cache(fake_bot, monkeypatch):
    reset_telegram_service()
    calls = {"count": 0}
    original = telegram.Bot.get_file

    async def counting_get_file(self, file_id):
        calls["count"] += 1
        return await original(self, file_id)

    monkeypatch.setattr(telegram.Bot, "get_file", counting_get_file)

    service = TelegramService(bot_token="123:token", channel_name="@channel")
    first = asyncio.run(service.get_download_url("file-id"))
    second = asyncio.run(service.get_download_url("file-id"))

    assert first == second
    assert calls["count"] == 1
