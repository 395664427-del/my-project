"""安全与红线：无本地路径/密钥泄露、跨租户同形 404、能力边界如实。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.run import RunOptions, run_superpod
from panoptes.agent.superpod.workers.registry import default_registry
from panoptes.platform import migrations
from panoptes.platform import superpod as superpod_index
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration


def test_artifacts_have_no_absolute_paths_or_secrets(tmp_path):
    import subprocess

    video = tmp_path / "sec.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=5", "-t", "3", "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    summary = run_superpod(RunOptions(
        media_path=str(video), out_dir=tmp_path / "run", run_id="spr_sec00001",
        tenant_id="t", user_id="u", media_id="sec", mode="scan",
        question="安全", lang="zh", pack_id="generic",
        budget=PlanBudget(max_calls=4, deadline_s=60)))
    blob = []
    for path in (tmp_path / "run" / "superpod").glob("*"):
        if path.suffix in (".json", ".jsonl"):
            blob.append(path.read_text(encoding="utf-8"))
    text = "\n".join(blob)
    assert str(tmp_path) not in text
    assert "sk-" not in text and "Bearer " not in text
    assert summary["media_path_digest"]


def test_run_index_is_tenant_and_user_scoped(tmp_path):
    db = Database(tmp_path / "sp.db")
    migrations.apply(db)
    superpod_index.create_run(db, tenant_id="t1", user_id="u1", task_id="task_abcdef1234567890",
                              media_kind="video", media_id="v", mode="scan")
    run_id = superpod_index.run_id_for_task("task_abcdef1234567890")
    assert superpod_index.get_run(db, "t1", "u1", run_id)
    assert superpod_index.get_run(db, "t2", "u1", run_id) is None
    assert superpod_index.get_run(db, "t1", "u2", run_id) is None


def test_capabilities_state_limits_and_boundaries():
    registry = default_registry()
    payload = superpod_index.capabilities_payload(
        workers=registry.describe(vision_available=False), batching_supported=False)
    assert payload["batching"]["supported"] is False
    assert "不是无限并发" in payload["limits"]["detail_zh"]
    joined = " ".join(payload["boundaries"]["zh"] + payload["boundaries"]["en"])
    assert "不承诺" in joined or "No all-scenario" in joined
    assert all(row["health"] == "unavailable" for row in payload["workers"]
               if row["kind"] == "vision")


def test_cancel_marker_is_written_outside_db(tmp_path):
    class Settings:
        runs_dir = tmp_path / "runs"

    assert superpod_index.request_cancel(Settings(), "task_x")
    marker = tmp_path / "runs" / "task_x" / "superpod" / "cancel.request"
    assert marker.is_file()
    assert "sk-" not in marker.read_text(encoding="utf-8")
