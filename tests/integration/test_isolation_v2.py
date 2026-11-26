"""US2：两租户 × 两用户全资源交叉访问一律 404，用量不泄漏。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import (  # noqa: E402,F401
    H, client, login_admin, make_video, register_user, submit_task, settings, wait_task,
)

pytestmark = pytest.mark.integration


def _upload(client, headers, path: Path, name: str) -> dict:
    with open(path, "rb") as f:
        r = client.post("/api/videos", headers=headers,
                        files={"file": (name, f, "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["video"]


def test_cross_tenant_and_cross_user_is_404_everywhere(client, tmp_path: Path):
    admin = login_admin(client)
    admin_headers = {**H, "Authorization": f"Bearer {admin['token']}"}
    a = register_user(client, "iso_a")
    a_headers = {**H, "Authorization": f"Bearer {a['token']}"}
    b = register_user(client, "iso_b")
    b_headers = {**H, "Authorization": f"Bearer {b['token']}"}

    a_video = _upload(client, a_headers, make_video(tmp_path / "a.mp4", seconds=1.0), "a.mp4")
    b_video = _upload(client, b_headers, make_video(tmp_path / "b.mp4", seconds=1.0), "b.mp4")

    a_task = submit_task(client, a_video["id"], mode="scan", headers=a_headers)
    wait_task(client, a_task["id"], timeout=120, headers=a_headers)

    assert all(t["id"] != a_task["id"]
               for t in client.get("/api/tasks", headers=b_headers).json()["tasks"])
    assert b_video["id"] != a_video["id"]
    for path in (f"/api/tasks/{a_task['id']}", f"/api/tasks/{a_task['id']}/progress",
                 f"/api/tasks/{a_task['id']}/artifact/player_package.json",
                 f"/api/tasks/{a_task['id']}/calls", f"/api/media/{a_task['id']}",
                 f"/api/v1/tasks/{a_task['id']}/progress"):
        assert client.get(path, headers=b_headers).status_code == 404, path
    assert client.post(f"/api/tasks/{a_task['id']}/media-token", headers=b_headers,
                       json={"kind": "original"}).status_code == 404

    b_usage = client.get("/api/usage", headers=b_headers).json()
    assert b_usage["tasks"]["total"] == 0
    a_usage = client.get("/api/usage", headers=a_headers).json()
    assert a_usage["tasks"]["total"] >= 1

    # 平台管理员看得到账号/审计元数据，但**不能**读取他人的任务产物或媒体内容
    assert client.get(f"/api/tasks/{a_task['id']}", headers=admin_headers).status_code == 404
    assert client.get(f"/api/tasks/{a_task['id']}/artifact/player_package.json",
                      headers=admin_headers).status_code == 404
    assert client.get(f"/api/media/{a_task['id']}", headers=admin_headers).status_code == 404

    # 删除视频后，A 自己的媒体也不再生效；B 始终 404
    assert client.delete(f"/api/videos/{a_video['id']}", headers=a_headers).status_code == 200
    assert client.get(f"/api/media/{a_task['id']}", headers=a_headers).status_code == 404
    assert client.get(f"/api/media/{a_task['id']}", headers=b_headers).status_code == 404
