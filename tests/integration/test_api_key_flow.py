"""US3：API Key 完整链路（提交→轮询→产物→审计→吊销）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import (  # noqa: E402,F401
    H, client, login_admin, make_video, settings, wait_task,
)

pytestmark = pytest.mark.integration


def test_api_key_can_upload_submit_and_read(client, tmp_path: Path):
    login_admin(client)
    issued = client.post("/api/keys", headers=H, json={"label": "flow"}).json()
    key = issued["key"]
    kh = {"X-Panoptes-Client": "web", "Authorization": f"Bearer {key}"}

    path = make_video(tmp_path / "k.mp4", seconds=1.0)
    with open(path, "rb") as f:
        up = client.post("/api/videos", headers=kh,
                         files={"file": ("k.mp4", f, "video/mp4")})
    assert up.status_code == 201, up.text
    video = up.json()["video"]

    sub = client.post("/api/tasks", headers=kh, json={"video_id": video["id"], "mode": "scan"})
    assert sub.status_code == 202, sub.text
    task_id = sub.json()["task"]["id"]
    wait_task(client, task_id, timeout=120, headers=kh)

    artifact = client.get(f"/api/tasks/{task_id}/artifact/player_package.json", headers=kh)
    assert artifact.status_code == 200
    usage = client.get("/api/usage", headers=kh)
    assert usage.status_code == 200 and usage.json()["tasks"]["total"] >= 1

    entries = client.get("/api/admin/audit?action=api_key_use", headers=H).json()["entries"]
    assert entries and entries[0]["target"] == issued["api_key"]["id"]

    client.delete(f"/api/keys/{issued['api_key']['id']}", headers=H)
    assert client.get("/api/tasks", headers=kh).status_code == 401
