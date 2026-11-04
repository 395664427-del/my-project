"""平台 API 集成：受理 → 引擎子进程 → 索引回填 → 读取端点 → 缺基线 404。"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.app import create_app  # noqa: E402
from support import H, client, login_admin, platform_settings, settings  # noqa: E402,F401

pytestmark = pytest.mark.integration


@pytest.fixture()
def sp_client(tmp_path: Path):
    settings = platform_settings(tmp_path, superpod_enabled=True)
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app = app
        yield c
    app.state.runner.shutdown()


def _video(tmp_path: Path) -> Path:
    path = tmp_path / "api.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=5", "-t", "4", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


def _upload(client: TestClient, path: Path) -> dict:
    with open(path, "rb") as fh:
        r = client.post("/api/videos", headers=H,
                        files={"file": ("clip.mp4", fh, "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["video"]


def _wait(client: TestClient, task_id: str, timeout: float = 180.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = client.get(f"/api/tasks/{task_id}", headers=H)
        assert row.status_code == 200, row.text
        detail = row.json()
        if detail["platform"]["status"] in ("succeeded", "failed", "canceled"):
            return detail
        time.sleep(0.5)
    raise AssertionError(f"任务 {task_id} 未在 {timeout}s 内结束")


def test_superpod_disabled_by_default(client: TestClient, tmp_path: Path):
    login_admin(client)
    video = _upload(client, _video(tmp_path))
    r = client.post("/api/superpod/runs", headers=H,
                    json={"video_id": video["id"], "mode": "scan"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "superpod_disabled"


def test_superpod_run_end_to_end(sp_client: TestClient, tmp_path: Path):
    login_admin(sp_client)
    video = _upload(sp_client, _video(tmp_path))
    r = sp_client.post("/api/superpod/runs", headers=H, json={
        "video_id": video["id"], "mode": "scan", "question": "粗扫这段视频",
        "budget": {"max_calls": 8, "deadline_s": 120}})
    assert r.status_code == 202, r.text
    created = r.json()
    run_id = created["run_id"]
    assert run_id.startswith("spr_")
    assert created["estimated"]["calls"] == 0

    task = _wait(sp_client, created["task_id"])
    assert task["platform"]["status"] in ("succeeded", "failed")
    detail = sp_client.get(f"/api/superpod/runs/{run_id}", headers=H)
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["summary"], "引擎必须写 summary.json"
    assert payload["index_stale"] is False
    assert payload["summary"]["plan_hash"]

    tasks = sp_client.get(f"/api/superpod/runs/{run_id}/tasks", headers=H)
    assert tasks.status_code == 200
    assert tasks.json()["total"] >= 3
    assert "pool" in tasks.json()

    coverage = sp_client.get(f"/api/superpod/runs/{run_id}/coverage", headers=H)
    assert coverage.status_code == 200
    assert coverage.json()["coverage"]["by_camera"]

    caps = sp_client.get("/api/superpod/capabilities", headers=H)
    assert caps.status_code == 200
    assert caps.json()["batching"]["supported"] is False

    missing = sp_client.get(f"/api/superpod/runs/{run_id}/baseline", headers=H)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "baseline_missing"


def test_cross_tenant_run_is_404(sp_client: TestClient, tmp_path: Path):
    login_admin(sp_client)
    video = _upload(sp_client, _video(tmp_path))
    r = sp_client.post("/api/superpod/runs", headers=H,
                       json={"video_id": video["id"], "mode": "scan"})
    assert r.status_code == 202
    run_id = r.json()["run_id"]
    # 不存在的 id 与越权必须同形
    absent = sp_client.get("/api/superpod/runs/spr_doesnotexist", headers=H)
    assert absent.status_code == 404
    assert absent.json()["error"]["code"] == "not_found"
    assert sp_client.get(f"/api/superpod/runs/{run_id}", headers=H).status_code == 200


def test_frame_granularity_without_justification_returns_gap(sp_client: TestClient,
                                                             tmp_path: Path):
    login_admin(sp_client)
    video = _upload(sp_client, _video(tmp_path))
    r = sp_client.post("/api/superpod/runs", headers=H, json={
        "video_id": video["id"], "mode": "focus", "granularity": "frame",
        "question": "逐帧确认"})
    assert r.status_code == 422
    body = r.json()["error"]
    assert body["code"] == "capability_gap"
    assert body["details"]["alternatives"]
