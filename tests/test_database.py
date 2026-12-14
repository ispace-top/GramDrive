"""数据库层测试（使用临时 SQLite 文件）。"""

from __future__ import annotations

import pytest

from app import database


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_URL", str(tmp_path / "test.db"))
    database.init_db()
    return database


def _add(db, name="a.txt", file_id="1:abc", size=100, mime="text/plain"):
    return db.add_file_metadata(name, file_id, size, mime)


def test_add_and_lookup(db):
    short_id = _add(db)
    assert len(short_id) == 6

    by_short = db.get_file_by_id(short_id)
    by_file_id = db.get_file_by_id("1:abc")

    assert by_short["filename"] == "a.txt"
    assert by_file_id["short_id"] == short_id
    # 本地优先与缩略图依赖这些字段
    assert "local_path" in by_short
    assert by_short["mime_type"] == "text/plain"
    assert by_short["download_status"]["status"] == "pending"


def test_duplicate_file_id_returns_existing_short_id(db):
    first = _add(db)
    second = _add(db, name="renamed.txt")
    assert first == second
    assert len(db.get_all_files(local_only=False)) == 1


def test_invalid_file_id_lookup(db):
    assert db.get_file_by_id("missing") is None


def test_search_escapes_like_wildcards(db):
    _add(db, name="100%_done.txt", file_id="1:a")
    _add(db, name="100Xdone.txt", file_id="2:b")

    results = db.get_all_files(local_only=False, search="%_")
    assert [item["filename"] for item in results] == ["100%_done.txt"]

    assert db.get_all_files(local_only=False, search="100") != []


def test_category_filter(db):
    _add(db, name="a.jpg", file_id="1:a", mime="image/jpeg")
    _add(db, name="b.mp4", file_id="2:b", mime="video/mp4")
    _add(db, name="c.pdf", file_id="3:c", mime="application/pdf")
    _add(db, name="d.bin", file_id="4:d", mime="application/octet-stream")

    images = db.get_all_files(category="image", local_only=False)
    assert [item["filename"] for item in images] == ["a.jpg"]

    documents = db.get_all_files(category="文档", local_only=False)
    assert [item["filename"] for item in documents] == ["c.pdf"]

    others = db.get_all_files(category="other", local_only=False)
    assert [item["filename"] for item in others] == ["d.bin"]


def test_download_status_lifecycle(db):
    short_id = _add(db)
    file_id = db.get_file_by_id(short_id)["file_id"]

    db.update_local_path(file_id, "__downloading_1")
    status = db.get_file_by_id(short_id)["download_status"]
    assert status["status"] == "downloading"

    db.update_local_path(file_id, "__error_download_failed")
    db.increment_retry_count(file_id)
    status = db.get_file_by_id(short_id)["download_status"]
    assert status["status"] == "retrying"
    assert status["retry_count"] == 1

    db.update_local_path(file_id, "image/2026-01-01/a.txt")
    status = db.get_file_by_id(short_id)["download_status"]
    assert status["status"] == "completed"
    assert db.get_file_by_id(short_id)["retry_count"] == 0


def test_local_only_filter(db):
    first = _add(db, file_id="1:a")
    _add(db, name="b.txt", file_id="2:b")

    db.update_local_path(db.get_file_by_id(first)["file_id"], "text/a.txt")

    local_files = db.get_all_files(local_only=True)
    assert len(local_files) == 1
    assert local_files[0]["filename"] == "a.txt"


def test_tags_are_removed_with_file(db):
    short_id = _add(db)
    file_id = db.get_file_by_id(short_id)["file_id"]

    assert db.add_file_tag(file_id, " Work ")
    assert not db.add_file_tag(file_id, "work")
    assert db.get_file_tags(file_id) == ["work"]
    assert db.get_all_tags() == [{"tag": "work", "count": 1}]

    db.delete_file_metadata(file_id)
    assert db.get_file_tags(file_id) == []


def test_delete_by_message_id(db):
    _add(db, file_id="42:abc")
    assert db.delete_file_by_message_id(42) == "42:abc"
    assert db.get_file_by_id("42:abc") is None


def test_settings_roundtrip_keeps_disabled_auto_download(db):
    settings = db.get_app_settings_from_db()
    settings.update(
        {
            "BOT_TOKEN": "123:token",
            "CHANNEL_NAME": "@channel",
            "AUTO_DOWNLOAD_ENABLED": False,
            "DOWNLOAD_MAX_RETRIES": 7,
            "DOWNLOAD_THREADS": 6,
            "TELEGRAM_API_BASE": "http://telegram-bot-api:8081/bot",
            "TELEGRAM_FILE_BASE": "http://telegram-bot-api:8081/file/bot",
            "TELEGRAM_LOCAL_MODE": True,
            "TELEGRAM_LOCAL_FILE_ROOT": "/var/lib/telegram-bot-api",
            "TELEGRAM_LOCAL_FILE_MOUNT": "/var/lib/telegram-bot-api",
            "TELEGRAM_LOCAL_MAX_FILE_SIZE": 1073741824,
        }
    )
    db.save_app_settings_to_db(settings)

    stored = db.get_app_settings_from_db()
    assert stored["AUTO_DOWNLOAD_ENABLED"] is False
    assert stored["DOWNLOAD_MAX_RETRIES"] == 7
    assert stored["DOWNLOAD_THREADS"] == 6
    assert stored["TELEGRAM_LOCAL_MODE"] is True
    assert stored["TELEGRAM_API_BASE"] == "http://telegram-bot-api:8081/bot"
    assert stored["TELEGRAM_LOCAL_MAX_FILE_SIZE"] == 1073741824

    # 重新初始化不应覆盖用户的开关（历史 bug：启动时强制置为 1）
    db.init_db()
    assert db.get_app_settings_from_db()["AUTO_DOWNLOAD_ENABLED"] is False


def test_session_lifecycle(db):
    db.create_session("session-1")
    assert db.get_session("session-1") is not None

    assert db.delete_session("session-1") is True
    assert db.get_session("session-1") is None
    assert db.delete_session("session-1") is False


def test_cleanup_expired_sessions(db):
    db.create_session("expired", expires_in_hours=-1)
    db.create_session("alive")
    assert db.cleanup_expired_sessions() == 1
    assert db.get_session("expired") is None
    assert db.get_session("alive") is not None


def test_statistics(db):
    short_id = _add(db)
    file_id = db.get_file_by_id(short_id)["file_id"]
    db.update_local_path(file_id, "text/a.txt")
    db.increment_download_count(file_id)

    stats = db.get_statistics()
    assert stats["total_files"] == 1
    assert stats["local_files_count"] == 1
    assert stats["total_downloads"] == 1
    assert stats["top_downloads"][0]["filename"] == "a.txt"


def test_clear_error_markers(db):
    short_id = _add(db)
    file_id = db.get_file_by_id(short_id)["file_id"]
    db.update_local_path(file_id, "__error_x")

    assert db.clear_error_markers() == 1
    assert db.get_file_by_id(short_id)["local_path"] is None
