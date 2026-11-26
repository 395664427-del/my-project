"""016 平台图像入口：上传栅格 → 受理 image 运行 → 任务子进程 → 详情/能力。

覆盖此前明确缺失的三段产品链路：
1. `POST /api/superpod/images` 只把可解码栅格登记为 image 媒体；
2. `POST /api/superpod/runs` 接受 `media_kind=image`，并把检测器/视觉开关交给任务；
3. `tasks.py` 以 `--image --detector ... --no-vision` 调起引擎，产物仍是事实源。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.app import create_app  # noqa: E402

from support import H, login_admin, platform_settings  # noqa: E402

pytestmark = pytest.mark.integration


@pytest.fixture()
def sp_client(tmp_path: Path):
    settings = platform_settings(tmp_path, superpod_enabled=True)
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app = app
        yield c
    app.state.runner.shutdown()


def _raster(path: Path) -> Path:
    img = np.zeros((360, 520, 3), dtype=np.uint8)
    img[:, :] = (18, 24, 32)
    img[80:140, 200:300] = (248, 248, 248)
    Image.fromarray(img).save(path)
    return path


def _upload_image(client: TestClient, path: Path) -> dict:
    with open(path, "rb") as fh:
        r = client.post("/api/superpod/images", headers=H,
                        files={"file": (path.name, fh, "image/png")})
    assert r.status_code == 201, r.text
    return r.json()


def _wait(client: TestClient, task_id: str, timeout: float = 180.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        row = client.get(f"/api/tasks/{task_id}", headers=H)
        assert row.status_code == 200, row.text
        detail = row.json()
        if detail["platform"]["status"] in ("succeeded", "failed", "canceled"):
            return detail
        time.sleep(0.5)
    raise AssertionError(f"任务 {task_id} 未在 {timeout}s 内结束")


def test_image_upload_is_separate_from_video_library(sp_client: TestClient, tmp_path: Path):
    login_admin(sp_client)
    uploaded = _upload_image(sp_client, _raster(tmp_path / "harbour.png"))
    media = uploaded["media"]
    assert media["media_kind"] == "image"
    assert media["width"] == 520 and media["height"] == 360
    assert media["media_meta"]["geo_reference"] is False
    assert media["media_meta"]["crs"] is None
    assert uploaded["notes"]

    videos = sp_client.get("/api/videos", headers=H)
    assert videos.status_code == 200
    assert all(v["media_kind"] == "video" for v in videos.json()["videos"])

    images = sp_client.get("/api/videos?media_kind=image", headers=H)
    assert images.status_code == 200
    assert [v["id"] for v in images.json()["videos"]] == [media["id"]]


def test_image_cannot_be_submitted_as_video_task(sp_client: TestClient, tmp_path: Path):
    login_admin(sp_client)
    media = _upload_image(sp_client, _raster(tmp_path / "harbour.png"))["media"]
    r = sp_client.post("/api/tasks", headers=H,
                       json={"video_id": media["id"], "mode": "scan"})
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "media_kind_mismatch"


def test_image_run_accepts_detector_and_reports_domain_caveat(sp_client: TestClient,
                                                              tmp_path: Path):
    login_admin(sp_client)
    media = _upload_image(sp_client, _raster(tmp_path / "harbour.png"))["media"]
    caps = sp_client.get("/api/superpod/capabilities", headers=H)
    assert caps.status_code == 200
    caps_body = caps.json()
    assert caps_body["media"]["image"] is True
    yolox = next(d for d in caps_body["detectors"] if d["id"] == "yolox")
    assert yolox["available"] is True, "本地应已有 var/models/yolox_s.onnx"

    r = sp_client.post("/api/superpod/runs", headers=H, json={
        "media_kind": "image", "media_id": media["id"], "mode": "scan",
        "question": "找画面里的白色目标", "detector": "yolox", "vision": False,
        "budget": {"max_calls": 4, "deadline_s": 120},
    })
    assert r.status_code == 202, r.text
    created = r.json()
    assert created["media_kind"] == "image"
    assert created["detector"] == "yolox" and created["vision"] is False
    assert created["estimated"]["tiles"] >= 1

    task = _wait(sp_client, created["task_id"])
    assert task["platform"]["status"] == "succeeded", task
    detail = sp_client.get(f"/api/superpod/runs/{created['run_id']}", headers=H)
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    summary = payload["summary"]
    assert summary["media_kind"] == "image"
    assert summary["mode"] == "satellite"
    # YOLOX 是 COCO 街景兜底：域不匹配必须 partial + 明确降级，不能当“没有目标”。
    assert summary["status"] == "partial"
    assert "detector_unverified" in [d["code"] for d in summary["degradations"]]
    assert summary["versions"]["models"]["detector"] == "yolox_s_coco"
    assert payload["tiles"], "图像运行必须写 tile 覆盖账本"
    assert payload["detections"]["geo_unavailable_reason"] == "missing_affine_and_crs"

    runs = sp_client.get("/api/superpod/runs", headers=H)
    assert runs.status_code == 200
    row = next(r for r in runs.json()["runs"] if r["run_id"] == created["run_id"])
    assert row["media_kind"] == "image"


def test_image_without_detector_or_vision_is_rejected(sp_client: TestClient, tmp_path: Path):
    login_admin(sp_client)
    media = _upload_image(sp_client, _raster(tmp_path / "harbour.png"))["media"]
    r = sp_client.post("/api/superpod/runs", headers=H, json={
        "media_kind": "image", "media_id": media["id"], "mode": "scan",
        "question": "找船", "detector": "none", "vision": False,
    })
    assert r.status_code == 422, r.text
    body = r.json()["error"]
    assert body["code"] == "capability_gap"
    assert body["details"]["alternatives"]


def test_image_vision_without_model_returns_gap(sp_client: TestClient, tmp_path: Path):
    login_admin(sp_client)
    media = _upload_image(sp_client, _raster(tmp_path / "harbour.png"))["media"]
    r = sp_client.post("/api/superpod/runs", headers=H, json={
        "media_kind": "image", "media_id": media["id"], "mode": "scan",
        "question": "找船", "detector": "none", "vision": True,
    })
    assert r.status_code == 422, r.text
    body = r.json()["error"]
    assert body["code"] == "capability_gap"
    assert any(a.get("vision") is False for a in body["details"]["alternatives"])


def test_image_upload_rejects_wrong_kind_and_junk(sp_client: TestClient, tmp_path: Path):
    login_admin(sp_client)
    r = sp_client.post("/api/superpod/images", headers=H,
                       files={"file": ("note.txt", b"not an image", "text/plain")})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "unsupported_image"

    junk = tmp_path / "broken.tif"
    junk.write_bytes(b"II*\x00broken")
    r = sp_client.post("/api/superpod/images", headers=H,
                       files={"file": ("broken.tif", junk.read_bytes(), "image/tiff")})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "image_unreadable"
