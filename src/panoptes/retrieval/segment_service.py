"""分段索引服务（012 T038/T039/T048/T081）。

把“免费信号分段 → 段内关键帧 → 可选向量索引 → 进度与版本”串成一个可重入的操作：

- 扫描按 `chunk_s` 分块，进度写在 `level=video, method=scan_progress` 的分段行里；
  中断后再调用会从上次进度继续（`resumed=true`），完成后进度行删除。
- 关键帧写进视频原有的 `library/<tenant>/<user>/<video>/frames/`，复用受权帧路由；
  文件名带 `seg_` 前缀，不会被库视频索引的 `f_*.jpg` 清理逻辑误删。
- 有编码器时写 `index_records.segment_id` 与向量；没有编码器时**不写空向量**，
  返回 `semantic=false` 并说明只建了时间索引。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from ..platform.db import Database, now_iso
from . import indexer, segment_repo, segments

#: 同一进程内串行构建同一视频，避免两个请求交叉写分段与关键帧。
_BUILD_LOCK = threading.Lock()
PROGRESS_METHOD = "scan_progress"


def _source_path(settings, video: dict) -> Path | None:
    path = indexer._video_source_path(settings, video)  # noqa: SLF001 - 同包内复用
    return path if path and path.is_file() else None


def _progress_row(db: Database, tenant_id: str, user_id: str, video_id: str,
                  version: str) -> dict | None:
    row = db.one(
        "SELECT * FROM temporal_segments WHERE tenant_id = ? AND user_id = ?"
        " AND video_id = ? AND level = 'video' AND method = ? AND version = ?",
        (tenant_id, user_id, video_id, PROGRESS_METHOD, version),
    )
    if not row:
        return None
    data = dict(row)
    try:
        data["attributes"] = json.loads(data.get("attributes_json") or "{}")
    except (TypeError, ValueError):
        data["attributes"] = {}
    return data


def _save_progress(db: Database, *, tenant_id: str, user_id: str, video_id: str,
                   version: str, progress_s: float, scores: list[float]) -> None:
    existing = _progress_row(db, tenant_id, user_id, video_id, version)
    payload = {"scan_progress_s": round(progress_s, 3), "scores": scores,
               "partial": True, "saved_at": now_iso()}
    if existing:
        with db.tx() as cur:
            cur.execute(
                "UPDATE temporal_segments SET t_end = ?, attributes_json = ?"
                " WHERE segment_id = ? AND tenant_id = ? AND user_id = ?",
                (max(progress_s, 0.001), json.dumps(payload, ensure_ascii=False),
                 existing["segment_id"], tenant_id, user_id),
            )
        return
    segment_repo.create_segments(
        db, tenant_id=tenant_id, user_id=user_id, video_id=video_id,
        segments=[{
            "segment_id": f"seg_scan_{video_id[:12]}_{version}",
            "level": "video", "t_start": 0.0, "t_end": max(progress_s, 0.001),
            "method": PROGRESS_METHOD, "version": version,
            "attributes": payload,
        }], duration_s=None, allow_gaps=True)


def _clear_progress(db: Database, tenant_id: str, user_id: str, video_id: str,
                    version: str) -> None:
    with db.tx() as cur:
        cur.execute(
            "DELETE FROM temporal_segments WHERE tenant_id = ? AND user_id = ?"
            " AND video_id = ? AND method = ? AND version = ?",
            (tenant_id, user_id, video_id, PROGRESS_METHOD, version),
        )


def keyframe_times(segment: dict, *, max_frames: int = 3) -> list[float]:
    """段内自适应关键帧：变化越大取越多，但每段最多 `max_frames` 个。"""
    start = float(segment["t_start"])
    end = float(segment["t_end"])
    if end - start <= 0.05:
        return [round(start, 3)]
    score = float(segment.get("change_score") or 0.0)
    count = max_frames if score >= 0.18 else (2 if score >= 0.06 else 1)
    count = max(1, min(max_frames, count))
    span = end - start
    times = [start + span * (index + 1) / (count + 1) for index in range(count)]
    times.append(end - 0.05)
    return sorted({round(min(end - 0.01, max(start, t)), 3) for t in times})


def extract_keyframes(source: Path, times: list[float], out_dir: Path, *,
                      prefix: str, width: int = 480) -> list[tuple[float, Path]]:
    """一次解码顺序取帧；取不到的时点跳过（如实返回少了哪些）。"""
    import cv2

    out_dir.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise ValueError("video_unreadable")
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0) or 25.0
    kept: list[tuple[float, Path]] = []
    try:
        for t in times:
            capture.set(cv2.CAP_PROP_POS_FRAMES, max(0.0, float(t) * fps))
            ok, frame = capture.read()
            if not ok or frame is None:
                continue
            if width and frame.shape[1] > width:
                scale = width / float(frame.shape[1])
                frame = cv2.resize(
                    frame, (width, max(1, int(round(frame.shape[0] * scale)))))
            path = out_dir / f"{prefix}_{t:09.2f}s.jpg"
            cv2.imwrite(str(path), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
            kept.append((float(t), path))
    finally:
        capture.release()
    return kept


def _clear_segment_records(db: Database, tenant_id: str, user_id: str,
                           video_id: str) -> None:
    """清掉本视频旧的“段关键帧”检索记录；不动库视频的常规 `frame:` 记录。"""
    rows = db.query(
        "SELECT id FROM index_records WHERE tenant_id = ? AND user_id = ?"
        " AND video_id = ? AND attributes_json LIKE '%segment_index%'",
        (tenant_id, user_id, video_id),
    )
    ids = [int(dict(row)["id"]) for row in rows]
    if not ids:
        return
    placeholders = ",".join("?" for _ in ids)
    with db.tx() as cur:
        cur.execute(
            f"DELETE FROM index_vectors WHERE record_id IN ({placeholders})", tuple(ids))
        cur.execute(
            f"DELETE FROM index_records WHERE id IN ({placeholders})", tuple(ids))


def _embedder(settings):
    try:
        from .embeddings import get_embedder, supports_images

        embedder = get_embedder(settings)
        return embedder if supports_images(embedder) else None
    except Exception:  # noqa: BLE001 - 编码器不可用只影响语义检索，不影响时间索引
        return None


def _embed_keyframes(db: Database, *, embedder, video: dict,
                     frames: list[tuple[float, str, Path, str]]) -> int:
    """写 `index_records`（带 segment_id）与向量；返回写入条数。"""
    from . import repo as retrieval_repo

    if not frames:
        return 0
    tenant_id = str(video["tenant_id"])
    user_id = str(video["user_id"])
    video_id = str(video["id"])
    profile_row = retrieval_repo.ensure_profile(db, embedder.profile())
    generation = retrieval_repo.ensure_generation(
        db, tenant_id=tenant_id, user_id=user_id,
        profile_id=str(profile_row["id"]))
    written = 0
    for index, (t, segment_id, path, thumb_key) in enumerate(frames, 1):
        try:
            vectors = list(embedder.embed_images([str(path)]))
        except Exception:  # noqa: BLE001 - 单帧失败不拖垮整段索引
            continue
        if not vectors:
            continue
        record = {
            "video_id": video_id,
            "task_id": "",
            "event_id": "",
            "report_id": "",
            "source_id": f"segment:{segment_id}:{index:06d}",
            "content_type": "frame",
            "source_type": "ingest",
            "doc_group_id": f"video:{video_id}",
            "scenario_pack": "",
            "language": "",
            "title_zh": str(video.get("name") or video_id)[:2000],
            "title_en": str(video.get("name") or video_id)[:2000],
            "snippet_zh": "",
            "snippet_en": "",
            "text_norm": "",
            "t_start": float(t),
            "t_end": float(t) + 1.0,
            "thumb_key": thumb_key[:512],
            "camera_id": str(video.get("camera_id") or ""),
            "site_id": str(video.get("site_id") or ""),
            "geo_json": "{}",
            "confidence": None,
            "status": "active",
            "attributes_json": (
                '{"content_type":["frame"],"library":["1"],"segment_index":["1"]}'),
            "evidence_json": (
                '{"video_id":"%s","frame":"%s","t":%s,"segment_id":"%s"}'
                % (video_id, Path(thumb_key).name, float(t), segment_id)),
            "generation_id": str(generation["id"]),
            "tenant_id": tenant_id,
            "user_id": user_id,
            "segment_id": segment_id,
        }
        record_id = retrieval_repo.upsert_record(db, record)
        retrieval_repo.upsert_vector(
            db, record_id=record_id, profile_id=str(profile_row["id"]),
            vector=vectors[0])
        written += 1
    return written


def build_index(db: Database, settings, *, tenant_id: str, user_id: str,
                video: dict, rebuild: bool = False, dry_run: bool = False,
                chunk_s: float = segments.DEFAULT_CHUNK_S) -> dict:
    """构建某视频的分层时间索引；返回可序列化结果（不包含密钥）。"""
    version = segments.VERSION
    video_id = str(video.get("id") or "")
    duration = float(video.get("duration_s") or 0.0)
    if duration <= 0:
        return {"video_id": video_id, "status": "failed",
                "error": "invalid_duration", "segments": 0, "version": version}
    source = _source_path(settings, video)
    if source is None:
        return {"video_id": video_id, "status": "failed",
                "error": "media_missing", "segments": 0, "version": version}
    with _BUILD_LOCK:
        if not rebuild:
            status = segment_repo.index_status(db, tenant_id, user_id, video_id)
            if status.get("status") == "ready" and status.get("version") == version:
                return {"video_id": video_id, "status": "skipped",
                        "segments": int(status.get("segments") or 0),
                        "version": version, "reason": "up_to_date"}
        progress = None if rebuild else _progress_row(
            db, tenant_id, user_id, video_id, version)
        scores: list[float] = list((progress or {}).get("attributes", {}).get("scores") or [])
        start = float((progress or {}).get("attributes", {}).get("scan_progress_s") or 0.0)
        resumed = bool(progress)
        try:
            while start < duration:
                end = min(duration, start + max(15.0, float(chunk_s)))
                chunk = segments.frame_change_scores(
                    source, fps=float(getattr(settings, "agent_segment_scan_fps",
                                              segments.DEFAULT_SCAN_FPS)),
                    width=160, start_s=start, end_s=end)
                if not resumed:
                    scores.extend(chunk)
                else:
                    # 续扫的第一分以块首为起点，没有前帧；丢弃以免把“续扫”误当突变。
                    scores.extend(chunk[1:] if chunk else [])
                    resumed = False
                start = end
                if not dry_run:
                    _save_progress(
                        db, tenant_id=tenant_id, user_id=user_id, video_id=video_id,
                        version=version, progress_s=start, scores=scores)
            found = segments.segment_scores(
                scores, fps=float(getattr(settings, "agent_segment_scan_fps",
                                          segments.DEFAULT_SCAN_FPS)),
                duration_s=duration,
                threshold_high=float(getattr(settings, "agent_segment_threshold_high",
                                              segments.DEFAULT_THRESHOLD_HIGH)),
                threshold_low=float(getattr(settings, "agent_segment_threshold_low",
                                             segments.DEFAULT_THRESHOLD_LOW)),
                min_s=float(getattr(settings, "agent_segment_min_s",
                                    segments.DEFAULT_MIN_S)),
                max_s=float(getattr(settings, "agent_segment_max_s",
                                    segments.DEFAULT_MAX_S)),
            )
            if dry_run:
                return {"video_id": video_id, "status": "dry_run",
                        "segments": len(found), "version": version,
                        "preview": [segment.as_dict(index=i, video_id=video_id)
                                    for i, segment in enumerate(found[:50])],
                        "duration_s": duration, "scanned": len(scores)}
            if rebuild:
                segment_repo.delete_version(db, tenant_id, user_id, video_id, version)
                target_dir = (settings.var_dir / "library" / tenant_id / user_id
                              / video_id / "frames")
                if target_dir.is_dir():
                    for old in target_dir.glob("seg_*.jpg"):
                        old.unlink(missing_ok=True)
            _clear_progress(db, tenant_id, user_id, video_id, version)
            payload = []
            for index, segment in enumerate(found):
                item = segment.as_dict(index=index, video_id=video_id)
                item["keyframe_count"] = 0
                payload.append(item)
            segment_repo.create_segments(
                db, tenant_id=tenant_id, user_id=user_id, video_id=video_id,
                segments=payload, duration_s=duration, allow_gaps=True)

            # 关键帧：一次性顺序解码取全部段的中点/边界帧。
            frame_dir = (settings.var_dir / "library" / tenant_id / user_id
                         / video_id / "frames")
            wanted: list[tuple[float, str]] = []
            for item in payload:
                for t in keyframe_times(item):
                    wanted.append((t, item["segment_id"]))
            wanted.sort()
            extracted = extract_keyframes(
                source, [t for t, _ in wanted], frame_dir,
                prefix="seg_keyframe", width=480)
            # 按时间就近映射回段（同一时点只取一次）。
            by_time: dict[float, str] = {}
            for t, segment_id in wanted:
                by_time.setdefault(round(t, 3), segment_id)
            per_segment: dict[str, int] = {}
            embed_inputs: list[tuple[float, str, Path, str]] = []
            for t, path in extracted:
                segment_id = by_time.get(round(t, 3), "")
                if not segment_id:
                    continue
                per_segment[segment_id] = per_segment.get(segment_id, 0) + 1
                embed_inputs.append(
                    (t, segment_id, path, f"frames/{path.name}"))
            for item in payload:
                count = per_segment.get(item["segment_id"], 0)
                with db.tx() as cur:
                    cur.execute(
                        "UPDATE temporal_segments SET keyframe_count = ?"
                        " WHERE segment_id = ? AND tenant_id = ? AND user_id = ?",
                        (count, item["segment_id"], tenant_id, user_id),
                    )
                item["keyframe_count"] = count

            embedder = _embedder(settings)
            indexed = 0
            if embedder is not None and embed_inputs:
                try:
                    _clear_segment_records(db, tenant_id, user_id, video_id)
                    indexed = _embed_keyframes(
                        db, embedder=embedder, video=video, frames=embed_inputs)
                except Exception:  # noqa: BLE001 - 向量索引失败不改变时间索引
                    indexed = 0
            return {
                "video_id": video_id,
                "status": "ready",
                "segments": len(payload),
                "keyframes": len(extracted),
                "version": version,
                "duration_s": duration,
                "scanned_samples": len(scores),
                "semantic_indexed": indexed,
                "semantic": indexed > 0,
                "note": "" if indexed else "temporal_index_only_encoder_unavailable",
                "index": segment_repo.index_status(db, tenant_id, user_id, video_id),
            }
        except ValueError as exc:
            return {"video_id": video_id, "status": "failed",
                    "error": str(exc), "segments": 0, "version": version}
        except Exception as exc:  # noqa: BLE001 - 失败必须带原因返回
            return {"video_id": video_id, "status": "failed",
                    "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                    "segments": 0, "version": version}
        finally:
            # 失败时保留进度行以便续建；成功路径已清除。
            pass
