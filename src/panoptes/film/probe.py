"""电影侧探测与镜头切分（040 T008 / FR-001 / FR-002 / FR-005）。

为什么不直接复用 `media/probe.py`
---------------------------------
`probe()` 的 `duration_s` 靠 `-count_frames` **全片解码计数**，对 40 秒警情片是对的，
对 2 小时的片是几十倍成本。电影链路要的是"能算 `t → frame_no` 的时间基"，
所以这里用**视频流自己的 duration**，并把容器时长单列作对照——
2026-11-10 在 27 部公版片上实测到 3 部容器 ≠ 流（最长差 192.2s），
这正是 FR-001「不信容器 duration」的现实依据。

镜头切分
--------
用 ffmpeg 的 `scene` 分（`select='gt(scene,threshold)'`）+ `showinfo` 取命中时刻，
纯本地、零 token、同输入同输出（宪法 Principle II / FR-004）。

阈值来自场景包 `shot_split_k`（默认 3 → `0.3`），不是硬编码常量。
`scale` 到 160 宽是为了解码快，**折衷要写清楚**：缩放会漏掉极短转场与
细微曝光变化；对"镜头数够用来分场景"这个目标足够，对逐帧精确度不够。

**实测校准（2026-11-10，小城之春 1948，5565s / 25fps / 852×480）**：
固定阈值 0.3 在低对比度的老片修复版上**明显欠切**——全片只切出 75 个镜头
（中位 13.5s），最长一段 1408s（23 分钟），而同一段 5 分钟窗口把阈值降到
0.2 / 0.1 分别能切出 11 / 14 刀。结论：**固定阈值不可用于交付**，
T018 的"自适应阈值 = 全局中位数 × k"才是验收路径；本模块的 `detect_shots`
只作 bootstrap（先把链路跑通、拿到真实耗时），不替代 T018。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ..media.probe import video_hash

#: `showinfo` 打的 `pts_time:` 行。
_PTS_RE = re.compile(r"pts_time:([0-9.]+)")
#: 缩放宽度：只为提速，不参与任何测量结论。
SCALE_WIDTH = 160
#: 短于这个长度的"镜头"并入相邻镜头（转场/闪白的碎片）。
MIN_SHOT_S = 0.5


class FilmProbeError(RuntimeError):
    """探测/切分失败。必须显式失败，不得返回半成品让上层当成"没有镜头"。"""


@dataclass
class FilmProfile:
    path: str
    duration_s: float
    container_duration_s: float
    width: int
    height: int
    fps: float
    nb_frames: int
    content_hash: str
    notes: list[str] = field(default_factory=list)

    @property
    def duration_mismatch_s(self) -> float:
        return round(self.container_duration_s - self.duration_s, 3)

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "duration_s": self.duration_s,
            "container_duration_s": self.container_duration_s,
            "duration_mismatch_s": self.duration_mismatch_s,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "nb_frames": self.nb_frames,
            "content_hash": self.content_hash,
            "notes": list(self.notes),
        }


def _run(cmd: list[str], *, timeout: float = 600.0) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def _ratio(raw: str) -> float:
    num, _, den = str(raw or "0/1").partition("/")
    try:
        value = float(num) / float(den or 1)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0
    return round(value, 3)


def probe_film(path: str | Path, *, content_hash: bool = True) -> FilmProfile:
    """实测时长/分辨率/帧率。时长取**视频流**，容器时长只作对照。"""
    p = Path(path)
    if not p.exists():
        raise FilmProbeError(f"文件不存在：{p}")
    proc = _run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_streams", "-show_format", str(p),
    ], timeout=180.0)
    if proc.returncode != 0:
        raise FilmProbeError(f"ffprobe 失败：{proc.stderr.strip()[:200]}")
    meta = json.loads(proc.stdout or "{}")
    streams = meta.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise FilmProbeError(f"没有视频流：{p.name}")

    fmt_duration = float((meta.get("format") or {}).get("duration") or 0.0)
    stream_duration = float(video.get("duration") or 0.0)
    fps = _ratio(str(video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"))
    notes: list[str] = []
    duration = stream_duration
    if stream_duration <= 0:
        # 少数容器不写流时长；这时只能退回容器时长，但必须记账。
        duration = fmt_duration
        notes.append("视频流未写 duration，退回容器时长（时间基可能不准）")
    if stream_duration > 0 and abs(fmt_duration - stream_duration) > 1.0:
        notes.append(
            f"容器时长与视频流时长相差 {fmt_duration - stream_duration:+.1f}s，"
            f"时间基一律用视频流（t→frame_no 不用容器时间）"
        )
    if fps <= 0:
        raise FilmProbeError(f"帧率无法解析：{p.name}")
    if duration <= 0:
        raise FilmProbeError(f"时长无法解析：{p.name}")
    nb_frames = int(video.get("nb_frames") or 0) or int(round(duration * fps))

    digest = video_hash(p) if content_hash else ""
    return FilmProfile(
        path=str(p),
        duration_s=round(duration, 3),
        container_duration_s=round(fmt_duration, 3),
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        fps=fps,
        nb_frames=nb_frames,
        content_hash=digest,
        notes=notes,
    )


@dataclass
class Shot:
    index: int
    t_start: float
    t_end: float
    boundary_score: float = 0.0

    def as_row(self, *, video_id: str, segment_id: str = "") -> dict:
        return {
            "shot_id": f"sh_{video_id}_{self.index:05d}",
            "t_start": round(self.t_start, 3),
            "t_end": round(self.t_end, 3),
            "method": "ffmpeg-scene",
            "confidence": round(self.boundary_score, 4),
            "scene_id": "",
            "segment_id": segment_id,
        }


def _cut_times(path: Path, threshold: float, *, timeout_s: float) -> list[tuple[float, float]]:
    """返回 [(pts_time, scene_score)]。scene_score 由 selection 命中反推（命中即高于阈值）。"""
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-v", "info", "-i", str(path),
        "-filter:v", f"scale={SCALE_WIDTH}:-2,select='gt(scene,{threshold:.3f})',showinfo",
        "-f", "null", "-",
    ]
    proc = _run(cmd, timeout=timeout_s)
    if proc.returncode != 0:
        raise FilmProbeError(f"ffmpeg 镜头切分失败：{proc.stderr.strip()[-300:]}")
    cuts: list[tuple[float, float]] = []
    for line in (proc.stderr or "").splitlines():
        if "showinfo" not in line or "pts_time:" not in line:
            continue
        match = _PTS_RE.search(line)
        if not match:
            continue
        try:
            cuts.append((float(match.group(1)), threshold))
        except ValueError:
            continue
    return cuts


def detect_shots(
    path: str | Path,
    profile: FilmProfile,
    *,
    split_k: int = 3,
    timeout_s: float = 3600.0,
) -> list[Shot]:
    """按 `split_k/10` 的场景分切镜头；零 token、决定性。

    切点是"命中帧的 pts"，因此每个镜头是 `[上一刀, 这一刀)`。首刀之前的内容
    也算一个镜头（电影常见：片头字幕先入画），不丢弃。
    """
    p = Path(path)
    threshold = max(0.01, min(0.99, float(split_k) / 10.0))
    cuts = sorted(_cut_times(p, threshold, timeout_s=timeout_s))
    bounds = [0.0] + [t for t, _ in cuts if 0.0 < t < profile.duration_s]
    bounds.append(profile.duration_s)

    shots: list[Shot] = []
    index = 0
    for start, end in zip(bounds, bounds[1:], strict=False):
        if end - start < MIN_SHOT_S:
            # 碎片并回上一个镜头（不单独成镜，也不悄悄丢时间）
            if shots:
                shots[-1].t_end = end
                continue
            continue
        shots.append(Shot(index=index, t_start=start, t_end=end))
        index += 1
    if not shots:
        # 整片一个镜头也要给出来；返回空列表等于"没切出东西"，不能用来表示"无镜头"
        shots = [Shot(index=0, t_start=0.0, t_end=profile.duration_s)]
    # 收口：最后一段必须覆盖到片尾（碎片并入后可能留缝）
    if shots[-1].t_end < profile.duration_s:
        shots[-1].t_end = profile.duration_s
    for shot in shots:
        shot.boundary_score = threshold if shot.index else 0.0
    return shots


def shot_stats(shots: list[Shot]) -> dict[str, float]:
    """镜头统计。**只报事实**，不解释成长度美学或节奏结论。"""
    if not shots:
        return {"count": 0, "duration_s": 0.0, "mean_s": 0.0, "median_s": 0.0,
                "min_s": 0.0, "max_s": 0.0}
    lengths = sorted(s.t_end - s.t_start for s in shots)
    mid = len(lengths) // 2
    median = (lengths[mid] if len(lengths) % 2 else
              (lengths[mid - 1] + lengths[mid]) / 2)
    total = sum(lengths)
    return {
        "count": len(shots),
        "duration_s": round(total, 2),
        "mean_s": round(total / len(shots), 2),
        "median_s": round(median, 2),
        "min_s": round(lengths[0], 2),
        "max_s": round(lengths[-1], 2),
    }


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
