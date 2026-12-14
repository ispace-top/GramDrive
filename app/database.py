"""SQLite 持久化层。

并发模型：
- 写操作通过进程内 ``db_lock`` 串行化，避免同一进程内的写冲突；
- 读操作不加锁，依赖 SQLite 的 WAL 快照与 ``busy_timeout``，不会被写操作阻塞；
- 每个操作使用独立连接并在结束时关闭，连接不跨线程复用。
"""

from __future__ import annotations

import os
import secrets
import sqlite3
import string
import threading
from datetime import datetime, timedelta

from .core.logging_config import get_logger

# 尽早加载项目根目录的 .env，保证本地开发时 DATA_DIR / DOWNLOAD_DIR 生效
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

# 使用绝对路径，确保 Docker 环境正常工作；本地开发默认落盘到 ./data
DATA_DIR = os.getenv("DATA_DIR") or os.path.join(os.getcwd(), "data")
os.makedirs(DATA_DIR, exist_ok=True)
DATABASE_URL = os.path.join(DATA_DIR, "file_metadata.db")
# Docker 中由环境变量指定为 /app/downloads；本地默认使用 ./downloads
DEFAULT_DOWNLOAD_DIR = os.getenv("DOWNLOAD_DIR") or os.path.join(os.getcwd(), "downloads")

logger = get_logger(__name__)

# 写操作锁
db_lock = threading.Lock()

# 下载状态占位符前缀
DOWNLOADING_PREFIX = "__downloading_"
ERROR_PREFIX = "__error_"
DEFAULT_MAX_RETRIES = 5

# 文档类型的 MIME 列表（用于分类过滤）
DOCUMENT_MIME_TYPES = (
    "application/pdf",
    "application/msword",
    "application/vnd.ms-excel",
    "application/vnd.ms-powerpoint",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
)

# 需要补齐的历史列（列名 -> 列定义）
_FILES_COLUMN_MIGRATIONS: dict[str, str] = {
    "short_id": "TEXT",
    "local_path": "TEXT",
    "download_count": "INTEGER DEFAULT 0",
    "mime_type": "TEXT",
    "retry_count": "INTEGER DEFAULT 0",
    "last_retry_time": "TIMESTAMP",
}

_SETTINGS_COLUMN_MIGRATIONS: dict[str, str] = {
    "auto_download_enabled": "INTEGER DEFAULT 1",
    "download_dir": f"TEXT DEFAULT '{DEFAULT_DOWNLOAD_DIR}'",
    "download_file_types": "TEXT DEFAULT 'image,video'",
    "download_max_size": "INTEGER DEFAULT 10737418240",
    "download_min_size": "INTEGER DEFAULT 0",
    "download_threads": "INTEGER DEFAULT 3",
    "download_polling_interval": "INTEGER DEFAULT 60",
    "download_max_retries": f"INTEGER DEFAULT {DEFAULT_MAX_RETRIES}",
    "telegram_api_base": "TEXT",
    "telegram_file_base": "TEXT",
    "telegram_local_mode": "INTEGER",
    "telegram_local_file_root": "TEXT",
    "telegram_local_file_mount": "TEXT",
    "telegram_local_max_file_size": "INTEGER",
}


def get_db_connection() -> sqlite3.Connection:
    """获取数据库连接并设置并发相关 PRAGMA。"""
    conn = sqlite3.connect(DATABASE_URL, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # WAL 允许读写并发；busy_timeout 让写操作排队而不是立刻报 locked
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def generate_short_id(length: int = 6) -> str:
    """生成分享用的短链接 ID（使用密码学安全随机数）。"""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _ensure_columns(cursor: sqlite3.Cursor, table: str, migrations: dict[str, str]) -> None:
    """按需为已存在的表补齐新增列。"""
    cursor.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cursor.fetchall()}
    for column, ddl in migrations.items():
        if column in existing:
            continue
        logger.info("数据库迁移: 为 %s 添加列 %s", table, column)
        try:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        except sqlite3.DatabaseError as exc:
            logger.error("数据库迁移失败: %s.%s - %s", table, column, exc)


