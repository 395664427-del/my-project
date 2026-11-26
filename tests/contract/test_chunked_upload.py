"""062 T019：分片上传契约（SC-001）。

覆盖：init 限额/配额/活跃数、分片幂等与尺寸校验、缺片拒绝、装配产物与单请求同构、
跨用户/不存在同形 404、放弃清理、ingest 失败会话保持可重试。
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from panoptes.platform import repo

from support import H, client, login_admin, make_video, register_user, settings  # noqa: F401

MB = 1024 * 1024


def _init(client, name: str, total: int, **kw):
    return client.post("/api/videos/uploads", headers=H,
                       json={"filename": name, "total_size": total, **kw})


def _put(client, up_id: str, index: int, data: bytes):
    return client.put(f"/api/videos/uploads/{up_id}/chunks/{index}", headers={
        **H, "Content-Type": "application/octet-stream"}, content=data)


def _big_video(path: Path) -> Path:
    """>8MiB 的真实可解码视频（多分片装配用）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc2=size=1280x720:rate=30", "-t", "12", "-b:v", "8M",
         "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def _sha(client, admin: dict, video_id: str) -> str:
    db = client.app.state.db
    row = repo.get_video(db, admin["user"]["tenant_id"], video_id, admin["user"]["id"])
    return str(row["sha256"])


def test_full_flow_small_file_matches_single_request(client: TestClient, tmp_path: Path, settings):
    admin = login_admin(client)
    mp4 = make_video(tmp_path / "seed.mp4", 1.0)
    data = mp4.read_bytes()
    r = _init(client, "clip.mp4", len(data), chunk_size_mb=4)
    assert r.status_code == 201, r.text
    up = r.json()["upload"]
    assert up["total_chunks"] == 1 and up["status"] == "uploading"
    assert _put(client, up["id"], 0, data).status_code == 200
    done = client.post(f"/api/videos/uploads/{up['id']}/complete", headers=H, json={})
    assert done.status_code == 201, done.text
    v = done.json()["video"]
    assert v["content_type"] == "video/mp4"
    assert v["ingest_status"] in ("ready", "counting", "capability_gap")
    # 与单请求上传同构：同字节 → 同 sha256（库内原件哈希口径）
    with open(mp4, "rb") as f:
        single = client.post("/api/videos", headers=H,
                             files={"file": ("clip.mp4", f, "video/mp4")})
    assert single.status_code == 201
    want = hashlib.sha256(data).hexdigest()
    assert _sha(client, admin, single.json()["video"]["id"]) == want
    assert _sha(client, admin, v["id"]) == want
    # 会话终态 + 分片目录清理
    st = client.get(f"/api/videos/uploads/{up['id']}", headers=H).json()["upload"]
    assert st["status"] == "completed" and st["video_id"] == v["id"]
    chunk_dir = settings.var_dir / "tmp" / "chunked"
    assert not list(chunk_dir.glob(f"*/*/{up['id']}"))


def test_multi_chunk_assembly_sha_equal(client: TestClient, tmp_path: Path):
    admin = login_admin(client)
    mp4 = _big_video(tmp_path / "big.mp4")
    data = mp4.read_bytes()
    assert len(data) > 8 * MB  # 至少 3 片（4MiB/片）
    up = _init(client, "big.mp4", len(data), chunk_size_mb=4).json()["upload"]
    n = up["total_chunks"]
    assert n >= 3
    for i in range(n):
        part = data[i * 4 * MB:(i + 1) * 4 * MB]
        assert _put(client, up["id"], i, part).status_code == 200, f"chunk {i}"
    done = client.post(f"/api/videos/uploads/{up['id']}/complete", headers=H, json={})
    assert done.status_code == 201, done.text
    assert _sha(client, admin, done.json()["video"]["id"]) == hashlib.sha256(data).hexdigest()


def test_init_rejects_over_limit_and_bad_input(client: TestClient):
    login_admin(client)
    r = _init(client, "huge.mp4", 4097 * MB)
    assert r.status_code == 413 and r.json()["error"]["code"] == "upload_too_large"
    assert _init(client, "", 10).status_code == 400
    assert _init(client, "a.mp4", 0).status_code == 422
    assert _init(client, "a.mp4", -5).status_code == 422


def test_init_quota_precheck(client: TestClient, tmp_path: Path):
    admin = login_admin(client)
    client.patch(f"/api/admin/users/{admin['user']['id']}",
                 headers={**H, "Authorization": f"Bearer {admin['token']}"},
                 json={"storage_quota_bytes": 1})
    r = _init(client, "a.mp4", 10 * MB)
    assert r.status_code == 413 and r.json()["error"]["code"] == "storage_quota_exceeded"


