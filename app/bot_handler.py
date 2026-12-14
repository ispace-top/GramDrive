import asyncio
import json
from datetime import UTC
from urllib.parse import quote

from telegram import Update
from telegram.ext import Application, ContextTypes, MessageHandler, filters

from . import database
from .core.config import TELEGRAM_CLOUD_DOWNLOAD_LIMIT_BYTES, get_telegram_endpoint_config
from .core.logging_config import get_logger
from .events import build_file_event, file_update_queue
from .services.telegram_service import get_telegram_service

logger = get_logger(__name__)

# 官方 Bot API 下载上限约 20MB；Local Bot API Server 模式改用配置的 2GB 上限。
BOT_API_DOWNLOAD_LIMIT_BYTES = TELEGRAM_CLOUD_DOWNLOAD_LIMIT_BYTES


def _get_bot_settings(context: ContextTypes.DEFAULT_TYPE) -> dict:
    """获取最新的应用设置。"""
    # 直接从数据库读取以确保获取到的是最新值，而不是启动时的快照
    try:
        return database.get_app_settings_from_db()
    except Exception:
        return {}


async def handle_new_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    处理新增的文件或照片，将其元数据存入数据库，并通过队列发送通知。
    在函数内部检查消息来源是否为授权的聊天（私聊、群组或频道）。
    """
    settings = _get_bot_settings(context)
    message = update.message or update.channel_post

    # 1. 确保有消息
    if not message:
        logger.debug("【Bot】收到消息但无效，已忽略")
        return

    # 2. 检查消息来源是否为指定的频道/群组
    channel_identifier = settings.get("CHANNEL_NAME")
    if not channel_identifier:
        logger.warning(
            "【Bot】CHANNEL_NAME 未设置，无法处理文件。消息ID: %d",
            message.message_id if message else "unknown",
        )
        return

    chat = message.chat
    is_allowed = False
    # 检查是公开频道 (e.g., "@username") 还是私密频道 (e.g., "-100123456789")
    if channel_identifier.startswith("@"):
        if chat.username and chat.username == channel_identifier.lstrip("@"):
            is_allowed = True
    else:
        if str(chat.id) == channel_identifier:
            is_allowed = True

    if not is_allowed:
        logger.debug(
            f"【Bot】消息来自未授权的聊天。聊天ID: {chat.id}，消息ID: {message.message_id}"
        )
        return

    # 3. 确定文件/照片信息
    file_obj = None
    file_name = None
    mime_type = None

    if message.document:
        file_obj = message.document
        file_name = file_obj.file_name or f"document_{message.message_id}"
        mime_type = file_obj.mime_type
        logger.debug(f"【Bot】检测到文档。文件名: {file_name}，mime_type: {mime_type}")
    elif message.photo:
        # 选择分辨率最高的照片
        file_obj = message.photo[-1]
        # 为照片创建一个默认文件名
        file_name = f"photo_{message.message_id}.jpg"
        mime_type = "image/jpeg"  # PhotoSize object does not have mime_type, so we hardcode it
        logger.debug(f"【Bot】检测到照片。文件名: {file_name}")
    elif message.video:
        file_obj = message.video
        file_name = file_obj.file_name or f"video_{message.message_id}.mp4"
        mime_type = file_obj.mime_type
        logger.debug(
            f"【Bot】检测到视频。文件名: {file_name}，mime_type: {mime_type}，大小: {file_obj.file_size} bytes"
        )
    elif message.audio:
        file_obj = message.audio
        file_name = file_obj.file_name or f"audio_{message.message_id}.mp3"
        mime_type = file_obj.mime_type
        logger.debug(f"【Bot】检测到音频。文件名: {file_name}，mime_type: {mime_type}")
    else:
        logger.debug(f"【Bot】消息不包含支持的媒体类型。消息ID: {message.message_id}")

    # 4. 如果成功获取到文件或照片对象，则处理它
    if file_obj and file_name:
        if file_name.endswith(".manifest"):
            logger.debug(f"【Bot】跳过清单文件。文件名: {file_name}")
            return

        # 注意：这里不按 DOWNLOAD_MAX_SIZE 过滤。该配置只控制“是否自动下载到本地”，
        # 若用它过滤元数据登记，会导致大文件既不显示也无法分享。
        file_size = file_obj.file_size or 0
        file_size_mb = file_size / 1024 / 1024

        endpoint = get_telegram_endpoint_config()
        max_size = (
            endpoint["local_max_size"]
            if endpoint["local_mode"]
            else BOT_API_DOWNLOAD_LIMIT_BYTES
        )
        if file_size > max_size:
            limit_label = "本地 Bot API 约 2GB" if endpoint["local_mode"] else "Telegram Bot API 约 20MB"
            logger.warning(
                "【Bot】文件 %.2fMB 超过 %s 下载限制，跳过登记: %s。"
                "请通过网页或 PicGo 上传，应用会自动分块。",
                file_size_mb,
                limit_label,
                file_name,
            )
            if message.chat.type == "private":
                try:
                    await message.reply_text(
                        f"这个文件超过 {limit_label} 的下载限制，已跳过。"
                        "请通过 GramDrive 网页或 PicGo 上传，应用会自动分块存储。"
                    )
                except Exception as exc:
                    logger.debug("【Bot】发送超大文件提示失败: %s", exc)
            return

        # 使用复合ID "message_id:file_id"
        composite_id = f"{message.message_id}:{file_obj.file_id}"
        logger.info(
            "【Bot】处理新文件。文件名: %s，大小: %.2fMB，mime_type: %s，消息ID: %s",
            file_name,
            file_size_mb,
            mime_type,
            message.message_id,
        )

        short_id = await asyncio.to_thread(
            database.add_file_metadata,
            file_name,
            composite_id,
            file_size,
            mime_type,
        )

        upload_date = message.date.astimezone(UTC).isoformat()
        file_event = build_file_event(
            action="add",
            file_id=composite_id,
            filename=file_name,
            filesize=file_size,
            upload_date=upload_date,
            short_id=short_id,
            mime_type=mime_type,
        )
        await file_update_queue.put(json.dumps(file_event))


async def handle_get_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    处理对文件消息回复 "get" 的情况。
    """
    if not (update.message and update.message.reply_to_message):
        return

    # 检查回复的文本是否完全是 "get"
    if update.message.text.lower().strip() != "get":
        return

    if not (update.message.reply_to_message.document or update.message.reply_to_message.photo):
        await update.message.reply_text("请回复到一个文件/图片消息，并发送 get 来获取下载链接。")
        return

    replied_message = update.message.reply_to_message
    document = replied_message.document or replied_message.photo[-1]
    file_id = document.file_id
    file_name = getattr(document, "file_name", None) or f"photo_{replied_message.message_id}.jpg"
    settings = _get_bot_settings(context)

    final_file_id = f"{replied_message.message_id}:{file_id}"
    final_file_name = file_name

    # 如果是清单文件，我们需要解析它以获取原始文件名
    if file_name.endswith(".manifest"):
        telegram_service = get_telegram_service()
        (
            ok,
            original_filename,
            error_message,
        ) = await telegram_service.try_get_manifest_original_filename(file_id)
        if not ok:
            await update.message.reply_text(f"错误：解析清单文件失败：{error_message}")
            return
        final_file_name = original_filename

    file_path = f"/d/{final_file_id}/{quote(final_file_name)}"

    if settings.get("BASE_URL"):
        base_url = (settings.get("BASE_URL") or "http://127.0.0.1:8000").strip("/")
        download_link = f"{base_url}{file_path}"
        reply_text = f"这是 '{final_file_name}' 的下载链接:\n{download_link}"
    else:
        reply_text = f"这是 '{final_file_name}' 的下载路径 (请自行拼接域名):\n`{file_path}`"

    await update.message.reply_text(reply_text)


