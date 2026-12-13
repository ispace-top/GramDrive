"""文件下载、列表与删除接口。"""

from __future__ import annotations

import mimetypes
import os
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from .. import database
from ..core.http_client import get_http_client
from ..core.logging_config import get_logger
from ..core.utils import (
    RangeNotSatisfiable,
    is_local_source,
    parse_range_header,
    safe_join,
    sanitize_filename,
)
from ..services.download_accelerator import DownloadAccelerator
from ..services.telegram_service import CHUNK_SIZE_BYTES, TelegramService, get_telegram_service
from .common import http_error

router = APIRouter()
logger = get_logger(__name__)

# 可在浏览器中直接预览的扩展名
PREVIEWABLE_EXTENSIONS = (
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".bmp",
    ".svg",
    ".ico",
    ".avif",
    ".txt",
    ".md",
    ".json",
    ".xml",
    ".html",
    ".css",
    ".js",
    ".py",
    ".log",
    ".mp4",
    ".webm",
    ".ogg",
    ".mp3",
    ".wav",
    ".pdf",
)

_TEXT_EXTENSIONS = ("txt", "log", "md", "json", "yml", "yaml", "ini", "conf", "csv")


def _guess_content_type(filename: str) -> str:
    content_type, _ = mimetypes.guess_type(filename)
    if not content_type:
        ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
        if ext in _TEXT_EXTENSIONS:
            return "text/plain; charset=utf-8"
        return "application/octet-stream"
    if content_type.startswith("text/") and "charset" not in content_type:
        return f"{content_type}; charset=utf-8"
    return content_type


def _content_disposition(filename: str, force_download: bool) -> str:
    safe_name = sanitize_filename(filename)
    is_previewable = safe_name.lower().endswith(PREVIEWABLE_EXTENSIONS)
    disposition = "attachment" if force_download or not is_previewable else "inline"
    return f"{disposition}; filename*=UTF-8''{quote(safe_name, safe='')}"


# 这些类型的内联预览可能执行脚本，需要 CSP sandbox 隔离
_SANDBOX_EXTENSIONS = {".html", ".htm", ".xhtml", ".svg", ".xml"}


def _base_headers(filename: str, force_download: bool, file_size: int | None = None) -> dict:
    safe_name = sanitize_filename(filename)
    headers = {
        "Content-Disposition": _content_disposition(filename, force_download),
        "Content-Type": _guess_content_type(filename),
        "X-Content-Type-Options": "nosniff",
        "Accept-Ranges": "bytes",
    }
    if safe_name.lower().endswith(tuple(_SANDBOX_EXTENSIONS)):
        headers["Content-Security-Policy"] = "sandbox"
    if file_size is not None:
        headers["Content-Length"] = str(file_size)
    return headers


