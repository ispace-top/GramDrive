"""应用生命周期管理：数据库、HTTP 客户端、Bot 与下载服务。"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from .. import database
from ..bot_handler import create_bot_app
from ..core.config import get_app_settings, invalidate_settings_cache
from ..core.logging_config import get_logger
from ..services.download_service import get_download_service, reset_download_service
from ..services.telegram_service import get_telegram_service, reset_telegram_service

logger = get_logger(__name__)

# 全局共享的 HTTP 客户端
http_client: httpx.AsyncClient | None = None

SESSION_CLEANUP_INTERVAL_SECONDS = 6 * 60 * 60


def _is_bot_ready(settings: dict) -> bool:
    return bool(settings.get("BOT_TOKEN") and settings.get("CHANNEL_NAME"))


async def _stop_bot(app: FastAPI) -> None:
    bot_app = getattr(app.state, "bot_app", None)
    if not bot_app:
        return

    logger.info("正在停止机器人...")
    try:
        # 必须先停止 updater 与 application，再调用 shutdown，
        # 否则 python-telegram-bot 会抛出 "This Application is still running!"。
        updater = getattr(bot_app, "updater", None)
        if updater and updater.running:
            await updater.stop()
        if bot_app.running:
            await bot_app.stop()
        await bot_app.shutdown()
        logger.info("机器人已关闭")
    except Exception as exc:
        logger.error("停止机器人时出错: %s", exc, exc_info=True)
    finally:
        app.state.bot_app = None
        app.state.bot_ready = False


async def _start_bot(app: FastAPI, settings: dict) -> None:
    await _stop_bot(app)
    bot_app = create_bot_app(settings)
    app.state.bot_app = bot_app
    try:
        await bot_app.initialize()
        await bot_app.bot.delete_webhook(drop_pending_updates=True)
        # 给 Telegram 服务器一点时间清理旧的 long polling 连接，降低冲突概率
        await asyncio.sleep(2)
        await bot_app.start()
        await bot_app.updater.start_polling(drop_pending_updates=True)
        app.state.bot_error = None
        app.state.bot_ready = True
        logger.info("机器人已启动并开始轮询")
    except Exception as exc:
        logger.error("启动机器人失败: %s", exc, exc_info=True)
        app.state.bot_error = str(exc)
        app.state.bot_ready = False
        app.state.bot_app = None


async def _stop_download_service(app: FastAPI) -> None:
    service = getattr(app.state, "download_service", None)
    if service:
        await service.stop()
        app.state.download_service = None
        reset_download_service()


async def _start_download_service(app: FastAPI) -> None:
    await _stop_download_service(app)
    try:
        telegram_service = get_telegram_service()
        service = await get_download_service(telegram_service, http_client)
        app.state.download_service = service
        await service.start()
        logger.info("【下载服务】已启动")
    except Exception as exc:
        app.state.download_service = None
        logger.error("启动下载服务失败: %s", exc, exc_info=True)


async def apply_runtime_settings(app: FastAPI, *, start_bot: bool = True) -> None:
    """保存配置后重新应用运行时状态（Bot、下载服务、缓存）。"""
    async with app.state.settings_lock:
        # 配置已变更，清除所有缓存并重新读取
        invalidate_settings_cache()
        reset_telegram_service()
        current = get_app_settings(force_refresh=True)
        app.state.app_settings = current
        app.state.bot_ready = _is_bot_ready(current)
        app.state.bot_error = None

        if not start_bot:
            return

        if app.state.bot_ready:
            try:
                await _start_bot(app, current)
                await _start_download_service(app)
            except Exception as exc:
                app.state.bot_error = str(exc)
                logger.error("应用配置成功，但启动机器人失败: %s", exc)
                await _stop_bot(app)
        else:
            await _stop_bot(app)
            await _stop_download_service(app)
            logger.info("【下载服务】已停止（Bot 未配置）")


async def _cleanup_sessions_periodically(app: FastAPI) -> None:
    """定期清理过期会话，避免 sessions 表无限增长。"""
    while True:
        try:
            await asyncio.sleep(SESSION_CLEANUP_INTERVAL_SECONDS)
            await asyncio.to_thread(database.cleanup_expired_sessions)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("清理过期会话失败: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用启动与关闭流程。"""
    logger.info("应用启动")
    logger.info("⭐ 如果 GramDrive 对你有帮助，欢迎点个 Star：https://github.com/ispace-top/GramDrive")

    database.init_db()
    await asyncio.to_thread(database.cleanup_expired_sessions)

    app.state.settings_lock = asyncio.Lock()
    app.state.app_settings = get_app_settings(force_refresh=True)
    app.state.bot_ready = False
    app.state.bot_error = None
    app.state.download_service = None

    global http_client
    limits = httpx.Limits(max_connections=500, max_keepalive_connections=100)
    timeout = httpx.Timeout(
        connect=30.0,
        read=3600.0,  # 大文件慢速下载最长等待 60 分钟
        write=300.0,
        pool=10.0,
    )
    http_client = httpx.AsyncClient(timeout=timeout, limits=limits)
    logger.info("共享 HTTP 客户端已创建")

    app.state.cleanup_task = asyncio.create_task(_cleanup_sessions_periodically(app))

    if _is_bot_ready(app.state.app_settings):
        try:
            await _start_bot(app, app.state.app_settings)
        except Exception as exc:
            logger.error("启动机器人失败: %s", exc)
            app.state.bot_error = str(exc)

        if app.state.bot_ready:
            await _start_download_service(app)

    yield

    logger.info("应用关闭")
    app.state.cleanup_task.cancel()
    await asyncio.gather(app.state.cleanup_task, return_exceptions=True)

    # 先停业务，再关连接池
    await _stop_download_service(app)
    await _stop_bot(app)

    if http_client:
        await http_client.aclose()
        http_client = None
        logger.info("共享 HTTP 客户端已关闭")


def get_http_client() -> httpx.AsyncClient:
    """FastAPI 依赖：获取共享 HTTP 客户端。"""
    if http_client is None:
        raise RuntimeError("HTTP 客户端尚未初始化，请检查 lifespan 配置")
    return http_client