def init_db() -> None:
    """初始化数据库表结构与索引。可重复执行。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    file_id TEXT NOT NULL UNIQUE,
                    filesize INTEGER NOT NULL,
                    upload_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    short_id TEXT UNIQUE,
                    local_path TEXT,
                    download_count INTEGER DEFAULT 0,
                    mime_type TEXT,
                    retry_count INTEGER DEFAULT 0,
                    last_retry_time TIMESTAMP
                );
                """
            )
            _ensure_columns(cursor, "files", _FILES_COLUMN_MIGRATIONS)

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS file_tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_id TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(file_id, tag),
                    FOREIGN KEY(file_id) REFERENCES files(file_id) ON DELETE CASCADE
                );
                """
            )

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    bot_token TEXT,
                    channel_name TEXT,
                    pass_word TEXT,
                    picgo_api_key TEXT,
                    base_url TEXT,
                    auto_download_enabled INTEGER DEFAULT 1,
                    download_dir TEXT,
                    download_file_types TEXT DEFAULT 'image,video',
                    download_max_size INTEGER DEFAULT 10737418240,
                    download_min_size INTEGER DEFAULT 0,
                    download_threads INTEGER DEFAULT 3,
                    download_polling_interval INTEGER DEFAULT 60,
                    download_max_retries INTEGER DEFAULT 5,
                    telegram_api_base TEXT,
                    telegram_file_base TEXT,
                    telegram_local_mode INTEGER,
                    telegram_local_file_root TEXT,
                    telegram_local_file_mount TEXT,
                    telegram_local_max_file_size INTEGER
                );
                """
            )
            _ensure_columns(cursor, "app_settings", _SETTINGS_COLUMN_MIGRATIONS)

            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    expires_at TIMESTAMP NOT NULL
                );
                """
            )

            # 索引
            cursor.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_files_short_id ON files(short_id)"
            )
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_files_upload_date ON files(upload_date)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_files_mime_type ON files(mime_type)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_file_tags_tag ON file_tags(tag)")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_file_tags_file_id ON file_tags(file_id)")
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at)"
            )

            # 仅在缺失时写入默认配置行，不覆盖用户已有设置
            cursor.execute("INSERT OR IGNORE INTO app_settings (id) VALUES (1)")

            conn.commit()
            logger.info("数据库已成功初始化（%s）", DATABASE_URL)
        finally:
            conn.close()


def _get_file_category_from_mime(mime_type: str | None, filename: str | None = None) -> str:
    """根据 MIME 类型或扩展名推断文件类别。

    Returns:
        文件类别（英文）: ``image`` / ``video`` / ``audio`` / ``document`` / ``other``
    """
    if mime_type:
        if mime_type.startswith("image/"):
            return "image"
        if mime_type.startswith("video/"):
            return "video"
        if mime_type.startswith("audio/"):
            return "audio"
        if mime_type in DOCUMENT_MIME_TYPES:
            return "document"

    if filename:
        filename_lower = filename.lower()
        if any(
            filename_lower.endswith(ext)
            for ext in (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico", ".avif")
        ):
            return "image"
        if any(
            filename_lower.endswith(ext)
            for ext in (".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".webm", ".m4v", ".3gp")
        ):
            return "video"
        if any(
            filename_lower.endswith(ext)
            for ext in (".mp3", ".wav", ".aac", ".flac", ".ogg", ".wma", ".m4a", ".opus")
        ):
            return "audio"
        if any(
            filename_lower.endswith(ext)
            for ext in (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods")
        ):
            return "document"

    return "other"


def _escape_like(value: str) -> str:
    """转义 LIKE 通配符，避免用户输入被当作模式。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _compute_download_status(file_info: dict, max_retries: int = DEFAULT_MAX_RETRIES) -> dict:
    """根据 local_path 与 retry_count 计算下载状态。"""
    local_path = file_info.get("local_path") or ""
    retry_count = file_info.get("retry_count") or 0

    if not local_path:
        return {"status": "pending", "label": "待下载"}

    if local_path.startswith(DOWNLOADING_PREFIX):
        return {"status": "downloading", "label": "下载中"}

    if local_path.startswith(ERROR_PREFIX):
        if retry_count >= max_retries:
            return {
                "status": "failed",
                "label": "下载失败",
                "retry_count": retry_count,
                "max_retries": max_retries,
            }
        return {
            "status": "retrying",
            "label": f"重试中 ({retry_count}/{max_retries})",
            "retry_count": retry_count,
            "max_retries": max_retries,
        }

    return {"status": "completed", "label": "已下载"}


