"""使用本地 Mock Bot API 启动真实 python-telegram-bot 轮询。

不依赖真实的 BOT_TOKEN，验证 getMe / deleteWebhook / getUpdates 轮询、
频道消息入库以及优雅停机流程。
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram.ext import Application, MessageHandler, filters

import app.core.http_client as http_client_module
from app import database
from app.bot_handler import handle_deleted_message, handle_get_reply, handle_new_file

CHANNEL_ID = -1001234567890
TOKEN = "123456:test-token"


class _MockBotApiHandler(BaseHTTPRequestHandler):
    updates_served = 0

    def log_message(self, *args):  # noqa: ANN002 - 静默测试服务器日志
        return

    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler 接口
        self.rfile.read(int(self.headers.get("content-length", 0)))
        endpoint = self.path.rsplit("/", 1)[-1]

        if endpoint == "getMe":
            result = {
                "id": 123,
                "is_bot": True,
                "first_name": "Test",
                "username": "test_bot",
            }
        elif endpoint == "getUpdates":
            if _MockBotApiHandler.updates_served == 0:
                _MockBotApiHandler.updates_served += 1
                result = [_build_update()]
            else:
                result = []
        elif endpoint in ("deleteWebhook", "setWebhook", "close"):
            result = True
        elif endpoint == "sendMessage":
            result = {
                "message_id": 1,
                "date": int(time.time()),
                "chat": {"id": CHANNEL_ID, "type": "channel"},
            }
        else:
            result = True

        body = json.dumps({"ok": True, "result": result}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _build_update() -> dict:
    return {
        "update_id": 1001,
        "channel_post": {
            "message_id": 77,
            "date": int(time.time()),
            "chat": {"id": CHANNEL_ID, "type": "channel", "title": "test"},
            "document": {
                "file_id": "poll-file-id",
                "file_unique_id": "unique-1",
                "file_name": "poll.txt",
                "file_size": 3,
                "mime_type": "text/plain",
            },
        },
    }


def test_bot_polling_ingests_channel_post(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_URL", str(tmp_path / "bot.db"))
    database.init_db()
    database.save_app_settings_to_db(
        {**database.get_app_settings_from_db(), "CHANNEL_NAME": str(CHANNEL_ID)}
    )

    _MockBotApiHandler.updates_served = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockBotApiHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}/bot{TOKEN}"

    def fake_create_bot_app(settings: dict) -> Application:  # noqa: ARG001
        application = (
            Application.builder()
            .token(TOKEN)
            .base_url(base_url)
            .base_file_url(f"{base_url}/file")
            .build()
        )
        application.add_handler(
            MessageHandler(filters.TEXT & (~filters.COMMAND) & filters.REPLY, handle_get_reply)
        )
        application.add_handler(
            MessageHandler(
                (filters.UpdateType.MESSAGE | filters.UpdateType.CHANNEL_POST)
                & (filters.Document.ALL | filters.PHOTO | filters.VIDEO | filters.AUDIO),
                handle_new_file,
            ),
            group=0,
        )
        application.add_handler(
            MessageHandler(filters.UpdateType.EDITED_MESSAGE, handle_deleted_message), group=1
        )
        return application

    monkeypatch.setattr(http_client_module, "create_bot_app", fake_create_bot_app)

    class FakeApp:
        def __init__(self):
            self.state = type("State", (), {})()

    async def run() -> None:
        app = FakeApp()
        app.state.settings_lock = asyncio.Lock()
        await http_client_module._start_bot(
            app, {"BOT_TOKEN": TOKEN, "CHANNEL_NAME": str(CHANNEL_ID)}
        )
        try:
            assert app.state.bot_ready is True
            for _ in range(30):
                if database.get_all_files(local_only=False):
                    break
                await asyncio.sleep(0.1)

            files = database.get_all_files(local_only=False)
            assert [(item["filename"], item["file_id"]) for item in files] == [
                ("poll.txt", "77:poll-file-id")
            ]
        finally:
            await http_client_module._stop_bot(app)
            server.shutdown()

        assert app.state.bot_app is None
        assert app.state.bot_ready is False

    asyncio.run(run())
