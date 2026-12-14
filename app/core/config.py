"""应用配置读取（数据库优先，环境变量兜底）。"""

from __future__ import annotations

import time
from functools import lru_cache
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict

# 官方 Telegram Bot API getFile 下载上限（留 0.5MB 缓冲）
TELEGRAM_CLOUD_DOWNLOAD_LIMIT_BYTES = int(19.5 * 1024 * 1024)

# 占位符：从 .env.example 直接复制而未修改的值不应被视为有效配置
TOKEN_PLACEHOLDERS = {
    "your_telegram_bot_token",
    "your_bot_token",
    "bot_token",
    "token",
}
CHANNEL_PLACEHOLDERS = {
    "@your_telegram_channel_or_your_id",
    "@your_channel",
    "your_channel",
    "channel_name",
}
PASSWORD_PLACEHOLDERS = {
    "your_secret_password",
    "your_password",
    "password",
    "change_me",
    "changeme",
    "your-password",
}
API_KEY_PLACEHOLDERS = {
    "your_picgo_api_key",
    "your_api_key",
    "api_key",
}

# 配置读取缓存：每个 HTTP 请求会多次读取配置，短 TTL 足以避免重复查询数据库，
# 同时保证保存配置后的生效延迟不超过 1 秒。
_SETTINGS_CACHE_TTL_SECONDS = 1.0
_settings_cache: tuple[float, dict[str, Any]] | None = None