def get_all_files(
    category: str | None = None,
    sort_by: str | None = None,
    sort_order: str | None = None,
    local_only: bool = True,
    search: str | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> list[dict]:
    """获取文件元数据列表。

    Args:
        category: 英文或中文类别（image/video/audio/document/other）
        sort_by: 排序字段（filename/filesize/upload_date）
        sort_order: asc 或 desc
        local_only: 只返回本地已存在（含下载中/重试中）的文件
        search: 按文件名模糊搜索
        max_retries: 计算下载状态时使用的最大重试次数
    """
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        query = (
            "SELECT filename, file_id, filesize, upload_date, short_id, mime_type, "
            "local_path, retry_count, last_retry_time FROM files"
        )
        params: list[object] = []
        where_clauses: list[str] = []

        if local_only:
            where_clauses.append("local_path IS NOT NULL AND local_path != ''")

        if category:
            category_lower = category.lower()
            if category_lower in ("image", "图片"):
                where_clauses.append("mime_type LIKE 'image/%'")
            elif category_lower in ("video", "视频"):
                where_clauses.append("mime_type LIKE 'video/%'")
            elif category_lower in ("audio", "音频"):
                where_clauses.append("mime_type LIKE 'audio/%'")
            elif category_lower in ("document", "文档"):
                placeholders = ", ".join("?" for _ in DOCUMENT_MIME_TYPES)
                where_clauses.append(f"mime_type IN ({placeholders})")
                params.extend(DOCUMENT_MIME_TYPES)
            elif category_lower in ("other", "其他"):
                placeholders = ", ".join("?" for _ in DOCUMENT_MIME_TYPES)
                where_clauses.append(
                    "(mime_type IS NULL OR ("
                    "mime_type NOT LIKE 'image/%' AND "
                    "mime_type NOT LIKE 'video/%' AND "
                    "mime_type NOT LIKE 'audio/%' AND "
                    f"mime_type NOT IN ({placeholders})"
                    "))"
                )
                params.extend(DOCUMENT_MIME_TYPES)

        if search:
            where_clauses.append("filename LIKE ? ESCAPE '\\'")
            params.append(f"%{_escape_like(search)}%")

        if where_clauses:
            query += " WHERE " + " AND ".join(where_clauses)

        order_map = {
            "filename": "filename",
            "filesize": "filesize",
            "upload_date": "upload_date",
        }
        safe_sort_by = order_map.get(sort_by or "", "upload_date")
        safe_sort_order = "ASC" if (sort_order or "").lower() == "asc" else "DESC"
        query += f" ORDER BY {safe_sort_by} {safe_sort_order}, id DESC"

        cursor.execute(query, params)
        files = []
        for row in cursor.fetchall():
            item = dict(row)
            item["download_status"] = _compute_download_status(item, max_retries)
            files.append(item)
        return files
    finally:
        conn.close()


def add_file_metadata(
    filename: str, file_id: str, filesize: int, mime_type: str | None = None
) -> str:
    """新增文件元数据；若 ``file_id`` 已存在则返回原有的 short_id。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()

            for attempt in range(5):
                short_id = generate_short_id()
                try:
                    cursor.execute(
                        "INSERT INTO files (filename, file_id, filesize, short_id, mime_type) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (filename, file_id, filesize, short_id, mime_type),
                    )
                    conn.commit()
                    logger.info(
                        "【数据库】文件元数据已添加。文件名: %s，short_id: %s，大小: %s bytes",
                        filename,
                        short_id,
                        filesize,
                    )
                    return short_id
                except sqlite3.IntegrityError as exc:
                    if "short_id" in str(exc):
                        logger.debug("【数据库】short_id 冲突，重试 (%d/5)", attempt + 1)
                        continue

                    cursor.execute("SELECT short_id FROM files WHERE file_id = ?", (file_id,))
                    row = cursor.fetchone()
                    if row and row[0]:
                        logger.info("【数据库】文件已存在，返回现有 short_id: %s", row[0])
                        return row[0]
                    if row:
                        # 历史数据缺少 short_id，补齐
                        new_short_id = generate_short_id()
                        cursor.execute(
                            "UPDATE files SET short_id = ? WHERE file_id = ?",
                            (new_short_id, file_id),
                        )
                        conn.commit()
                        return new_short_id
                    logger.error("【数据库】file_id 冲突但记录不存在: %s", file_id)
                    raise

            raise RuntimeError("无法生成唯一的 short_id（已重试 5 次）")
        finally:
            conn.close()


def get_file_by_id(identifier: str) -> dict | None:
    """通过 ``short_id`` 或 ``file_id`` 查询单个文件。"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT filename, filesize, upload_date, file_id, short_id, local_path, "
            "mime_type, download_count, retry_count, last_retry_time "
            "FROM files WHERE short_id = ? OR file_id = ?",
            (identifier, identifier),
        )
        result = cursor.fetchone()
        if not result:
            return None
        item = dict(result)
        item["download_status"] = _compute_download_status(item)
        return item
    finally:
        conn.close()


