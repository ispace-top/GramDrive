"""登录、登出与会话管理。"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .. import database
from ..core.config import get_active_password, invalidate_settings_cache
from ..core.logging_config import get_logger
from ..core.security import hash_password, is_password_hash, verify_password

logger = get_logger(__name__)

router = APIRouter()

COOKIE_NAME = "tgstate_session"
SESSION_TTL_HOURS = 24

# 简单的登录失败限流：每个 IP 5 分钟内最多 10 次失败
_MAX_FAILURES = 10
_FAILURE_WINDOW_SECONDS = 300
_failures: dict[str, deque[float]] = defaultdict(deque)


class LoginRequest(BaseModel):
    password: str


def _is_secure_request(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"


def _is_rate_limited(ip: str) -> bool:
    now = time.monotonic()
    attempts = _failures[ip]
    while attempts and now - attempts[0] > _FAILURE_WINDOW_SECONDS:
        attempts.popleft()
    return len(attempts) >= _MAX_FAILURES


def _record_failure(ip: str) -> None:
    # 防御性上限，避免大量不同来源 IP 导致内存无限增长
    if len(_failures) > 10_000:
        _failures.clear()
    _failures[ip].append(time.monotonic())


def _clear_failures(ip: str) -> None:
    _failures.pop(ip, None)


@router.post("/api/auth/login")
async def login(payload: LoginRequest, request: Request):
    ip = _client_ip(request)
    if _is_rate_limited(ip):
        logger.warning("【登录】请求过于频繁，已拒绝。IP: %s", ip)
        return JSONResponse(
            status_code=429,
            content={"status": "error", "message": "尝试过于频繁，请稍后再试"},
        )

    stored_password = get_active_password()
    matched, needs_rehash = verify_password(payload.password, stored_password)
    if not matched:
        _record_failure(ip)
        logger.warning("【登录】密码错误。IP: %s", ip)
        return JSONResponse(status_code=401, content={"status": "error", "message": "密码错误"})

    _clear_failures(ip)

    # 兼容历史明文密码：登录成功后自动升级为 PBKDF2 哈希
    if needs_rehash and stored_password:
        new_hash = hash_password(payload.password.strip())
        current = database.get_app_settings_from_db()
        if is_password_hash(stored_password) or current.get("PASS_WORD") == stored_password:
            current["PASS_WORD"] = new_hash
            await asyncio.to_thread(database.save_app_settings_to_db, current)
            invalidate_settings_cache()
            logger.info("【登录】已将明文密码升级为哈希存储")

    session_id = secrets.token_urlsafe(32)
    await asyncio.to_thread(database.create_session, session_id, SESSION_TTL_HOURS)

    logger.info("【登录】登录成功。IP: %s，会话: %s...", ip, session_id[:8])
    response = JSONResponse(content={"status": "ok", "message": "登录成功"})
    response.set_cookie(
        key=COOKIE_NAME,
        value=session_id,
        httponly=True,
        samesite="lax",
        path="/",
        secure=_is_secure_request(request),
    )
    return response


@router.post("/api/auth/logout")
async def logout(request: Request):
    session_id = request.cookies.get(COOKIE_NAME)
    if session_id:
        await asyncio.to_thread(database.delete_session, session_id)
        logger.info("【登出】会话已删除: %s...", session_id[:8])

    response = JSONResponse(content={"status": "ok", "message": "已退出登录"})
    response.delete_cookie(
        key=COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_is_secure_request(request),
    )
    return response
