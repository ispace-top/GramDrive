"""基于 HTTP Range 的并发下载加速器。

设计要点：
- 每个分段使用独立的 Range 请求并发读取；
- 分段数据通过容量受限的队列按序输出，内存占用只与线程数和队列长度有关，
  不会像旧实现那样把整个文件（甚至多个分块）读进内存；
- 一旦服务端不支持 Range 或返回的范围不匹配，立即放弃加速，由调用方回退到单流下载。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator

import httpx

# 每次从网络读取并写入队列的块大小
_CHUNK_SIZE = 64 * 1024
# 每个分段队列最多缓存多少个块（线程数 × 队列长度 × 64KB 即为内存上限）
_QUEUE_MAX_CHUNKS = 8


class RangeUnsupportedError(RuntimeError):
    """服务端不支持或未正确响应 Range 请求。"""


def _parse_content_range(value: str | None) -> tuple[int, int, int | None] | None:
    """解析 ``bytes start-end/total``，解析失败返回 ``None``。"""
    if not value or not value.lower().startswith("bytes "):
        return None

    try:
        range_part, _, total_part = value[6:].partition("/")
        start_str, _, end_str = range_part.partition("-")
        start = int(start_str)
        end = int(end_str)
        total = int(total_part) if total_part not in ("", "*") else None
    except (TypeError, ValueError):
        return None

    return start, end, total


class DownloadAccelerator:
    """使用多个并发 Range 请求按序输出文件内容。"""

    def __init__(self, http_client: httpx.AsyncClient, thread_count: int = 4):
        self.client = http_client
        self.thread_count = max(1, min(int(thread_count or 1), 16))

    async def probe(self, url: str, expected_size: int | None = None) -> int | None:
        """探测是否支持 Range，返回文件总大小。

        返回 ``None`` 表示不支持 Range 或大小不可信，调用方应使用单流下载。
        """
        try:
            async with self.client.stream(
                "GET", url, headers={"Range": "bytes=0-0"}, follow_redirects=True
            ) as response:
                if response.status_code != 206:
                    return None
                parsed = _parse_content_range(response.headers.get("content-range"))
                if not parsed:
                    return None
                start, end, total = parsed
                if start != 0 or end != 0 or not total:
                    return None
                if expected_size and total != expected_size:
                    return None
                # 读取并丢弃这 1 个字节，确保连接正常关闭
                async for _ in response.aiter_bytes():
                    pass
                return total
        except (httpx.HTTPError, ValueError):
            return None

    async def stream(self, url: str, file_size: int) -> AsyncGenerator[bytes, None]:
        """并发下载并按字节顺序输出内容。

        Raises:
            RangeUnsupportedError: 服务端未按 Range 返回数据。
        """
        if file_size <= 0:
            return

        parts = min(self.thread_count, max(1, file_size // (64 * 1024)))
        part_size = -(-file_size // parts)  # 向上取整

        queues: list[asyncio.Queue[bytes | BaseException | None]] = [
            asyncio.Queue(maxsize=_QUEUE_MAX_CHUNKS) for _ in range(parts)
        ]

        async def fetch_part(index: int, start: int, end: int) -> None:
            queue = queues[index]
            try:
                async with self.client.stream(
                    "GET",
                    url,
                    headers={"Range": f"bytes={start}-{end}"},
                    follow_redirects=True,
                ) as response:
                    if response.status_code != 206:
                        raise RangeUnsupportedError(
                            f"分段 {index} 返回状态码 {response.status_code}，服务端不支持 Range"
                        )

                    parsed = _parse_content_range(response.headers.get("content-range"))
                    if not parsed or parsed[0] != start:
                        raise RangeUnsupportedError(
                            f"分段 {index} 的 Content-Range 与请求不匹配: "
                            f"{response.headers.get('content-range')}"
                        )

                    async for chunk in response.aiter_bytes(_CHUNK_SIZE):
                        if chunk:
                            await queue.put(chunk)
            except asyncio.CancelledError:
                raise
            except BaseException as exc:
                # 把异常交给消费端，保证错误不会被静默吞掉
                await queue.put(exc)
                raise
            finally:
                await queue.put(None)

        tasks: list[asyncio.Task[None]] = []
        for index in range(parts):
            start = index * part_size
            end = min(file_size - 1, start + part_size - 1)
            if start > end:
                break
            tasks.append(asyncio.create_task(fetch_part(index, start, end)))

        try:
            for index in range(len(tasks)):
                queue = queues[index]
                while True:
                    item = await queue.get()
                    if item is None:
                        break
                    if isinstance(item, BaseException):
                        raise item
                    yield item
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
