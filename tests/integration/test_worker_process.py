"""独立 worker 进程：API 只入队、worker 原子领取执行、重启后可继续。"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import (  # noqa: E402
    H, login_admin, make_video, submit_task, upload_seed_video, wait_task,
)
from panoptes.platform.app import create_app  # noqa: E402
from panoptes.platform.config import PlatformSettings  # noqa: E402

pytestmark = pytest.mark.integration


def _worker_env(var_dir: Path) -> dict:
    env = dict(os.environ)
    env.update({
        "PANOPTES_VAR_DIR": str(var_dir),
        "PANOPTES_EMBEDDED_WORKER": "0",
        "PANOPTES_ENGINE_PYTHON": sys.executable,
        "PANOPTES_TASK_CONCURRENCY": "1",
        "PYTHONPATH": str(REPO / "src") + os.pathsep + env.get("PYTHONPATH", ""),
    })
    return env


def _start_worker(var_dir: Path) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "panoptes.platform", "worker", "--workers", "1"],
        cwd=str(REPO), env=_worker_env(var_dir),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def _stop(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=10)
    except (subprocess.TimeoutExpired, OSError):
        try:
            proc.kill()
        except OSError:
            pass


def test_external_worker_executes_and_survives_restart(tmp_path: Path):
    var = tmp_path / "var"
    settings = PlatformSettings(var_dir=var, repo_root=REPO, embedded_worker=False,
                                task_concurrency=1)
    app = create_app(settings)
    worker = _start_worker(var)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            client.app = app
            login_admin(client)
            clip = make_video(tmp_path / "w.mp4", seconds=1.0)

            # 等 worker 心跳（ready 才可能为绿）
            deadline = time.time() + 30
            while time.time() < deadline:
                if client.get("/api/health/ready").status_code == 200:
                    break
                time.sleep(0.5)
            assert client.get("/api/health/ready").status_code == 200

            video = upload_seed_video(client, clip)
            task = submit_task(client, video["id"], mode="scan")
            detail = wait_task(client, task["id"], timeout=120)
            assert detail["platform"]["status"] == "succeeded", detail["platform"]["error"]
            # API 的 embedded runner 不得执行任务（终态由 worker 写）
            row = app.state.db.one("SELECT lease_owner FROM tasks WHERE id = ?", (task["id"],))
            assert row["lease_owner"] == ""

            # 杀掉 worker，提交的任务应停在 queued
            _stop(worker)
            video2 = upload_seed_video(client, clip, "w2.mp4")
            task2 = submit_task(client, video2["id"], mode="scan")
            time.sleep(2)
            pending = client.get(f"/api/tasks/{task2['id']}", headers=H).json()
            assert pending["platform"]["status"] in ("queued", "running")

            worker = _start_worker(var)
            detail2 = wait_task(client, task2["id"], timeout=120)
            assert detail2["platform"]["status"] == "succeeded", detail2["platform"]["error"]
    finally:
        _stop(worker)
        app.state.runner.shutdown()
