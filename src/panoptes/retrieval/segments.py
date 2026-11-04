"""免费信号分段（012 T038/T081；research.md D4）。

**不调用模型、零 token**：先用 2 fps 的帧差/直方图变化把长视频切成有意义的段，
之后的取证才有“去哪儿看”的依据。段的边界不是语义，只是变化点；真正的语义
由观察与测量补上。

算法（`free_segment_v1`）：
1. 逐采样点计算帧差与颜色直方图差，取加权分；
2. 3 点滑动平均去抖；
3. 高于高阈值、且是局部峰（或首次由低升高）的位置作为候选边界；
4. 相邻边界间隔小于 `min_s` 时保留变化更大的那个；
5. 段长超过 `max_s` 时均分（保证段内取帧可控）；
6. 无变化点时整片作为一段（仍受 `max_s` 约束）。

长视频按块扫描（默认 300 秒一块），块之间把进度写进索引行，可断点续建。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

VERSION = "free_segment_v1"
DEFAULT_SCAN_FPS = 2.0
DEFAULT_THRESHOLD_HIGH = 0.18
DEFAULT_THRESHOLD_LOW = 0.06
DEFAULT_MIN_S = 2.0
DEFAULT_MAX_S = 120.0
DEFAULT_CHUNK_S = 300.0


@dataclass
class Segment:
    t_start: float
    t_end: float
    change_score: float
    boundary: bool = True

    def as_dict(self, *, index: int = 0, video_id: str = "") -> dict:
        return {
            # 契约要求 `^seg_[A-Za-z0-9]+$`：视频令牌、序号、毫秒都只保留字母数字。
            # 必须带视频令牌——`temporal_segments.segment_id` 是全局主键，
            # 只按"序号+毫秒"生成会让同一库里第二段视频索引直接撞键（2026-11-02 实测）。
            "segment_id": (f"seg_{_video_token(video_id)}{int(index):04d}"
                           f"{int(round(self.t_start * 1000)):010d}"),
            "level": "segment",
            "t_start": round(float(self.t_start), 3),
            "t_end": round(float(self.t_end), 3),
            "change_score": round(min(1.0, max(0.0, float(self.change_score))), 4),
            "method": VERSION,
            "version": VERSION,
        }


def _video_token(video_id: str) -> str:
    """视频 id → 契约允许的字母数字令牌（用于段 id 去重，不做安全判断）。"""
    token = "".join(ch for ch in str(video_id or "") if ch.isalnum())
    return token[:16] or "unknown"


def smooth_scores(scores: list[float], window: int = 3) -> list[float]:
    """3 点滑动平均；边界处保持原值，避免把视频结尾的变化抹平。"""
    values = [max(0.0, float(value)) for value in scores]
    if len(values) < 3 or window <= 1:
        return values
    half = max(1, int(window) // 2)
    out: list[float] = []
    for index in range(len(values)):
        start = max(0, index - half)
        end = min(len(values), index + half + 1)
        chunk = values[start:end]
        out.append(sum(chunk) / len(chunk))
    return out


def detect_boundaries(scores: list[float], *, fps: float,
                      threshold_high: float = DEFAULT_THRESHOLD_HIGH,
                      threshold_low: float = DEFAULT_THRESHOLD_LOW,
                      min_s: float = DEFAULT_MIN_S) -> list[int]:
    """返回候选边界的采样点下标（不含 0）。"""
    values = smooth_scores(scores)
    candidates: list[int] = []
    for index in range(1, len(values)):
        value = values[index]
        if value < threshold_high:
            continue
        previous = values[index - 1]
        nxt = values[index + 1] if index + 1 < len(values) else 0.0
        # 局部峰；或刚刚从低阈值下跳上来（突变起点）。
        if value >= nxt and value >= previous:
            candidates.append(index)
        elif previous < threshold_low and value >= threshold_high:
            candidates.append(index)
    # 相邻边界太近：保留变化更大的那个。
    min_gap = max(1, int(round(min_s * max(0.1, fps))))
    kept: list[int] = []
    for index in candidates:
        if kept and index - kept[-1] < min_gap:
            if values[index] > values[kept[-1]]:
                kept[-1] = index
            continue
        kept.append(index)
    return kept


def segment_scores(scores: list[float], *, fps: float,
                   duration_s: float | None = None,
                   threshold_high: float = DEFAULT_THRESHOLD_HIGH,
                   threshold_low: float = DEFAULT_THRESHOLD_LOW,
                   min_s: float = DEFAULT_MIN_S,
                   max_s: float = DEFAULT_MAX_S) -> list[Segment]:
    """把逐采样点变化分切成段；覆盖整个 `[0, duration_s]`，不留缝。"""
    fps = max(0.1, float(fps))
    duration = float(duration_s) if duration_s else len(scores) / fps
    duration = max(0.001, duration)
    values = smooth_scores(scores)
    boundaries = [0] + [index for index in detect_boundaries(
        scores, fps=fps, threshold_high=threshold_high,
        threshold_low=threshold_low, min_s=min_s)]
    times = [0.0] + [min(duration, index / fps) for index in boundaries[1:]] + [duration]
    # 去重并排序；边界不得超出时长。
    times = sorted({round(t, 3) for t in times})
    segments: list[Segment] = []
    for start, end in zip(times, times[1:], strict=False):
        if end - start <= 1e-6:
            continue
        segments.extend(_split_long(start, end, values, fps=fps, max_s=max_s))
    if not segments:
        segments = [Segment(0.0, duration, _peak(values))]
    return segments


def _split_long(start: float, end: float, values: list[float], *,
                fps: float, max_s: float) -> list[Segment]:
    max_s = max(1.0, float(max_s))
    length = end - start
    if length <= max_s:
        return [Segment(start, end, _window_score(values, start, end, fps))]
    count = int(length // max_s) + (1 if length % max_s else 0)
    step = length / count
    return [
        Segment(start + index * step, start + (index + 1) * step,
                _window_score(values, start + index * step,
                              start + (index + 1) * step, fps))
        for index in range(count)
    ]


def _window_score(values: list[float], start: float, end: float, fps: float) -> float:
    if not values:
        return 0.0
    first = max(0, int(start * fps))
    last = min(len(values), max(first + 1, int(end * fps)))
    chunk = values[first:last] or values[first:first + 1]
    return max(chunk) if chunk else 0.0


def _peak(values: list[float]) -> float:
    return max(values) if values else 0.0


def frame_change_scores(path: str | Path, *, fps: float = DEFAULT_SCAN_FPS,
                        width: int = 160, start_s: float = 0.0,
                        end_s: float | None = None) -> list[float]:
    """逐采样点计算变化分；解码失败抛 `ValueError`（不返回空列表冒充“无变化”）。"""
    import cv2

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise ValueError("video_unreadable")
    source_fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0) or 25.0
    step = max(1, int(round(source_fps / max(0.1, fps))))
    start_frame = max(0, int(start_s * source_fps))
    end_frame = int(end_s * source_fps) if end_s is not None else None
    scores: list[float] = []
    previous = None
    previous_hist = None
    index = start_frame
    try:
        capture.set(cv2.CAP_PROP_POS_FRAMES, float(start_frame))
        while True:
            if end_frame is not None and index > end_frame:
                break
            ok, frame = capture.read()
            if not ok or frame is None:
                break
            if (index - start_frame) % step:
                index += 1
                continue
            index += 1
            if width and frame.shape[1] > width:
                scale = width / float(frame.shape[1])
                frame = cv2.resize(frame, (width, max(1, int(round(frame.shape[0] * scale)))))
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            hist = cv2.calcHist([frame], [0, 1, 2], None,
                                [8, 8, 8], [0, 256, 0, 256, 0, 256])
            cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)
            if previous is not None:
                diff = float(cv2.absdiff(previous, gray).mean()) / 255.0
                hist_diff = float(
                    cv2.compareHist(previous_hist, hist, cv2.HISTCMP_BHATTACHARYYA)
                ) if previous_hist is not None else 0.0
                scores.append(min(1.0, 0.6 * diff * 4.0 + 0.4 * hist_diff))
            else:
                scores.append(0.0)
            previous = gray
            previous_hist = hist
    finally:
        capture.release()
    return scores
