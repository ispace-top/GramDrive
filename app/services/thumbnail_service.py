"""图片缩略图生成与磁盘缓存。"""

from __future__ import annotations

import asyncio
import hashlib
import os
from io import BytesIO
from pathlib import Path

import httpx
from PIL import Image

from ..core.config import get_app_settings
from ..core.logging_config import get_logger

logger = get_logger(__name__)

# 与接口参数保持一致：small / medium / large
THUMBNAIL_SIZES: dict[str, tuple[int, int]] = {
    "small": (150, 150),
    "medium": (300, 300),
    "large": (600, 600),
}

# 兼容中文尺寸名
_SIZE_ALIASES = {"小": "small", "中": "medium", "大": "large"}

# 远程图片最大读取体积（避免把一个超大文件读进内存）
_MAX_SOURCE_BYTES = 50 * 1024 * 1024


def normalize_size(size: str | None) -> str:
    """把尺寸参数规范化为 small/medium/large。"""
    if size in THUMBNAIL_SIZES:
        return size
    if size in _SIZE_ALIASES:
        return _SIZE_ALIASES[size]
    return "medium"


def _default_cache_dir() -> str:
    data_dir = os.getenv("DATA_DIR") or os.path.join(os.getcwd(), "data")
    return os.path.join(data_dir, "thumbnails")


class ThumbnailService:
    """缩略图生成和缓存服务。"""

    def __init__(self, cache_dir: str | None = None):
        self.cache_dir = Path(cache_dir or _default_cache_dir())
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.sizes = THUMBNAIL_SIZES

    def _get_cache_path(self, file_id: str, size: str = "medium") -> Path:
        file_hash = hashlib.sha256(file_id.encode("utf-8")).hexdigest()[:32]
        return self.cache_dir / f"{file_hash}_{normalize_size(size)}.jpg"

    def get_cached_thumbnail(self, file_id: str, size: str = "medium") -> bytes | None:
        cache_path = self._get_cache_path(file_id, size)
        if not cache_path.exists():
            return None
        try:
            return cache_path.read_bytes()
        except OSError as exc:
            logger.error("读取缩略图缓存失败: %s (%s)", cache_path, exc)
            return None

    async def generate_thumbnail(
        self,
        file_id: str,
        source: str,
        size: str = "medium",
        client: httpx.AsyncClient | None = None,
        is_local_file: bool = False,
    ) -> bytes | None:
        """生成并缓存缩略图。

        Args:
            file_id: 文件 ID
            source: 本地文件路径（``is_local_file=True``）或远程 URL
            size: small / medium / large
            client: 共享 HTTP 客户端
            is_local_file: 是否为本地文件
        """
        size = normalize_size(size)
        target_size = self.sizes[size]

        cached = self.get_cached_thumbnail(file_id, size)
        if cached:
            return cached

        try:
            if is_local_file:
                image_data = await asyncio.to_thread(Path(source).read_bytes)
            else:
                close_client = False
                if client is None:
                    client = httpx.AsyncClient(timeout=30.0)
                    close_client = True
                try:
                    response = await client.get(source, follow_redirects=True)
                    response.raise_for_status()
                    image_data = response.content
                finally:
                    if close_client:
                        await client.aclose()

            if len(image_data) > _MAX_SOURCE_BYTES:
                logger.warning("图片过大，跳过缩略图生成: %s", file_id)
                return None

            thumbnail_data = await asyncio.to_thread(
                self._create_thumbnail, image_data, target_size
            )
            if not thumbnail_data:
                return None

            cache_path = self._get_cache_path(file_id, size)
            await asyncio.to_thread(cache_path.write_bytes, thumbnail_data)
            return thumbnail_data

        except httpx.HTTPError as exc:
            logger.error("下载图片失败: %s (%s)", file_id, exc)
            return None
        except Exception as exc:
            logger.error("生成缩略图失败: %s (%s)", file_id, exc, exc_info=True)
            return None

    @staticmethod
    def _create_thumbnail(image_data: bytes, size: tuple[int, int]) -> bytes | None:
        """使用 Pillow 生成 JPEG 缩略图。"""
        try:
            with Image.open(BytesIO(image_data)) as img:
                if img.mode in ("RGBA", "LA", "P"):
                    background = Image.new("RGB", img.size, (255, 255, 255))
                    if img.mode == "P":
                        img = img.convert("RGBA")
                    background.paste(img, mask=img.split()[-1] if img.mode == "RGBA" else None)
                    img = background
                elif img.mode != "RGB":
                    img = img.convert("RGB")

                img.thumbnail(size, Image.Resampling.LANCZOS)

                output = BytesIO()
                img.save(output, format="JPEG", quality=85, optimize=True)
                return output.getvalue()
        except Exception as exc:
            logger.error("Pillow 处理图片失败: %s", exc, exc_info=True)
            return None

    def clear_cache(self, file_id: str | None = None) -> int:
        """清除缓存，返回删除的文件数量。"""
        removed = 0
        if file_id:
            file_hash = hashlib.sha256(file_id.encode("utf-8")).hexdigest()[:32]
            for cache_path in self.cache_dir.glob(f"{file_hash}_*.jpg"):
                cache_path.unlink(missing_ok=True)
                removed += 1
        else:
            for cache_path in self.cache_dir.glob("*.jpg"):
                cache_path.unlink(missing_ok=True)
                removed += 1
        if removed:
            logger.info("已清除 %d 个缩略图缓存", removed)
        return removed


_thumbnail_service: ThumbnailService | None = None


def get_thumbnail_service() -> ThumbnailService:
    """获取缩略图服务单例。"""
    global _thumbnail_service
    if _thumbnail_service is None:
        settings = get_app_settings()
        cache_dir = settings.get("THUMBNAIL_CACHE_DIR") or _default_cache_dir()
        _thumbnail_service = ThumbnailService(cache_dir=cache_dir)
    return _thumbnail_service
