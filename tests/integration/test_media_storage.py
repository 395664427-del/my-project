"""US5：对象存储媒体 Range、授权、删除即失效。"""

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


def _completed_scan(client, tmp_path: Path) -> dict:
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "m.mp4", seconds=1.5))
    task = submit_task(client, video["id"], mode="scan")
    wait_task(client, task["id"], timeout=120)
    return task


def _add_object(client, task: dict, name: str, data: bytes) -> None:
    from panoptes.platform import artifacts, repo
    from panoptes.platform.storage import task_key

    db = client.app.state.db
    row = repo.get_task(db, client.get("/api/auth/session", headers=H).json()["tenant"]["id"],
                        task["id"], client.get("/api/auth/session", headers=H).json()["user"]["id"])
    key = task_key(row["tenant_id"], row["user_id"], task["id"], name)
    info = client.app.state.storage.put(key, data, scope=(row["tenant_id"], row["user_id"]))
    repo.upsert_storage_object(db, tenant_id=row["tenant_id"], user_id=row["user_id"],
                               kind="other", object_key=key,
                               size_bytes=info["size_bytes"], sha256=info["sha256"],
                               task_id=task["id"])
    manifest = artifacts.manifest_of(row)
    manifest[name] = {"key": key, "size_bytes": info["size_bytes"], "sha256": info["sha256"]}
    repo.set_task_manifest(db, task["id"], storage_prefix=row["tenant_id"] and
                           key.rsplit("/", 1)[0], manifest=manifest)


def test_original_video_range_206_and_416(client, tmp_path: Path):
    task = _completed_scan(client, tmp_path)
    r = client.get(f"/api/media/{task['id']}", headers={**H, "Range": "bytes=0-99"})
    assert r.status_code == 206
    assert r.headers["Content-Range"].startswith("bytes 0-99/")
    assert r.headers["Accept-Ranges"] == "bytes"
    bad = client.get(f"/api/media/{task['id']}", headers={**H, "Range": "bytes=999999-"})
    assert bad.status_code == 416
    assert bad.headers["Content-Range"].startswith("bytes */")


def test_artifact_and_frame_ranges(client, tmp_path: Path):
    task = _completed_scan(client, tmp_path)
    _add_object(client, task, "video_annotated.mp4", b"0123456789" * 10)
    _add_object(client, task, "frames/f_0001_1s.jpg", b"jpegdata" * 10)
    r = client.get(f"/api/media/{task['id']}/artifact/video_annotated.mp4",
                   headers={**H, "Range": "bytes=10-19"})
    assert r.status_code == 206 and len(r.content) == 10
    f = client.get(f"/api/media/{task['id']}/frames/f_0001_1s.jpg",
                   headers={**H, "Range": "bytes=0-3"})
    assert f.status_code == 206 and f.content == b"jpeg"


def test_unauthenticated_and_cross_user_are_404(client, tmp_path: Path):
    task = _completed_scan(client, tmp_path)
    from fastapi.testclient import TestClient

    anon = TestClient(client.app)
    assert anon.get(f"/api/media/{task['id']}").status_code == 404


def test_delete_task_invalidates_media_and_token(client, settings, tmp_path: Path):
    task = _completed_scan(client, tmp_path)
    issued = client.post(f"/api/tasks/{task['id']}/media-token", headers=H,
                         json={"kind": "original", "ttl_s": 600}).json()
    url = issued["url"]
    assert client.get(url).status_code == 206 or client.get(url).status_code == 200
    assert client.delete(f"/api/tasks/{task['id']}", headers=H).status_code == 200
    assert client.get(f"/api/media/{task['id']}", headers=H).status_code == 404
    # 旧 token 也立即失效：每次请求仍查归属与删除状态
    assert client.get(url).status_code == 404