def delete_file_metadata(file_id: str) -> bool:
    """根据 file_id 删除文件元数据及其标签。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT filename FROM files WHERE file_id = ?", (file_id,))
            file_row = cursor.fetchone()
            filename = file_row["filename"] if file_row else "unknown"

            cursor.execute("DELETE FROM file_tags WHERE file_id = ?", (file_id,))
            cursor.execute("DELETE FROM files WHERE file_id = ?", (file_id,))
            conn.commit()
            deleted = cursor.rowcount > 0
            if deleted:
                logger.info(
                    "【数据库】文件元数据已删除。文件名: %s，file_id: %s", filename, file_id
                )
            else:
                logger.warning("【数据库】文件元数据删除失败（未找到）: %s", file_id)
            return deleted
        finally:
            conn.close()


def delete_file_by_message_id(message_id: int) -> str | None:
    """根据 Telegram 消息 ID 删除文件记录，返回被删除的 file_id。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT file_id FROM files WHERE file_id LIKE ?", (f"{message_id}:%",))
            result = cursor.fetchone()
            if not result:
                return None

            file_id = result[0]
            cursor.execute("DELETE FROM file_tags WHERE file_id = ?", (file_id,))
            cursor.execute("DELETE FROM files WHERE file_id = ?", (file_id,))
            conn.commit()
            logger.info("已从数据库中删除与消息 ID %s 关联的文件: %s", message_id, file_id)
            return file_id
        finally:
            conn.close()


def get_app_settings_from_db() -> dict:
    """读取应用设置（单行配置）。"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT bot_token, channel_name, pass_word, picgo_api_key, base_url,
                   auto_download_enabled, download_dir, download_file_types,
                   download_max_size, download_min_size, download_threads,
                   download_polling_interval, download_max_retries,
                   telegram_api_base, telegram_file_base, telegram_local_mode,
                   telegram_local_file_root, telegram_local_file_mount,
                   telegram_local_max_file_size
            FROM app_settings WHERE id = 1
            """
        )
        row = cursor.fetchone()
        if not row:
            return {}
        return {
            "BOT_TOKEN": row[0],
            "CHANNEL_NAME": row[1],
            "PASS_WORD": row[2],
            "PICGO_API_KEY": row[3],
            "BASE_URL": row[4],
            "AUTO_DOWNLOAD_ENABLED": bool(row[5]) if row[5] is not None else True,
            "DOWNLOAD_DIR": row[6] or DEFAULT_DOWNLOAD_DIR,
            "DOWNLOAD_FILE_TYPES": row[7] or "image,video",
            # 0 是合法值（表示不限制），因此不能用 or 兜底
            "DOWNLOAD_MAX_SIZE": row[8] if row[8] is not None else 10737418240,
            "DOWNLOAD_MIN_SIZE": row[9] if row[9] is not None else 0,
            "DOWNLOAD_THREADS": row[10] if row[10] is not None else 3,
            "DOWNLOAD_POLLING_INTERVAL": row[11] if row[11] is not None else 60,
            "DOWNLOAD_MAX_RETRIES": (row[12] if row[12] is not None else DEFAULT_MAX_RETRIES),
            "TELEGRAM_API_BASE": row[13],
            "TELEGRAM_FILE_BASE": row[14],
            "TELEGRAM_LOCAL_MODE": bool(row[15]) if row[15] is not None else None,
            "TELEGRAM_LOCAL_FILE_ROOT": row[16],
            "TELEGRAM_LOCAL_FILE_MOUNT": row[17],
            "TELEGRAM_LOCAL_MAX_FILE_SIZE": row[18],
        }
    finally:
        conn.close()


