"""056 T009：上传格式契约（accept-any、真实 MIME、诚实错误、配额、入库状态、同形 404）。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, register_user, settings  # noqa: F401


def _upload(client, path: Path, name: str, mime: str = "application/octet-stream"):
    with open(path, "rb") as f:
        return client.post("/api/videos", headers=H, files={"file": (name, f, mime)})


def test_accept_any_container_and_real_mime(client: TestClient, tmp_path: Path):
    login_admin(client)
    mp4 = make_video(tmp_path / "seed.mp4", 1.0)
    # mp4 → video/mp4
    r = _upload(client, mp4, "clip.mp4", "video/mp4")
    assert r.status_code == 201, r.text
    v = r.json()["video"]
    assert v["content_type"] == "video/mp4"
    assert v["ingest_status"] in ("ready", "counting", "capability_gap")
    # mkv（客户端 MIME 故意给错）→ 服务端按真实容器登记 video/x-matroska
    mkv = tmp_path / "clip.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-c", "copy", str(mkv)], check=True)
    r2 = _upload(client, mkv, "clip.mkv", "application/octet-stream")
    assert r2.status_code == 201, r2.text
    assert r2.json()["video"]["content_type"] == "video/x-matroska"
    assert r2.json()["video"]["source_container"]
    # webm → video/webm
    webm = tmp_path / "clip.webm"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-c:v", "libvpx",
                    "-b:v", "200k", str(webm)], check=True)
    r3 = _upload(client, webm, "clip.webm")
    assert r3.status_code == 201, r3.text
    assert r3.json()["video"]["content_type"] == "video/webm"


def test_corrupt_file_rejected_422_bilingual(client: TestClient, tmp_path: Path):
    login_admin(client)
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(b"\x00\x01\x02not a video at all" * 100)
    r = _upload(client, bad, "broken.mp4", "video/mp4")
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "video_unreadable"


def test_ingest_read_face_and_same_shape_404(client: TestClient, tmp_path: Path):
    login_admin(client)
    mp4 = make_video(tmp_path / "seed.mp4", 1.0)
    v = _upload(client, mp4, "clip.mp4").json()["video"]
    r = client.get(f"/api/videos/{v['id']}/ingest", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ingest_status"] and body["provenance"]
    # 不存在同形 404
    assert client.get("/api/videos/v_nope/ingest", headers=H).status_code == 404
    # 跨用户同形 404
    other = register_user(client, "upload_other")
    h2 = {**H, "Authorization": f"Bearer {other['token']}"}
    assert client.get(f"/api/videos/{v['id']}/ingest", headers=h2).status_code == 404


def test_storage_quota_exceeded_413_keeps_existing(client: TestClient, tmp_path: Path):
    admin = login_admin(client)
    mp4 = make_video(tmp_path / "seed.mp4", 1.0)
    first = _upload(client, mp4, "a.mp4").json()["video"]
    # 给上传者的账号（管理员）设一个极小配额（小于已用+新文件）
    client.patch(f"/api/admin/users/{admin['user']['id']}",
                 headers={**H, "Authorization": f"Bearer {admin['token']}"},
                 json={"storage_quota_bytes": 1})
    r = _upload(client, mp4, "b.mp4")
    assert r.status_code == 413, r.text
    assert r.json()["error"]["code"] == "storage_quota_exceeded"
    # 既有数据不删
    assert client.get(f"/api/videos/{first['id']}/ingest", headers=H).status_code == 200
