"""时基 stage（033 T026）：把容器参数固化成唯一时基 + V25 行。

纪律：
- 一律用**视频流时长**；容器时长只作漂移对照（`film.probe` 已按此口径）。
- 没有实测 PTS 时只能声明"恒定帧率"（synthesized_fallback），**不得**自称 VFR。
- 漂移 ≥1 帧即质量门失败（stage 记 failed，不写 ready）。

056 T018（承接 047 T009）：
- 实测包 PTS 可得时经 `TimeBase.from_pts_us` 建唯一时基；VFR/等效帧率与流声明
  偏差 >2% → `timebase_source=measured_packet_pts`，**禁"帧号/声明 fps"线性估算**
  （宪法媒体条款）；PTS 证实恒定帧率 → verified_cfr。
- V25 加法列（V36 迁移已加）：timebase_source / stream_duration_s /
  container_duration_s；PTS 表复用既有 `vfr_json`。
- `timebase_version` 口径不变（hash(n_frames|fps_num/fps_den|pts_us)）→
  帧缓存七项指纹自然失效旧缓存，无需额外失效机制。
- 生产接线：`run_timebase` 缺 PTS 时自动经 `probe.measure_packet_pts` 实测
  （measure_pts=False 可离线回放），不再恒 synthesized_fallback。
"""

from __future__ import annotations

import json as _json
from datetime import datetime, timezone
from typing import Any, Callable

from ..media.probe import classify_timebase_source, is_vfr_pts
from ..platform.security import gen_id
from ..timebase import TimeBase
from . import quality as quality_mod
from .artifacts import ArtifactStore
from .stages import stage_key
from .store import CatalogStore

STAGE_NAME = "timebase"
STAGE_VERSION = "1"
ARTIFACT = "timebase"


def build_artifact(profile: Any, *, pts_us: list[int] | None = None) -> dict[str, Any]:
    """从 `film.probe.FilmProfile` 形状的对象构造时基产物。

    `pts_us`：实测包 PTS 表（整数微秒，呈现顺序）。提供时以 PTS 为唯一权威；
    缺省时按恒定帧率建模并如实标 synthesized_fallback。
    """
    header_fps = float(getattr(profile, "fps", 0.0) or 0.0)
    n_frames = int(getattr(profile, "nb_frames", 0) or 0)
    pts = list(pts_us) if pts_us else list(getattr(profile, "pts_us", None) or [])
    if pts:
        timebase = TimeBase.from_pts_us(pts)
        source = classify_timebase_source(header_fps, pts)
        vfr = is_vfr_pts(pts)
        note_zh = f"实测包 PTS 表建立唯一时基（来源={source}）；时间换算以 PTS 为准"
        note_en = (f"Unique timebase from measured packet PTS (source={source}); "
                   "all time mapping uses the PTS table")
    else:
        if header_fps <= 0 or n_frames <= 0:
            raise ValueError("fps/n_frames 必须为正")
        timebase = TimeBase.constant_fps(header_fps, n_frames)
        source = "synthesized_fallback"
        vfr = False
        note_zh = "未读实测 PTS：按恒定帧率建模；VFR 需 PTS 摄取后再判定"
        note_en = ("No measured PTS: modeled as constant frame rate; "
                   "VFR cannot be claimed until PTS is ingested")
    container = float(getattr(profile, "container_duration_s", 0.0) or 0.0)
    duration = float(getattr(profile, "duration_s", 0.0) or 0.0)
    stream_raw = getattr(profile, "stream_duration_s", None)
    stream_duration = float(stream_raw) if stream_raw is not None else None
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
        "stream_duration_s": stream_duration,
        "timebase_source": source,
        "drift_ms": drift_ms,
        "vfr": vfr,
        "vfr_json": pts,
        "note_zh": note_zh,
        "note_en": note_en,
        "content_hash": str(getattr(profile, "content_hash", "") or ""),
        "width": int(getattr(profile, "width", 0) or 0),
        "height": int(getattr(profile, "height", 0) or 0),
    }