def save_app_settings_to_db(payload: dict) -> None:
    """保存应用设置（单行更新）。"""

    def norm(value):
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                UPDATE app_settings
                SET bot_token = ?, channel_name = ?, pass_word = ?, picgo_api_key = ?, base_url = ?,
                    auto_download_enabled = ?, download_dir = ?, download_file_types = ?,
                    download_max_size = ?, download_min_size = ?, download_threads = ?,
                    download_polling_interval = ?, download_max_retries = ?,
                    telegram_api_base = ?, telegram_file_base = ?, telegram_local_mode = ?,
                    telegram_local_file_root = ?, telegram_local_file_mount = ?,
                    telegram_local_max_file_size = ?
                WHERE id = 1
                """,
                (
                    norm(payload.get("BOT_TOKEN")),
                    norm(payload.get("CHANNEL_NAME")),
                    norm(payload.get("PASS_WORD")),
                    norm(payload.get("PICGO_API_KEY")),
                    norm(payload.get("BASE_URL")),
                    1 if payload.get("AUTO_DOWNLOAD_ENABLED") else 0,
                    norm(payload.get("DOWNLOAD_DIR")) or DEFAULT_DOWNLOAD_DIR,
                    norm(payload.get("DOWNLOAD_FILE_TYPES")) or "image,video",
                    payload.get("DOWNLOAD_MAX_SIZE")
                    if payload.get("DOWNLOAD_MAX_SIZE") is not None
                    else 0,
                    payload.get("DOWNLOAD_MIN_SIZE")
                    if payload.get("DOWNLOAD_MIN_SIZE") is not None
                    else 0,
                    payload.get("DOWNLOAD_THREADS") or 3,
                    payload.get("DOWNLOAD_POLLING_INTERVAL") or 60,
                    payload.get("DOWNLOAD_MAX_RETRIES")
                    if payload.get("DOWNLOAD_MAX_RETRIES") is not None
                    else DEFAULT_MAX_RETRIES,
                    norm(payload.get("TELEGRAM_API_BASE")),
                    norm(payload.get("TELEGRAM_FILE_BASE")),
                    (
                        None
                        if payload.get("TELEGRAM_LOCAL_MODE") is None
                        else 1
                        if payload.get("TELEGRAM_LOCAL_MODE")
                        else 0
                    ),
                    norm(payload.get("TELEGRAM_LOCAL_FILE_ROOT")),
                    norm(payload.get("TELEGRAM_LOCAL_FILE_MOUNT")),
                    payload.get("TELEGRAM_LOCAL_MAX_FILE_SIZE"),
                ),
            )
            conn.commit()
        finally:
            conn.close()


def reset_app_settings_in_db() -> None:
    """重置应用设置（清空配置，恢复默认下载参数）。"""
    logger.info("【数据库】开始重置应用设置")
    save_app_settings_to_db(
        {
            "BOT_TOKEN": None,
            "CHANNEL_NAME": None,
            "PASS_WORD": None,
            "PICGO_API_KEY": None,
            "BASE_URL": None,
            "AUTO_DOWNLOAD_ENABLED": True,
            "DOWNLOAD_DIR": DEFAULT_DOWNLOAD_DIR,
            "DOWNLOAD_FILE_TYPES": "image,video",
            "DOWNLOAD_MAX_SIZE": 10737418240,
            "DOWNLOAD_MIN_SIZE": 0,
            "DOWNLOAD_THREADS": 3,
            "DOWNLOAD_POLLING_INTERVAL": 60,
            "DOWNLOAD_MAX_RETRIES": DEFAULT_MAX_RETRIES,
            "TELEGRAM_API_BASE": None,
            "TELEGRAM_FILE_BASE": None,
            "TELEGRAM_LOCAL_MODE": None,
            "TELEGRAM_LOCAL_FILE_ROOT": None,
            "TELEGRAM_LOCAL_FILE_MOUNT": None,
            "TELEGRAM_LOCAL_MAX_FILE_SIZE": None,
        }
    )
    logger.info("【数据库】应用设置已重置")


# ==================== 会话管理 ====================


def create_session(session_id: str, expires_in_hours: int = 24) -> None:
    """创建会话。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            expires_at = datetime.now() + timedelta(hours=expires_in_hours)
            cursor.execute(
                "INSERT OR REPLACE INTO sessions (session_id, created_at, expires_at) "
                "VALUES (?, CURRENT_TIMESTAMP, ?)",
                (session_id, expires_at.isoformat()),
            )
            conn.commit()
        finally:
            conn.close()


