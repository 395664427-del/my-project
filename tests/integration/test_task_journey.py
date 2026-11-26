"""US1 独立验收：登录 → 上传 → 提交 → 轮询 → 取回产物；失败可读。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import (  # noqa: E402,F401
    H, client, login_admin, make_video, settings, submit_task, upload_seed_video, wait_task,
)

pytestmark = pytest.mark.integration


def test_upload_to_artifacts_journey(client, settings, tmp_path: Path):
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "journey.mp4", seconds=1.5))
    # 上传即写入对象存储并登记哈希
    db = client.app.state.db
    row = db.one("SELECT storage_key, sha256 FROM videos WHERE id = ?", (video["id"],))
    assert row["storage_key"].startswith("videos/")
    assert len(row["sha256"]) == 64
    assert client.app.state.storage.head(row["storage_key"]) is not None

    task = submit_task(client, video["id"], mode="scan", concern="journey")
    detail = wait_task(client, task["id"], timeout=120)
    assert detail["platform"]["status"] == "succeeded", detail["platform"]["error"]
    assert detail["platform"]["storage_synced"] is True
    assert detail["platform"]["attempts"] == 0
    assert detail["summary"]["has"]["package"] is True
    assert detail["summary"]["storage_synced"] is True

    pkg = client.get(f"/api/v1/tasks/{task['id']}/artifact/player_package.json")
    assert pkg.status_code == 200
    assert pkg.json()["package_version"]

    progress = client.get(f"/api/v1/tasks/{task['id']}/progress").json()
    assert progress["status"] == "succeeded"
    assert progress["percent"] == 100
    assert progress["eta"] is None
    assert "Retry-After" not in client.get(
        f"/api/v1/tasks/{task['id']}/progress").headers


def test_unreadable_upload_is_rejected_and_absent(client):
    login_admin(client)
    fake = b"definitely not a video" * 50
    r = client.post("/api/videos", headers=H,
                    files={"file": ("bad.mp4", fake, "video/mp4")})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "video_unreadable"
    assert client.get("/api/videos", headers=H).json()["videos"] == []


def test_failed_task_has_readable_error_not_none_found(client, settings, tmp_path: Path):
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "x.mp4", seconds=1.0))
    # 让引擎必然失败：把视频文件从本地与对象存储同时移走（模拟素材丢失）
    db = client.app.state.db
    row = db.one("SELECT * FROM videos WHERE id = ?", (video["id"],))
    (settings.var_dir / row["rel_path"]).unlink(missing_ok=True)
    client.app.state.storage.delete(row["storage_key"])
    task = submit_task(client, video["id"], mode="scan")
    detail = wait_task(client, task["id"], timeout=60)
    assert detail["platform"]["status"] == "failed"
    assert detail["platform"]["error"]
    assert "未检出" not in detail["platform"]["error"]
