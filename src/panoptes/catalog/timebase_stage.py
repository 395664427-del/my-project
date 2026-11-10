"""时基 stage（033 T026）：把容器参数固化成唯一时基 + V25 行。

纪律：
- 一律用**视频流时长**；容器时长只作漂移对照（`film.probe` 已按此口径）。
- 没有实测 PTS 时只能声明"恒定帧率"，**不得**自称 VFR；VFR 检测留待 PTS 摄取。
- 漂移 ≥1 帧即质量门失败（stage 记 failed，不写 ready）。
"""

from __future__ import annotations

import json as _json
from datetime import datetime, timezone
from typing import Any, Callable

from ..platform.security import gen_id
from ..timebase import TimeBase
from . import quality as quality_mod
from .artifacts import ArtifactStore
from .stages import stage_key
from .store import CatalogStore

STAGE_NAME = "timebase"
STAGE_VERSION = "1"
ARTIFACT = "timebase"


def build_artifact(profile: Any) -> dict[str, Any]:
    """从 `film.probe.FilmProfile` 形状的对象构造时基产物。"""
    fps = float(getattr(profile, "fps", 0.0) or 0.0)
    n_frames = int(getattr(profile, "nb_frames", 0) or 0)
    if fps <= 0 or n_frames <= 0:
        raise ValueError("fps/n_frames 必须为正")
    timebase = TimeBase.constant_fps(fps, n_frames)
    container = float(getattr(profile, "container_duration_s", 0.0) or 0.0)
    duration = float(getattr(profile, "duration_s", 0.0) or 0.0)
    drift_ms = timebase.drift_ms(container or duration)
    return {
        "timebase_version": timebase.version,
        "fps_num": timebase.fps_num,
        "fps_den": timebase.fps_den,
        "fps": round(timebase.fps, 6),
        "n_frames": timebase.n_frames,
        "duration_s": round(timebase.duration_s, 6),
        "duration_us": timebase.duration_us,
        "container_duration_s": container,
        "drift_ms": drift_ms,
        "vfr": False,
        "vfr_json": [],
        "note_zh": "未读实测 PTS：按恒定帧率建模；VFR 需 PTS 摄取后再判定",
        "note_en": "No measured PTS: modeled as constant frame rate; "
                   "VFR cannot be claimed until PTS is ingested",
        "content_hash": str(getattr(profile, "content_hash", "") or ""),
        "width": int(getattr(profile, "width", 0) or 0),
        "height": int(getattr(profile, "height", 0) or 0),
    }


def quality_checks(artifact: dict[str, Any]) -> list[quality_mod.QualityCheck]:
    frame_s = 1.0 / float(artifact.get("fps") or 1.0)
    drift_s = abs(float(artifact.get("drift_ms") or 0.0)) / 1000.0
    n_frames = float(artifact.get("n_frames") or 0)
    fps = float(artifact.get("fps") or 0.0)
    return [
        quality_mod.check_timebase_drift(drift_s, frame_s),
        quality_mod.QualityCheck(
            name="timebase_n_frames", ok=n_frames > 0, value=n_frames,
            threshold=1.0, unit="frames",
            note_zh="帧数必须为正；否则时基不可用",
            note_en="frame count must be positive; otherwise the timebase is unusable"),
        quality_mod.QualityCheck(
            name="timebase_fps", ok=fps > 0, value=fps, threshold=0.0, unit="fps",
            note_zh="帧率必须为正；否则时基不可用",
            note_en="fps must be positive; otherwise the timebase is unusable"),
    ]


def run_timebase(
    store: CatalogStore,
    artifacts: ArtifactStore,
    *,
    path: str,
    content_hash: str = "",
    profile: Any = None,
    persist: Callable[[dict[str, Any]], None] | None = None,
) -> Any:
    """执行/跳过时基 stage；返回 `StageRun`（失败/跳过都不写 ready）。"""
    if profile is None:
        from ..film import probe as film_probe

        profile = film_probe.probe_film(path)
    sha = str(content_hash or getattr(profile, "content_hash", "") or "")
    key = stage_key(sha, STAGE_NAME, STAGE_VERSION)

    def _build() -> dict[str, Any]:
        artifact = build_artifact(profile)
        artifacts.write(ARTIFACT, artifact)
        if persist is not None:
            persist(artifact)
        return artifact

    return store.run_stage(STAGE_NAME, key, _build, version=STAGE_VERSION,
                           gate=quality_checks)


def write_timebase_row(db: Any, *, tenant_id: str, user_id: str, video_id: str,
                       artifact: dict[str, Any], timebase_id: str = "") -> str:
    """写 V25 `timebases` 行（唯一约束冲突即忽略，保持幂等）。"""
    tid = timebase_id or gen_id("tb_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO timebases (timebase_id, tenant_id, user_id, video_id,"
            " content_hash, timebase_version, n_frames, fps_num, fps_den, vfr_json,"
            " drift_ms, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT DO NOTHING",
            (tid, tenant_id, user_id, video_id, str(artifact.get("content_hash") or ""),
             str(artifact.get("timebase_version") or ""), int(artifact.get("n_frames") or 0),
             int(artifact.get("fps_num") or 0), int(artifact.get("fps_den") or 0),
             _json.dumps(artifact.get("vfr_json") or [], ensure_ascii=False),
             float(artifact.get("drift_ms") or 0.0),
             str(artifact.get("created_at") or "") or
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    return tid


__all__ = ["ARTIFACT", "STAGE_NAME", "STAGE_VERSION", "build_artifact",
           "quality_checks", "run_timebase", "write_timebase_row"]
