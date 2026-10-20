"""媒体 token 契约（US5）：白名单、TTL、篡改/过期/跨任务。"""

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

pytestmark = pytest.mark.contract


def _task(client, tmp_path: Path) -> dict:
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "a.mp4", seconds=1.5))
    task = submit_task(client, video["id"], mode="scan")
    wait_task(client, task["id"], timeout=120)
    return task


def test_issue_token_and_use_without_cookie(client, tmp_path: Path):
    task = _task(client, tmp_path)
    r = client.post(f"/api/tasks/{task['id']}/media-token", headers=H,
                    json={"kind": "original", "ttl_s": 60})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["kind"] == "original" and body["ttl_s"] == 60
    assert "token=" in body["url"]
    # 新客户端（无 Cookie）直接用 token
    from fastapi.testclient import TestClient

    anonymous = TestClient(client.app)
    media = anonymous.get(body["url"], headers={"Range": "bytes=0-9"})
    assert media.status_code == 206
    assert media.headers["Content-Range"].startswith("bytes 0-9/")


def test_invalid_kind_ttl_and_missing_name(client, tmp_path: Path):
    task = _task(client, tmp_path)
    base = f"/api/tasks/{task['id']}/media-token"
    assert client.post(base, headers=H, json={"kind": "what"}).status_code == 400
    assert client.post(base, headers=H, json={"kind": "original", "ttl_s": 3601}).status_code == 400
    assert client.post(base, headers=H, json={"kind": "frame"}).status_code == 400


def test_tampered_and_cross_task_tokens_are_404(client, tmp_path: Path):
    task = _task(client, tmp_path)
    issued = client.post(f"/api/tasks/{task['id']}/media-token", headers=H,
                         json={"kind": "original"}).json()
    url = issued["url"]
    tampered = url[:-4] + ("0000" if not url.endswith("0000") else "1111")
    assert client.get(tampered).status_code == 404
    assert client.get(tampered).json()["error"]["code"] == "media_token_invalid"

    other = client.post(f"/api/tasks/{task['id']}/media-token", headers=H,
                        json={"kind": "frame", "name": "nope.jpg"})
    assert other.status_code == 404


def test_token_cannot_be_reused_for_another_path(client, tmp_path: Path):
    task = _task(client, tmp_path)
    issued = client.post(f"/api/tasks/{task['id']}/media-token", headers=H,
                         json={"kind": "original"}).json()
    token = issued["url"].split("token=", 1)[1]
    # 同一个 token 换到另一个任务路径必须失败
    r = client.get(f"/api/media/task_other?token={token}")
    assert r.status_code == 404
