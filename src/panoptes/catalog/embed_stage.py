"""嵌入 stage（033 T029）：把 004 的库视频索引收进目录。

复用 `retrieval.service.index_video_now`（抽帧 1fps → 语义编码 → `index_records` /
`index_vectors`），不新写第二套向量化。产物只登记**索引代际与计数**，向量本体仍在
004 的表里（目录不复制向量，避免双写）。

质量门：`indexed_frames == expected_frames` 且 >0；编码器不支持图像/无向量时
`index_video_now` 会抛错，stage 记 failed，不写 ready。
"""

from __future__ import annotations

from typing import Any, Callable

from . import quality as quality_mod
from .artifacts import ArtifactStore
from .stages import stage_key
from .store import CatalogStore

STAGE_NAME = "embed"
STAGE_VERSION = "1"
ARTIFACT = "embeddings"


def build_artifact(result: dict[str, Any], *, max_frames: int) -> dict[str, Any]:
    expected = int((result.get("expected") or {}).get("frames") or 0)
    indexed = int((result.get("indexed") or {}).get("frames") or 0)
    return {
        "method": "retrieval.index_library_video",
        "embedder": str(result.get("embedder") or ""),
        "semantic": bool(result.get("semantic", False)),
        "sample_fps": float(result.get("sample_fps") or 0.0),
        "duration_s": float(result.get("duration_s") or 0.0),
        "expected_frames": expected,
        "indexed_frames": indexed,
        "tombstoned": int(result.get("tombstoned") or 0),
        "max_frames": int(max_frames),
        "vector_store": "index_vectors(004)",
        "index_generation_note_zh": "代际由 004 的 index_generations 维护；本产物只登记计数与编码器",
        "index_generation_note_en": "generations are owned by 004 index_generations; "
                                    "this artifact records counts and embedder only",
    }


def quality_checks(artifact: dict[str, Any]) -> list[quality_mod.QualityCheck]:
    expected = float(artifact.get("expected_frames") or 0)
    indexed = float(artifact.get("indexed_frames") or 0)
    coverage = indexed / expected if expected > 0 else 0.0
    checks = [
        quality_mod.QualityCheck(
            name="embed_indexed_frames", ok=expected > 0 and indexed == expected,
            value=round(coverage, 6), threshold=1.0, unit="ratio",
            note_zh="索引帧数必须等于抽帧数；缺帧不能写 ready",
            note_en="indexed frames must equal extracted frames; fewer is not a pass"),
    ]
    if not bool(artifact.get("semantic")):
        checks.append(quality_mod.QualityCheck(
            name="embed_semantic", ok=True, value=0.0, threshold=None,
            note_zh="编码器非 semantic：向量可用但不承诺语义检索质量",
            note_en="non-semantic embedder: vectors exist but no semantic-quality claim"))
    return checks


def run_embed(
    store: CatalogStore,
    artifacts: ArtifactStore,
    *,
    db: Any,
    video: dict[str, Any],
    settings: Any,
    content_hash: str = "",
    indexer: Callable[..., dict[str, Any]] | None = None,
) -> Any:
    """执行/跳过嵌入 stage；返回 `StageRun`。"""
    if indexer is None:
        from ..retrieval.service import index_video_now as indexer  # type: ignore[no-redef]
    sha = str(content_hash or video.get("sha256") or "")
    max_frames = int(getattr(settings, "retrieval_index_max_frames", 300))
    key = stage_key(sha, STAGE_NAME, STAGE_VERSION, params_hash=f"max_frames={max_frames}")

    def _build() -> dict[str, Any]:
        result = indexer(db=db, video=video, settings=settings)
        artifact = build_artifact(result, max_frames=max_frames)
        if int(artifact.get("expected_frames") or 0) <= 0:
            raise RuntimeError("no_frames: 索引器没有抽到任何帧，不能写 ready")
        artifacts.write(ARTIFACT, artifact)
        return artifact

    return store.run_stage(STAGE_NAME, key, _build, version=STAGE_VERSION,
                           gate=quality_checks)


__all__ = ["ARTIFACT", "STAGE_NAME", "STAGE_VERSION", "build_artifact",
           "quality_checks", "run_embed"]
