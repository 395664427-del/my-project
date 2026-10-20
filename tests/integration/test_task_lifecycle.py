"""US1：任务生命周期（取消、租约过期、绝不永久 running）。"""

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


def test_queue_cancel_reaches_terminal_state(client, tmp_path: Path):
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "q.mp4", seconds=1.0))
    task = submit_task(client, video["id"], mode="scan")
    r = client.post(f"/api/tasks/{task['id']}/cancel", headers=H)
    assert r.status_code == 200, r.text
    detail = wait_task(client, task["id"], timeout=60)
    assert detail["platform"]["status"] in ("canceled", "succeeded")
    assert detail["platform"]["status"] != "running"


def test_expired_lease_is_requeued_then_failed_with_readable_reason(settings, tmp_path: Path):
    from fastapi.testclient import TestClient

    from panoptes.platform import repo
    from panoptes.platform.app import create_app

    # 这个用例模拟"worker 崩溃后的租约"，必须没有内嵌 worker 抢先执行任务；
    # 否则提交后的 queued 任务会被正常领取，与手工写入的过期租约互相覆盖。
    settings.embedded_worker = False
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        login_admin(client)
        video = upload_seed_video(client, make_video(tmp_path / "l.mp4", seconds=1.0))
        task = submit_task(client, video["id"], mode="scan")
        db = client.app.state.db
        # 模拟 worker 崩溃：任务被领取后租约过期
        repo.update_task(db, task["id"], status="running", lease_owner="dead-worker",
                         lease_until="2000-01-01T00:00:00+00:00")
        first = repo.release_expired_leases(db)
        assert task["id"] in first["requeued"]
        repo.update_task(db, task["id"], status="running", lease_owner="dead-worker",
                         lease_until="2000-01-01T00:00:00+00:00")
        second = repo.release_expired_leases(db)
        assert task["id"] in second["failed"]
        row = repo.get_task(db, client.get("/api/auth/session", headers=H).json()["tenant"]["id"],
                            task["id"])
        assert row["status"] == "failed"
        assert row["error"] == "lease_expired"
        # 终态错误可被客户端读到（不会显示成"未检出"）
        detail = client.get(f"/api/tasks/{task['id']}", headers=H).json()
        assert detail["platform"]["error"] == "lease_expired"
    app.state.runner.shutdown()


def test_running_task_exposes_execution_events_and_live_ledger(settings, tmp_path: Path):
    """执行过程：进度事件（含 facts）与运行中的逐笔台账都必须可读、可解释。"""
    import json

    from fastapi.testclient import TestClient

    from panoptes.platform import repo
    from panoptes.platform.app import create_app

    settings.embedded_worker = False
    settings.agent_runtime = "off"
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        login_admin(client)
        video = upload_seed_video(client, make_video(tmp_path / "exec.mp4", seconds=1.0))
        task = submit_task(client, video["id"], mode="scan")
        db = client.app.state.db
        repo.update_task(db, task["id"], status="running",
                         started_at="2026-10-20T10:00:00+00:00")

        progress_path = settings.progress_dir / f"{task['id']}.jsonl"
        progress_path.parent.mkdir(parents=True, exist_ok=True)
        progress_path.write_text("\n".join([
            '{"stage":"P1","state":"running","ts":100.0,"note":""}',
            '{"stage":"P1","state":"done","ts":104.0,"note":"3 个窗口",'
            '"facts":{"windows":3,"candidates":1,"spikes":7,"parse_failures":0}}',
            '{"stage":"budget","state":"decision","ts":104.1,"note":"阶段前预算检查",'
            '"decision":{"phase":"checkpoint","action":"degrade","step":"reduce_fps"},'
            '"facts":{"calls":1,"call_budget":10,"input_tokens":900,"token_budget":4000}}',
        ]) + "\n", encoding="utf-8")

        run_root = settings.runs_dir / task["id"]
        run_root.mkdir(parents=True, exist_ok=True)
        (run_root / "llm_calls.jsonl").write_text(json.dumps({
            "seq": 1, "stage": "P1", "model": "fast-model", "prompt": "v-sweep",
            "window_start": 10.0, "window_end": 15.0, "fps": 10, "frames": 40,
            "cached": False, "input_tokens": 900, "output_tokens": 40,
            "latency_s": 1.25, "ok": True, "error": "", "parse_failed": False,
        }) + "\n", encoding="utf-8")

        prog = client.get(f"/api/tasks/{task['id']}/progress", headers=H).json()
        assert prog["events"][1]["facts"]["windows"] == 3
        assert prog["events"][2]["decision"]["step"] == "reduce_fps"
        assert prog["usage"]["calls"] == 1
        assert prog["stage_usage"]["P1"]["calls"] == 1

        calls = client.get(f"/api/tasks/{task['id']}/calls", headers=H).json()
        assert calls["complete"] is False
        assert calls["calls"][0]["live"] is True
        assert calls["calls"][0]["input_tokens"] == 900
        assert "引擎正在追加" in calls["note"]

        detail = client.get(f"/api/tasks/{task['id']}", headers=H).json()
        assert detail["platform"]["progress"]["events"][0]["stage"] == "P1"
        assert detail["platform"]["stage_usage"]["P1"]["calls"] == 1
    app.state.runner.shutdown()
