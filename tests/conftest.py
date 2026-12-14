"""测试环境初始化。

在导入应用模块之前设置数据目录，避免测试污染项目根目录下的 data/。
"""

import os
import tempfile

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="gramdrive-test-"))
os.environ.setdefault("DOWNLOAD_DIR", tempfile.mkdtemp(prefix="gramdrive-downloads-"))
os.environ.setdefault("LOG_LEVEL", "WARNING")


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_config_cache():
    from app.core.config import invalidate_settings_cache

    invalidate_settings_cache()
    yield
    invalidate_settings_cache()
