"""配置校验测试。"""

import pytest
from fastapi import HTTPException

from app.api.settings import _validate_config


@pytest.mark.parametrize(
    "channel",
    ["@my_channel", "-1001234567890", "1217089572"],
)
def test_accepts_supported_channel_formats(channel):
    _validate_config({"CHANNEL_NAME": channel})


@pytest.mark.parametrize(
    "channel",
    ["my_channel", "-100abc", "0", "01234567", "@", "@bad name"],
)
def test_rejects_invalid_channel_formats(channel):
    with pytest.raises(HTTPException) as exc_info:
        _validate_config({"CHANNEL_NAME": channel})
    assert exc_info.value.status_code == 400


def test_accepts_local_bot_api_config():
    _validate_config(
        {
            "TELEGRAM_API_BASE": "http://telegram-bot-api:8081/bot",
            "TELEGRAM_FILE_BASE": "http://telegram-bot-api:8081/file/bot",
            "TELEGRAM_LOCAL_MODE": True,
            "TELEGRAM_LOCAL_FILE_ROOT": "/var/lib/telegram-bot-api",
            "TELEGRAM_LOCAL_FILE_MOUNT": "/var/lib/telegram-bot-api",
        }
    )


@pytest.mark.parametrize(
    "cfg",
    [
        {"TELEGRAM_API_BASE": "telegram-bot-api:8081/bot"},
        {"TELEGRAM_FILE_BASE": "ftp://example.com/file/bot"},
        {"TELEGRAM_LOCAL_FILE_ROOT": "relative/path"},
        {"TELEGRAM_LOCAL_FILE_MOUNT": "relative/path"},
    ],
)
def test_rejects_invalid_local_bot_api_config(cfg):
    with pytest.raises(HTTPException) as exc_info:
        _validate_config(cfg)
    assert exc_info.value.status_code == 400
