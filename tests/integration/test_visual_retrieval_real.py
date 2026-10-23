"""真实 SigLIP 2 权重下的视觉检索 API 冒烟（无权重时自动跳过）。

不依赖演示语料：上传一段 ffmpeg 生成的测试图案，验证
上传 → 抽帧索引 → 以图搜视频 → 以视频搜视频 → 契约形状。
文本→视觉的精度由 `validation-positive.md` 的记录与手工语料验证，不在本测试里断言阈值。
"""

from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient

from panoptes.platform.app import create_app
from panoptes.platform.config import PlatformSettings

REPO = Path(__file__).resolve().parents[2]
MODEL_DIR = REPO / "var" / "models" / "siglip2-base-patch16-224"
SCHEMA = json.loads(
    (REPO / "specs/004-retrieval/contracts/search-response.schema.json").read_text(encoding="utf-8")
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (MODEL_DIR / "onnx" / "text_model_int8.onnx").is_file(),
        reason="SigLIP 2 ONNX weights are not installed",
    ),
]

H = {"X-Panoptes-Client": "web"}


@pytest.fixture()
def client(tmp_path: Path):
    settings = PlatformSettings(
        var_dir=tmp_path / "var", repo_root=REPO, task_concurrency=1,
        embedded_worker=False, retrieval_embedder="siglip2",
        retrieval_model_dir=str(MODEL_DIR), retrieval_index_max_frames=4,
    )
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app = app
        yield c
    app.state.runner.shutdown()


def make_video(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=10", "-t", "4", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


def test_visual_search_end_to_end(client: TestClient, tmp_path: Path):
    login = client.post("/api/auth/login", headers=H,
                        json={"username": "jamespang", "password": "Nimei1234"})
    assert login.status_code == 200, login.text
    video_path = make_video(tmp_path / "pattern.mp4")
    with open(video_path, "rb") as handle:
        upload = client.post("/api/videos", headers=H,
                             files={"file": ("pattern.mp4", handle, "video/mp4")})
    assert upload.status_code == 201, upload.text
    video = upload.json()["video"]

    started = client.post(f"/api/videos/{video['id']}/index", headers=H)
    assert started.status_code == 202, started.text
    status = client.get(f"/api/videos/{video['id']}/index", headers=H).json()
    assert status["complete"] is True, status
    assert status["indexed"]["frames"] >= 1

    stream = client.get(f"/api/videos/{video['id']}/stream", headers={**H, "Range": "bytes=0-15"})
    assert stream.status_code == 206, stream.text
    assert stream.headers.get("content-range", "").startswith("bytes 0-15/")
    assert len(stream.content) == 16

    caps = client.get("/api/search/capabilities", headers=H).json()
    assert caps["modes"]["image"] == "ok"
    assert caps["modes"]["video"] == "ok"
    assert caps["cross_modal_scores_comparable"] is True
    assert caps["matrix"]["image"]["frame"] == "ok"

    frame = client.get(f"/api/videos/{video['id']}/frames/f_000001.jpg", headers=H)
    assert frame.status_code == 200
    payload = base64.b64encode(frame.content).decode("ascii")
    image = client.post("/api/search", headers=H, json={
        "modality": "image", "image_base64": payload, "top_k": 5,
    })
    assert image.status_code == 200, image.text
    image_data = image.json()
    errors = list(jsonschema.Draft202012Validator(SCHEMA).iter_errors(image_data))
    assert not errors, [error.message for error in errors]
    assert image_data["hits"], image_data
    assert image_data["hits"][0]["content_type"] == "clip"
    assert image_data["hits"][0]["score_kind"] == "clip_cosine_v1"
    assert image_data["groups"][0]["video_id"] == video["id"]

    found = client.post("/api/search", headers=H, json={
        "modality": "video", "asset_id": video["id"], "top_k": 5,
    })
    assert found.status_code == 200, found.text
    video_data = found.json()
    errors = list(jsonschema.Draft202012Validator(SCHEMA).iter_errors(video_data))
    assert not errors, [error.message for error in errors]
    assert video_data["hits"], video_data
    assert video_data["layers"][0]["layer"] == "frames"
    assert video_data["query_truncation"]["sampled_frames"] >= 1

    text = client.post("/api/search", headers=H, json={
        "modality": "text", "text": "a test pattern", "top_k": 5,
    })
    assert text.status_code == 200, text.text
    errors = list(jsonschema.Draft202012Validator(SCHEMA).iter_errors(text.json()))
    assert not errors, [error.message for error in errors]
