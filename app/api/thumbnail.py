"""文件缩略图接口。"""

from __future__ import annotations

import os

import httpx
from fastapi import APIRouter, Depends, Query, Response

from .. import database
from ..core.http_client import get_http_client
from ..core.logging_config import get_logger
from ..core.utils import is_local_source, safe_join
from ..services.telegram_service import CHUNK_SIZE_BYTES, get_telegram_service
from ..services.thumbnail_service import get_thumbnail_service, normalize_size
from .common import http_error

router = APIRouter()
logger = get_logger(__name__)

_IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif", ".heic")


def _looks_like_image(mime_type: str | None, filename: str | None) -> bool:
    # SVG 是矢量图，Pillow 无法栅格化，交给前端回退到原图
    if mime_type == "image/svg+xml" or (filename or "").lower().endswith(".svg"):
        return False
    if mime_type and mime_type.startswith("image/"):
        return True
    return bool(filename) and filename.lower().endswith(_IMAGE_EXTENSIONS)


@router.get("/api/thumbnail/{file_id}")
async def get_thumbnail(
    file_id: str,
    size: str = Query("medium", pattern="^(small|medium|large)$"),
    client: httpx.AsyncClient = Depends(get_http_client),
):
    """获取文件缩略图，本地文件优先。"""
    file_meta = database.get_file_by_id(file_id)
    if not file_meta:
        raise http_error(404, "文件不存在", code="file_not_found")

    if not _looks_like_image(file_meta.get("mime_type"), file_meta.get("filename")):
        raise http_error(415, "该文件不是图片，无法生成缩略图", code="not_an_image")

    # 分块文件由清单 + 多个分块组成，无法直接交给 Pillow；前端会回退到原图
    if (file_meta.get("filesize") or 0) >= CHUNK_SIZE_BYTES:
        raise http_error(415, "图片过大，已回退到原图", code="thumbnail_too_large")

    size = normalize_size(size)
    thumbnail_service = get_thumbnail_service()

    cached = thumbnail_service.get_cached_thumbnail(file_meta["file_id"], size)
    if cached:
        return Response(
            content=cached,
            media_type="image/jpeg",
            headers={"Cache-Control": "public, max-age=86400", "X-Thumbnail-Cache": "hit"},
        )

    local_file_path: str | None = None
    local_path = file_meta.get("local_path") or ""
    if local_path and not local_path.startswith("__"):
        settings = database.get_app_settings_from_db()
        download_dir = settings.get("DOWNLOAD_DIR") or database.DEFAULT_DOWNLOAD_DIR
        full_path = safe_join(download_dir, local_path)
        if full_path and os.path.isfile(full_path):
            local_file_path = full_path

    download_url = None
    if not local_file_path:
        try:
            telegram_service = get_telegram_service()
        except Exception as exc:
            raise http_error(503, "Telegram 服务不可用", code="telegram_unavailable") from exc

        real_file_id = file_meta["file_id"].split(":", 1)[-1]
        download_url = await telegram_service.get_download_url(real_file_id)
        if not download_url:
            raise http_error(404, "无法获取文件下载链接", code="download_url_failed")
        if is_local_source(download_url):
            local_file_path = download_url
            download_url = None

    thumbnail_data = await thumbnail_service.generate_thumbnail(
        file_meta["file_id"],
        download_url or local_file_path,
        size,
        client,
        is_local_file=local_file_path is not None,
    )

    if not thumbnail_data:
        raise http_error(500, "缩略图生成失败", code="thumbnail_generation_failed")

    return Response(
        content=thumbnail_data,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400", "X-Thumbnail-Cache": "miss"},
    )


@router.delete("/api/thumbnail/{file_id}")
async def delete_thumbnail_cache(file_id: str):
    """删除指定文件的缩略图缓存（支持 short_id 与复合 file_id）。"""
    meta = database.get_file_by_id(file_id)
    cache_key = meta["file_id"] if meta else file_id
    removed = get_thumbnail_service().clear_cache(cache_key)
    return {"status": "ok", "message": f"已清除 {removed} 个缩略图缓存文件"}


@router.post("/api/thumbnail/clear-all")
async def clear_all_thumbnails():
    """清除所有缩略图缓存。"""
    removed = get_thumbnail_service().clear_cache()
    return {"status": "ok", "message": f"已清除 {removed} 个缩略图缓存文件"}
