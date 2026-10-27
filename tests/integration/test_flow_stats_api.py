"""统计任务 API 集成测试（spec 013 T009）。

真实 ffmpeg 小视频（testsrc，无车辆）走完整平台链路：上传 → 建统计任务 →
worker 子进程跑 `panoptes stats` → 成功且产物齐；0 检出是**诚实空结果**
（US1 验收场景 3），不是失败。另有 mode 校验与隔离断言。
"""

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

from support import ADMIN, H, client, login_admin, settings  # noqa: E402,F401
from panoptes.platform.config import PlatformSettings  # noqa: E402

pytestmark = pytest.mark.integration


def _make_video(path: Path, seconds: float = 3.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=25", "-t", str(seconds), "-pix_fmt", "yuv420p",
         str(path)],
        check=True,
    )
    return path


def _upload(client, path: Path) -> dict:
    with open(path, "rb") as f:
        r = client.post("/api/videos", headers=H, files={"file": ("clip.mp4", f, "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["video"]


def _wait(client, task_id: str, timeout: float = 120.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = client.get(f"/api/tasks/{task_id}", headers=H).json()
        if row.get("platform", {}).get("status") in ("succeeded", "failed", "canceled"):
            return row
        time.sleep(0.5)
    raise AssertionError(f"任务 {task_id} 在 {timeout}s 内未到终态")


def test_invalid_mode_rejected(client: TestClient, tmp_path: Path):
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "v.mp4"))
    r = client.post("/api/tasks", headers=H,
                    json={"video_id": video["id"], "mode": "weird"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "validation_failed"


def test_statistics_task_end_to_end_honest_empty(client: TestClient, tmp_path: Path):
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "s.mp4"))
    r = client.post("/api/tasks", headers=H,
                    json={"video_id": video["id"], "mode": "statistics",
                          "pack": "flow_stats", "concern": "统计测试"})
    assert r.status_code == 202, r.text
    task_id = r.json()["task"]["id"]
    row = _wait(client, task_id)
    status = row["platform"]["status"]
    assert status in ("succeeded", "failed")
    summary = row["summary"]
    if status == "failed":
        # 权重缺失环境下诚实失败：错误信息必须指向模型获取，而不是"没有车"
        assert "fetch_smallmodel" in summary.get("status_note", "")
        return
    assert summary["has"]["report"] is True
    report = row["report"]["md"] or ""
    assert "统计口径" in report and "误差与边界" in report
    assert row["pkg"]["events"] == []           # 统计任务无事件结论
    assert row["pkg"]["provenance"].startswith("statistics")
    # 0 检出（testsrc 无车）→ 报告必须含诚实空说明，不是"没有车"
    assert "0 检出" in report or "Zero detections" in report


def test_statistics_task_is_user_scoped(client: TestClient, tmp_path: Path):
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "iso.mp4"))
    r = client.post("/api/tasks", headers=H,
                    json={"video_id": video["id"], "mode": "statistics"})
    assert r.status_code == 202
    # 未认证查询该任务 → 401（任务面未认证即拒绝；媒体面才做 404 同形）
    client.cookies.clear()
    r2 = client.get(f"/api/tasks/{r.json()['task']['id']}", headers=H)
    assert r2.status_code == 401


def test_agent_chat_statistics_mode_creates_task(client: TestClient, tmp_path: Path,
                                                 settings: PlatformSettings):
    """宪法 IX 端到端：聊天显式统计模式 → 直接建统计任务（不做抽样兜底）。"""
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "chat.mp4"))
    r = client.post("/api/agent/chat", headers=H, json={
        "text": "统计一下这段视频里的车辆", "mode": "statistics",
        "video_ids": [video["id"]]})
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["executed_mode"] == "statistics"
    kinds = [m["kind"] for m in data["messages"]]
    assert "turn-ack" in kinds
    ack = next(m for m in data["messages"] if m["kind"] == "turn-ack")
    assert ack["task_id"]
    # 等任务到终态：应成功（权重在本机）且产物为统计报告
    row = _wait(client, ack["task_id"])
    assert row["platform"]["status"] in ("succeeded", "failed")
    if row["platform"]["status"] == "succeeded":
        assert row["summary"]["has"]["report"] is True
        assert (row["report"]["md"] or "").find("统计口径") >= 0
        # 会话回话必须用统计措辞（不套"未检出事件"）
        import json as _json
        conv = client.get(f"/api/conversations/{data['conversation']['id']}",
                          headers=H).json()
        results = [m.get("text", "") for m in conv.get("messages", [])
                   if m.get("kind") == "turn-result"]
        assert any("统计完成" in t for t in results), \
            f"turn-result texts: {results!r}"


def test_agent_chat_statistics_requires_video(client: TestClient):
    login_admin(client)
    r = client.post("/api/agent/chat", headers=H, json={
        "text": "统计一下", "mode": "statistics"})
    assert r.status_code == 422
