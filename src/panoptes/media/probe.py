"""P0/T1 素材体检：ffprobe 探测 + 解码实测帧数。

**时间基准纪律（宪法「技术栈与部署」）**：一切时间换算以 `n_frames / fps` 为准；
容器 duration 只作为对照记录，差异进 notes。

056 T010（承接 047 US1）：
- 真实容器/编码表面化（`container`/`codec`/`audio_codec`/`stream_duration_s`），
  数据来自既有 `-show_streams -show_format` 输出，**零额外子进程**；
- `_run` 捕获 `TimeoutExpired`/依赖缺失 → `VideoProbeError`（修裸 500）；
- `container_mime`：format_name → 真实 MIME（禁写死 video/mp4）；
- `measure_packet_pts` + `classify_timebase_source`：三源时基交叉校准，
  VFR/偏差>2% 必须 measured_packet_pts，禁线性估算（宪法媒体条款）；
- `build_timebase`：生产入口（probe→实测 PTS→校准），供 platform_tools/app 接线；
- `VideoProbeError.dependency_missing`：服务端依赖缺失(503) 与文件不可读(422) 分流。
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np

from ..models.profile import VideoProfile
from ..timebase import TimeBase


class VideoProbeError(RuntimeError):
    """输入不可解码或缺少视频流——必须明确失败，**不得**报"无事故"。

    056 生产接线：`dependency_missing=True` 表示**服务端媒体依赖缺失/不可执行**
    （ffprobe/ffmpeg 未安装），上层应回 503 `probe_dependency_missing`（双语文案
    见 i18n `cloud.upload.probe_dependency_missing`），而不是 422——文件本身没有错。
    其余情形（文件不可读/无视频流/超时）保持 422 语义。
    """

    def __init__(self, message: str, *, dependency_missing: bool = False) -> None:
        super().__init__(message)
        self.dependency_missing = dependency_missing


def _run(cmd: list[str], timeout: float = 120.0) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        # 056 C2：超时必须归因为结构化探测错误，不得逃逸成裸 500。
        raise VideoProbeError(
            f"ffprobe 超时（{timeout:.0f}s）：{' '.join(cmd[:3])}…（{cmd[-1]}）"
        ) from exc
    except (FileNotFoundError, PermissionError) as exc:
        # 依赖缺失/不可执行 → 503 语义（dependency_missing），与"文件不可读(422)"区分。
        raise VideoProbeError(
            f"ffprobe 缺失或不可执行：{cmd[0]}（媒体探测依赖未安装）",
            dependency_missing=True,
        ) from exc
    if proc.returncode != 0:
        raise VideoProbeError(
            f"ffprobe 失败（{proc.returncode}）：{proc.stderr.strip()[:400]}"
        )
    return proc.stdout


#: format_name token → 真实 MIME（056 data-model §2.3）。未知容器诚实回退
#: application/octet-stream，播放端按实测决定，不得写死 video/mp4。
_CONTAINER_MIME: dict[str, str] = {
    "mov": "video/mp4",
    "mp4": "video/mp4",
    "m4a": "video/mp4",
    "m4v": "video/mp4",
    "3gp": "video/mp4",
    "3g2": "video/mp4",
    "mj2": "video/mp4",
    "matroska": "video/x-matroska",
    "webm": "video/webm",
    "mpeg": "video/mpeg",
    "mpegvideo": "video/mpeg",
    "mpegts": "video/mp2t",
    "avi": "video/x-msvideo",
    "flv": "video/x-flv",
    "asf": "video/x-ms-asf",
    "wmv": "video/x-ms-asf",
    "ogg": "video/ogg",
    "ogv": "video/ogg",
    "rm": "application/vnd.rn-realmedia",
    "rmvb": "application/vnd.rn-realmedia",
}


def container_mime(format_name: str, *, filename: str | None = None) -> str:
    """真实容器（ffprobe format_name 原值）→ MIME。

    format_name 可能是逗号分隔的家族列表（如 "mov,mp4,m4a,3gp,3g2,mj2"、
    "matroska,webm"）。matroska 与 webm 共享同一 ffprobe 家族名，仅凭探测无法
    区分二者——此时用可选的 `filename` 后缀消歧（**.webm → video/webm**）；
    这不是"按扩展名识别容器"：容器家族已由 ffprobe 实测确认，扩展名只在
    同家族两个 MIME 之间做选择。未知 → application/octet-stream（诚实）。
    """
    tokens = [t.strip().lower() for t in (format_name or "").split(",") if t.strip()]
    if not tokens:
        return "application/octet-stream"
    if "webm" in tokens and "matroska" in tokens and filename:
        if filename.lower().endswith(".webm"):
            return "video/webm"
    for token in tokens:
        if token in _CONTAINER_MIME:
            return _CONTAINER_MIME[token]
    return "application/octet-stream"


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
    astreams = [s for s in streams if s.get("codec_type") == "audio"]
    audio_codec = str(astreams[0].get("codec_name") or "") if astreams else ""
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
        # 056 T010：真实容器/编码表面化——全部来自上面已有的 ffprobe 输出，
        # 零额外子进程。format_name 原值保留（如 "mov,mp4,m4a,3gp,3g2,mj2"）。
        container=str(meta.get("format", {}).get("format_name") or ""),
        codec=str(vs.get("codec_name") or ""),
        audio_codec=audio_codec,
        stream_duration_s=_parse_float(vs.get("duration")),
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


# ---------------------------------------------------------------------------
# 056 T010：三源时基交叉校准（实测包 PTS + 视频流时长 + 解码帧数）
# ---------------------------------------------------------------------------
def measure_packet_pts(path: str | Path, *, timeout: float = 180.0) -> list[int]:
    """实测视频包 PTS 表（整数微秒，呈现顺序）。

    这是**独立的一次 ffprobe 调用**（只在需要精确时基时调用，快探路径不走这里）。
    包按解封装顺序输出，B 帧场景下 PTS 可能乱序 → 排序去重后得到呈现顺序表。
    读取失败/无 PTS 返回空列表（调用方必须如实降级，不得伪造 PTS）。
    """
    out = _run(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "packet=pts_time",
            "-of", "csv=p=0", str(path),
        ],
        timeout=timeout,
    )
    pts: list[int] = []
    for line in out.splitlines():
        token = line.strip().rstrip(",").strip()
        if not token or token in ("N/A", "nan"):
            continue
        try:
            pts.append(int(round(float(token) * 1_000_000)))
        except ValueError:
            continue
    return sorted(set(pts))


def is_vfr_pts(pts_us: list[int] | tuple[int, ...]) -> bool:
    """PTS 间隔是否显著非均匀（VFR 判据之一：中位间隔偏差 >2% 或 >1ms）。"""
    pts = list(pts_us)
    if len(pts) < 3:
        return False
    deltas = [b - a for a, b in zip(pts, pts[1:], strict=False)]
    median = sorted(deltas)[len(deltas) // 2]
    if median <= 0:
        return True
    tol = max(1000, int(median * 0.02))
    return any(abs(d - median) > tol for d in deltas)


def classify_timebase_source(header_fps: float, pts_us: list[int] | tuple[int, ...]) -> str:
    """时基来源判定（047 口径 / 056 data-model §2.4）。

    - 无实测 PTS → synthesized_fallback（只能按恒定帧率建模，不得自称 VFR）；
    - VFR（PTS 间隔非均匀）或实测等效帧率与流声明偏差 >2% → measured_packet_pts
      （宪法媒体条款：禁"帧号/声明 fps"线性估算）；
    - 其余（PTS 证实恒定帧率）→ verified_cfr。
    """
    pts = list(pts_us)
    if len(pts) < 2:
        return "synthesized_fallback"
    span_us = pts[-1] - pts[0]
    if span_us <= 0:
        return "measured_packet_pts"
    eff_fps = (len(pts) - 1) * 1_000_000 / span_us
    deviation = abs(eff_fps - float(header_fps)) / eff_fps if eff_fps > 0 else 1.0
    if is_vfr_pts(pts) or deviation > 0.02:
        return "measured_packet_pts"
    return "verified_cfr"


def calibrate_timebase(
    profile: VideoProfile, pts_us: list[int] | None = None
) -> tuple[TimeBase, str]:
    """三源校准入口：有实测 PTS 用 `TimeBase.from_pts_us`（VFR 安全），
    否则按恒定帧率建模并如实标 synthesized_fallback。返回 (时基, 来源)。"""
    if pts_us:
        tb = TimeBase.from_pts_us(pts_us)
        return tb, classify_timebase_source(profile.fps, pts_us)
    return TimeBase.constant_fps(profile.fps, profile.n_frames), "synthesized_fallback"


def build_timebase(
    path: str | Path,
    *,
    profile: VideoProfile | None = None,
    count_frames: bool = True,
    pts_timeout: float = 180.0,
) -> tuple[TimeBase, str, list[int]]:
    """三源时基**生产入口**（056 接线：platform_tools `run_timebase` 工具 / app 上传）。

    流程：probe（可传已有档案跳过）→ `measure_packet_pts` 实测包 PTS →
    `calibrate_timebase`。返回 `(timebase, source, pts_us)`：

    - 有实测 PTS 时以 PTS 为唯一权威：VFR/等效帧率与流声明偏差 >2% →
      `measured_packet_pts`（宪法媒体条款：禁"帧号/声明 fps"线性估算）；
      PTS 证实恒定帧率 → `verified_cfr`；
    - PTS 表读取失败（超时/包不可读）→ 如实降级 `synthesized_fallback`（空表），
      **不得伪造 PTS**；
    - probe 本身失败（依赖缺失/文件不可读）→ 抛 `VideoProbeError`
      （`dependency_missing` 区分 503/422），不得吞掉。

    `pts_us` 可直接喂 `catalog.timebase_stage.build_artifact/run_timebase` 与
    `write_timebase_row`（V25 `vfr_json`）。
    """
    prof = profile if profile is not None else probe(path, count_frames=count_frames)
    try:
        pts = measure_packet_pts(path, timeout=pts_timeout)
    except (VideoProbeError, OSError):
        pts = []
    tb, source = calibrate_timebase(prof, pts or None)
    return tb, source, pts