async def serve_local_file(
    local_path: str,
    filename: str,
    request: Request,
    force_download: bool = False,
):
    """从本地磁盘提供文件，支持 Range 与 HEAD。"""
    if not os.path.isfile(local_path):
        raise http_error(404, "本地文件不存在", code="local_file_not_found")

    file_size = os.path.getsize(local_path)
    headers = _base_headers(filename, force_download, file_size)

    if request.method == "HEAD":
        return Response(status_code=200, headers=headers)

    try:
        byte_range = parse_range_header(request.headers.get("Range"), file_size)
    except RangeNotSatisfiable:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})

    if byte_range:
        start, end = byte_range
        length = end - start + 1
        headers.update(
            {
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Content-Length": str(length),
            }
        )

        async def range_streamer():
            with open(local_path, "rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return StreamingResponse(range_streamer(), status_code=206, headers=headers)

    file_headers = {
        "Content-Disposition": headers["Content-Disposition"],
        "X-Content-Type-Options": "nosniff",
        "Accept-Ranges": "bytes",
    }
    if "Content-Security-Policy" in headers:
        file_headers["Content-Security-Policy"] = headers["Content-Security-Policy"]

    return FileResponse(
        local_path,
        media_type=headers["Content-Type"],
        headers=file_headers,
    )


async def _stream_local_sources(sources: list[str]):
    """按顺序流式输出多个本地文件（Local Bot API Server 的分块文件）。"""
    for source in sources:
        if not os.path.isfile(source):
            raise FileNotFoundError(f"本地分块文件不存在: {source}")
        with open(source, "rb") as handle:
            while True:
                chunk = handle.read(64 * 1024)
                if not chunk:
                    break
                yield chunk


async def _stream_sources(
    sources: list[str], client: httpx.AsyncClient, byte_range: tuple[int, int] | None = None
):
    """按顺序流式输出一个或多个远程文件。"""
    for index, source in enumerate(sources):
        headers = None
        if byte_range and index == 0:
            start, end = byte_range
            headers = {"Range": f"bytes={start}-{end}"}

        async with client.stream("GET", source, headers=headers, follow_redirects=True) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes(64 * 1024):
                yield chunk


async def serve_file(
    file_id: str,
    filename: str,
    filesize: int | None,
    telegram_service: TelegramService,
    client: httpx.AsyncClient,
    request: Request,
    force_download: bool = False,
):
    """从 Telegram 提供文件，支持分块文件、Range、HEAD 与并发加速。"""
    if ":" in file_id:
        _, real_file_id = file_id.split(":", 1)
    else:
        real_file_id = file_id

    # HEAD 请求无需访问 Telegram，直接使用数据库中的元数据
    if request.method == "HEAD":
        return Response(status_code=200, headers=_base_headers(filename, force_download, filesize))

    is_large = bool(filesize and filesize >= CHUNK_SIZE_BYTES)
    sources: list[str] | None
    if is_large:
        sources = await telegram_service.get_download_sources(client, real_file_id)
    else:
        url = await telegram_service.get_download_url(real_file_id)
        sources = [url] if url else None

    if not sources:
        raise http_error(404, "文件未找到或下载链接已过期。", code="file_not_found")

    headers = _base_headers(filename, force_download)
    range_header = request.headers.get("Range")

    # Local Bot API Server：直接提供服务器共享卷中的文件
    if len(sources) == 1 and is_local_source(sources[0]):
        return await serve_local_file(
            sources[0], filename, request, force_download
        )

    if len(sources) > 1 and all(is_local_source(source) for source in sources):
        headers = _base_headers(filename, force_download, filesize)
        return StreamingResponse(_stream_local_sources(sources), headers=headers)

    # 分块文件：无法随机定位，忽略 Range 但内容仍完整
    if len(sources) > 1:
        if filesize:
            headers["Content-Length"] = str(filesize)
        return StreamingResponse(_stream_sources(sources, client), headers=headers)

    download_url = sources[0]
    accelerator: DownloadAccelerator | None = None
    effective_size = filesize
    range_supported = False

    # 仅对 Range 请求或大文件做一次探测，确认服务端是否真正支持断点续传
    if range_header or (filesize and filesize > 5 * 1024 * 1024):
        threads = int(database.get_app_settings_from_db().get("DOWNLOAD_THREADS") or 4)
        accelerator = DownloadAccelerator(client, threads)
        probed_size = await accelerator.probe(download_url, filesize)
        if probed_size:
            effective_size = probed_size
            range_supported = True

    if range_header and effective_size and range_supported:
        try:
            byte_range = parse_range_header(range_header, effective_size)
        except RangeNotSatisfiable:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{effective_size}"})

        if byte_range:
            start, end = byte_range
            headers.update(
                {
                    "Content-Range": f"bytes {start}-{end}/{effective_size}",
                    "Content-Length": str(end - start + 1),
                }
            )
            return StreamingResponse(
                _stream_sources([download_url], client, byte_range),
                status_code=206,
                headers=headers,
            )

    if effective_size:
        headers["Content-Length"] = str(effective_size)

    # 大文件整文件下载时尝试多连接加速
    if (
        accelerator
        and range_supported
        and effective_size
        and effective_size > 5 * 1024 * 1024
        and not range_header
        and accelerator.thread_count > 1
    ):
        return StreamingResponse(accelerator.stream(download_url, effective_size), headers=headers)

    return StreamingResponse(_stream_sources([download_url], client), headers=headers)


def _should_count_download(request: Request) -> bool:
    """Range 续传请求不重复计数，避免统计被播放器刷高。"""
    if request.method != "GET":
        return False
    range_header = request.headers.get("Range")
    if not range_header:
        return True
    return range_header.strip().lower().startswith("bytes=0-")


async def _serve_meta(
    meta: dict,
    request: Request,
    client: httpx.AsyncClient,
    *,
    filename: str | None = None,
    force_download: bool = False,
):
    """优先从本地磁盘提供文件，否则回源 Telegram。"""
    local_path = meta.get("local_path") or ""
    if local_path and not local_path.startswith("__"):
        settings = database.get_app_settings_from_db()
        download_dir = settings.get("DOWNLOAD_DIR") or database.DEFAULT_DOWNLOAD_DIR
        full_path = safe_join(download_dir, local_path)
        if full_path and os.path.isfile(full_path):
            logger.debug("【本地文件】从本地提供文件: %s", meta["filename"])
            return await serve_local_file(
                full_path, filename or meta["filename"], request, force_download
            )
        logger.warning("【本地文件】数据库记录存在但文件缺失: %s", full_path)

    try:
        telegram_service = get_telegram_service()
    except Exception as exc:
        raise http_error(
            503, "未配置 BOT_TOKEN/CHANNEL_NAME，下载不可用", code="cfg_missing"
        ) from exc

    return await serve_file(
        meta["file_id"],
        filename or meta["filename"],
        meta.get("filesize"),
        telegram_service,
        client,
        request,
        force_download,
    )


@router.api_route("/d/{file_id}/{filename}", methods=["GET", "HEAD"])
async def download_file_legacy(
    file_id: str,
    filename: str,
    request: Request,
    download: str | None = Query(None),
    client: httpx.AsyncClient = Depends(get_http_client),
):
    """兼容旧格式：``/d/{file_id}/{filename}``。"""
    # 分享页生成的链接是 /d/{short_id}/{filename}，需要先解析出真实的复合 file_id
    meta = database.get_file_by_id(file_id)
    if not meta:
        raise http_error(404, "文件不存在", code="file_not_found")

    if _should_count_download(request):
        database.increment_download_count(meta["file_id"])

    return await _serve_meta(
        meta,
        request,
        client,
        filename=filename,
        force_download=download in ("1", "true"),
    )


@router.api_route("/d/{identifier}", methods=["GET", "HEAD"])
async def download_file_short(
    identifier: str,
    request: Request,
    download: str | None = Query(None),
    client: httpx.AsyncClient = Depends(get_http_client),
):
    """通过 short_id 或 file_id 下载，本地文件优先。"""
    meta = database.get_file_by_id(identifier)
    if not meta:
        raise http_error(404, "文件不存在", code="file_not_found")

    if _should_count_download(request):
        database.increment_download_count(meta["file_id"])

    return await _serve_meta(
        meta,
        request,
        client,
        force_download=download in ("1", "true"),
    )


@router.get("/api/files")
async def get_files_list(
    category: str | None = Query(None),
    sort_by: str | None = Query(None, pattern="^(filename|filesize|upload_date)$"),
    sort_order: str | None = Query(None, pattern="^(asc|desc)$"),
    local_only: bool = Query(False, description="是否只返回本地已下载的文件"),
    search: str | None = Query(None, max_length=200, description="按文件名搜索"),
):
    settings = database.get_app_settings_from_db()
    return database.get_all_files(
        category=category,
        sort_by=sort_by,
        sort_order=sort_order,
        local_only=local_only,
        search=search,
        max_retries=int(settings.get("DOWNLOAD_MAX_RETRIES") or database.DEFAULT_MAX_RETRIES),
    )


@router.delete("/api/files/{file_id}")
async def delete_file(file_id: str):
    try:
        telegram_service = get_telegram_service()
    except Exception as exc:
        logger.error("【删除】配置缺失：无法初始化 Telegram 服务")
        raise http_error(
            503, "未配置 BOT_TOKEN/CHANNEL_NAME，删除不可用", code="cfg_missing"
        ) from exc

    logger.info("【删除】请求删除文件: %s", file_id)
    delete_result = await telegram_service.delete_file_with_chunks(file_id)

    # 无论 Telegram 侧结果如何，都清理数据库记录，避免留下不可用的死数据
    was_deleted = database.delete_file_metadata(file_id)
    delete_result["db_status"] = "deleted" if was_deleted else "not_found_in_db"

    if delete_result.get("status") == "success" or was_deleted:
        return {
            "status": "ok",
            "message": f"文件 {file_id} 已删除。",
            "details": delete_result,
        }

    if delete_result.get("status") == "partial_failure":
        raise http_error(
            500,
            f"文件 {file_id} 删除部分失败。",
            code="delete_partial_failure",
            details=delete_result,
        )

    raise http_error(
        400, f"删除文件 {file_id} 时出错。", code="delete_failed", details=delete_result
    )


class BatchDeleteRequest(BaseModel):
    file_ids: list[str]


@router.post("/api/batch_delete")
async def batch_delete_files(request_data: BatchDeleteRequest):
    try:
        get_telegram_service()
    except Exception as exc:
        raise http_error(
            503, "未配置 BOT_TOKEN/CHANNEL_NAME，批量删除不可用", code="cfg_missing"
        ) from exc

    logger.info("【批量删除】开始，文件数: %d", len(request_data.file_ids))
    deleted: list[dict] = []
    failed: list[dict] = []

    for file_id in request_data.file_ids:
        try:
            deleted.append(await delete_file(file_id))
        except Exception as exc:
            detail = getattr(exc, "detail", None) or {"file_id": file_id, "error": str(exc)}
            failed.append(detail)

    logger.info("【批量删除】完成。成功: %d，失败: %d", len(deleted), len(failed))
    return {"status": "completed", "deleted": deleted, "failed": failed}
