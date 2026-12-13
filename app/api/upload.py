"""文件上传接口（网页会话 / PicGo API Key 双认证）。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import tempfile
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Header, HTTPException, Request, UploadFile

from .. import database
from ..core.config import get_app_settings
from ..core.logging_config import get_logger
from ..core.utils import sanitize_filename
from ..events import file_update_queue
from ..services.telegram_service import get_telegram_service
from .common import ensure_upload_auth, http_error

router = APIRouter()
logger = get_logger(__name__)


def _write_upload_to_tempfile(upload: UploadFile, temp_path: str) -> int:
    """把上传内容写入临时文件，返回字节数。"""
    total = 0
    with open(temp_path, "wb") as target:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            target.write(chunk)
            total += len(chunk)
    return total


@router.post("/api/upload")
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    key: str | None = Form(None),
    token: str | None = Form(None),
    x_api_key: str | None = Header(None),
    authorization: str | None = Header(None),
):
    app_settings = get_app_settings()
    if not app_settings.get("BOT_TOKEN") or not app_settings.get("CHANNEL_NAME"):
        logger.error("【上传】缺少配置：BOT_TOKEN 或 CHANNEL_NAME")
        raise http_error(503, "缺少 BOT_TOKEN 或 CHANNEL_NAME，无法上传", code="cfg_missing")

    submitted_key = x_api_key or key or token
    if not submitted_key and authorization and authorization.startswith("Bearer "):
        submitted_key = authorization.split(" ", 1)[1]

    await ensure_upload_auth(request, app_settings, submitted_key)

    original_name = sanitize_filename(file.filename or "upload", fallback="upload")
    logger.info("【上传】开始上传: %s", original_name)

    temp_file_path = None
    try:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=f"_{original_name}", dir=tempfile.gettempdir()
        ) as temp_file:
            temp_file_path = temp_file.name

        # 文件读写属于阻塞操作，放到线程池避免卡住事件循环
        size = await asyncio.to_thread(_write_upload_to_tempfile, file, temp_file_path)
        if size == 0:
            raise http_error(400, "上传内容为空", code="empty_file")

        telegram_service = get_telegram_service()
        short_id = await telegram_service.upload_file(temp_file_path, original_name)
    except Exception as exc:
        if isinstance(exc, HTTPException):
            raise
        logger.error("【上传】上传失败: %s，原因: %s", original_name, exc, exc_info=True)
        raise http_error(500, "文件上传失败。", code="upload_failed", details=str(exc)) from exc
    finally:
        if temp_file_path and os.path.exists(temp_file_path):
            with contextlib.suppress(OSError):
                os.unlink(temp_file_path)

    if not short_id:
        raise http_error(500, "文件上传失败。", code="upload_failed")

    download_path = f"/d/{short_id}"
    base_url = (app_settings.get("BASE_URL") or str(request.base_url)).rstrip("/")
    full_url = f"{base_url}{download_path}"

    # 实时通知前端（含图床页面）
    meta = database.get_file_by_id(short_id)
    if meta:
        await file_update_queue.publish(
            json.dumps(
                {
                    "action": "add",
                    "file_id": meta["file_id"],
                    "short_id": meta.get("short_id"),
                    "filename": meta["filename"],
                    "filesize": meta["filesize"],
                    "mime_type": meta.get("mime_type"),
                    "upload_date": meta.get("upload_date"),
                },
                ensure_ascii=False,
                default=str,
            )
        )

    logger.info("【上传】上传成功: %s -> %s", original_name, short_id)
    return {
        "file_id": short_id,
        "short_id": short_id,
        "download_path": download_path,
        "path": download_path,
        "url": full_url,
        "filename": original_name,
        "size": size,
        "markdown": f"![{original_name}]({full_url})",
        "html": f'<img src="{full_url}" alt="{quote(original_name)}">',
    }
