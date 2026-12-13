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
