"""媒体/产物只读 GET 豁免会话限流（回归：报告页批量拉截图被 429 打断）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import H, client, login_admin, settings  # noqa: E402,F401

pytestmark = pytest.mark.contract


def test_media_reads_exempt_from_session_rate_limit(client):
    login_admin(client)
    # 310 次媒体只读（任务不存在 → 媒体面同形 404）：一次报告页要拉几百张
    # 截图/证据帧，任何一次都不许被会话桶打成 429。
    for _ in range(310):
        r = client.get("/api/media/task_nonexistent/frames/x.jpg", headers=H)
        assert r.status_code == 404, r.text


def test_normal_endpoints_still_rate_limited(client):
    login_admin(client)
    # 会话桶（300/min + burst 60）对普通端点仍然生效：连打 400 次，尾部必须出现 429。
    codes = [client.get("/api/tasks", headers=H).status_code for _ in range(400)]
    assert codes[-1] == 429 or 429 in codes
