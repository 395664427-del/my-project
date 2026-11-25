"""T2 抽帧：切片 → 抽帧 → 帧内时间戳叠加 → SSIM 去冗 → 载荷封顶。

载荷纪律（宪法「性能与成本基线」）：
- **标准档** ≤45 帧、宽度 ≤640px、JPEG q72 —— 用于粗筛/审问/定性三元组；
- **叙事档** ≤90 帧 —— 仅用于 P3 连续校验（FR-022，"叙事用全长"）。
超限时一律**减帧**，不放大载荷（FR-013）。
"""

from __future__ import annotations

import base64
import io
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..config import JPEG_QUALITY, MAX_FRAMES_PER_CALL

#: P5 写入的证据帧名形如 `f_0021_29s.jpg`（21.29 秒）；兼容未转换的 `f_0003.20s.jpg`。
_FRAME_TIME_RE = re.compile(r"^f_(\d+)[._](\d+)s")


def frame_time_from_name(path: str | Path) -> float | None:
    """从证据帧文件名解析真实时刻；解析不出返回 None（不假装 0.0 是事实）。"""
    match = _FRAME_TIME_RE.match(Path(path).name)
    if not match:
        return None
    whole, frac = match.groups()
    try:
        return float(f"{int(whole)}.{frac}")
    except ValueError:
        return None


class PayloadLimitError(ValueError):
    """载荷请求超出硬上限——调用方必须减帧而不是放大载荷。"""


@dataclass
class ExtractedFrames:
    """一次抽帧的结果。"""

    timestamps: list[float]
    """每帧相对**片段起点**的秒数（用于帧内时间戳叠加）。"""

    b64_jpegs: list[str]
    kept_indices: list[int]
    """去冗后保留的原始帧序号（升序）。"""

    total_frames: int
    dedup_threshold: float | None
    width: int
    height: int
    dedup_applied: bool = False

    @property
    def count(self) -> int:
        return len(self.b64_jpegs)

    @property
    def reduction_ratio(self) -> float:
        """去冗压缩比：1 - 保留/总数。"""
        if self.total_frames <= 0:
            return 0.0
        return 1.0 - self.count / self.total_frames


# ---------------------------------------------------------------------------
# 字体查找（跨平台；不用 macOS 专有路径）
# ---------------------------------------------------------------------------
_FONT_CANDIDATES = (
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/Library/Fonts/Arial.ttf",
    "C:/Windows/Fonts/arial.ttf",
)


