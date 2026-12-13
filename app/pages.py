"""页面路由（Jinja2 模板渲染）。"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from starlette.templating import Jinja2Templates

from . import database
from .core.config import get_app_settings
from .core.utils import format_size, sanitize_filename
from .version import (
    __author__,
    __email__,
    __github__,
    __license__,
    __repository__,
    __version__,
)

BASE_DIR = Path(__file__).resolve().parent
router = APIRouter()
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.filters["filesize"] = format_size
templates.env.filters["dom_id"] = lambda value: re.sub(r"[^\w-]", "-", str(value or ""))


def _page_cfg(request: Request) -> dict:
    cfg = get_app_settings()
    bot_token = cfg.get("BOT_TOKEN")
    channel = cfg.get("CHANNEL_NAME")
    missing = []
    if not bot_token:
        missing.append("BOT_TOKEN")
    if not channel:
        missing.append("CHANNEL_NAME")
    return {
        "bot_ready": bool(bot_token and channel),
        "bot_running": bool(getattr(request.app.state, "bot_app", None)),
        "missing": missing,
        "version": __version__,
    }


def _render_error(request: Request, message: str, status_code: int = 404):
    return templates.TemplateResponse(
        request,
        "error.html",
        {"message": message, "status_code": status_code},
        status_code=status_code,
    )


@router.get("/welcome", response_class=HTMLResponse)
async def welcome_page(request: Request):
    return templates.TemplateResponse(request, "welcome.html")


@router.get("/", response_class=HTMLResponse)
async def main_page(request: Request):
    files = database.get_all_files()
    return templates.TemplateResponse(
        request, "index.html", {"files": files, "cfg": _page_cfg(request)}
    )


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    return templates.TemplateResponse(request, "settings.html", {"cfg": _page_cfg(request)})


@router.get("/login", response_class=HTMLResponse)
@router.get("/pwd", response_class=HTMLResponse)
async def get_password_page(request: Request):
    return templates.TemplateResponse(request, "pwd.html")


@router.get("/image_hosting", response_class=HTMLResponse)
async def image_hosting_page(request: Request):
    files = database.get_all_files(category="image", sort_by="upload_date", sort_order="desc")
    return templates.TemplateResponse(
        request,
        "image_hosting.html",
        {"files": files, "cfg": _page_cfg(request)},
    )


@router.get("/share/{file_id}", response_class=HTMLResponse)
async def share_page(request: Request, file_id: str):
    """生成可直接分享的下载页（无需登录）。"""
    file_info = database.get_file_by_id(file_id)
    if not file_info:
        return _render_error(request, "文件未找到或已被删除", status_code=404)

    cfg = get_app_settings()
    base_url = (cfg.get("BASE_URL") or "").strip().rstrip("/") or str(request.base_url).rstrip("/")
    display_name = sanitize_filename(file_info["filename"])

    # 使用 short_id 生成短链，同时保留文件名便于识别
    identifier = file_info.get("short_id") or file_info["file_id"]
    file_url = f"{base_url}/d/{identifier}/{quote(display_name, safe='')}"

    file_data = {
        "filename": file_info["filename"],
        "filesize": file_info["filesize"],
        "filesize_formatted": format_size(file_info.get("filesize")),
        "upload_date": file_info["upload_date"],
        "mime_type": file_info.get("mime_type") or "",
        "file_url": file_url,
        "html_code": f'<a href="{file_url}">下载 {display_name}</a>',
        "markdown_code": f"[{display_name}]({file_url})",
    }
    return templates.TemplateResponse(request, "download.html", {"file": file_data})


@router.get("/stats", response_class=HTMLResponse)
async def stats_page(request: Request):
    return templates.TemplateResponse(request, "stats.html", {"cfg": _page_cfg(request)})


@router.get("/downloads", response_class=HTMLResponse)
async def downloads_page(request: Request):
    return templates.TemplateResponse(request, "downloads.html", {"cfg": _page_cfg(request)})


@router.get("/about", response_class=HTMLResponse)
async def about_page(request: Request):
    return templates.TemplateResponse(
        request,
        "about.html",
        {
            "version": __version__,
            "author": __author__,
            "email": __email__,
            "github": __github__,
            "repository": __repository__,
            "license": __license__,
            "cfg": _page_cfg(request),
        },
    )


@router.get("/guide", response_class=HTMLResponse)
async def guide_page(request: Request):
    return templates.TemplateResponse(request, "guide.html", {"cfg": _page_cfg(request)})
