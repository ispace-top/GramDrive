"""FastAPI 应用入口：中间件、静态资源与路由挂载。"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import database
from .api import routes as api_routes
from .api.auth import COOKIE_NAME
from .api.common import error_payload
from .core.config import get_app_settings, has_password_configured
from .core.http_client import lifespan
from .core.logging_config import get_logger, setup_logging
from .pages import router as pages_router
from .version import __version__

BASE_DIR = Path(__file__).resolve().parent

setup_logging()
logger = get_logger(__name__)

app = FastAPI(
    lifespan=lifespan,
    title="Gram Drive",
    description="一个基于 Telegram 的个人网盘服务。",
    version=__version__,
)

# 未配置应用时仅放行引导流程所需的路径
UNCONFIGURED_ALLOWED_PREFIXES = (
    "/welcome",
    "/login",
    "/static",
    "/favicon.ico",
    "/api/auth/",
    "/api/app-config/apply",
    "/api/app-config/save",
    "/api/set-password",
    "/api/verify",
)

# 无需登录即可访问的路径：静态资源、分享页、下载链接、登录接口
PUBLIC_PREFIXES = ("/static", "/d/", "/share/", "/favicon.ico", "/api/auth/")
PUBLIC_PATHS = {"/welcome", "/login", "/pwd"}


def _path_requires_auth(path: str) -> bool:
    return not (path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES))


def _is_api(path: str) -> bool:
    return path.startswith("/api/")


def _apply_security_headers(response, request: Request):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = (
        "geolocation=(), microphone=(), camera=(), payment=(), usb=()"
    )
    if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


async def _session_is_valid(request: Request) -> bool:
    session_id = request.cookies.get(COOKIE_NAME)
    if not session_id:
        return False
    session = await asyncio.to_thread(database.get_session, session_id)
    return session is not None


@app.middleware("http")
async def request_pipeline(request: Request, call_next):
    """统一处理反向代理头、访问日志、初始化引导与登录鉴权。"""
    start_time = time.perf_counter()

    # 反向代理场景下恢复真实的 HTTPS 协议
    if request.headers.get("x-forwarded-proto") == "https":
        request.scope["scheme"] = "https"

    path = request.url.path
    settings = get_app_settings()
    configured = has_password_configured(settings)

    response = None

    if not configured:
        # 首次使用：强制进入引导页完成初始化
        if not path.startswith(UNCONFIGURED_ALLOWED_PREFIXES):
            logger.info("【引导】应用未配置，重定向: %s -> /welcome", path)
            response = RedirectResponse(url="/welcome", status_code=307)
    else:
        # 已配置后不再允许访问引导页
        if path == "/welcome" or (path in ("/login", "/pwd") and await _session_is_valid(request)):
            response = RedirectResponse(url="/", status_code=307)
        elif _path_requires_auth(path) and not await _session_is_valid(request):
            if path.startswith("/api/upload") and request.headers.get("x-api-key"):
                # PicGo 使用 API Key 认证，交由接口内部校验
                pass
            elif _is_api(path):
                logger.warning("【认证】未登录的 API 访问被拒绝: %s %s", request.method, path)
                response = JSONResponse(
                    status_code=401,
                    content={"detail": error_payload("需要网页登录", code="login_required")},
                )
            else:
                logger.info("【认证】未登录，重定向: %s -> /login", path)
                response = RedirectResponse(url="/login", status_code=307)

    if response is None:
        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error("【请求异常】%s %s - %s", request.method, path, exc, exc_info=True)
            raise

    duration_ms = (time.perf_counter() - start_time) * 1000
    if path.startswith("/static"):
        logger.debug(
            "%s %s -> %s (%.1fms)", request.method, path, response.status_code, duration_ms
        )
    else:
        logger.info("%s %s -> %s (%.1fms)", request.method, path, response.status_code, duration_ms)

    return _apply_security_headers(response, request)


# 挂载静态文件与路由（使用绝对路径，避免依赖启动目录）
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(api_routes.router)
app.include_router(pages_router)
