"""自动下载服务：把 Telegram 频道中的文件同步到本地目录。

流程：轮询数据库中的文件 → 过滤（类型/大小/重试状态）→ 并发下载 → 更新状态并广播事件。
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

from .. import database
from ..core.logging_config import get_logger
from ..core.utils import ensure_unique_path, is_local_source, safe_join, sanitize_filename
from ..events import BroadcastEventBus, file_update_queue
from ..services.telegram_service import CHUNK_SIZE_BYTES, TelegramService

logger = get_logger(__name__)

# 下载进度事件总线：每个 SSE 客户端独立订阅，避免多个客户端互相抢消息
progress_event_queue = BroadcastEventBus(queue_maxsize=200)

# 下载中的占位符超过该时长视为陈旧（进程可能已重启）
STALE_DOWNLOADING_SECONDS = 600
# 重试退避的基础延迟（秒）
RETRY_BASE_DELAY_SECONDS = 30


def _seconds_since(timestamp_str: str | None) -> float | None:
    """把 SQLite 的 ``CURRENT_TIMESTAMP``（UTC）转换为距今秒数。"""
    if not timestamp_str:
        return None
    try:
        parsed = datetime.strptime(timestamp_str, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(timestamp_str)
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return (datetime.now(UTC) - parsed).total_seconds()


class DownloadService:
    """后台自动下载服务。"""

    def __init__(
        self,
        telegram_service: TelegramService,
        http_client: httpx.AsyncClient | None = None,
    ):
        self.telegram_service = telegram_service
        self.http_client = http_client
        self.running = False
        self.download_task: asyncio.Task | None = None
        logger.info("【下载服务】已初始化")

    async def start(self) -> None:
        if self.running:
            logger.warning("【下载服务】已在运行，忽略重复启动")
            return
        self.running = True
        self.download_task = asyncio.create_task(self._monitor_and_download())
        logger.info("【下载服务】已启动")

    async def stop(self) -> None:
        if not self.running:
            return
        logger.info("【下载服务】正在停止...")
        self.running = False
        if self.download_task:
            self.download_task.cancel()
            try:
                await self.download_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.error("【下载服务】停止时出错: %s", exc, exc_info=True)
            self.download_task = None
        logger.info("【下载服务】已停止")

    # ------------------------------------------------------------------ 轮询

    async def _monitor_and_download(self) -> None:
        while self.running:
            settings: dict[str, Any] | None = None
            try:
                settings = await self._get_download_settings()
                if settings["enabled"]:
                    pending = await self._collect_pending_files(settings)
                    if pending:
                        await self._download_many(pending, settings)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("【下载服务】轮询过程中出错: %s", exc, exc_info=True)

            interval = (settings or {}).get("polling_interval", 60)
            await asyncio.sleep(max(5, int(interval)))

    async def _get_download_settings(self) -> dict[str, Any]:
        settings = await asyncio.to_thread(database.get_app_settings_from_db)
        file_types = [
            item.strip().lower()
            for item in str(settings.get("DOWNLOAD_FILE_TYPES", "image,video")).split(",")
            if item.strip()
        ]
        return {
            "enabled": bool(settings.get("AUTO_DOWNLOAD_ENABLED", False)),
            "download_dir": settings.get("DOWNLOAD_DIR") or database.DEFAULT_DOWNLOAD_DIR,
            "file_types": file_types or ["image", "video"],
            "max_size": int(settings.get("DOWNLOAD_MAX_SIZE") or 0),
            "min_size": int(settings.get("DOWNLOAD_MIN_SIZE") or 0),
            "threads": max(1, min(int(settings.get("DOWNLOAD_THREADS") or 3), 16)),
            "polling_interval": int(settings.get("DOWNLOAD_POLLING_INTERVAL") or 60),
            "max_retries": int(
                settings.get("DOWNLOAD_MAX_RETRIES") or database.DEFAULT_MAX_RETRIES
            ),
        }

    async def _collect_pending_files(self, settings: dict[str, Any]) -> list[dict]:
        """筛选出符合条件且需要下载的文件。"""
        all_files = await asyncio.to_thread(
            database.get_all_files,
            None,  # category
            None,  # sort_by
            None,  # sort_order
            False,  # local_only
            None,  # search
            settings["max_retries"],
        )

        pending: list[dict] = []
        for file_info in all_files:
            local_path = file_info.get("local_path") or ""
            filename = file_info.get("filename", "")

            if local_path and not local_path.startswith("__"):
                continue  # 已下载

            if local_path.startswith(database.DOWNLOADING_PREFIX):
                marker_time = local_path.rsplit("_", 1)[-1]
                try:
                    age = time.time() - int(marker_time)
                except ValueError:
                    age = STALE_DOWNLOADING_SECONDS + 1
                if age < STALE_DOWNLOADING_SECONDS:
                    continue
                logger.warning("【下载服务】检测到陈旧的下载标记，重新排队: %s", filename)

            if local_path.startswith(database.ERROR_PREFIX):
                retry_count = int(file_info.get("retry_count") or 0)
                if retry_count >= settings["max_retries"]:
                    continue
                delay = RETRY_BASE_DELAY_SECONDS * (2**retry_count)
                elapsed = _seconds_since(file_info.get("last_retry_time"))
                if elapsed is not None and elapsed < delay:
                    continue

            file_size = int(file_info.get("filesize") or 0)
            if settings["max_size"] and file_size > settings["max_size"]:
                continue
            if file_size < settings["min_size"]:
                continue

            category = database._get_file_category_from_mime(file_info.get("mime_type"), filename)
            if "all" not in settings["file_types"] and category not in settings["file_types"]:
                continue

            pending.append(file_info)

        if pending:
            logger.info("【下载服务】发现 %d 个待下载文件", len(pending))
        return pending

    async def _download_many(self, files: list[dict], settings: dict[str, Any]) -> None:
        semaphore = asyncio.Semaphore(settings["threads"])

        async def worker(file_info: dict) -> None:
            async with semaphore:
                await self._download_one(file_info, settings)

        await asyncio.gather(*(worker(item) for item in files), return_exceptions=True)

    # ------------------------------------------------------------------ 单个文件

    async def _download_one(self, file_info: dict, settings: dict[str, Any]) -> None:
        file_id = file_info["file_id"]
        filename = file_info.get("filename") or "unknown"
        total_size = int(file_info.get("filesize") or 0)
        task_id = str(uuid.uuid4())
        local_filepath: str | None = None
        completed = False
        client: httpx.AsyncClient | None = None
        owns_client = False

        logger.info("【下载服务】开始下载: %s (%s bytes)", filename, total_size)
        await asyncio.to_thread(
            database.update_local_path, file_id, f"__downloading_{int(time.time())}"
        )
        await self._publish_progress(
            task_id, file_id, filename, status="starting", total_size=total_size
        )

        try:
            actual_file_id = file_id.split(":", 1)[-1]

            if self.http_client is not None:
                client = self.http_client
            else:
                client = httpx.AsyncClient(timeout=3600.0, follow_redirects=True)
                owns_client = True

            # 小于分块阈值的文件必然是单文件，跳过清单探测以节省一次请求
            if 0 < total_size < CHUNK_SIZE_BYTES:
                url = await self.telegram_service.get_download_url(actual_file_id)
                sources = [url] if url else None
            else:
                sources = await self.telegram_service.get_download_sources(client, actual_file_id)
            if not sources:
                raise RuntimeError("无法获取有效的下载链接")

            category = database._get_file_category_from_mime(file_info.get("mime_type"), filename)
            date_str = datetime.now().strftime("%Y-%m-%d")
            # 统一为真实路径，避免 /tmp -> /private/tmp 之类的符号链接导致相对路径出现 ..
            download_dir = os.path.realpath(settings["download_dir"])
            target_dir = safe_join(download_dir, category, date_str)
            if not target_dir:
                raise RuntimeError("下载目录配置不合法")

            await asyncio.to_thread(os.makedirs, target_dir, exist_ok=True)
            safe_name = sanitize_filename(filename)
            local_filepath = await asyncio.to_thread(ensure_unique_path, target_dir, safe_name)

            downloaded = 0
            started_at = time.time()
            last_update = started_at

            with open(local_filepath, "wb") as handle:
                for source in sources:
                    async for chunk in self._iter_source(source, client):
                        handle.write(chunk)
                        downloaded += len(chunk)

                        now = time.time()
                        if now - last_update >= 1:
                            speed = downloaded / max(now - started_at, 0.001) / 1024 / 1024
                            await self._publish_progress(
                                task_id,
                                file_id,
                                filename,
                                status="downloading",
                                downloaded=downloaded,
                                total_size=total_size,
                                progress=(downloaded / total_size) if total_size else 0,
                                speed=speed,
                            )
                            last_update = now

            actual_size = os.path.getsize(local_filepath)
            if total_size and actual_size != total_size:
                raise RuntimeError(
                    f"文件大小不一致（预期 {total_size} 字节，实际 {actual_size} 字节）"
                )

            relative_path = os.path.relpath(local_filepath, start=download_dir)
            updated = await asyncio.to_thread(database.update_local_path, file_id, relative_path)
            if not updated:
                raise RuntimeError("下载完成但数据库写入失败")

            completed = True
            elapsed = max(time.time() - started_at, 0.001)
            logger.info(
                "【下载服务】下载完成: %s，耗时 %.1fs，平均速度 %.2fMB/s，保存至 %s",
                filename,
                elapsed,
                downloaded / elapsed / 1024 / 1024,
                relative_path,
            )
            await self._publish_progress(
                task_id, file_id, filename, status="completed", downloaded=downloaded
            )
            await self._publish_file_update(file_id, settings["max_retries"])

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error(
                "【下载服务】下载失败: %s，异常类型: %s，原因: %s",
                filename,
                type(exc).__name__,
                exc,
                exc_info=True,
            )
            await self._mark_failed(file_id, filename, task_id, str(exc), settings)
        finally:
            if owns_client and client is not None:
                await client.aclose()
            if not completed and local_filepath and os.path.exists(local_filepath):
                try:
                    os.remove(local_filepath)
                except OSError as exc:
                    logger.warning("【下载服务】清理未完成文件失败: %s", exc)

    @staticmethod
    async def _iter_source(source: str, client: httpx.AsyncClient):
        """按块读取 HTTP 或 Local Bot API Server 的本地文件。"""
        if is_local_source(source):
            if not os.path.isfile(source):
                raise FileNotFoundError(f"本地文件不存在: {source}")
            with open(source, "rb") as handle:
                while True:
                    chunk = handle.read(64 * 1024)
                    if not chunk:
                        break
                    yield chunk
            return

        async with client.stream("GET", source, follow_redirects=True) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes(64 * 1024):
                yield chunk

    async def _mark_failed(
        self,
        file_id: str,
        filename: str,
        task_id: str,
        reason: str,
        settings: dict[str, Any],
    ) -> None:
        await asyncio.to_thread(database.update_local_path, file_id, "__error_download_failed")
        await asyncio.to_thread(database.increment_retry_count, file_id)
        await self._publish_progress(task_id, file_id, filename, status="error", error=reason)
        await self._publish_file_update(file_id, settings["max_retries"])

    # ------------------------------------------------------------------ 事件

    async def _publish_progress(self, task_id: str, file_id: str, filename: str, **payload) -> None:
        await progress_event_queue.publish(
            json.dumps(
                {"task_id": task_id, "file_id": file_id, "filename": filename, **payload},
                ensure_ascii=False,
            )
        )

    async def _publish_file_update(self, file_id: str, max_retries: int) -> None:
        updated = await asyncio.to_thread(database.get_file_by_id, file_id)
        if not updated:
            return
        updated["download_status"] = database._compute_download_status(updated, max_retries)
        await file_update_queue.publish(
            json.dumps({"action": "update", **updated}, ensure_ascii=False, default=str)
        )


_download_service_instance: DownloadService | None = None


async def get_download_service(
    telegram_service: TelegramService | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> DownloadService:
    """获取下载服务单例。"""
    global _download_service_instance
    if _download_service_instance is None:
        if telegram_service is None:
            raise ValueError("首次调用必须提供 TelegramService 实例")
        _download_service_instance = DownloadService(telegram_service, http_client)
    return _download_service_instance


def reset_download_service() -> None:
    """清除下载服务单例（配置变更或关闭时调用）。"""
    global _download_service_instance
    _download_service_instance = None
