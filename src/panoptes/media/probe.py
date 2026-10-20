"""P0/T1 素材体检：ffprobe 探测 + 解码实测帧数。

**时间基准纪律（宪法「技术栈与部署」）**：一切时间换算以 `n_frames / fps` 为准；
容器 duration 只作为对照记录，差异进 notes。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np

from ..models.profile import VideoProfile


class VideoProbeError(RuntimeError):
    """输入不可解码或缺少视频流——必须明确失败，**不得**报"无事故"。"""


def _run(cmd: list[str], timeout: float = 120.0) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise VideoProbeError(
            f"ffprobe 失败（{proc.returncode}）：{proc.stderr.strip()[:400]}"
        )
    return proc.stdout


def video_hash(path: str | Path, chunk_mb: int = 4) -> str:
    """视频内容 hash（缓存键的第一段）。

    只读头部若干块：对"同一文件不重复计费"足够，且避免大文件全量读盘。
    若需严格全量校验，可传 chunk_mb 覆盖。
    """
    p = Path(path)
    size = p.stat().st_size
    h = hashlib.sha256()
    h.update(str(size).encode())
    limit = max(1, chunk_mb) * 1024 * 1024
    with p.open("rb") as f:
        h.update(f.read(min(limit, size)))
        if size > limit:
            f.seek(max(0, size - limit))
            h.update(f.read(limit))
    return h.hexdigest()[:16]


def probe(path: str | Path, *, count_frames: bool = True, sample_black: int = 0) -> VideoProfile:
    """探测视频技术档案。

    Args:
        count_frames: 是否用 `-count_frames` 精确解码计数（慢但准确；基准必须准确）。
        sample_black: 抽样检查黑帧的帧数（0 = 不检查）。
    """
    p = Path(path)
    if not p.exists():
        raise VideoProbeError(f"文件不存在：{p}")

    raw = _run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_streams", "-show_format", str(p),
        ],
        timeout=180.0,
    )
    meta = json.loads(raw)

    streams = meta.get("streams", [])
    vstreams = [s for s in streams if s.get("codec_type") == "video"]
    if not vstreams:
        raise VideoProbeError(f"没有视频流：{p}")
    vs = vstreams[0]

    width = int(vs.get("width") or 0)
    height = int(vs.get("height") or 0)
    if width <= 0 or height <= 0:
        raise VideoProbeError(f"无法解析分辨率：{p}")

    fps = _parse_fps(vs)
    container_duration = _parse_float(meta.get("format", {}).get("duration"))

    n_frames = 0
    if count_frames:
        out = _run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-count_frames", "-show_entries", "stream=nb_read_frames",
                "-of", "default=nokey=1:noprint_wrappers=1", str(p),
            ],
            timeout=900.0,
        )
        n_frames = int((out.strip().splitlines() or ["0"])[0] or 0)
    if n_frames <= 0:
        # 退路：流声明帧数 → 时长×fps 估算
        n_frames = int(vs.get("nb_frames") or 0)
    if n_frames <= 0 and container_duration:
        n_frames = int(round(container_duration * fps))
    if n_frames <= 0:
        raise VideoProbeError(f"无法确定帧数（无视频内容？）：{p}")

    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    black_ratio = _sample_black_ratio(p, sample_black) if sample_black > 0 else 0.0

    tags: dict[str, str] = {}
    for source in (meta.get("format", {}).get("tags"), vs.get("tags")):
        if isinstance(source, dict):
            for k, v in source.items():
                if v:
                    tags[str(k).lower()] = str(v)
    capture_time = _first_tag(tags, ("creation_time", "creationdate", "date"))
    location_text = _first_tag(
        tags,
        (
            "com.apple.quicktime.location.iso6709",
            "location",
            "location-eng",
            "gps",
        ),
    )

    notes: list[str] = []
    profile = VideoProfile(
        video_id=p.stem,
        path=str(p),
        n_frames=n_frames,
        fps=fps,
        width=width,
        height=height,
        has_audio=has_audio,
        black_frame_ratio=black_ratio,
        container_duration_s=container_duration,
        capture_time=capture_time[:120] if capture_time else None,
        location_text=location_text[:200] if location_text else None,
    )
    mismatch = profile.container_mismatch_s
    if mismatch is not None and abs(mismatch) > 0.05:
        notes.append(
            f"容器时长与实测帧数不一致：container={container_duration:.3f}s, "
            f"frames/fps={profile.duration_s:.3f}s, 差={mismatch:+.3f}s"
            f"（以帧数为准）"
        )
    if vs.get("avg_frame_rate") and vs.get("r_frame_rate") and vs.get("avg_frame_rate") != vs.get(
        "r_frame_rate"
    ):
        notes.append(
            f"帧率非恒定：avg={vs.get('avg_frame_rate')} r={vs.get('r_frame_rate')}"
        )
    if profile.is_below_720p:
        notes.append(
            f"源分辨率 {width}x{height} 低于 720p：聚焦阶段应提高放大倍数"
        )
    profile.notes = notes
    return profile


def _parse_fps(vs: dict) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        raw = vs.get(key)
        if not raw or raw in ("0/0", "N/A"):
            continue
        if "/" in raw:
            num, den = raw.split("/", 1)
            try:
                num_f, den_f = float(num), float(den)
            except ValueError:
                continue
            if den_f > 0 and num_f > 0:
                return num_f / den_f
        else:
            try:
                v = float(raw)
            except ValueError:
                continue
            if v > 0:
                return v
    return 25.0


def _first_tag(tags: dict[str, str], keys: tuple[str, ...]) -> str | None:
    """按优先级取第一个非空元数据标签；值为空/占位符时视为未提供。"""
    for key in keys:
        value = (tags.get(key) or "").strip()
        if value and value.lower() not in ("unknown", "n/a", "none", "null"):
            return value
    return None


def _parse_float(raw) -> float | None:
    try:
        return float(raw) if raw is not None else None
    except (TypeError, ValueError):
        return None


def _sample_black_ratio(path: Path, n: int) -> float:
    """抽样检查前 n 帧的黑帧比例（帧数上限内均匀取点）。"""
    try:
        import cv2
    except ImportError:  # pragma: no cover
        return 0.0
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return 0.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if total <= 0:
        cap.release()
        return 0.0
    idxs = np.linspace(0, max(0, total - 1), num=min(n, total), dtype=int)
    black = 0
    checked = 0
    for i in idxs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(i))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        checked += 1
        if float(gray.mean()) < 8.0 and float(gray.std()) < 6.0:
            black += 1
    cap.release()
    return (black / checked) if checked else 0.0
