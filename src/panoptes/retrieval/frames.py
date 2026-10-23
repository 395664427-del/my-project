"""视频抽帧（004 P2/P3）。

索引与查询共用同一个抽帧器，保证"入库的帧"和"查询视频的帧"来自同一套时间语义：
- 默认最多 300 帧、1 fps；长视频按 `max_frames / duration` 均匀降采样；
- 输出 320px 宽的 JPEG 缩略图，视觉塔再统一缩到 SigLIP 的 224px；
- 时间戳取帧中心（`(n - 0.5) / fps`），与播放器 seek 的误差小于半个采样间隔。

ffmpeg 不在 PATH 时回退 OpenCV；两者都不可用时抛 `FrameExtractionError`，
调用方必须把它写成"索引失败"，不能当成"这段视频没有内容"。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class FrameExtractionError(RuntimeError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def sample_fps(duration_s: float, max_frames: int, *, cap: float = 1.0) -> float:
    duration = max(0.0, float(duration_s or 0.0))
    limit = max(1, int(max_frames))
    if duration <= 0:
        return min(cap, 1.0)
    return max(0.01, min(cap, limit / duration))


def extract_frames(video_path: Path, out_dir: Path, *, duration_s: float = 0.0,
                   max_frames: int = 300, width: int = 320,
                   cap_fps: float = 1.0) -> list[tuple[Path, float]]:
    """把视频抽成 JPEG 帧，返回 `[(path, t_seconds)]`（按时间升序）。"""
    source = Path(video_path)
    if not source.is_file():
        raise FrameExtractionError("video_missing", str(source))
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    for old in target.glob("f_*.jpg"):
        old.unlink(missing_ok=True)

    fps = sample_fps(duration_s, max_frames, cap=cap_fps)
    frames = _extract_ffmpeg(source, target, fps=fps, max_frames=max_frames, width=width)
    if frames:
        return frames
    return _extract_cv2(source, target, fps=fps, max_frames=max_frames, width=width)


def _extract_ffmpeg(source: Path, target: Path, *, fps: float, max_frames: int,
                    width: int) -> list[tuple[Path, float]]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return []
    pattern = str(target / "f_%06d.jpg")
    vf = f"fps={fps:.6f},scale={max(64, int(width))}:-2"
    command = [
        ffmpeg, "-nostdin", "-v", "error", "-y",
        "-i", str(source),
        "-vf", vf,
        "-frames:v", str(max(1, int(max_frames))),
        "-q:v", "3",
        pattern,
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, timeout=300, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FrameExtractionError("ffmpeg_failed", str(exc)) from exc
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace")[-500:]
        raise FrameExtractionError("ffmpeg_failed", detail)
    return _timestamped(target, fps)


def _extract_cv2(source: Path, target: Path, *, fps: float, max_frames: int,
                 width: int) -> list[tuple[Path, float]]:
    try:
        import cv2
    except ImportError as exc:
        raise FrameExtractionError("frame_decoder_missing", "ffmpeg and cv2 are unavailable") from exc
    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        raise FrameExtractionError("video_unreadable", str(source))
    source_fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0) or 25.0
    step = max(1, int(round(source_fps / max(fps, 0.01))))
    saved: list[tuple[Path, float]] = []
    index = 0
    frame_no = 0
    try:
        while len(saved) < max_frames:
            ok, frame = capture.read()
            if not ok:
                break
            if frame_no % step == 0:
                index += 1
                height, width_px = frame.shape[:2]
                target_width = max(64, int(width))
                target_height = max(2, int(round(height * target_width / max(1, width_px))))
                resized = cv2.resize(frame, (target_width, target_height))
                path = target / f"f_{index:06d}.jpg"
                cv2.imwrite(str(path), resized, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
                saved.append((path, frame_no / source_fps))
            frame_no += 1
    finally:
        capture.release()
    return saved


def _timestamped(target: Path, fps: float) -> list[tuple[Path, float]]:
    out: list[tuple[Path, float]] = []
    for index, path in enumerate(sorted(target.glob("f_*.jpg")), start=1):
        out.append((path, max(0.0, (index - 0.5) / max(fps, 0.01))))
    return out
