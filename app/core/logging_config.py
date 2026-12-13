"""统一日志配置。

只在根 logger 上挂载一次 handler，业务模块通过 ``get_logger`` 复用，
避免每个模块各挂一个 handler 导致同一条日志被重复输出。
"""

from __future__ import annotations

import logging
import os
import sys

LOG_LEVEL_MAP = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
NUMERIC_LOG_LEVEL = LOG_LEVEL_MAP.get(LOG_LEVEL, logging.INFO)

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s:%(lineno)d - %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class ColoredFormatter(logging.Formatter):
    """终端彩色日志格式化器；输出到文件或非 TTY 时自动降级为纯文本。"""

    COLORS = {
        "DEBUG": "\033[36m",
        "INFO": "\033[32m",
        "WARNING": "\033[33m",
        "ERROR": "\033[31m",
        "CRITICAL": "\033[41m",
    }
    RESET = "\033[0m"

    def __init__(self, *args, use_color: bool = True, **kwargs):
        super().__init__(*args, **kwargs)
        self.use_color = use_color

    def format(self, record: logging.LogRecord) -> str:
        if not self.use_color:
            return super().format(record)

        color = self.COLORS.get(record.levelname, "")
        original = record.levelname
        record.levelname = f"{color}{original}{self.RESET}"
        try:
            return super().format(record)
        finally:
            record.levelname = original


def _build_handler() -> logging.Handler:
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(NUMERIC_LOG_LEVEL)
    use_color = sys.stdout.isatty() and os.getenv("NO_COLOR") is None
    handler.setFormatter(ColoredFormatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT, use_color=use_color))
    return handler


def setup_logging() -> None:
    """初始化根 logger（可重复调用）。"""
    root = logging.getLogger()
    root.setLevel(NUMERIC_LOG_LEVEL)

    if root.handlers:
        return

    root.addHandler(_build_handler())

    log_file = os.getenv("LOG_FILE")
    if log_file:
        try:
            file_handler = logging.FileHandler(log_file, encoding="utf-8")
            file_handler.setLevel(logging.DEBUG)
            file_handler.setFormatter(logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT))
            root.addHandler(file_handler)
        except OSError as exc:
            root.warning("无法创建日志文件 %s: %s", log_file, exc)

    # 降低第三方库的日志噪音
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("telegram").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """获取业务 logger（复用根 handler，不重复挂载）。"""
    logger = logging.getLogger(name)
    logger.setLevel(NUMERIC_LOG_LEVEL)
    return logger
