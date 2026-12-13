"""Local Bot API Server 模式测试（不依赖真实 Telegram）。"""

from __future__ import annotations

import asyncio
import hashlib
import time
from types import SimpleNamespace

import httpx
import telegram
from telegram import Update

from app import database
from app.bot_handler import handle_new_file
from app.services.download_service import DownloadService
from app.services.telegram_service import TelegramService


def _fake_get_file(mapping: dict[str, str]):
    async def fake_get_file(self, file_id):  # noqa: ANN001
        return SimpleNamespace(file_path=mapping[file_id])

    return fake_get_file


def test_local_path_mapping_and_manifest(tmp_path, monkeypatch):
    server_root = tmp_path / "server"
    mount_root = tmp_path / "mount"
    (server_root / "documents").mkdir(parents=True)
    (mount_root / "documents").mkdir(parents=True)

    manifest = server_root / "documents" / "big.manifest"
    manifest.write_text(
        "tgstate-blob\nbig.bin\n1:chunk-a\n2:chunk-b\n", encoding="utf-8"
    )
    chunk_a = server_root / "documents" / "chunk-a"
    chunk_b = server_root / "documents" / "chunk-b"
    chunk_a.write_bytes(b"A" * 100)
    chunk_b.write_bytes(b"B" * 50)

    (mount_root / "documents" / "big.manifest").write_text(
        "tgstate-blob\nbig.bin\n1:chunk-a\n2:chunk-b\n", encoding="utf-8"
    )
    (mount_root / "documents" / "chunk-a").write_bytes(b"A" * 100)
    (mount_root / "documents" / "chunk-b").write_bytes(b"B" * 50)

    mapping = {
        "manifest": str(manifest),
        "chunk-a": str(chunk_a),
        "chunk-b": str(chunk_b),
    }
    monkeypatch.setattr(telegram.Bot, "get_file", _fake_get_file(mapping))

    service = TelegramService(
        "123:token",
        "@channel",
        local_mode=True,
        local_file_root=str(server_root),
        local_file_mount=str(mount_root),
    )

    async def run():
        async with httpx.AsyncClient() as client:
            source = await service.get_download_url("manifest")
            assert source == str(mount_root / "documents" / "big.manifest")
            sources = await service.get_download_sources(client, "manifest")
            assert sources == [
                str(mount_root / "documents" / "chunk-a"),
                str(mount_root / "documents" / "chunk-b"),
            ]

    asyncio.run(run())


def test_local_mode_ingests_large_forwarded_file(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_URL", str(tmp_path / "bot.db"))
    database.init_db()
    database.save_app_settings_to_db(
        {**database.get_app_settings_from_db(), "CHANNEL_NAME": "1217089572"}
    )
    monkeypatch.setattr(
        "app.bot_handler.get_telegram_endpoint_config",
        lambda: {"local_mode": True, "local_max_size": 2 * 1024**3},
    )

    payload = {
        "update_id": 1,
        "message": {
            "message_id": 99,
            "date": int(time.time()),
            "chat": {"id": 1217089572, "type": "private", "first_name": "Tester"},
            "document": {
                "file_id": "large-local",
                "file_unique_id": "large-local-unique",
                "file_name": "forwarded.mp4",
                "file_size": 279 * 1024 * 1024,
                "mime_type": "video/mp4",
            },
        },
    }
    asyncio.run(handle_new_file(Update.de_json(payload, None), None))

    files = database.get_all_files(local_only=False)
    assert [(item["filename"], item["filesize"]) for item in files] == [
        ("forwarded.mp4", 279 * 1024 * 1024)
    ]


def test_download_service_copies_local_source(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_URL", str(tmp_path / "download.db"))
    database.init_db()
    short_id = database.add_file_metadata(
        "copied.bin", "1:local", 18, "application/octet-stream"
    )
    file_info = database.get_file_by_id(short_id)

    source = tmp_path / "source.bin"
    payload = b"local-file-content"
    source.write_bytes(payload)
    download_dir = tmp_path / "downloads"

    service = DownloadService(
        telegram_service=SimpleNamespace(),
        http_client=httpx.AsyncClient(),
    )
    settings = {"download_dir": str(download_dir), "max_retries": 5}

    async def fake_url(file_id):  # noqa: ANN001
        return str(source)

    service.telegram_service.get_download_url = fake_url

    async def run():
        try:
            await service._download_one(file_info, settings)
        finally:
            await service.http_client.aclose()

    asyncio.run(run())

    files = list((download_dir / "other").rglob("copied.bin"))
    assert len(files) == 1
    assert hashlib.sha256(files[0].read_bytes()).hexdigest() == hashlib.sha256(payload).hexdigest()


def test_create_bot_app_uses_local_endpoints(monkeypatch):
    monkeypatch.setattr(
        "app.bot_handler.get_telegram_endpoint_config",
        lambda: {
            "local_mode": True,
            "api_base": "http://telegram-bot-api:8081/bot",
            "file_base": "http://telegram-bot-api:8081/file/bot",
        },
    )
    from app.bot_handler import create_bot_app

    application = create_bot_app({"BOT_TOKEN": "123:test"})
    assert application.bot.local_mode is True
    assert application.bot.base_url == "http://telegram-bot-api:8081/bot123:test"
    assert application.bot.base_file_url == "http://telegram-bot-api:8081/file/bot123:test"