def test_chunk_size_mismatch_idempotent_and_index_range(client: TestClient, tmp_path: Path):
    login_admin(client)
    mp4 = make_video(tmp_path / "seed.mp4", 1.0)
    data = mp4.read_bytes()
    up = _init(client, "clip.mp4", len(data), chunk_size_mb=4).json()["upload"]
    # 尺寸不符（短/长都拒）
    assert _put(client, up["id"], 0, data[:-1]).status_code == 422
    r = _put(client, up["id"], 0, data + b"\x00")
    assert r.status_code == 422 and r.json()["error"]["code"] == "chunk_size_mismatch"
    # 越界 index
    assert _put(client, up["id"], 5, b"x").status_code == 422
    # 幂等：同片重传不重复计数
    assert _put(client, up["id"], 0, data).status_code == 200
    r2 = _put(client, up["id"], 0, data)
    assert r2.status_code == 200
    assert r2.json()["received_chunks"] == [0]
    assert r2.json()["received_bytes"] == len(data)


def test_complete_missing_chunks(client: TestClient):
    login_admin(client)
    up = _init(client, "a.mp4", 9 * MB, chunk_size_mb=4).json()["upload"]
    assert up["total_chunks"] == 3
    assert _put(client, up["id"], 0, b"\x00" * (4 * MB)).status_code == 200
    r = client.post(f"/api/videos/uploads/{up['id']}/complete", headers=H, json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "chunks_missing"
    # 会话仍可续传
    st = client.get(f"/api/videos/uploads/{up['id']}", headers=H).json()["upload"]
    assert st["status"] == "uploading" and st["received_chunks"] == [0]


def test_cross_user_and_missing_same_shape_404(client: TestClient, tmp_path: Path):
    login_admin(client)
    mp4 = make_video(tmp_path / "seed.mp4", 1.0)
    data = mp4.read_bytes()
    up = _init(client, "clip.mp4", len(data)).json()["upload"]
    other = register_user(client, "chunk_other")
    h2 = {**H, "Authorization": f"Bearer {other['token']}"}
    assert client.get(f"/api/videos/uploads/{up['id']}", headers=h2).status_code == 404
    assert client.put(f"/api/videos/uploads/{up['id']}/chunks/0",
                      headers={**h2, "Content-Type": "application/octet-stream"},
                      content=data).status_code == 404
    assert client.post(f"/api/videos/uploads/{up['id']}/complete",
                       headers=h2, json={}).status_code == 404
    assert client.delete(f"/api/videos/uploads/{up['id']}", headers=h2).status_code == 404
    # 不存在同形
    assert client.get("/api/videos/uploads/up_nope", headers=H).status_code == 404
    assert client.put("/api/videos/uploads/up_nope/chunks/0",
                      headers={**H, "Content-Type": "application/octet-stream"},
                      content=b"x").status_code == 404


def test_abort_cleans_and_terminal_404(client: TestClient, tmp_path: Path, settings):
    login_admin(client)
    mp4 = make_video(tmp_path / "seed.mp4", 1.0)
    data = mp4.read_bytes()
    up = _init(client, "clip.mp4", len(data)).json()["upload"]
    assert _put(client, up["id"], 0, data).status_code == 200
    assert client.delete(f"/api/videos/uploads/{up['id']}", headers=H).status_code == 200
    chunk_dir = settings.var_dir / "tmp" / "chunked"
    assert not list(chunk_dir.glob(f"*/*/{up['id']}"))
    # 终态与不存在同形 404
    assert client.post(f"/api/videos/uploads/{up['id']}/complete",
                       headers=H, json={}).status_code == 404
    assert client.delete(f"/api/videos/uploads/{up['id']}", headers=H).status_code == 404


def test_too_many_active_uploads(client: TestClient):
    login_admin(client)
    for i in range(4):
        assert _init(client, f"a{i}.mp4", MB).status_code == 201
    r = _init(client, "a4.mp4", MB)
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_uploads"


def test_complete_ingest_failure_keeps_session_retryable(client: TestClient):
    login_admin(client)
    garbage = b"\x00\x01\x02not a video" * 1000
    up = _init(client, "bad.mp4", len(garbage), chunk_size_mb=4).json()["upload"]
    assert _put(client, up["id"], 0, garbage).status_code == 200
    r = client.post(f"/api/videos/uploads/{up['id']}/complete", headers=H, json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "video_unreadable"
    # 分片不丢、会话保持 uploading（可修复后重试）
    st = client.get(f"/api/videos/uploads/{up['id']}", headers=H).json()["upload"]
    assert st["status"] == "uploading" and st["received_chunks"] == [0]
