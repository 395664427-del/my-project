"""v1 任务提交/进度/用量契约（US1）。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import (  # noqa: E402,F401
    H, client, login_admin, make_video, settings, upload_seed_video,
)

pytestmark = pytest.mark.contract


def _video(client, tmp_path: Path) -> dict:
    login_admin(client)
    path = make_video(tmp_path / "seed.mp4", seconds=1.5)
    return upload_seed_video(client, path)


def test_submit_idempotency_and_progress_shape(client, tmp_path: Path):
    video = _video(client, tmp_path)
    body = {"video_id": video["id"], "mode": "scan", "pack": "traffic"}
    first = client.post("/api/v1/tasks", headers={**H, "Idempotency-Key": "k-1"}, json=body)
    assert first.status_code == 202, first.text
    assert first.headers["Idempotency-Replayed"] == "false"
    task_id = first.json()["task"]["id"]

    replay = client.post("/api/v1/tasks", headers={**H, "Idempotency-Key": "k-1"}, json=body)
    assert replay.status_code == 200, replay.text
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert replay.json()["task"]["id"] == task_id

    progress = client.get(f"/api/v1/tasks/{task_id}/progress")
    assert progress.status_code == 200
    p = progress.json()
    for field in ("task_id", "status", "stage", "stages", "percent", "queue_position",
                  "updated_at", "note", "eta", "retry_after_s"):
        assert field in p
    assert p["eta"] is None
    assert isinstance(p["stages"], dict)


def test_usage_shape_and_range_limits(client, tmp_path: Path):
    _video(client, tmp_path)
    r = client.get("/api/v1/usage")
    assert r.status_code == 200
    body = r.json()
    assert body["scope"]["user_id"]
    assert set(body["tasks"]) == {"total", "succeeded", "failed", "canceled"}
    assert set(body["calls"]) == {"total", "cached", "failed"}
    assert "remaining" in body["quota"]

    bad = client.get("/api/v1/usage?from=2020-01-01T00:00:00%2B00:00&to=2021-01-01T00:00:00%2B00:00")
    assert bad.status_code == 400
    invalid = client.get("/api/v1/usage?from=nope")
    assert invalid.status_code == 400


def test_idempotency_conflict_and_key_validation(client, tmp_path: Path):
    video = _video(client, tmp_path)
    headers = {**H, "Idempotency-Key": "k-2"}
    ok = client.post("/api/v1/tasks", headers=headers,
                     json={"video_id": video["id"], "mode": "scan"})
    assert ok.status_code == 202
    conflict = client.post("/api/v1/tasks", headers=headers,
                           json={"video_id": video["id"], "mode": "scan", "strictness": "strict"})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    too_long = client.post("/api/v1/tasks", headers={**H, "Idempotency-Key": "x" * 129},
                           json={"video_id": video["id"], "mode": "scan"})
    assert too_long.status_code == 400
    assert too_long.json()["error"]["code"] == "idempotency_key_invalid"
