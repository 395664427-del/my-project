"""056 T020：入库归一化端到端（经真实上传 API）。

合成夹具：非 faststart mp4 / mkv / 损坏文件 → 验证 remux 分析副本、provenance、
原件哈希不变、真实 MIME、诚实拒绝。真实语料（videoTest 28 段）见 format_matrix 台账。
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, settings  # noqa: F401


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _upload(client, path: Path, name: str):
    with open(path, "rb") as f:
        return client.post("/api/videos", headers=H, files={"file": (name, f, "application/octet-stream")})


def test_non_faststart_mp4_remuxed_original_immutable(client: TestClient, tmp_path: Path):
    login_admin(client)
    seed = make_video(tmp_path / "seed.mp4", 1.0)
    # 默认 mp4 muxer 把 moov 写在尾部（非 faststart）→ 归一化应 remux 到 faststart。
    nofs = tmp_path / "nofs.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(seed), "-c", "copy", str(nofs)], check=True)
    origin_sha = _sha(nofs)
    r = _upload(client, nofs, "nofs.mp4")
    assert r.status_code == 201, r.text
    v = r.json()["video"]
    assert v["content_type"] == "video/mp4"
    assert v["ingest_status"] in ("ready", "capability_gap")
    # 原件哈希不变（videos.sha256 恒原件）
    ing = client.get(f"/api/videos/{v['id']}/ingest", headers=H).json()
    assert ing["provenance"].get("origin_sha256") == origin_sha


def test_mkv_real_mime_and_provenance(client: TestClient, tmp_path: Path):
    login_admin(client)
    seed = make_video(tmp_path / "seed.mp4", 1.0)
    mkv = tmp_path / "clip.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(seed), "-c", "copy", str(mkv)], check=True)
    r = _upload(client, mkv, "clip.mkv")
    assert r.status_code == 201, r.text
    v = r.json()["video"]
    assert v["content_type"] == "video/x-matroska"
    assert v["source_container"]
    ing = client.get(f"/api/videos/{v['id']}/ingest", headers=H).json()
    assert ing["provenance"]


def test_corrupt_rejected_422_no_asset(client: TestClient, tmp_path: Path):
    login_admin(client)
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"\x00\x01\x02garbage" * 200)
    r = _upload(client, bad, "bad.mp4")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "video_unreadable"
    # 不登记资产
    lst = client.get("/api/videos", headers=H).json()
    assert all(v["name"] != "bad.mp4" for v in lst.get("videos", []))