def _load_font(size: int):
    from PIL import ImageFont

    for path in _FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def stamp_timestamp(img, seconds: float, fps: float):
    """在帧左上角叠加片段内秒级时间戳（黑底黄字）——FR-014。

    模型与人工都要能把描述对应回时刻，因此时间戳必须烧进像素而不是放在 prompt 里。
    """
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    font = _load_font(max(14, img.width // 28))
    label = (
        f"t={seconds:.2f}s" if (seconds >= 0 and fps >= 4.0)
        else (f"t={seconds:.1f}s" if seconds >= 0 else "t=?")
    )
    # 黑底块宽度按文字实测尺寸，避免固定宽度截断长标签
    try:
        bbox = draw.textbbox((0, 0), label, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    except Exception:
        tw, th = 8 * len(label), 14
    pad = 4
    draw.rectangle([4, 4, 4 + tw + 2 * pad, 4 + th + 2 * pad], fill=(0, 0, 0))
    draw.text((4 + pad, 4 + pad), label, fill=(255, 255, 0), font=font)
    return img


def stamp_reverse_watermark(
    img,
    seconds: float,
    fps: float,
    *,
    rev_index: int,
    rev_total: int,
):
    """059 T011：在倒放关键帧左上角烧录高对比 `t=XX.XXs [REV k/N]` 水印，防 VLM 误判时间方向。"""
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    font = _load_font(max(14, img.width // 28))
    time_txt = f"t={seconds:.2f}s" if (seconds >= 0 and (fps >= 4.0 or True)) else "t=?"
    label = f"{time_txt} [REV {max(1, int(rev_index))}/{max(1, int(rev_total))}]"
    try:
        bbox = draw.textbbox((0, 0), label, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    except Exception:
        tw, th = 8 * len(label), 14
    pad = 4
    draw.rectangle([4, 4, 4 + tw + 2 * pad, 4 + th + 2 * pad], fill=(12, 16, 28))
    draw.text((4 + pad, 4 + pad), label, fill=(255, 196, 64), font=font)
    return img


@dataclass
class StepDecodedFrames:
    """059 T010：TimeBase 对齐、物理顺序 grab/retrieve 步进解码结果。"""

    frames_bgr: list[np.ndarray]
    timestamps: list[float]
    frame_indices: list[int]
    source_frames: list[dict]
    timebase_source: str
    boundary_eligible: bool
    effective_step: int
    width: int
    height: int


def arc_length_subsample(
    frames_bgr: list[np.ndarray],
    timestamps: list[float],
    limit: int,
    max_gap_s: float,
) -> list[int]:
    """059 FR-003：按累积运动弧长 A(t)=sum(eps + v_i) 等弧长重采样，并保底最大静态间距 <= max_gap_s。"""
    import cv2

    n = len(frames_bgr)
    if n <= 0:
        return []
    if n <= limit or limit <= 0:
        return list(range(n))
    if limit == 1:
        return [0]

    motion = [0.0] * n
    prev_small = cv2.cvtColor(cv2.resize(frames_bgr[0], (160, 90)), cv2.COLOR_BGR2GRAY)
    for i in range(1, n):
        cur_small = cv2.cvtColor(cv2.resize(frames_bgr[i], (160, 90)), cv2.COLOR_BGR2GRAY)
        diff = float(np.mean(cv2.absdiff(cur_small, prev_small))) / 255.0
        motion[i] = diff
        prev_small = cur_small

    total_motion = sum(motion)
    # 保底地板 epsilon，保证纯静态片段也稳定推进弧长且配额不被空转噪声吞尽
    eps = max(0.015, (total_motion / max(1.0, float(n))) * 0.35 + 0.01)
    arc = [0.0] * n
    for i in range(1, n):
        dt = max(1e-4, float(timestamps[i]) - float(timestamps[i - 1])) if i < len(timestamps) else 0.1
        # 用时间+运动混合弧长，长静态窗口自然分配均布保底
        arc[i] = arc[i - 1] + eps * dt + motion[i]

    total_arc = arc[-1]
    selected: set[int] = {0, n - 1}
    if total_arc > 0 and limit > 2:
        step_arc = total_arc / float(limit - 1)
        cursor = 0
        for slot in range(1, limit - 1):
            target = slot * step_arc
            while cursor + 1 < n and arc[cursor] < target:
                cursor += 1
            selected.add(cursor)

    # 再检查静态最大盲区约束：确保相邻选中间隔不超过 max_gap_s（仅对超过安全间隙的区间插入保底点）
    safe_gap = max(0.2, float(max_gap_s or 2.0))
    if timestamps and len(timestamps) == n:
        ordered = sorted(selected)
        guard_points: list[int] = []
        for left, right in zip(ordered, ordered[1:], strict=False):
            if float(timestamps[right]) - float(timestamps[left]) > safe_gap:
                cur_t = float(timestamps[left])
                for i in range(left + 1, right):
                    if float(timestamps[i]) - cur_t >= safe_gap * 0.85:
                        guard_points.append(i)
                        cur_t = float(timestamps[i])
        selected.update(guard_points)

    out = sorted(selected)
    if len(out) > limit:
        # 优先保留首尾 + 静态保底栅格点，余下按运动峰值留足 limit
        must = {0, n - 1}
        if timestamps and len(timestamps) == n:
            last_t = float(timestamps[0])
            for idx in out[1:-1]:
                if float(timestamps[idx]) - last_t >= safe_gap:
                    must.add(idx)
                    last_t = float(timestamps[idx])
        if len(must) >= limit:
            chosen = sorted(must)
            idxs = [int(round(k * (len(chosen) - 1) / max(1, limit - 1))) for k in range(limit)]
            return sorted({chosen[j] for j in idxs} | {0, n - 1})
        optional = sorted((idx for idx in out if idx not in must), key=lambda idx: motion[idx], reverse=True)
        for idx in optional[: max(0, limit - len(must))]:
            must.add(idx)
        return sorted(must)
    return out


def decode_step_frames(
    video: str | Path,
    start: float,
    end: float,
    *,
    frame_step: int = 1,
    width: int = 640,
    max_frames: int = MAX_FRAMES_PER_CALL,
    timebase=None,
    pts_us: list[int] | tuple[int, ...] | None = None,
    source_id: str = "",
    timebase_id: str = "tb_video",
) -> StepDecodedFrames:
    """059 T010：按实测 `TimeBase`/`pts_us` 定位起点并顺序 `grab()/retrieve()` 抽帧。

    - `frame_step=1` 为真物理逐帧（每 1 个物理帧保留 1 帧，绝不跳 PTS）；
    - 超出 `max_frames`（硬顶 <=45）时自动整除放大步进并报告 `effective_step`；
    - 缺实测时基（PTS/calibrated）时诚实设置 `boundary_eligible=False` 与
      `clock_source="synthesized_unverified"`。
    """
    import cv2

    from ..timebase import TimeBase
    from ..units import US_PER_S, seconds_to_micros

    path = Path(str(video))
    req_step = max(1, int(frame_step or 1))
    cap_limit = min(MAX_FRAMES_PER_CALL, max(1, int(max_frames or MAX_FRAMES_PER_CALL)))
    tb = timebase
    tb_source = "caller_timebase" if tb is not None else "synthesized_fallback"

    if tb is None and pts_us:
        from .probe import classify_timebase_source

        tb = TimeBase.from_pts_us(list(pts_us))
        tb_source = classify_timebase_source(tb.fps, pts_us)

    if tb is None:
        try:
            from .probe import build_timebase

            tb, tb_source, _pts = build_timebase(path, count_frames=False, pts_timeout=10.0)
        except Exception:  # noqa: BLE001 - 缺 ffprobe 或流损坏时退回 OpenCV 元数据，诚实标 unverified
            tb = None
            tb_source = "synthesized_fallback"

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return StepDecodedFrames([], [], [], [], "video_unreadable", False, req_step, 0, 0)
    try:
        src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        raw_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        raw_total = max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 1))
        if raw_fps <= 0.1:
            raw_fps = 25.0
        if tb is None:
            tb = TimeBase.constant_fps(raw_fps, raw_total)
            tb_source = "synthesized_fallback"

        t0 = max(0.0, float(start or 0.0))
        t1 = max(t0 + 0.01, float(end or t0 + 0.4))
        start_idx = max(0, int(tb.micros_to_frame(seconds_to_micros(t0))))
        end_idx = min(tb.n_frames - 1, max(start_idx, int(tb.micros_to_frame(seconds_to_micros(t1)))))

        # 先看总候选物理步数是否超 cap_limit；按整数物理步进保证真零插值
        span_frames = max(1, (end_idx - start_idx) // req_step + 1)
        eff_step = req_step
        if span_frames > cap_limit:
            eff_step = max(req_step, int(np.ceil((end_idx - start_idx + 1) / float(cap_limit))))

        # 回退到 start_idx 前略早关键位置再顺序 grab()，防 B 帧回seek偏差
        seek_idx = max(0, start_idx - 2)
        if seek_idx > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, float(seek_idx))
        cur_idx = seek_idx

        target_w = min(src_w, max(160, int(width or src_w or 640))) & ~1 if src_w > 0 else max(160, int(width or 640)) & ~1
        out_h = 0
        if src_w > 0 and src_h > 0:
            out_h = max(2, int(round(src_h * (target_w / float(src_w)))) & ~1)

        frames_bgr: list[np.ndarray] = []
        timestamps: list[float] = []
        indices: list[int] = []
        source_frames: list[dict] = []
        measured = tb_source in ("measured_packet_pts", "verified_cfr", "caller_timebase")
        clock_src = (
            "packet_pts"
            if tb_source in ("measured_packet_pts", "caller_timebase")
            else ("verified_cfr" if tb_source == "verified_cfr" else "synthesized_unverified")
        )
        tb_ver = getattr(tb, "version", "unverified")
        start_pts_tick = int(tb.frame_to_micros(0))

        while cur_idx <= end_idx and len(frames_bgr) < cap_limit:
            grabbed = cap.grab()
            if not grabbed:
                break
            if cur_idx >= start_idx and ((cur_idx - start_idx) % eff_step == 0):
                ok, frame = cap.retrieve()
                if not ok or frame is None:
                    cur_idx += 1
                    continue
                if target_w > 0 and out_h > 0 and (frame.shape[1] != target_w or frame.shape[0] != out_h):
                    frame = cv2.resize(frame, (target_w, out_h), interpolation=cv2.INTER_AREA)
                elif out_h == 0:
                    out_h = frame.shape[0]
                    target_w = frame.shape[1]
                pts_tick = int(tb.frame_to_micros(cur_idx)) if cur_idx < tb.n_frames else int(round(cur_idx * US_PER_S / max(1.0, tb.fps)))
                t_sec = round(pts_tick / float(US_PER_S), 4)
                norm_t = round(max(0.0, (pts_tick - start_pts_tick) / float(US_PER_S)), 4)
                frames_bgr.append(frame)
                timestamps.append(t_sec)
                indices.append(cur_idx)
                locator: dict = {
                    "source_id": str(source_id or path.name or "video"),
                    "stream_index": 0,
                    "timebase_id": str(timebase_id or "tb_video"),
                    "timebase_version": str(tb_ver),
                    "presentation_index": int(cur_idx),
                    "decode_index": int(cur_idx),
                    "pts_ticks": pts_tick if measured else None,
                    "codec_time_base": {"numerator": 1, "denominator": US_PER_S},
                    "source_start_pts_ticks": start_pts_tick if measured else None,
                    "pts_time_s": (pts_tick / float(US_PER_S)) if measured else None,
                    "normalized_t_s": norm_t,
                    "decode_status": "decoded",
                    "clock_source": clock_src,
                    "calibration_ref": f"tb:{tb_ver}" if measured else None,
                    "estimated": not measured,
                    "estimation_reason": (
                        None
                        if measured
                        else {
                            "code": "synthesized_fallback",
                            "text": {
                                "zh": "缺少实测包 PTS 时基，timestamps 按容器标称帧率推算（不作为边界精确证据）。",
                                "en": "Measured packet PTS timebase unavailable; timestamps inferred from nominal container FPS.",
                            },
                        }
                    ),
                    "boundary_eligible": bool(measured),
                }
                source_frames.append(locator)
            cur_idx += 1

        return StepDecodedFrames(
            frames_bgr=frames_bgr,
            timestamps=timestamps,
            frame_indices=indices,
            source_frames=source_frames,
            timebase_source=tb_source,
            boundary_eligible=bool(measured),
            effective_step=eff_step,
            width=target_w,
            height=out_h,
        )
    finally:
        cap.release()


# ---------------------------------------------------------------------------
# 抽帧
# ---------------------------------------------------------------------------
def decode_frames(
    video: str | Path,
    start: float,
    duration: float,
    *,
    fps: float,
    width: int,
    gray: bool = False,
    timeout: float = 120.0,
) -> list[np.ndarray]:
    """解码指定片段并按 fps 抽帧，返回 BGR（或灰度）帧数组列表。

    056 T012：子进程必须有超时守卫；超时/依赖缺失/解码失败分别诚实归因，
    不得挂死请求或逃逸成裸 500。依赖缺失抛 `VideoProbeError(dependency_missing=True)`
    （仍是 RuntimeError 子类），上层可据此回 503 而非 422。
    """
    import cv2

    from .probe import VideoProbeError

    vf = f"fps={fps},scale={int(width)}:-2"
    with tempfile.TemporaryDirectory() as td:
        out_pat = str(Path(td) / "f_%05d.jpg")
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.0, duration):.3f}",
            "-i", str(video), "-vf", vf, "-q:v", "2", out_pat,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise VideoProbeError(
                f"ffmpeg 抽帧超时（{timeout:.0f}s）：start={start:.1f}s "
                f"duration={duration:.1f}s video={video}——解码未在限时内完成，"
                f"不是'无画面'，请缩短片段或提高超时"
            ) from exc
        except (FileNotFoundError, PermissionError) as exc:
            raise VideoProbeError(
                f"ffmpeg 缺失或不可执行，无法抽帧：video={video}（媒体依赖未安装）",
                dependency_missing=True,
            ) from exc
        if proc.returncode != 0:
            raise VideoProbeError(f"ffmpeg 抽帧失败：{proc.stderr.strip()[:400]}")
        files = sorted(Path(td).glob("f_*.jpg"))
        frames: list[np.ndarray] = []
        for f in files:
            img = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE if gray else cv2.IMREAD_COLOR)
            if img is not None:
                frames.append(img)
        return frames


def _subsample_indices(n: int, limit: int) -> list[int]:
    """均匀减帧：把 n 帧压到 ≤limit 帧，且必然包含首末帧。"""
    if n <= limit:
        return list(range(n))
    if limit <= 1:
        return [0]
    idxs = np.linspace(0, n - 1, num=limit, dtype=int)
    out = sorted({int(i) for i in idxs})
    out[0], out[-1] = 0, n - 1
    return out


def _extract_uncached(
    video: str | Path,
    start: float,
    duration: float,
    *,
    fps: float,
    width: int = 640,
    dedup: bool = True,
    ssim_target_range: tuple[int, int] = (8, 15),
    ssim_threshold_start: float = 0.92,
    max_frames: int = MAX_FRAMES_PER_CALL,
    quality: int = JPEG_QUALITY,
    triple_only: bool = False,
    stamp_offset_s: float = 0.0,
) -> ExtractedFrames:
    """抽帧全流程：解码 → 时间戳叠加 → (SSIM 去冗) → 载荷封顶 → base64 JPEG。

    Args:
        dedup: 是否启用 SSIM 关键帧去冗（默认开启，FR-012）。
        triple_only: 定性调用的三元组模式（前/中/后三帧）——FR-015。
        max_frames: 硬上限；超限时减帧（FR-013）。
    """
    from PIL import Image

    if max_frames <= 0:
        raise PayloadLimitError("max_frames 必须为正")

    frames = decode_frames(video, start, duration, fps=fps, width=width)
    total = len(frames)
    if total == 0:
        return ExtractedFrames([], [], [], 0, None, width, 0)

    dedup_threshold: float | None = None
    dedup_applied = False

    if triple_only and total > 3:
        keep = sorted({0, total // 2, total - 1})
    elif dedup:
        gray = np.stack([f if f.ndim == 2 else f.mean(axis=2) for f in frames])
        from ..signals.ssim_dedup import dedup_indices

        keep, dedup_threshold = dedup_indices(
            gray, target_range=ssim_target_range, threshold_start=ssim_threshold_start
        )
        dedup_applied = True
    else:
        keep = list(range(total))

    if len(keep) > max_frames:
        keep = _subsample_indices(total, max_frames)
        keep = [i for i in keep]
        # 减帧后重新映射：保留的仍是原始下标，语义不变
        dedup_applied = True

    timestamps: list[float] = []
    payloads: list[str] = []
    for idx in keep:
        frame = frames[idx]
        if frame.ndim == 2:
            frame = np.stack([frame] * 3, axis=2)
        img = Image.fromarray(frame[:, :, ::-1])  # BGR → RGB
        t_rel = idx / fps if fps > 0 else 0.0
        stamp_timestamp(img, max(0.0, float(stamp_offset_s or 0.0)) + t_rel, fps)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=quality)
        payloads.append(base64.b64encode(buf.getvalue()).decode())
        timestamps.append(round(t_rel, 3))

    h = frames[0].shape[0]
    return ExtractedFrames(
        timestamps=timestamps,
        b64_jpegs=payloads,
        kept_indices=keep,
        total_frames=total,
        dedup_threshold=dedup_threshold,
        width=width,
        height=h,
        dedup_applied=dedup_applied,
    )


def extract(
    video: str | Path,
    start: float,
    duration: float,
    *,
    fps: float,
    width: int = 640,
    dedup: bool = True,
    ssim_target_range: tuple[int, int] = (8, 15),
    ssim_threshold_start: float = 0.92,
    max_frames: int = MAX_FRAMES_PER_CALL,
    quality: int = JPEG_QUALITY,
    triple_only: bool = False,
    stamp_offset_s: float = 0.0,
) -> ExtractedFrames:
    """带缓存的抽帧入口（P1-A）。参数与 `_extract_uncached` 完全一致。"""
    from dataclasses import asdict

    from . import frame_cache

    if not frame_cache.enabled():
        return _extract_uncached(
            video, start, duration, fps=fps, width=width, dedup=dedup,
            ssim_target_range=ssim_target_range,
            ssim_threshold_start=ssim_threshold_start, max_frames=max_frames,
            quality=quality, triple_only=triple_only,
            stamp_offset_s=stamp_offset_s)
    cache_params: dict[str, object] = {
        "start": float(start), "duration": float(duration), "fps": float(fps),
        "width": int(width), "dedup": bool(dedup),
        "ssim_target_range": list(ssim_target_range),
        "ssim_threshold_start": float(ssim_threshold_start),
        "max_frames": int(max_frames), "quality": int(quality),
        "triple_only": bool(triple_only),
    }
    if float(stamp_offset_s or 0.0) != 0.0:
        cache_params["stamp_offset_s"] = round(float(stamp_offset_s), 3)
    key = frame_cache.make_key(video, kind="frames.extract", params=cache_params)
    hit = frame_cache.load(key)
    if hit is not None:
        try:
            return ExtractedFrames(**hit)
        except TypeError:
            pass  # 旧格式：忽略缓存，重新抽
    result = _extract_uncached(
        video, start, duration, fps=fps, width=width, dedup=dedup,
        ssim_target_range=ssim_target_range,
        ssim_threshold_start=ssim_threshold_start, max_frames=max_frames,
        quality=quality, triple_only=triple_only,
        stamp_offset_s=stamp_offset_s)
    if result.count > 0:
        frame_cache.store(key, asdict(result))
    return result


def payload_bytes(frames: ExtractedFrames) -> int:
    """估算载荷字节数（base64 解码后的近似值）——用于观察是否接近网关写超时阈值。"""
    return int(sum(len(b) for b in frames.b64_jpegs) * 3 / 4)