def get_session(session_id: str) -> dict | None:
    """获取会话；不存在或已过期返回 ``None``。"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT session_id, created_at, expires_at FROM sessions WHERE session_id = ?",
            (session_id,),
        )
        row = cursor.fetchone()
        if not row:
            return None

        try:
            expires_at = datetime.fromisoformat(row["expires_at"])
        except (TypeError, ValueError):
            return None

        if datetime.now() > expires_at:
            # 过期会话交给 cleanup_expired_sessions 统一清理，避免读路径写库
            return None

        return {
            "session_id": row["session_id"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
        }
    finally:
        conn.close()


def delete_session(session_id: str) -> bool:
    """删除指定会话。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def delete_all_sessions() -> int:
    """删除全部会话（修改密码或重置配置时调用）。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM sessions")
            conn.commit()
            deleted = cursor.rowcount
            if deleted:
                logger.info("已删除全部会话（%d 个）", deleted)
            return deleted
        finally:
            conn.close()


def cleanup_expired_sessions() -> int:
    """清理所有过期会话，返回删除数量。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM sessions WHERE expires_at < ?", (datetime.now().isoformat(),)
            )
            conn.commit()
            deleted_count = cursor.rowcount
            if deleted_count > 0:
                logger.info("已清理 %d 个过期会话", deleted_count)
            return deleted_count
        finally:
            conn.close()


# ==================== 标签管理 ====================


def add_file_tag(file_id: str, tag: str) -> bool:
    """为文件添加标签。"""
    normalized = (tag or "").strip().lower()
    if not normalized:
        return False

    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    "INSERT INTO file_tags (file_id, tag) VALUES (?, ?)",
                    (file_id, normalized),
                )
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                logger.debug("标签已存在: %s -> %s", file_id, normalized)
                return False
        finally:
            conn.close()


def remove_file_tag(file_id: str, tag: str) -> bool:
    """移除文件标签。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM file_tags WHERE file_id = ? AND tag = ?",
                (file_id, (tag or "").strip().lower()),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def get_file_tags(file_id: str) -> list[str]:
    """获取文件的全部标签。"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT tag FROM file_tags WHERE file_id = ? ORDER BY created_at",
            (file_id,),
        )
        return [row[0] for row in cursor.fetchall()]
    finally:
        conn.close()


def get_all_tags() -> list[dict]:
    """获取全部标签及使用次数。"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT tag, COUNT(*) AS count
            FROM file_tags
            GROUP BY tag
            ORDER BY count DESC, tag ASC
            """
        )
        return [{"tag": row[0], "count": row[1]} for row in cursor.fetchall()]
    finally:
        conn.close()


def get_files_by_tag(tag: str) -> list[str]:
    """按标签查询文件 ID 列表。"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT file_id FROM file_tags WHERE tag = ? ORDER BY created_at DESC",
            ((tag or "").strip().lower(),),
        )
        return [row[0] for row in cursor.fetchall()]
    finally:
        conn.close()


# ==================== 本地文件管理 ====================


def update_local_path(file_id: str, local_path: str) -> bool:
    """更新本地路径；成功下载时同时重置重试计数。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            if local_path and not local_path.startswith("__"):
                cursor.execute(
                    "UPDATE files SET local_path = ?, retry_count = 0, last_retry_time = NULL "
                    "WHERE file_id = ?",
                    (local_path, file_id),
                )
            else:
                cursor.execute(
                    "UPDATE files SET local_path = ? WHERE file_id = ?",
                    (local_path, file_id),
                )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def increment_retry_count(file_id: str) -> bool:
    """增加重试计数并记录最后重试时间。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE files SET retry_count = retry_count + 1, "
                "last_retry_time = CURRENT_TIMESTAMP WHERE file_id = ?",
                (file_id,),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def reset_retry_count(file_id: str) -> bool:
    """重置重试计数。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE files SET retry_count = 0, last_retry_time = NULL WHERE file_id = ?",
                (file_id,),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def get_local_files() -> list[dict]:
    """获取已下载到本地的文件（排除占位符）。"""
    conn = get_db_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT filename, file_id, filesize, upload_date, short_id, local_path
            FROM files
            WHERE local_path IS NOT NULL
              AND local_path != ''
              AND local_path NOT GLOB '__*'
            ORDER BY upload_date DESC
            """
        )
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def clear_local_path(file_id: str) -> bool:
    """清空本地路径字段。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("UPDATE files SET local_path = NULL WHERE file_id = ?", (file_id,))
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


