"""唯一时基（F0）。

**问题**：同一段视频会被 ffprobe 容器时长、ffmpeg 解码帧数、OpenCV 抓帧、
模型窗口时间戳分别描述；VFR 素材下"帧号 × fps"根本不成立。没有唯一时基，
证据指针会互指，覆盖账本会重复或漏记。

**口径**：

- 内部只用**整数微秒**（`Micros`）与**帧号**（`FrameIndex`）；
- 秒只在展示层出现；
- 时基由实测 PTS 表（`pts_us`）或恒定帧率 `fps_num/fps_den` 推导；
- `version` 是内容指纹，进证据指针与记忆失效判断。

**VFR**：`pts_us` 允许非等差；`micros_to_frame` 用二分查找，不做线性除法。
"""

from __future__ import annotations

import bisect
import hashlib
from dataclasses import dataclass, field
from fractions import Fraction

from .units import US_PER_S, FrameIndex, Micros


@dataclass(frozen=True)
class TimeBase:
    """一段媒体的唯一时基。不可变；任何参数变化都必须产生新对象。"""

    n_frames: int
    fps_num: int
    fps_den: int = 1
    pts_us: tuple[int, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if self.n_frames <= 0:
            raise ValueError("n_frames must be > 0")
        if self.fps_num <= 0 or self.fps_den <= 0:
            raise ValueError("fps must be positive")
        pts = self.pts_us
        if not pts:
            pts = tuple(
                int(round(FrameIndex(i) * self.fps_den * US_PER_S / self.fps_num))
                for i in range(self.n_frames)
            )
            object.__setattr__(self, "pts_us", pts)
        else:
            if len(pts) != self.n_frames:
                raise ValueError("pts length must equal n_frames")
            if any(b <= a for a, b in zip(pts, pts[1:], strict=False)):
                raise ValueError("pts must be strictly increasing")

    # -- 构造 -----------------------------------------------------------
    @classmethod
    def constant_fps(cls, fps: float, n_frames: int) -> "TimeBase":
        """恒定帧率。``29.97`` 会被解析为 ``2997/100``，不是 ``30000/1001``。"""
        frac = Fraction(float(fps)).limit_denominator(1001)
        return cls(n_frames=int(n_frames), fps_num=frac.numerator, fps_den=frac.denominator)

    @classmethod
    def ntsc(cls, *, n_frames: int, rate: str = "30000/1001") -> "TimeBase":
        """广播帧率（23.976 / 29.97 / 59.94），用精确有理数。"""
        num, den = (int(x) for x in rate.split("/"))
        return cls(n_frames=int(n_frames), fps_num=num, fps_den=den)

    @classmethod
    def from_pts_us(cls, pts_us: list[int] | tuple[int, ...]) -> "TimeBase":
        """实测 PTS（微秒）。首帧不必为 0；构造函数按实测值使用。"""
        pts = tuple(int(x) for x in pts_us)
        if not pts:
            raise ValueError("empty pts")
        fps_num, fps_den = _fps_from_pts(pts)
        return cls(n_frames=len(pts), fps_num=fps_num, fps_den=fps_den, pts_us=pts)

    # -- 换算 -----------------------------------------------------------
    def frame_to_micros(self, frame: int | FrameIndex) -> Micros:
        idx = int(frame)
        if idx < 0 or idx >= self.n_frames:
            raise IndexError(f"frame {idx} out of range [0,{self.n_frames})")
        return Micros(self.pts_us[idx])

    def micros_to_frame(self, micros: int | Micros) -> FrameIndex:
        """最后一个 ``pts <= micros`` 的帧；早于首帧返回 0。"""
        idx = bisect.bisect_right(self.pts_us, int(micros)) - 1
        return FrameIndex(max(0, min(idx, self.n_frames - 1)))

    def frame_to_seconds(self, frame: int | FrameIndex) -> float:
        return self.pts_us[int(frame)] / US_PER_S

    @property
    def fps(self) -> float:
        return self.fps_num / self.fps_den

    @property
    def duration_us(self) -> int:
        """末帧 + 一个平均帧间隔（半开区间口径）。"""
        last = self.pts_us[-1]
        step = self.pts_us[-1] - self.pts_us[-2] if self.n_frames > 1 else round(
            self.fps_den * US_PER_S / self.fps_num)
        return int(last + max(1, step))

    @property
    def duration_s(self) -> float:
        return self.duration_us / US_PER_S

    # -- 指纹与漂移 -----------------------------------------------------
    @property
    def version(self) -> str:
        """时基指纹：帧数 + 有理 fps + PTS 表。进证据指针与记忆失效。"""
        payload = f"{self.n_frames}|{self.fps_num}/{self.fps_den}|{','.join(map(str, self.pts_us))}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

    def drift_ms(self, container_duration_s: float) -> float:
        """容器时长与实测时基的偏差（毫秒）；正数表示容器偏大（常见音轨 padding）。"""
        return round((float(container_duration_s) - self.duration_s) * 1000.0, 3)

    def within_drift(self, container_duration_s: float, *, tolerance_ms: float = 100.0) -> bool:
        return abs(self.drift_ms(container_duration_s)) <= float(tolerance_ms)


def _fps_from_pts(pts: tuple[int, ...]) -> tuple[int, int]:
    """从 PTS 估计有理 fps（取中位帧间隔，避免片头静帧/丢帧带偏）。"""
    if len(pts) < 2:
        return (25, 1)
    deltas = sorted(b - a for a, b in zip(pts, pts[1:], strict=False))
    median = deltas[len(deltas) // 2] or (US_PER_S // 25)
    frac = Fraction(US_PER_S, int(median)).limit_denominator(1001)
    return frac.numerator, frac.denominator


__all__ = ["TimeBase"]
