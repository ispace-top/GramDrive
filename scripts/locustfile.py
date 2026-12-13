"""Locust 压测脚本。

用法：
    locust -f scripts/locustfile.py --host http://127.0.0.1:8000
    GRAMDRIVE_SESSION=<session_id> locust -f scripts/locustfile.py --headless \
        -u 50 -r 5 -t 1m --host http://127.0.0.1:8000
"""

from __future__ import annotations

import os

from locust import HttpUser, between, task

SESSION_ID = os.getenv("GRAMDRIVE_SESSION", "")


class GramDriveUser(HttpUser):
    """模拟浏览文件列表、统计页与分享链接的普通用户。"""

    wait_time = between(1, 3)

    def on_start(self) -> None:
        if SESSION_ID:
            self.client.cookies.set("tgstate_session", SESSION_ID)

    @task(5)
    def list_files(self) -> None:
        self.client.get("/api/files?local_only=false", name="/api/files")

    @task(2)
    def stats_dashboard(self) -> None:
        self.client.get("/api/stats/dashboard", name="/api/stats/dashboard")

    @task(1)
    def download_config(self) -> None:
        self.client.get("/api/downloads/config", name="/api/downloads/config")

    @task(1)
    def homepage(self) -> None:
        self.client.get("/", name="/")
