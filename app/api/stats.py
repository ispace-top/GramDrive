"""统计数据接口。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter

from .. import database
from ..core.logging_config import get_logger
from ..core.utils import format_size
from .common import http_error

router = APIRouter()
logger = get_logger(__name__)

TYPE_LABELS = {
    "image": "图片",
    "video": "视频",
    "audio": "音频",
    "document": "文档",
    "pdf": "PDF",
    "text": "文本",
    "other": "其他",
}


def _build_type_rows(by_type: dict) -> list[dict]:
    return [
        {
            "type": type_name,
            "type_label": TYPE_LABELS.get(type_name, "未知"),
            "count": data.get("count", 0),
            "size": data.get("size", 0),
            "size_formatted": format_size(data.get("size", 0)),
        }
        for type_name, data in by_type.items()
    ]


@router.get("/api/stats/dashboard")
async def get_dashboard_stats():
    """仪表板统计数据。"""
    try:
        raw_stats = await asyncio.to_thread(database.get_statistics)

        total_files = raw_stats.get("total_files", 0)
        total_size = raw_stats.get("total_size", 0)
        avg_size = total_size / total_files if total_files else 0

        popular_files = []
        for item in raw_stats.get("top_downloads", []):
            entry = dict(item)
            entry["filesize_formatted"] = format_size(entry.get("filesize", 0))
            popular_files.append(entry)

        return {
            "status": "success",
            "data": {
                "total_count": total_files,
                "total_size": total_size,
                "total_size_formatted": format_size(total_size),
                "total_downloads": raw_stats.get("total_downloads", 0),
                "avg_size": avg_size,
                "avg_size_formatted": format_size(avg_size),
                "file_types": _build_type_rows(raw_stats.get("by_type", {})),
                "popular_files": popular_files,
                "recent_uploads": raw_stats.get("recent_uploads", []),
                "local_files_count": raw_stats.get("local_files_count", 0),
                "local_files_size": raw_stats.get("local_files_size", 0),
                "local_files_size_formatted": format_size(raw_stats.get("local_files_size", 0)),
                "local_file_types": _build_type_rows(raw_stats.get("local_by_type", {})),
                "total_tags": raw_stats.get("total_tags", 0),
            },
        }
    except Exception as exc:
        logger.error("处理仪表板统计数据出错: %s", exc, exc_info=True)
        raise http_error(500, "无法加载统计数据。") from exc


@router.get("/api/stats/local-files")
async def get_local_files_stats():
    """本地文件列表。"""
    local_files = await asyncio.to_thread(database.get_local_files)
    return {"status": "success", "count": len(local_files), "files": local_files}
