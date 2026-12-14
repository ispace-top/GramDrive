"""应用配置的读取、保存、应用与验证。"""

from __future__ import annotations

import asyncio
import contextlib
import secrets

import telegram
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from telegram.request import HTTPXRequest

from .. import database
from ..core.config import (
    TELEGRAM_CLOUD_DOWNLOAD_LIMIT_BYTES,
    get_app_settings,
    get_telegram_endpoint_config,
    invalidate_settings_cache,
)
from ..core.http_client import apply_runtime_settings
from ..core.logging_config import get_logger
from ..core.security import hash_password, is_password_hash
from ..core.utils import format_size
from .auth import COOKIE_NAME, SESSION_TTL_HOURS
from .common import http_error

router = APIRouter()
logger = get_logger(__name__)

VERIFY_TIMEOUT = 10.0


class PasswordRequest(BaseModel):
    password: str


class AppConfigRequest(BaseModel):
    BOT_TOKEN: str | None = None
    CHANNEL_NAME: str | None = None
    PASS_WORD: str | None = None
    BASE_URL: str | None = None
    PICGO_API_KEY: str | None = None
    DOWNLOAD_THREADS: int | None = Field(default=None, ge=1, le=16)
    TELEGRAM_API_BASE: str | None = None
    TELEGRAM_FILE_BASE: str | None = None
    TELEGRAM_LOCAL_MODE: bool | None = None
    TELEGRAM_LOCAL_FILE_ROOT: str | None = None
    TELEGRAM_LOCAL_FILE_MOUNT: str | None = None
    TELEGRAM_LOCAL_MAX_FILE_SIZE: int | None = Field(default=None, ge=1024 * 1024)


def _is_valid_channel(value: str) -> bool:
    """接受 @username、-100... 频道/群组 ID，以及纯数字用户 ID。"""
    if value.startswith("@"):
        return len(value) > 1 and " " not in value
    if value.startswith("-100"):
        return value[4:].isdigit()
    return value.isdigit() and not value.startswith("0")


def _validate_config(cfg: dict) -> None:
    token = (cfg.get("BOT_TOKEN") or "").strip()
    if token and (":" not in token or len(token) < 20):
        raise http_error(400, "BOT_TOKEN 格式不正确", code="invalid_bot_token")

    channel = (cfg.get("CHANNEL_NAME") or "").strip()
    if channel and not _is_valid_channel(channel):
        raise http_error(
            400,
            "CHANNEL_NAME 格式不正确（@username、-100... 群组/频道 ID，或纯数字用户 ID）",
            code="invalid_channel",
        )

    base_url = (cfg.get("BASE_URL") or "").strip()
    if base_url and not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise http_error(400, "BASE_URL 必须以 http:// 或 https:// 开头", code="invalid_base_url")

    for key, label in (
        ("TELEGRAM_API_BASE", "Telegram API Base"),
        ("TELEGRAM_FILE_BASE", "Telegram File Base"),
    ):
        value = (cfg.get(key) or "").strip()
        if value and not (value.startswith("http://") or value.startswith("https://")):
            raise http_error(400, f"{label} 必须以 http:// 或 https:// 开头", code="invalid_telegram_url")

    for key, label in (
        ("TELEGRAM_LOCAL_FILE_ROOT", "本地 Bot API 文件根目录"),
        ("TELEGRAM_LOCAL_FILE_MOUNT", "本地 Bot API 文件挂载目录"),
    ):
        value = (cfg.get(key) or "").strip()
        if value and not value.startswith("/"):
            raise http_error(400, f"{label} 必须是绝对路径", code="invalid_local_path")


def _merge_config(existing: dict, incoming: dict) -> dict:
    merged = dict(existing)
    for key, value in incoming.items():
        if value is None:
            continue
        merged[key] = value.strip() if isinstance(value, str) else value
    return merged


def _validate_incoming_password(payload: AppConfigRequest) -> None:
    """仅校验本次提交的明文密码，避免历史短密码阻塞其他配置保存。"""
    password = (payload.PASS_WORD or "").strip()
    if password and not is_password_hash(password) and len(password) < 4:
        raise http_error(400, "密码至少需要 4 个字符", code="password_too_short")


def _hash_incoming_password(merged: dict) -> None:
    """把明文密码替换为哈希，已哈希的值保持原样。"""
    password = (merged.get("PASS_WORD") or "").strip()
    if password and not is_password_hash(password):
        merged["PASS_WORD"] = hash_password(password)