async def handle_deleted_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    处理消息删除事件，同步删除数据库中的文件记录。
    """
    # 在 `python-telegram-bot` v20+ 中，删除事件是通过 `update.edited_message` 捕获的，
    # 当消息被删除时，它会变成一个内容为空的 `edited_message`。
    # 我们通过检查 `update.edited_message` 是否存在来判断消息是否被删除。
    edited = update.edited_message
    if (
        edited
        and not edited.text
        and not edited.caption
        and not edited.document
        and not edited.photo
        and not edited.video
        and not edited.audio
    ):
        message_id = edited.message_id
        deleted_file_id = database.delete_file_by_message_id(message_id)
        if deleted_file_id:
            delete_event = build_file_event(action="delete", file_id=deleted_file_id)
            await file_update_queue.put(json.dumps(delete_event))


def create_bot_app(settings: dict) -> Application:
    bot_token = (settings.get("BOT_TOKEN") or "").strip()
    if not bot_token:
        logger.warning("BOT_TOKEN 未配置，机器人功能将不可用")
        raise ValueError("BOT_TOKEN not configured.")

    endpoint = get_telegram_endpoint_config()
    builder = Application.builder().token(bot_token)
    if endpoint["api_base"]:
        builder = builder.base_url(endpoint["api_base"])
    if endpoint["file_base"]:
        builder = builder.base_file_url(endpoint["file_base"])
    if endpoint["local_mode"]:
        builder = builder.local_mode(True)
    application = builder.build()
    application.bot_data["settings"] = settings

    # --- 添加处理器 ---

    # 1. 处理对文件消息回复 "get" 的情况 (在任何地方)
    get_handler = MessageHandler(
        filters.TEXT & (~filters.COMMAND) & filters.REPLY, handle_get_reply
    )
    application.add_handler(get_handler)

    # 2. 只处理文件和照片消息
    new_file_handler = MessageHandler(
        (filters.UpdateType.MESSAGE | filters.UpdateType.CHANNEL_POST)
        & (filters.Document.ALL | filters.PHOTO | filters.VIDEO | filters.AUDIO),
        handle_new_file,
    )
    application.add_handler(new_file_handler, group=0)

    # 3. 处理消息删除事件
    # 注意：机器人需要有管理员权限才能接收到此事件
    delete_handler = MessageHandler(filters.UpdateType.EDITED_MESSAGE, handle_deleted_message)
    application.add_handler(delete_handler, group=1)

    return application