def quality_checks(artifact: dict[str, Any]) -> list[quality_mod.QualityCheck]:
    frame_s = 1.0 / float(artifact.get("fps") or 1.0)
    drift_s = abs(float(artifact.get("drift_ms") or 0.0)) / 1000.0
    n_frames = float(artifact.get("n_frames") or 0)
    fps = float(artifact.get("fps") or 0.0)
    if artifact.get("vfr_json"):
        # 实测 PTS 时基（056 FR-008/SC-001）：三口径一致性门 <0.1s。
        # VFR 下"1 帧"不是常量，沿用帧单位门会误杀真实 VFR 素材。
        drift_check = quality_mod.QualityCheck(
            name=quality_mod.TIMEBASE_DRIFT, ok=drift_s < 0.1,
            value=round(drift_s, 4), threshold=0.1, unit="s",
            note_zh=f"实测 PTS 时基与容器时长差 {drift_s:.3f}s（三口径门槛 <0.1s）",
            note_en=(f"measured-PTS timebase vs container duration differs by "
                     f"{drift_s:.3f}s (three-source threshold <0.1s)"),
        )
    else:
        drift_check = quality_mod.check_timebase_drift(drift_s, frame_s)
    return [
        drift_check,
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
    pts_us: list[int] | None = None,
    persist: Callable[[dict[str, Any]], None] | None = None,
    measure_pts: bool = True,
) -> Any:
    """执行/跳过时基 stage；返回 `StageRun`（失败/跳过都不写 ready）。

    `pts_us`：实测包 PTS（056 T018）；缺省时回退 profile 自带的 pts_us 属性。
    056 生产接线：两者都缺且 `measure_pts=True` 时，经 `probe.measure_packet_pts`
    实测包 PTS 表（VFR/偏差>2% → measured_packet_pts，禁线性估算）；读取失败
    如实降级 synthesized_fallback，**不得伪造 PTS**。离线回放可传 measure_pts=False。
    """
    if profile is None:
        from ..film import probe as film_probe

        profile = film_probe.probe_film(path)
    if pts_us is None and measure_pts and not getattr(profile, "pts_us", None):
        from ..media.probe import VideoProbeError, measure_packet_pts

        try:
            pts_us = measure_packet_pts(path) or None
        except (VideoProbeError, OSError):
            pts_us = None  # 诚实降级：build_artifact 会标 synthesized_fallback
    sha = str(content_hash or getattr(profile, "content_hash", "") or "")
    key = stage_key(sha, STAGE_NAME, STAGE_VERSION)

    def _build() -> dict[str, Any]:
        artifact = build_artifact(profile, pts_us=pts_us)
        artifacts.write(ARTIFACT, artifact)
        if persist is not None:
            persist(artifact)
        return artifact

    return store.run_stage(STAGE_NAME, key, _build, version=STAGE_VERSION,
                           gate=quality_checks)


def _timebase_columns(db: Any) -> set[str]:
    """timebases 现有列名（V36 加法列可能尚未迁移的旧库要诚实降级）。"""
    try:
        if db.dialect == "sqlite":
            rows = db.query("PRAGMA table_info(timebases)")
        else:
            rows = db.query(
                "SELECT column_name AS name FROM information_schema.columns"
                " WHERE table_name = 'timebases'")
        return {str(dict(row).get("name") or "") for row in rows}
    except Exception:
        return set()


def write_timebase_row(db: Any, *, tenant_id: str, user_id: str, video_id: str,
                       artifact: dict[str, Any], timebase_id: str = "") -> str:
    """写 V25 `timebases` 行（唯一约束冲突即忽略，保持幂等）。

    056 T018：加法列 timebase_source/stream_duration_s/container_duration_s
    存在即写（V36）；旧库缺列时回退原 INSERT，不伪造口径。
    """
    tid = timebase_id or gen_id("tb_")
    cols = [
        "timebase_id", "tenant_id", "user_id", "video_id", "content_hash",
        "timebase_version", "n_frames", "fps_num", "fps_den", "vfr_json",
        "drift_ms", "created_at",
    ]
    vals: list[Any] = [
        tid, tenant_id, user_id, video_id, str(artifact.get("content_hash") or ""),
        str(artifact.get("timebase_version") or ""), int(artifact.get("n_frames") or 0),
        int(artifact.get("fps_num") or 0), int(artifact.get("fps_den") or 0),
        _json.dumps(artifact.get("vfr_json") or [], ensure_ascii=False),
        float(artifact.get("drift_ms") or 0.0),
        str(artifact.get("created_at") or "") or
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    ]
    existing = _timebase_columns(db)
    if "timebase_source" in existing:
        cols.append("timebase_source")
        vals.append(str(artifact.get("timebase_source") or "synthesized_fallback"))
    if "stream_duration_s" in existing:
        cols.append("stream_duration_s")
        stream = artifact.get("stream_duration_s")
        vals.append(float(stream) if stream is not None else None)
    if "container_duration_s" in existing:
        cols.append("container_duration_s")
        container = artifact.get("container_duration_s")
        vals.append(float(container) if container is not None else None)
    placeholders = ",".join("?" for _ in cols)
    with db.tx() as cur:
        cur.execute(
            f"INSERT INTO timebases ({','.join(cols)}) VALUES ({placeholders})"
            " ON CONFLICT DO NOTHING",
            tuple(vals))
    return tid


__all__ = ["ARTIFACT", "STAGE_NAME", "STAGE_VERSION", "build_artifact",
           "quality_checks", "run_timebase", "write_timebase_row"]
