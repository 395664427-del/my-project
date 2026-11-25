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
