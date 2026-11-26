"""视觉检索的确定性单元测试（不加载 SigLIP 权重）。

真实权重验证由 `tests/integration/test_visual_retrieval_real.py`（需要模型目录）
与手工冒烟覆盖；这里用 4 维假编码器验证：抽帧→写记录→片段聚合→三种查询形状，
确保业务逻辑不依赖模型精度。
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from panoptes.platform import repo as platform_repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from panoptes.retrieval import repo
from panoptes.retrieval import search as search_mod
from panoptes.retrieval.indexer import index_library_video
from panoptes.retrieval.models import SearchRequest

REPO = Path(__file__).resolve().parents[3]


class FakeVisualEmbedder:
    profile_id = "fake_visual_v1"
    model_id = "fake-visual"
    revision = "test"
    dimension = 4
    modalities = ("text", "image", "video")
    semantic = True

    def profile(self) -> dict:
        return {
            "id": self.profile_id, "family": "fake", "model_id": self.model_id,
            "revision": self.revision, "modalities": list(self.modalities),
            "dimension": self.dimension, "mrl_dims": [4], "dtype": "f32",
            "quantization": "none", "semantic": True, "status": "ok", "reason": None,
        }

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] if "red" in text.lower() else [0.0, 1.0, 0.0, 0.0]
                for text in texts]

    def embed_images(self, paths: list[Path]) -> list[list[float]]:
        out = []
        for index, path in enumerate(paths, start=1):
            # 查询图片固定落在第二簇；入库第 1 帧落在第一簇，其余落在第二簇。
            if path.name == "query.jpg":
                out.append([0.0, 1.0, 0.0, 0.0])
            elif index == 1:
                out.append([1.0, 0.0, 0.0, 0.0])
            else:
                out.append([0.0, 1.0, 0.0, 0.0])
        return out


def make_video(path: Path, seconds: float = 4.0) -> Path:
    import subprocess

    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=10", "-t", str(seconds), "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


@pytest.fixture()
def seeded(tmp_path: Path):
    settings = PlatformSettings(
        var_dir=tmp_path / "var", repo_root=REPO, task_concurrency=1,
        embedded_worker=False, retrieval_embedder="stub",
        retrieval_index_max_frames=4,
    )
    settings.ensure_dirs()
    db = Database(settings.db_target)
    tenant = platform_repo.create_tenant(db, "visual-test")
    user = platform_repo.create_user(
        db, tenant_id=tenant["id"], username="visual", password="Passw0rd-123"
    )
    rel = Path("uploads") / tenant["id"] / user["id"] / "street.mp4"
    make_video(settings.var_dir / rel)
    video = platform_repo.create_video(
        db, tenant_id=tenant["id"], user_id=user["id"], name="street.mp4",
        rel_path=str(rel), size_bytes=1,
        probe={"duration_s": 4, "fps": 10, "width": 320, "height": 240, "n_frames": 40},
    )
    embedder = FakeVisualEmbedder()
    result = index_library_video(db, video, settings=settings, embedder=embedder)
    return db, settings, tenant, user, video, embedder, result


def test_library_index_writes_frame_vectors(seeded):
    db, _settings, tenant, user, video, _embedder, result = seeded
    assert result["indexed"]["frames"] == 4
    rows = repo.list_records(db, tenant_id=tenant["id"], user_id=user["id"],
                             filters={"content_types": ["frame"]})
    assert len(rows) == 4
    assert {row["source_type"] for row in rows} == {"ingest"}
    assert {row["video_id"] for row in rows} == {video["id"]}
    vectors = repo.vectors_for_records(
        db, [int(row["id"]) for row in rows], profile_id="fake_visual_v1"
    )
    assert len(vectors) == 4


def test_text_to_video_returns_clip_and_group(seeded):
    db, settings, tenant, user, video, embedder, _result = seeded
    result = search_mod.search(
        db, settings=settings, tenant_id=tenant["id"], user_id=user["id"], lang="en",
        request=SearchRequest(modality="text", text="red", top_k=5,
                              targets=["frame"]),
        embedder=embedder,
    )
    assert result["hits"], result
    first = result["hits"][0]
    assert first["content_type"] == "clip"
    assert first["score_kind"] == "clip_cosine_v1"
    assert first["basis"] == ["omni"]
    assert first["video_id"] == video["id"]
    assert first["score"] == 1.0
    assert result["groups"][0]["video_id"] == video["id"]
    assert result["groups"][0]["library"] is True
    assert result["degraded"] is False


def test_image_to_video_uses_uploaded_image(seeded):
    db, settings, tenant, user, video, embedder, _result = seeded
    frame = next((settings.var_dir / "library" / tenant["id"] / user["id"]
                  / video["id"] / "frames").glob("f_*.jpg"))
    payload = base64.b64encode(frame.read_bytes()).decode("ascii")
    result = search_mod.search(
        db, settings=settings, tenant_id=tenant["id"], user_id=user["id"], lang="en",
        request=SearchRequest(modality="image", image_base64=payload, top_k=5),
        embedder=embedder,
    )
    assert result["hits"], result
    assert result["hits"][0]["content_type"] == "clip"
    assert result["spaces"][0]["status"] == "ok"


def test_video_to_video_returns_layers(seeded):
    db, settings, tenant, user, video, embedder, _result = seeded
    result = search_mod.search(
        db, settings=settings, tenant_id=tenant["id"], user_id=user["id"], lang="en",
        request=SearchRequest(modality="video", asset_id=video["id"], top_k=5),
        embedder=embedder,
    )
    assert result["hits"], result
    assert result["layers"][0]["layer"] == "frames"
    assert result["layers"][0]["status"] == "ok"
    assert result["layers"][1]["status"] == "unavailable"
    assert result["query_truncation"]["sampled_frames"] > 0


def test_visual_capabilities_are_fake_but_explicit():
    from panoptes.retrieval.capabilities import _matrix

    matrix = _matrix(True, True)
    assert matrix["text"]["frame"] == "ok"
    assert matrix["image"]["frame"] == "ok"
    assert matrix["video"]["clip"] == "ok"
    assert matrix["audio"]["frame"] == "unavailable"


def test_historical_frame_paths_are_normalized():
    from panoptes.retrieval.indexer import _frame_name

    assert _frame_name("f_0000_00s.jpg") == "f_0000_00s.jpg"
    assert _frame_name("frames/f_0000_00s.jpg") == "f_0000_00s.jpg"
    assert _frame_name("smallmodel/debris_0.jpg") is None
    assert _frame_name("../secret.jpg") is None


def test_native_video_mode_is_rejected(seeded):
    from panoptes.retrieval.errors import RetrievalError

    db, settings, tenant, user, video, embedder, _result = seeded
    with pytest.raises(RetrievalError) as exc:
        search_mod.search(
            db, settings=settings, tenant_id=tenant["id"], user_id=user["id"], lang="en",
            request=SearchRequest(modality="video", asset_id=video["id"],
                                  video_mode="native", top_k=5),
            embedder=embedder,
        )
    assert exc.value.code == "unsupported_modality"


def test_rrf_fusion_keeps_both_space_scores():
    visual = [{
        "record_id": 1, "content_type": "clip", "t_start": 1.0, "task_id": "t1",
        "band": "strong", "space_scores": {"omni": 0.7},
    }]
    lexical = [{
        "record_id": 1, "content_type": "clip", "t_start": 1.0, "task_id": "t1",
        "band": "strong", "space_scores": {"lexical": 0.8},
    }]
    fused = search_mod._fuse(visual, lexical)
    assert len(fused) == 1
    assert fused[0]["score_kind"] == "rrf_fused_v2"
    assert fused[0]["basis"] == ["omni", "lexical"]
    assert fused[0]["space_scores"] == {"omni": 0.7, "lexical": 0.8}
