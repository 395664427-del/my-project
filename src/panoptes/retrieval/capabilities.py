"""能力声明（004 FR-033/035/036，SC-012）。

能力矩阵是**声明**，必须与真实后端一致：
- stub embedder：词法通道可用，omni `degraded`，图片/视频/音频查询 `unavailable`；
- SigLIP 2：文本/图片/视频帧同一空间，三种查询都 `ok`；原生视频/音频仍未加载。

把未加载模态写成 `ok` 会直接违反宪法 Principle V，也会让前端误报能力。
"""

from __future__ import annotations

from ..platform.db import Database
from . import repo
from .embeddings import EmbedderUnavailable, get_embedder, supports_images
from .errors import RetrievalError

_TARGETS = ("frame", "clip", "event", "report_chunk", "summary", "image", "video", "track", "audio_chunk")


def _matrix(semantic: bool, image_ready: bool) -> dict:
    text = {target: "unavailable" for target in _TARGETS}
    text["event"] = "ok"
    text["report_chunk"] = "ok"
    if image_ready:
        text["frame"] = "ok"
        text["clip"] = "ok"
    image = {target: "unavailable" for target in _TARGETS}
    video = {target: "unavailable" for target in _TARGETS}
    if image_ready:
        for target in ("frame", "clip"):
            image[target] = "ok"
            video[target] = "ok"
    return {"text": text, "image": image, "video": video,
            "audio": {target: "unavailable" for target in _TARGETS}}


def capabilities(db: Database, *, settings, tenant_id: str) -> dict:
    try:
        embedder = get_embedder(settings)
        profile = embedder.profile()
        semantic = bool(getattr(embedder, "semantic", False))
        image_ready = semantic and supports_images(embedder)
        unavailable_reason = None
    except EmbedderUnavailable as exc:
        profile = {
            "id": "unavailable",
            "family": "none",
            "model_id": "",
            "revision": "",
            "modalities": [],
            "dimension": 0,
            "mrl_dims": [],
            "dtype": "",
            "quantization": "",
            "semantic": False,
            "status": "unavailable",
            "reason": str(exc),
        }
        semantic = False
        image_ready = False
        unavailable_reason = str(exc)

    freshness = repo.freshness(db, tenant_id)
    enabled = bool(getattr(settings, "retrieval_enabled", True))
    omni_status = "ok" if semantic else ("unavailable" if unavailable_reason else "degraded")
    omni_reason = unavailable_reason or (
        None if semantic else str(getattr(embedder, "reason", "") or "stub_embedder_not_semantic")
    )
    modes = {
        "text": "ok" if enabled else "unavailable",
        "image": "ok" if (enabled and image_ready) else "unavailable",
        "video": "ok" if (enabled and image_ready) else "unavailable",
        "intask": "ok" if enabled else "unavailable",
    }
    return {
        "profiles": {"omni": profile},
        "multi_space": False,
        "cross_modal_scores_comparable": bool(semantic),
        "spaces": [
            {"space": "omni", "status": omni_status, "reason": omni_reason},
            {"space": "lexical", "status": "ok" if enabled else "unavailable",
             "reason": None if enabled else "retrieval_disabled"},
            {"space": "attribute", "status": "ok" if enabled else "unavailable",
             "reason": None if enabled else "retrieval_disabled"},
        ],
        "matrix": _matrix(semantic, image_ready) if enabled else {
            key: {target: "unavailable" for target in values}
            for key, values in _matrix(False, False).items()
        },
        "modes": modes,
        "freshness": freshness,
        "limits": {
            "top_k_max": int(getattr(settings, "retrieval_top_k_max", 100)),
            "query_text_max": 512,
            "image_max_mb": int(getattr(settings, "retrieval_query_image_max_mb", 10)),
            "video_max_mb": 200,
            "audio_max_mb": 50,
            "video_max_s": 300,
            "video_frame_batch": int(getattr(settings, "retrieval_query_frames", 16)),
            "index_frames_max": int(getattr(settings, "retrieval_index_max_frames", 300)),
        },
    }


def index_status(db: Database, *, tenant_id: str, user_id: str, task_id: str) -> dict:
    task = db.one(
        "SELECT id FROM tasks WHERE id = ? AND tenant_id = ? AND user_id = ?"
        " AND deleted_at IS NULL",
        (task_id, tenant_id, user_id),
    )
    if not task:
        raise RetrievalError("not_found", 404, "task")
    return repo.index_counts(db, tenant_id=tenant_id, user_id=user_id, task_id=task_id)


def video_index_status(db: Database, *, tenant_id: str, user_id: str, video_id: str) -> dict:
    video = db.one(
        "SELECT id FROM videos WHERE id = ? AND tenant_id = ? AND user_id = ?"
        " AND deleted_at IS NULL",
        (video_id, tenant_id, user_id),
    )
    if not video:
        raise RetrievalError("not_found", 404, "video")
    return repo.video_index_counts(db, tenant_id=tenant_id, user_id=user_id, video_id=video_id)
