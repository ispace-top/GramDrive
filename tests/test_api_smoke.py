"""HTTP 层冒烟测试：引导、登录、鉴权与分享页。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import database
from app.core.config import invalidate_settings_cache
from app.main import app


def test_welcome_login_and_auth_flow(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_URL", str(tmp_path / "api.db"))
    invalidate_settings_cache()
    database.init_db()

    with TestClient(app, follow_redirects=False) as client:
        # 未配置：强制进入引导页，公开接口也不放行
        assert client.get("/").status_code == 307
        assert client.get("/").headers["location"] == "/welcome"
        assert client.get("/welcome").status_code == 200
        assert client.get("/api/files").status_code == 307

        # 设置密码后需要登录
        assert client.post("/api/set-password", json={"password": "test1234"}).status_code == 200
        assert client.get("/api/files").status_code == 401
        assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401

        response = client.post("/api/auth/login", json={"password": "test1234"})
        assert response.status_code == 200
        assert "tgstate_session" in response.cookies

        assert client.get("/").status_code == 200
        assert client.get("/api/files").json() == []
        assert client.get("/api/stats/dashboard").status_code == 200

        app_config = client.get("/api/app-config").json()
        assert app_config["telegram"]["local_mode"] is False
        assert app_config["telegram"]["max_file_size"] > 0
        assert app_config["telegram"]["api_base"].startswith("https://")
        assert app_config["cfg"]["TELEGRAM_LOCAL_MODE"] is False
        assert app_config["cfg"]["TELEGRAM_LOCAL_MAX_FILE_SIZE"] == 2 * 1024 * 1024 * 1024

        saved = client.post(
            "/api/app-config/save",
            json={
                "TELEGRAM_API_BASE": "http://telegram-bot-api:8081/bot",
                "TELEGRAM_FILE_BASE": "http://telegram-bot-api:8081/file/bot",
                "TELEGRAM_LOCAL_MODE": True,
                "TELEGRAM_LOCAL_FILE_ROOT": "/var/lib/telegram-bot-api",
                "TELEGRAM_LOCAL_FILE_MOUNT": "/var/lib/telegram-bot-api",
                "TELEGRAM_LOCAL_MAX_FILE_SIZE": 1073741824,
            },
        )
        assert saved.status_code == 200
        saved_cfg = client.get("/api/app-config").json()["cfg"]
        assert saved_cfg["TELEGRAM_LOCAL_MODE"] is True
        assert saved_cfg["TELEGRAM_API_BASE"] == "http://telegram-bot-api:8081/bot"
        assert saved_cfg["TELEGRAM_LOCAL_MAX_FILE_SIZE"] == 1073741824

        # 分享页：未知 ID 返回带模板的 404，而不是 500
        response = client.get("/share/unknown")
        assert response.status_code == 404
        assert "请求无法完成" in response.text

        # 标签读写
        short_id = database.add_file_metadata("a.txt", "1:a", 10, "text/plain")
        file_id = database.get_file_by_id(short_id)["file_id"]
        assert (
            client.post("/api/tags/add", json={"file_id": file_id, "tag": "Work"}).status_code
            == 200
        )
        assert client.get(f"/api/tags/file/{file_id}").json()["tags"] == ["work"]

        # 登出后接口再次要求登录
        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/files").status_code == 401
