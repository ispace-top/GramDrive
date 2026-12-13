"""Bot 消息处理测试。"""

import asyncio
import time

from telegram import Update

from app import database
from app.bot_handler import BOT_API_DOWNLOAD_LIMIT_BYTES, handle_new_file

CHANNEL_ID = -1001234567890


def _document_update(file_name: str, file_size: int) -> dict:
    return {
        "update_id": 1,
        "channel_post": {
            "message_id": 42,
            "date": int(time.time()),
            "chat": {"id": CHANNEL_ID, "type": "channel", "title": "test"},
            "document": {
                "file_id": "test-file-id",
                "file_unique_id": "unique-1",
                "file_name": file_name,
                "file_size": file_size,
                "mime_type": "video/mp4",
            },
        },
    }


def test_skips_files_above_bot_api_download_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_URL", str(tmp_path / "bot.db"))
    database.init_db()
    database.save_app_settings_to_db(
        {**database.get_app_settings_from_db(), "CHANNEL_NAME": str(CHANNEL_ID)}
    )

    update = Update.de_json(
        _document_update("too-large.mp4", BOT_API_DOWNLOAD_LIMIT_BYTES + 1), None
    )
    asyncio.run(handle_new_file(update, None))

    assert database.get_all_files(local_only=False) == []


def test_registers_small_files(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_URL", str(tmp_path / "bot.db"))
    database.init_db()
    database.save_app_settings_to_db(
        {**database.get_app_settings_from_db(), "CHANNEL_NAME": str(CHANNEL_ID)}
    )

    update = Update.de_json(_document_update("small.mp4", 1024), None)
    asyncio.run(handle_new_file(update, None))

    files = database.get_all_files(local_only=False)
    assert [(item["filename"], item["filesize"]) for item in files] == [("small.mp4", 1024)]
