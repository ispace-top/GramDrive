"""API 公共工具：统一错误结构与上传鉴权。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import HTTPException, Request

from .. import database
from ..core.security import constant_time_equals
from .auth import COOKIE_NAME

logger = logging.getLogger(__name__)


def error_payload(message: str, *, code: str = "error", details: Any | None = None) -> dict:
    payload = {"status": "error", "code": code, "message": message}
    if details is not None:
        payload["details"] = details
    return payload


def http_error(
    status_code: int, message: str, *, code: str = "error", details: Any | None = None
) -> HTTPException:
    return HTTPException(
        status_code=status_code, detail=error_payload(message, code=code, details=details)
    )


async def ensure_upload_auth(
    request: Request, app_settings: dict, submitted_key: str | None
) -> None:
    """校验上传权限：会话 Cookie 或 PicGo API Key 任一通过即可。"""
    picgo_api_key = app_settings.get("PICGO_API_KEY")
    web_password_set = bool(app_settings.get("PASS_WORD"))

    # 完全开放（未设置密码，也未设置 API Key）
    if not web_password_set and not picgo_api_key:
        return

    session_id = request.cookies.get(COOKIE_NAME)
    if session_id and await asyncio.to_thread(database.get_session, session_id):
        return

    if constant_time_equals(picgo_api_key, submitted_key):
        return

    if web_password_set:
        raise http_error(401, "需要网页登录", code="login_required")
    raise http_error(401, "无效的 API 密钥", code="invalid_api_key")
