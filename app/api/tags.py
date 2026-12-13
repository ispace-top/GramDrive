"""文件标签接口。"""

from __future__ import annotations

import asyncio
import re

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import database
from ..core.logging_config import get_logger
from .common import http_error

router = APIRouter()
logger = get_logger(__name__)

_TAG_PATTERN = re.compile(r"^[\w\-\u4e00-\u9fff ]{1,32}$")


class TagRequest(BaseModel):
    file_id: str = Field(min_length=1, max_length=256)
    tag: str = Field(min_length=1, max_length=32)


class TagsRequest(BaseModel):
    file_id: str = Field(min_length=1, max_length=256)
    tags: list[str] = Field(default_factory=list, max_length=20)


def _normalize_tag(tag: str) -> str:
    normalized = (tag or "").strip().lower()
    if not _TAG_PATTERN.match(normalized):
        raise http_error(
            400,
            "标签只能包含字母、数字、下划线、连字符、中文或空格，长度 1-32",
            code="invalid_tag",
        )
    return normalized


@router.post("/api/tags/add")
async def add_tag(request: TagRequest):
    tag = _normalize_tag(request.tag)
    success = await asyncio.to_thread(database.add_file_tag, request.file_id, tag)
    if not success:
        raise http_error(400, "标签已存在", code="tag_exists")
    return {"status": "success", "message": "标签添加成功"}


@router.post("/api/tags/batch-add")
async def batch_add_tags(request: TagsRequest):
    added: list[str] = []
    failed: list[str] = []
    for raw_tag in request.tags[:20]:
        try:
            tag = _normalize_tag(raw_tag)
        except Exception:
            failed.append(raw_tag)
            continue
        if await asyncio.to_thread(database.add_file_tag, request.file_id, tag):
            added.append(tag)
        else:
            failed.append(tag)

    return {
        "status": "success",
        "added": added,
        "failed": failed,
        "message": f"成功添加 {len(added)} 个标签",
    }


@router.delete("/api/tags/remove")
async def remove_tag(request: TagRequest):
    tag = _normalize_tag(request.tag)
    success = await asyncio.to_thread(database.remove_file_tag, request.file_id, tag)
    if not success:
        raise http_error(404, "标签不存在", code="tag_not_found")
    return {"status": "success", "message": "标签移除成功"}


@router.get("/api/tags/file/{file_id}")
async def get_file_tags(file_id: str):
    tags = await asyncio.to_thread(database.get_file_tags, file_id)
    return {"file_id": file_id, "tags": tags}


@router.get("/api/tags/all")
async def get_all_tags():
    tags = await asyncio.to_thread(database.get_all_tags)
    return {"tags": tags}


@router.get("/api/tags/search/{tag}")
async def search_by_tag(tag: str):
    normalized = _normalize_tag(tag)
    file_ids = await asyncio.to_thread(database.get_files_by_tag, normalized)

    files = []
    for file_id in file_ids:
        file_data = await asyncio.to_thread(database.get_file_by_id, file_id)
        if file_data:
            file_data["tags"] = await asyncio.to_thread(database.get_file_tags, file_id)
            files.append(file_data)

    return {"tag": normalized, "count": len(files), "files": files}