def _secure_cookie(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


@router.get("/api/app-config")
async def get_app_config(request: Request):
    cfg = get_app_settings()
    db_settings = database.get_app_settings_from_db()
    endpoint = get_telegram_endpoint_config()
    local_mode = bool(endpoint["local_mode"])
    max_file_size = (
        endpoint["local_max_size"] if local_mode else TELEGRAM_CLOUD_DOWNLOAD_LIMIT_BYTES
    )
    return {
        "status": "ok",
        "cfg": {
            "BOT_TOKEN_SET": bool(cfg.get("BOT_TOKEN")),
            "CHANNEL_NAME": cfg.get("CHANNEL_NAME") or "",
            "PASS_WORD_SET": bool(cfg.get("PASS_WORD")),
            "BASE_URL": cfg.get("BASE_URL") or "",
            "PICGO_API_KEY_SET": bool(cfg.get("PICGO_API_KEY")),
            "DOWNLOAD_THREADS": db_settings.get("DOWNLOAD_THREADS") or 3,
            "TELEGRAM_API_BASE": cfg.get("TELEGRAM_API_BASE") or "",
            "TELEGRAM_FILE_BASE": cfg.get("TELEGRAM_FILE_BASE") or "",
            "TELEGRAM_LOCAL_MODE": bool(cfg.get("TELEGRAM_LOCAL_MODE")),
            "TELEGRAM_LOCAL_FILE_ROOT": cfg.get("TELEGRAM_LOCAL_FILE_ROOT") or "",
            "TELEGRAM_LOCAL_FILE_MOUNT": cfg.get("TELEGRAM_LOCAL_FILE_MOUNT") or "",
            "TELEGRAM_LOCAL_MAX_FILE_SIZE": int(
                cfg.get("TELEGRAM_LOCAL_MAX_FILE_SIZE") or 2 * 1024 * 1024 * 1024
            ),
        },
        "bot": {
            "ready": bool(getattr(request.app.state, "bot_ready", False)),
            "running": bool(getattr(request.app.state, "bot_app", None)),
            "error": getattr(request.app.state, "bot_error", None),
        },
        "telegram": {
            "local_mode": local_mode,
            "max_file_size": max_file_size,
            "max_file_size_formatted": format_size(max_file_size),
            "api_base": endpoint["api_base"] or "https://api.telegram.org/bot",
            "file_base": endpoint["file_base"] or "https://api.telegram.org/file/bot",
            "local_file_root": endpoint["local_file_root"],
            "local_file_mount": endpoint["local_file_mount"],
        },
    }


@router.post("/api/app-config/save")
async def save_config_only(payload: AppConfigRequest, request: Request):
    _validate_incoming_password(payload)
    existing = database.get_app_settings_from_db()
    merged = _merge_config(existing, payload.model_dump())
    _validate_config(merged)

    # 密码修改涉及会话失效与 Cookie 刷新，统一要求走“保存并应用”
    _hash_incoming_password(merged)
    password_changed = merged.get("PASS_WORD") != existing.get("PASS_WORD")
    if password_changed:
        merged["PASS_WORD"] = existing.get("PASS_WORD")

    await asyncio.to_thread(database.save_app_settings_to_db, merged)
    invalidate_settings_cache()
    logger.info("配置已保存（未应用）")

    if password_changed:
        return {
            "status": "ok",
            "message": "其余配置已保存；密码修改需要点击“保存并应用”才会生效",
        }
    return {"status": "ok", "message": "已保存（未应用）"}


@router.post("/api/app-config/apply")
async def save_and_apply(payload: AppConfigRequest, request: Request):
    _validate_incoming_password(payload)
    existing = database.get_app_settings_from_db()
    merged = _merge_config(existing, payload.model_dump())
    _validate_config(merged)
    _hash_incoming_password(merged)

    if merged.get("BASE_URL"):
        merged["BASE_URL"] = merged["BASE_URL"].rstrip("/")

    password_changed = merged.get("PASS_WORD") != existing.get("PASS_WORD")
    await asyncio.to_thread(database.save_app_settings_to_db, merged)
    await apply_runtime_settings(request.app, start_bot=True)

    resp = JSONResponse(
        status_code=200,
        content={
            "status": "ok",
            "message": "已保存并应用",
            "bot": {
                "ready": bool(getattr(request.app.state, "bot_ready", False)),
                "running": bool(getattr(request.app.state, "bot_app", None)),
            },
        },
    )

    password = (merged.get("PASS_WORD") or "").strip()
    if password:
        # 密码变更时让所有旧会话失效，避免已泄露的 Cookie 继续可用
        if password_changed:
            await asyncio.to_thread(database.delete_all_sessions)

        session_id = secrets.token_urlsafe(32)
        await asyncio.to_thread(database.create_session, session_id, SESSION_TTL_HOURS)
        resp.set_cookie(
            key=COOKIE_NAME,
            value=session_id,
            httponly=True,
            samesite="lax",
            path="/",
            secure=_secure_cookie(request),
        )
    else:
        resp.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax")

    return resp


@router.post("/api/reset-config")
async def reset_config(request: Request):
    await asyncio.to_thread(database.reset_app_settings_in_db)
    await asyncio.to_thread(database.delete_all_sessions)
    await apply_runtime_settings(request.app, start_bot=True)
    logger.warning("配置已重置")
    resp = JSONResponse(status_code=200, content={"status": "ok", "message": "配置已重置"})
    resp.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax")
    return resp


@router.post("/api/set-password")
async def set_password(payload: PasswordRequest, request: Request):
    password = (payload.password or "").strip()
    if len(password) < 4:
        raise http_error(400, "密码至少需要 4 个字符", code="password_too_short")

    try:
        current = database.get_app_settings_from_db()
        current["PASS_WORD"] = hash_password(password)
        await asyncio.to_thread(database.save_app_settings_to_db, current)
        await asyncio.to_thread(database.delete_all_sessions)
        await apply_runtime_settings(request.app, start_bot=False)
        logger.info("管理员密码已更新")
        return {"status": "ok", "message": "密码已成功设置。"}
    except Exception as exc:
        logger.error("写入密码失败: %s", exc, exc_info=True)
        raise http_error(500, "无法写入密码。", code="write_password_failed") from exc


class VerifyRequest(BaseModel):
    BOT_TOKEN: str | None = None
    CHANNEL_NAME: str | None = None


@router.post("/api/verify/bot")
async def verify_bot(payload: VerifyRequest):
    token = (payload.BOT_TOKEN or "").strip() or (get_app_settings().get("BOT_TOKEN") or "")
    if not token:
        return {"status": "ok", "ok": False, "available": False, "message": "未提供 BOT_TOKEN"}

    request_obj = HTTPXRequest(
        connect_timeout=VERIFY_TIMEOUT,
        read_timeout=VERIFY_TIMEOUT,
        write_timeout=VERIFY_TIMEOUT,
    )
    bot = telegram.Bot(token=token, request=request_obj)
    try:
        async with bot:
            me = await bot.get_me()
        return {
            "status": "ok",
            "ok": True,
            "available": True,
            "result": {"username": getattr(me, "username", None)},
        }
    except Exception as exc:
        logger.warning("Bot Token 验证失败: %s", exc)
        return {"status": "ok", "ok": False, "available": False, "message": str(exc)}


@router.post("/api/verify/channel")
async def verify_channel(payload: VerifyRequest):
    settings = get_app_settings()
    token = (payload.BOT_TOKEN or "").strip() or (settings.get("BOT_TOKEN") or "")
    channel = (payload.CHANNEL_NAME or "").strip() or (settings.get("CHANNEL_NAME") or "")

    if not token or not channel:
        return {
            "status": "ok",
            "available": False,
            "message": "未提供 BOT_TOKEN 或 CHANNEL_NAME",
        }

    _validate_config({"BOT_TOKEN": token, "CHANNEL_NAME": channel})
    request_obj = HTTPXRequest(
        connect_timeout=VERIFY_TIMEOUT,
        read_timeout=VERIFY_TIMEOUT,
        write_timeout=VERIFY_TIMEOUT,
    )
    bot = telegram.Bot(token=token, request=request_obj)
    try:
        async with bot:
            message = await bot.send_message(chat_id=channel, text="GramDrive channel check")
            with contextlib.suppress(Exception):
                await bot.delete_message(chat_id=channel, message_id=message.message_id)
        return {"status": "ok", "available": True}
    except Exception as exc:
        logger.warning("频道验证失败: %s", exc)
        return {"status": "ok", "available": False, "message": str(exc)}
