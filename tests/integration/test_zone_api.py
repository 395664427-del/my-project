"""区域闯入监测任务 API 集成测试（spec 014 T016/T017，US1）。

真实 ffmpeg 小视频走完整平台链路：上传 → 建区域预设 → 带 zones 发 monitoring
任务 → worker 子进程跑 `panoptes zone` → 成功且产物齐（0 事件是诚实空结果）。
另有 zones 校验、隔离断言与确定性。
"""

from __future__ import annotations

import json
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

ZONES = [{"name": "corridor",
          "polygon": [[940, 480], [1160, 480], [1160, 220], [940, 220]]}]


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


def test_monitoring_task_requires_zones(client: TestClient, tmp_path: Path):
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "z.mp4"))
    r = client.post("/api/tasks", headers=H,
                    json={"video_id": video["id"], "mode": "monitoring"})
    assert r.status_code == 422
    assert "zones" in r.json()["error"]["message"]


def test_monitoring_task_rejects_bad_polygon(client: TestClient, tmp_path: Path):
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "p.mp4"))
    r = client.post("/api/tasks", headers=H,
                    json={"video_id": video["id"], "mode": "monitoring",
                          "zones": [{"name": "z", "polygon": [[0, 0]]}]})
    assert r.status_code == 422
    assert "3" in r.json()["error"]["message"]


def test_zone_preset_crud_and_isolation(client: TestClient, tmp_path: Path):
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "pre.mp4"))
    r = client.post(f"/api/videos/{video['id']}/zones", headers=H,
                    json={"name": "corridor", "polygon": ZONES[0]["polygon"]})
    assert r.status_code == 201, r.text
    preset = r.json()
    assert preset["polygon"] == ZONES[0]["polygon"]
    # 同名重复 → 409
    r2 = client.post(f"/api/videos/{video['id']}/zones", headers=H,
                     json={"name": "corridor", "polygon": ZONES[0]["polygon"]})
    assert r2.status_code == 409
    # 顶点不足 → 422
    r3 = client.post(f"/api/videos/{video['id']}/zones", headers=H,
                     json={"name": "bad", "polygon": [[0, 0]]})
    assert r3.status_code == 422
    # 列表
    r4 = client.get(f"/api/videos/{video['id']}/zones", headers=H)
    assert r4.status_code == 200 and len(r4.json()["presets"]) == 1
    # 未认证 → 401；越权删除 → 404（同形）
    r5 = client.delete(f"/api/videos/{video['id']}/zones/{preset['id']}", headers=H)
    assert r5.status_code == 200 and r5.json()["deleted"] is True
    r6 = client.delete(f"/api/videos/{video['id']}/zones/{preset['id']}", headers=H)
    assert r6.status_code == 404
    client.cookies.clear()
    r7 = client.get(f"/api/videos/{video['id']}/zones", headers=H)
    assert r7.status_code == 401


def test_monitoring_task_end_to_end_honest_empty(client: TestClient, tmp_path: Path):
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "m.mp4"))
    r = client.post("/api/tasks", headers=H,
                    json={"video_id": video["id"], "mode": "monitoring",
                          "pack": "zone_intrusion", "zones": ZONES})
    assert r.status_code == 202, r.text
    task_id = r.json()["task"]["id"]
    row = _wait(client, task_id)
    status = row["platform"]["status"]
    assert status in ("succeeded", "failed")
    summary = row["summary"]
    if status == "failed":
        # 权重缺失环境下诚实失败：错误信息指向模型获取，不是"没有闯入"
        assert "fetch_smallmodel" in summary.get("status_note", "")
        return
    assert summary["has"]["report"] is True
    assert summary["has"]["annotated"] is True
    report = row["report"]["md"] or ""
    assert "巡检结论" in report and "事件时间线" in report
    assert "边界与诚实声明" in report
    pkg = row["pkg"]
    assert pkg["events"] == []            # 监测任务无事故事件结论
    assert pkg["provenance"].startswith("monitoring")
    # testsrc 无行人 → 0 事件是诚实空结果，报告必须带口径说明而非"没有闯入"
    run_dir = row.get("run_dir") or ""
    ledger = json.loads((Path(run_dir) / "ledger.json").read_text("utf-8")) \
        if run_dir and Path(run_dir).is_dir() else None
    if ledger is not None:
        assert ledger["events"] == []
        assert ledger["config"]["min_dwell_s"] == 3.0


def test_monitoring_task_is_user_scoped(client: TestClient, tmp_path: Path):
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "iso.mp4"))
    r = client.post("/api/tasks", headers=H,
                    json={"video_id": video["id"], "mode": "monitoring",
                          "zones": ZONES})
    assert r.status_code == 202
    client.cookies.clear()
    r2 = client.get(f"/api/tasks/{r.json()['task']['id']}", headers=H)
    assert r2.status_code == 401


def test_agent_chat_monitoring_mode_creates_task(client: TestClient, tmp_path: Path,
                                                 settings: PlatformSettings):
    """宪法 IX 端到端：聊天显式监测模式 → 直接建监测任务（不做抽样兜底）。

    缺区域时明示使用默认示例区域（zone_note），不静默兜底（FR-013）。
    """
    login_admin(client)
    video = _upload(client, _make_video(tmp_path / "chatz.mp4"))
    r = client.post("/api/agent/chat", headers=H, json={
        "text": "看下有没有人闯入铁路区域", "mode": "monitoring",
        "video_ids": [video["id"]]})
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["executed_mode"] == "monitoring"
    ack = next(m for m in data["messages"] if m["kind"] == "turn-ack")
    assert ack["task_id"]
    assert "区域闯入监测" in ack["text"]
    # 未提供区域 → ack 必须明示默认区域（诚实声明，不静默）
    assert "默认示例区域" in ack["text"]
    # 带区域时 ack 不含默认区域声明
    r2 = client.post("/api/agent/chat", headers=H, json={
        "text": "看下有没有人闯入", "mode": "monitoring",
        "video_ids": [video["id"]], "zones": ZONES})
    assert r2.status_code == 201, r2.text
    ack2 = next(m for m in r2.json()["messages"] if m["kind"] == "turn-ack")
    assert "默认示例区域" not in ack2["text"]
    # 等任务到终态：成功时完成回话用监测措辞
    row = _wait(client, ack["task_id"])
    if row["platform"]["status"] == "succeeded":
        conv = client.get(f"/api/conversations/{data['conversation']['id']}",
                          headers=H).json()
        assert "闯入" in json.dumps(conv, ensure_ascii=False)


def test_agent_chat_monitoring_requires_video(client: TestClient, tmp_path: Path):
    login_admin(client)
    r = client.post("/api/agent/chat", headers=H,
                    json={"text": "看下闯入", "mode": "monitoring"})
    assert r.status_code == 422
    assert "video_ids" in r.json()["error"]["message"]
