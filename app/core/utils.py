"""通用工具函数。

集中放置文件名净化、路径越界校验、HTTP Range 解析、大小格式化等
被多个模块复用的纯函数，避免各模块重复实现导致行为不一致。
"""

from __future__ import annotations

import os
import re
import unicodedata

# 控制字符与文件系统保留字符
_UNSAFE_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
# 文件名最大字节数（多数文件系统限制 255 字节，预留扩展名与去重后缀空间）
_MAX_FILENAME_BYTES = 180


class RangeNotSatisfiable(ValueError):
    """Range 请求无法满足（应返回 416）。"""


def sanitize_filename(name: str | None, fallback: str = "file") -> str:
    """将任意字符串转换为安全的单层文件名。

    - 去掉路径部分，防止 ``../`` 之类的目录穿越
    - 替换控制字符与文件系统保留字符
    - 去掉首尾的点和空白，避免生成隐藏文件或空文件名
    - 按 UTF-8 字节数截断，保留扩展名
    """
    if not name:
        return fallback

    # 同时兼容 Windows 与 POSIX 分隔符
    candidate = str(name).replace("\\", "/").rsplit("/", 1)[-1]
    candidate = unicodedata.normalize("NFC", candidate)
    candidate = _UNSAFE_CHARS.sub("_", candidate).strip().strip(".")

    if not candidate:
        return fallback

    encoded = candidate.encode("utf-8")
    if len(encoded) <= _MAX_FILENAME_BYTES:
        return candidate

    stem, ext = os.path.splitext(candidate)
    ext_bytes = ext.encode("utf-8")
    keep = max(1, _MAX_FILENAME_BYTES - len(ext_bytes))
    stem = stem.encode("utf-8")[:keep].decode("utf-8", errors="ignore").rstrip(" .")
    return f"{stem or 'file'}{ext}"


def safe_join(base_dir: str, *paths: str) -> str | None:
    """把 ``paths`` 拼接到 ``base_dir`` 下，并确保结果不会逃逸出该目录。

    返回绝对路径；若发生目录穿越则返回 ``None``。
    """
    if not base_dir:
        return None

    base = os.path.realpath(base_dir)
    target = os.path.realpath(os.path.join(base, *paths))
    if target == base or target.startswith(base + os.sep):
        return target
    return None


def ensure_unique_path(directory: str, filename: str) -> str:
    """在 ``directory`` 下生成不冲突的文件路径。

    若同名文件已存在，则追加 ``_1``、``_2`` … 后缀，保持扩展名不变。
    """
    candidate = os.path.join(directory, filename)
    if not os.path.exists(candidate):
        return candidate

    stem, ext = os.path.splitext(filename)
    index = 1
    while True:
        candidate = os.path.join(directory, f"{stem}_{index}{ext}")
        if not os.path.exists(candidate):
            return candidate
        index += 1


def parse_range_header(value: str | None, file_size: int) -> tuple[int, int] | None:
    """解析单段 HTTP Range 头。

    返回闭区间 ``(start, end)``：

    - ``None`` 表示不存在 Range 或无法解析（调用方应返回完整内容）
    - 抛出 :class:`RangeNotSatisfiable` 表示范围越界（调用方应返回 416）

    多段 Range 暂不支持，按规范返回完整内容。
    """
    if not value or file_size <= 0:
        return None

    unit, separator, raw_ranges = value.partition("=")
    if not separator or unit.strip().lower() != "bytes":
        return None

    # 多段范围（如 bytes=0-1,5-6）不在本项目支持范围内
    if "," in raw_ranges:
        return None

    start_str, _, end_str = raw_ranges.strip().partition("-")
    start_str = start_str.strip()
    end_str = end_str.strip()

    try:
        if not start_str:
            # 后缀范围：bytes=-500 表示最后 500 字节
            suffix_length = int(end_str)
            if suffix_length <= 0:
                raise RangeNotSatisfiable
            start = max(0, file_size - suffix_length)
            end = file_size - 1
        else:
            start = int(start_str)
            end = int(end_str) if end_str else file_size - 1
    except (TypeError, ValueError) as exc:
        if isinstance(exc, RangeNotSatisfiable):
            raise
        return None

    if start < 0 or start >= file_size:
        raise RangeNotSatisfiable

    if end < start:
        return None

    return start, min(end, file_size - 1)


def format_size(size_in_bytes: int | float | None) -> str:
    """把字节数格式化为人类可读的字符串。"""
    if size_in_bytes is None:
        return "0 B"

    value = float(size_in_bytes)
    if value < 1024:
        return f"{int(value)} B"

    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0:
            return f"{value:.2f} {unit}"
    return f"{value:.2f} PB"


def is_placeholder_path(local_path: str | None) -> bool:
    """判断数据库中的 ``local_path`` 是否为下载状态占位符。"""
    return bool(local_path) and local_path.startswith("__")


def is_local_source(source: str | None) -> bool:
    """判断下载源是否为本地文件路径（而非 HTTP URL）。"""
    return bool(source) and not source.startswith(("http://", "https://")) and os.path.isabs(source)
