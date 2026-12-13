"""自动下载配置、本地文件管理与下载进度 SSE。"""

from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import database
from ..core.config import invalidate_settings_cache
from ..core.logging_config import get_logger
from ..core.utils import format_size, safe_join
from ..services.download_service import progress_event_queue
from .common import http_error

router = APIRouter()
logger = get_logger(__name__)

VALID_FILE_TYPES = {"image", "video", "audio", "document", "other", "all"}


class DownloadConfigPayload(BaseModel):
    enabled: bool
    download_dir: str = Field(min_length=1, max_length=512)
    file_types: str = ""
    max_size: int = Field(ge=0)
    min_size: int = Field(ge=0)
    max_retries: int = Field(default=5, ge=0, le=20)


class DeleteLocalFilePayload(BaseModel):
    file_id: str


def _normalize_file_types(raw: str) -> str:
    """规范化下载类型列表，过滤未知类型。"""
    items = [item.strip().lower() for item in (raw or "").split(",") if item.strip()]
    valid = [item for item in items if item in VALID_FILE_TYPES]
    return ",".join(dict.fromkeys(valid)) or "image,video"


def _get_local_file_details() -> list[dict]:
    """获取本地文件详情（含文件系统状态）。"""
    db_files = database.get_local_files()
    settings = database.get_app_settings_from_db()
    download_dir = settings.get("DOWNLOAD_DIR") or database.DEFAULT_DOWNLOAD_DIR

    detailed_files = []
    for record in db_files:
        full_path = safe_join(download_dir, record["local_path"])
        exists = bool(full_path and os.path.isfile(full_path))
        detailed_files.append(
            {
                **record,
                "full_path": full_path,
                "exists": exists,
                "actual_size": os.path.getsize(full_path) if exists else None,
            }
        )
    return detailed_files


@router.get("/api/downloads/config")
async def get_download_config():
    """获取自动下载配置。"""
    settings = database.get_app_settings_from_db()
    return {
        "status": "success",
        "data": {
            "enabled": settings.get("AUTO_DOWNLOAD_ENABLED", True),
            "download_dir": settings.get("DOWNLOAD_DIR") or database.DEFAULT_DOWNLOAD_DIR,
            "file_types": settings.get("DOWNLOAD_FILE_TYPES") or "image,video",
            "max_size": settings.get("DOWNLOAD_MAX_SIZE") or 0,
            "min_size": settings.get("DOWNLOAD_MIN_SIZE") or 0,
            "max_retries": settings.get("DOWNLOAD_MAX_RETRIES") or database.DEFAULT_MAX_RETRIES,
            "threads": settings.get("DOWNLOAD_THREADS") or 3,
            "polling_interval": settings.get("DOWNLOAD_POLLING_INTERVAL") or 60,
        },
    }


@router.post("/api/downloads/config")
async def save_download_config(payload: DownloadConfigPayload):
    """保存自动下载配置。"""
    if payload.max_size and payload.max_size < payload.min_size:
        raise http_error(400, "最大文件大小不能小于最小文件大小", code="invalid_size_range")

    download_dir = payload.download_dir.strip()
    try:
        os.makedirs(download_dir, exist_ok=True)
    except OSError as exc:
        raise http_error(
            400, f"下载目录不可用: {download_dir}", code="invalid_download_dir"
        ) from exc
    if not os.access(download_dir, os.W_OK):
        raise http_error(400, f"下载目录不可写: {download_dir}", code="download_dir_not_writable")

    try:
        current = database.get_app_settings_from_db()
        current.update(
            {
                "AUTO_DOWNLOAD_ENABLED": payload.enabled,
                "DOWNLOAD_DIR": download_dir,
                "DOWNLOAD_FILE_TYPES": _normalize_file_types(payload.file_types),
                "DOWNLOAD_MAX_SIZE": payload.max_size,
                "DOWNLOAD_MIN_SIZE": payload.min_size,
                "DOWNLOAD_MAX_RETRIES": payload.max_retries,
            }
        )
        database.save_app_settings_to_db(current)
        invalidate_settings_cache()
        logger.info("【下载服务】配置已保存: %s", current.get("DOWNLOAD_FILE_TYPES"))
        return {"status": "success", "message": "配置已保存，将在下一轮轮询生效。"}
    except Exception as exc:
        logger.error("保存下载配置出错: %s", exc, exc_info=True)
        raise http_error(500, "保存下载配置失败。") from exc


@router.get("/api/downloads/stats")
async def get_local_stats():
    """本地存储统计。"""
    try:
        local_files = _get_local_file_details()
        total_size = sum(item["actual_size"] or 0 for item in local_files if item["exists"])
        exists_count = sum(1 for item in local_files if item["exists"])
        return {
            "status": "success",
            "data": {
                "total_count": len(local_files),
                "total_size": total_size,
                "total_size_formatted": format_size(total_size),
                "exists_count": exists_count,
                "missing_count": len(local_files) - exists_count,
            },
        }
    except Exception as exc:
        logger.error("获取本地文件统计出错: %s", exc, exc_info=True)
        raise http_error(500, "无法获取本地文件统计。") from exc


@router.get("/api/downloads/local-files")
async def get_local_files_list():
    """本地文件列表及状态。"""
    try:
        return {"status": "success", "data": _get_local_file_details()}
    except Exception as exc:
        logger.error("获取本地文件列表出错: %s", exc, exc_info=True)
        raise http_error(500, "无法获取本地文件列表。") from exc


@router.delete("/api/downloads/local-file")
async def delete_local_file(payload: DeleteLocalFilePayload):
    """删除本地文件副本（不影响 Telegram 上的文件）。"""
    db_file = database.get_file_by_id(payload.file_id)
    if not db_file or not db_file.get("local_path"):
        raise http_error(404, "数据库中未找到该文件的本地记录。", code="local_record_not_found")

    settings = database.get_app_settings_from_db()
    download_dir = settings.get("DOWNLOAD_DIR") or database.DEFAULT_DOWNLOAD_DIR
    full_path = safe_join(download_dir, db_file["local_path"])
    if full_path is None:
        logger.error("拒绝删除越界路径: %s", db_file["local_path"])
        raise http_error(400, "本地路径不合法", code="invalid_local_path")

    try:
        if os.path.isfile(full_path):
            os.remove(full_path)
            logger.info("已删除本地文件: %s", full_path)
        elif os.path.exists(full_path):
            raise http_error(400, "目标不是普通文件", code="not_a_file")
    except OSError as exc:
        logger.error("删除本地文件失败: %s", exc, exc_info=True)
        raise http_error(500, "删除本地文件失败。") from exc

    database.clear_local_path(db_file["file_id"])
    return {"status": "success", "message": "本地文件记录已清除。"}


@router.get("/api/downloads/progress-stream")
async def download_progress_stream(request: Request):
    """下载进度 SSE；每个客户端独立订阅，互不抢占消息。"""
    subscriber = await progress_event_queue.subscribe()

    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event = await asyncio.wait_for(subscriber.get(), timeout=15)
                    yield f"data: {event}\n\n"
                except TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            await progress_event_queue.unsubscribe(subscriber)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/downloads/clear-errors")
async def clear_download_errors():
    """清除下载占位符，允许重新尝试。"""
    try:
        cleared_count = database.clear_error_markers()
        return {
            "status": "success",
            "message": f"已清除 {cleared_count} 个下载标记",
            "cleared_count": cleared_count,
        }
    except Exception as exc:
        logger.error("清除下载标记出错: %s", exc, exc_info=True)
        raise http_error(500, "清除下载标记失败。") from exc
