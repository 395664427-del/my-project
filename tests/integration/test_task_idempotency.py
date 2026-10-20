"""US1：幂等键、指纹去重、失败/取消后可重提。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from support import (  # noqa: E402,F401
    H, client, login_admin, make_video, settings, upload_seed_video, wait_task,
)

pytestmark = pytest.mark.integration


def _submit(client, body, key: str = ""):
    headers = dict(H)
    if key:
        headers["Idempotency-Key"] = key
    return client.post("/api/tasks", headers=headers, json=body)


def test_same_key_same_body_replays(client, tmp_path: Path):
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "a.mp4", seconds=1.0))
    body = {"video_id": video["id"], "mode": "scan", "pack": "traffic"}
    first = _submit(client, body, key="idem-a")
    assert first.status_code == 202
    second = _submit(client, body, key="idem-a")
    assert second.status_code == 200
    assert second.headers["Idempotency-Replayed"] == "true"
    assert second.json()["task"]["id"] == first.json()["task"]["id"]


def test_same_key_different_body_conflicts(client, tmp_path: Path):
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "b.mp4", seconds=1.0))
    assert _submit(client, {"video_id": video["id"], "mode": "scan"}, key="idem-b").status_code == 202
    r = _submit(client, {"video_id": video["id"], "mode": "scan", "strictness": "strict"},
                key="idem-b")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "idempotency_conflict"


def test_fingerprint_dedupe_without_key(client, tmp_path: Path):
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "c.mp4", seconds=1.0))
    body = {"video_id": video["id"], "mode": "scan"}
    first = _submit(client, body)
    second = _submit(client, body)
    assert second.status_code == 200
    assert second.headers.get("X-Panoptes-Deduplicated") == "true"
    assert second.json()["task"]["id"] == first.json()["task"]["id"]


def test_canceled_task_can_be_resubmitted_without_key(client, settings, tmp_path: Path):
    login_admin(client)
    # 先用一段较长的视频占住唯一执行位，让目标任务稳定停在 queued（取消是确定性的）
    blocker = upload_seed_video(client, make_video(tmp_path / "blocker.mp4", seconds=4.0))
    video = upload_seed_video(client, make_video(tmp_path / "d.mp4", seconds=1.0))
    body = {"video_id": video["id"], "mode": "scan"}
    blocker_task = _submit(client, {"video_id": blocker["id"], "mode": "scan"}).json()["task"]
    first = _submit(client, body).json()["task"]
    client.post(f"/api/tasks/{first['id']}/cancel", headers=H)
    detail = wait_task(client, first["id"], timeout=60)
    assert detail["platform"]["status"] == "canceled", detail["platform"]["error"]
    second = _submit(client, body)
    assert second.status_code == 202
    assert second.json()["task"]["id"] != first["id"]
    wait_task(client, second.json()["task"]["id"], timeout=120)
    wait_task(client, blocker_task["id"], timeout=120)