class Settings(BaseSettings):
    """环境变量配置（同时支持项目根目录下的 .env 文件）。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    BOT_TOKEN: str | None = None
    CHANNEL_NAME: str | None = None
    PASS_WORD: str | None = None
    PICGO_API_KEY: str | None = None
    BASE_URL: str = "http://127.0.0.1:8000"
    MODE: str = "p"
    FILE_ROUTE: str = "/d/"
    # 可选：Telegram Local Bot API Server（--local）
    TELEGRAM_API_BASE: str | None = None
    TELEGRAM_FILE_BASE: str | None = None
    TELEGRAM_LOCAL_MODE: bool = False
    TELEGRAM_LOCAL_FILE_ROOT: str | None = None
    TELEGRAM_LOCAL_FILE_MOUNT: str | None = None
    TELEGRAM_LOCAL_MAX_FILE_SIZE: int = 2 * 1024 * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """获取环境变量配置（进程内缓存）。"""
    return Settings()


def invalidate_settings_cache() -> None:
    """清除生效配置缓存（保存配置后调用）。"""
    global _settings_cache
    _settings_cache = None


def _filter_placeholder(value: Any, placeholders: set[str]) -> str | None:
    """过滤空值与占位符，返回去除首尾空白的字符串。"""
    if value is None:
        return None
    value_str = str(value).strip()
    if not value_str or value_str.lower() in placeholders:
        return None
    return value_str


def _read_db_settings() -> dict:
    try:
        from .. import database

        return database.get_app_settings_from_db()
    except Exception:
        # 数据库尚未初始化或不可用时静默回退到环境变量
        return {}


def get_app_settings(*, force_refresh: bool = False) -> dict[str, Any]:
    """获取当前生效的应用设置（数据库优先，环境变量兜底）。

    返回字段：BOT_TOKEN、CHANNEL_NAME、PASS_WORD、PICGO_API_KEY、BASE_URL。
    占位符与空字符串会被过滤为 ``None``。
    """
    global _settings_cache

    now = time.monotonic()
    if not force_refresh and _settings_cache is not None:
        cached_at, cached_value = _settings_cache
        if now - cached_at < _SETTINGS_CACHE_TTL_SECONDS:
            return dict(cached_value)

    env = get_settings()
    db_settings = _read_db_settings()

    merged = {
        "BOT_TOKEN": _filter_placeholder(
            db_settings.get("BOT_TOKEN") or env.BOT_TOKEN, TOKEN_PLACEHOLDERS
        ),
        "CHANNEL_NAME": _filter_placeholder(
            db_settings.get("CHANNEL_NAME") or env.CHANNEL_NAME, CHANNEL_PLACEHOLDERS
        ),
        "PASS_WORD": _filter_placeholder(
            db_settings.get("PASS_WORD") or env.PASS_WORD, PASSWORD_PLACEHOLDERS
        ),
        "PICGO_API_KEY": _filter_placeholder(
            db_settings.get("PICGO_API_KEY") or env.PICGO_API_KEY, API_KEY_PLACEHOLDERS
        ),
        "BASE_URL": (db_settings.get("BASE_URL") or env.BASE_URL or "").strip()
        or "http://127.0.0.1:8000",
        "TELEGRAM_API_BASE": (
            db_settings.get("TELEGRAM_API_BASE") or env.TELEGRAM_API_BASE or ""
        ).strip()
        or None,
        "TELEGRAM_FILE_BASE": (
            db_settings.get("TELEGRAM_FILE_BASE") or env.TELEGRAM_FILE_BASE or ""
        ).strip()
        or None,
        "TELEGRAM_LOCAL_MODE": (
            bool(db_settings["TELEGRAM_LOCAL_MODE"])
            if db_settings.get("TELEGRAM_LOCAL_MODE") is not None
            else bool(env.TELEGRAM_LOCAL_MODE)
        ),
        "TELEGRAM_LOCAL_FILE_ROOT": (
            db_settings.get("TELEGRAM_LOCAL_FILE_ROOT")
            or env.TELEGRAM_LOCAL_FILE_ROOT
            or ""
        ).strip()
        or None,
        "TELEGRAM_LOCAL_FILE_MOUNT": (
            db_settings.get("TELEGRAM_LOCAL_FILE_MOUNT")
            or env.TELEGRAM_LOCAL_FILE_MOUNT
            or ""
        ).strip()
        or None,
        "TELEGRAM_LOCAL_MAX_FILE_SIZE": (
            db_settings["TELEGRAM_LOCAL_MAX_FILE_SIZE"]
            if db_settings.get("TELEGRAM_LOCAL_MAX_FILE_SIZE") is not None
            else env.TELEGRAM_LOCAL_MAX_FILE_SIZE
        ),
    }

    _settings_cache = (now, merged)
    return dict(merged)


def get_active_password() -> str | None:
    """返回当前生效的密码（可能是哈希，也可能是历史遗留的明文）。"""
    return get_app_settings().get("PASS_WORD")


def has_password_configured(settings: dict[str, Any] | None = None) -> bool:
    """是否已配置访问密码。"""
    current = settings if settings is not None else get_app_settings()
    return bool((current.get("PASS_WORD") or "").strip())


def get_telegram_endpoint_config() -> dict[str, Any]:
    """返回 Telegram Bot API 端点配置。

    默认使用官方云 API；设置 ``TELEGRAM_LOCAL_MODE=true`` 后切换到
    Local Bot API Server，并允许读取服务器本地文件（最大默认 2GB）。
    """
    current = get_app_settings()
    local_mode = bool(current.get("TELEGRAM_LOCAL_MODE"))

    api_base = current.get("TELEGRAM_API_BASE")
    file_base = current.get("TELEGRAM_FILE_BASE")
    if local_mode:
        api_base = api_base or "http://127.0.0.1:8081/bot"
        file_base = file_base or "http://127.0.0.1:8081/file/bot"

    local_root = current.get("TELEGRAM_LOCAL_FILE_ROOT")
    local_mount = current.get("TELEGRAM_LOCAL_FILE_MOUNT")

    return {
        "api_base": api_base,
        "file_base": file_base,
        "local_mode": local_mode,
        "local_file_root": local_root,
        "local_file_mount": local_mount or local_root,
        "local_max_size": int(
            current.get("TELEGRAM_LOCAL_MAX_FILE_SIZE") or 2 * 1024 * 1024 * 1024
        ),
    }
