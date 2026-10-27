"""小模型层的稳定数据类型。

小模型只做两件事：**找候选**、**留下可复核的证据**。它不写最终结论，也不做责任判断。
这些类型刻意与 P2/P3 的 Candidate 分开：hazard 场景不需要 Gap 触发器与碰撞测量语义，
混用会让报告读者误以为"小模型测量 = L4 碰撞收口"。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Detection:
    """单帧检测。bbox 是原图像素坐标 (x, y, w, h)。"""

    t_s: float
    frame_index: int
    label: str
    confidence: float
    bbox: tuple[float, float, float, float]
    source: str = ""


@dataclass
class TrackPoint:
    t_s: float
    frame_index: int
    bbox: tuple[float, float, float, float]
    confidence: float

    @property
    def center(self) -> tuple[float, float]:
        x, y, w, h = self.bbox
        return x + w / 2.0, y + h / 2.0

    @property
    def area(self) -> float:
        return max(0.0, self.bbox[2]) * max(0.0, self.bbox[3])


@dataclass
class Track:
    track_id: int
    label: str
    source: str
    points: list[TrackPoint] = field(default_factory=list)

    @property
    def first(self) -> TrackPoint:
        return self.points[0]

    @property
    def last(self) -> TrackPoint:
        return self.points[-1]

    @property
    def duration_s(self) -> float:
        return max(0.0, self.last.t_s - self.first.t_s)

    @property
    def displacement(self) -> tuple[float, float]:
        x0, y0 = self.first.center
        x1, y1 = self.last.center
        return x1 - x0, y1 - y0

    @property
    def speed_px_s(self) -> float:
        dx, dy = self.displacement
        return (dx * dx + dy * dy) ** 0.5 / max(self.duration_s, 1e-6)

    @property
    def area_growth(self) -> float:
        first = max(self.first.area, 1e-6)
        return self.last.area / first

    def point_at(self, t_s: float) -> TrackPoint:
        """离给定时刻最近的点（不插值——小模型证据必须对应真实帧）。"""
        return min(self.points, key=lambda p: abs(p.t_s - t_s))


@dataclass
class EvidenceFrame:
    """一张可复核的证据帧。路径相对产物目录，便于平台迁移/脱敏。"""

    t_s: float
    image: str
    crop: str = ""
    boxes: list[list[float]] = field(default_factory=list)


@dataclass
class SmallModelEvent:
    type_id: str
    t_start: float
    t_end: float
    confidence: float
    metric: str
    """触发规则：static_foreground | direction_opposite | rapid_approach | bright_approach。"""

    tracks: list[Track] = field(default_factory=list)
    evidence: list[EvidenceFrame] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    description_zh: str = ""
    description_en: str = ""
    source_engine: str = ""

    @property
    def primary_bbox(self) -> list[float]:
        if not self.tracks or not self.tracks[0].points:
            return []
        return [float(v) for v in self.tracks[0].points[-1].bbox]


@dataclass
class SmallModelResult:
    available: bool
    engine: str
    elapsed_s: float
    frames_analyzed: int
    events: list[SmallModelEvent] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    notes_en: list[str] = field(default_factory=list)
    scene_cuts: int = 0
    mean_brightness: float = 0.0
    candidates_seen: int = 0