def clear_error_markers() -> int:
    """清除所有占位符标记（错误/陈旧下载中），使文件可以重新下载。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("UPDATE files SET local_path = NULL WHERE local_path GLOB '__*'")
            conn.commit()
            cleared = cursor.rowcount
            if cleared > 0:
                logger.info("【数据库】已清除 %d 个下载占位符", cleared)
            return cleared
        finally:
            conn.close()


# ==================== 下载统计 ====================


def increment_download_count(file_id: str) -> bool:
    """增加文件下载计数。"""
    with db_lock:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "UPDATE files SET download_count = download_count + 1 WHERE file_id = ?",
                (file_id,),
            )
            conn.commit()
            return cursor.rowcount > 0
        finally:
            conn.close()


# ==================== 统计查询 ====================


def get_statistics() -> dict:
    """获取系统统计信息。"""
    local_filter = "local_path IS NOT NULL AND local_path != '' AND local_path NOT GLOB '__*'"

    conn = get_db_connection()
    try:
        cursor = conn.cursor()

        cursor.execute(
            "SELECT COUNT(*), COALESCE(SUM(filesize), 0), "
            "COALESCE(SUM(download_count), 0) FROM files"
        )
        row = cursor.fetchone()
        total_files, total_size, total_downloads = row[0], row[1], row[2]

        cursor.execute(
            f"SELECT COUNT(*), COALESCE(SUM(filesize), 0) FROM files WHERE {local_filter}"
        )
        row = cursor.fetchone()
        local_files_count, local_files_size = row[0], row[1]

        type_case = """
            CASE
                WHEN mime_type LIKE 'image/%' THEN 'image'
                WHEN mime_type LIKE 'video/%' THEN 'video'
                WHEN mime_type LIKE 'audio/%' THEN 'audio'
                WHEN mime_type LIKE 'application/pdf' THEN 'pdf'
                WHEN mime_type LIKE 'text/%' THEN 'text'
                ELSE 'other'
            END
        """

        cursor.execute(
            f"""
            SELECT {type_case} AS type, COUNT(*) AS count, COALESCE(SUM(filesize), 0) AS size
            FROM files
            WHERE mime_type IS NOT NULL
            GROUP BY type
            """
        )
        by_type = {row[0]: {"count": row[1], "size": row[2]} for row in cursor.fetchall()}

        cursor.execute(
            f"""
            SELECT {type_case} AS type, COUNT(*) AS count, COALESCE(SUM(filesize), 0) AS size
            FROM files
            WHERE mime_type IS NOT NULL AND {local_filter}
            GROUP BY type
            """
        )
        local_by_type = {row[0]: {"count": row[1], "size": row[2]} for row in cursor.fetchall()}

        cursor.execute(
            """
            SELECT DATE(upload_date) AS date, COUNT(*) AS count
            FROM files
            WHERE upload_date >= datetime('now', '-7 days')
            GROUP BY DATE(upload_date)
            ORDER BY date DESC
            """
        )
        recent_uploads = [{"date": row[0], "count": row[1]} for row in cursor.fetchall()]

        cursor.execute(
            """
            SELECT filename, file_id, short_id, download_count, filesize
            FROM files
            WHERE download_count > 0
            ORDER BY download_count DESC
            LIMIT 10
            """
        )
        top_downloads = [
            {
                "filename": row[0],
                "file_id": row[1],
                "short_id": row[2],
                "download_count": row[3],
                "filesize": row[4],
            }
            for row in cursor.fetchall()
        ]

        cursor.execute("SELECT COUNT(DISTINCT tag) FROM file_tags")
        total_tags = cursor.fetchone()[0]

        return {
            "total_files": total_files,
            "total_size": total_size,
            "total_downloads": total_downloads,
            "by_type": by_type,
            "local_by_type": local_by_type,
            "recent_uploads": recent_uploads,
            "top_downloads": top_downloads,
            "local_files_count": local_files_count,
            "local_files_size": local_files_size,
            "total_tags": total_tags,
        }
    finally:
        conn.close()
