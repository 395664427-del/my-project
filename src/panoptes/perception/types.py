"""感知层数据模型（spec 008）。

只放**可序列化的证据形状**，不放算法。轨迹坐标一律是源视频像素；
`*_m` 字段只在标定有效时出现。所有校验都对应
`specs/008-traffic-accident-quality/contracts/perception-evidence.schema.json`。

诚实降级规则：数据不完整不是异常，而是 `validity=invalid/unknown + invalid_reason`；
禁止用默认 0 值把“没测到”伪装成“没接触”。
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..models.evidence import (
    InvalidReason,
    MeasurementValidity,
    PostImpactCue,
)
from ..models.scene import SceneProfile

__all__ = [
    "CalibrationControlPoint",
    "CalibrationProfile",
    "EventCandidate",
    "EventDecision",
    "EventDecisionState",
    "MeasurementEvidence",
    "ModelEntry",
    "ModelManifest",
    "ModelStatus",
    "PerceptionDevice",
    "PerceptionRecord",
    "RoadUserClass",
    "RoadUserFrame",
    "RoadUserTrack",
    "SceneProfile",
    "TrackQuality",
    "TrackState",
]


class RoadUserClass(str, Enum):
    PERSON = "person"
    RIDER = "rider"
    BICYCLE = "bicycle"
    E_BIKE = "e_bike"
    TRICYCLE = "tricycle"
    MOTORCYCLE = "motorcycle"
    CAR = "car"
    VAN = "van"
    TRUCK = "truck"
    BUS = "bus"
    FALLEN_PERSON = "fallen_person"


class TrackState(str, Enum):
    TENTATIVE = "tentative"
    CONFIRMED = "confirmed"
    LOST = "lost"
    REMOVED = "removed"


class ModelStatus(str, Enum):
    AVAILABLE = "available"
    MISSING = "missing"
    HASH_MISMATCH = "hash_mismatch"
    LICENSE_BLOCKED = "license_blocked"
    LOAD_FAILED = "load_failed"


class PerceptionDevice(str, Enum):
    GPU = "gpu"
    CPU = "cpu"
    UNKNOWN = "unknown"


class EventDecisionState(str, Enum):
    NO_EVENT = "no_event"
    NEAR_MISS = "near_miss"
    SUSPECTED_COLLISION = "suspected_collision"
    CONFIRMED_COLLISION = "confirmed_collision"
    MEASUREMENT_INVALID = "measurement_invalid"


# ---------------------------------------------------------------------------
# 标定
# ---------------------------------------------------------------------------
class CalibrationControlPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image_xy: list[float] = Field(min_length=2, max_length=2)
    world_xy: list[float] = Field(min_length=2, max_length=2)


class CalibrationProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: str = Field(default="none", description="ground_homography | scale_ttc | none")
    control_points: list[CalibrationControlPoint] = Field(default_factory=list)
    homography: list[list[float]] = Field(default_factory=list)
    reprojection_error_px: float | None = Field(default=None, ge=0.0)
    metric_valid: bool = False
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_method(self) -> CalibrationProfile:
        if self.method not in ("ground_homography", "scale_ttc", "none"):
            raise ValueError(f"标定方法非法：{self.method}")
        if self.method == "ground_homography":
            if len(self.control_points) < 4:
                self.metric_valid = False
                self.notes.append("控制点少于 4 个：无法建立单应，按无度量处理")
            if len(self.homography) != 3 or any(len(row) != 3 for row in self.homography):
                self.metric_valid = False
                self.notes.append("单应矩阵缺失/形状非法：按无度量处理")
            if self.reprojection_error_px is None:
                self.metric_valid = False
                self.notes.append("缺少重投影误差：按无度量处理")
            elif self.reprojection_error_px > 5.0:
                self.metric_valid = False
                self.notes.append(
                    f"重投影误差 {self.reprojection_error_px:.2f}px > 5.0px：按无度量处理"
                )
        elif self.metric_valid:
            self.metric_valid = False
            self.notes.append(f"method={self.method} 不输出绝对米制量；metric_valid 已置 false")
        return self


# ---------------------------------------------------------------------------
# 轨迹
# ---------------------------------------------------------------------------
class RoadUserFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")

    t_s: float = Field(ge=0.0)
    frame_index: int = Field(ge=0)
    bbox: list[float] = Field(min_length=4, max_length=4)
    score: float = Field(ge=0.0, le=1.0)
    mask_ref: str | None = None
    on_ground_xy: list[float] | None = None
    speed_mps: float | None = None
    ttc_s: float | None = None

    @model_validator(mode="after")
    def _positive_box(self) -> RoadUserFrame:
        if self.bbox[2] <= 0 or self.bbox[3] <= 0:
            raise ValueError("bbox 宽高必须为正")
        return self


class TrackQuality(BaseModel):
    model_config = ConfigDict(extra="forbid")

    detection_support: float = Field(ge=0.0, le=1.0)
    lost_frames: int = Field(default=0, ge=0)
    identity_stability: float = Field(default=1.0, ge=0.0, le=1.0)
    scale_jump_count: int = Field(default=0, ge=0)
    id_switch_suspects: int = Field(default=0, ge=0)


class RoadUserTrack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_id: int = Field(ge=1)
    class_name: str = Field(alias="class")
    t_start: float = Field(ge=0.0)
    t_end: float = Field(ge=0.0)
    frames: list[RoadUserFrame] = Field(min_length=1)
    quality: TrackQuality
    state: TrackState = TrackState.CONFIRMED
    source_model: str = Field(min_length=1)
    scene_route_id: str = Field(min_length=1)
    reid_count: int = Field(default=0, ge=0)
    previous_track_id: int | None = Field(default=None, ge=1)
    notes: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _ordered_frames(self) -> RoadUserTrack:
        if any(b.t_s < a.t_s for a, b in zip(self.frames, self.frames[1:], strict=False)):
            raise ValueError("track frames 必须按 t_s 升序")
        indices = [f.frame_index for f in self.frames]
        if len(set(indices)) != len(indices):
            raise ValueError("同一 track 不得有重复 frame_index")
        return self

    @property
    def detection_support(self) -> float:
        return self.quality.detection_support


# ---------------------------------------------------------------------------
# 测量
# ---------------------------------------------------------------------------
class MeasurementEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pair_track_ids: list[int] = Field(min_length=2, max_length=2)
    method: str
    gap_series_px: list[float] = Field(default_factory=list)
    gap_series_m: list[float] = Field(default_factory=list)
    gap_min_px: float | None = Field(default=None, ge=0.0)
    gap_end_px: float | None = Field(default=None, ge=0.0)
    gap_min_m: float | None = Field(default=None, ge=0.0)
    gap_end_m: float | None = Field(default=None, ge=0.0)
    ttc_min_s: float | None = Field(default=None, ge=0.0)
    pet_s: float | None = Field(default=None, ge=0.0)
    impact_detected: bool = False
    post_impact_cue: list[PostImpactCue] = Field(default_factory=list)
    identity_distinct: bool = False
    track_coverage: float = Field(default=0.0, ge=0.0, le=1.0)
    metric_valid: bool = False
    validity: MeasurementValidity = MeasurementValidity.UNKNOWN
    invalid_reason: InvalidReason | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: list[str] = Field(default_factory=list)
    impact_kind: str = ""
    """确定性形态：rear_end | vehicle_vehicle | barrier | rollover | single_vehicle。"""

    @model_validator(mode="after")
    def _validate_evidence(self) -> MeasurementEvidence:
        if self.method not in (
            "ground_homography", "scale_ttc", "pixel_scan", "template_fallback"
        ):
            raise ValueError(f"测量方法非法：{self.method}")
        if self.validity is MeasurementValidity.VALID:
            if not self.gap_series_px:
                raise ValueError("validity=valid 要求 gap_series_px 非空")
            if not self.identity_distinct:
                raise ValueError("validity=valid 要求 identity_distinct=true")
            if self.track_coverage < 0.70:
                raise ValueError("validity=valid 要求 track_coverage≥0.70")
        if self.validity is MeasurementValidity.INVALID and self.invalid_reason is None:
            raise ValueError("validity=invalid 必须给出 invalid_reason")
        if self.metric_valid and self.gap_min_m is None:
            raise ValueError("metric_valid=true 必须给出 gap_min_m")
        if self.gap_min_px is None and self.gap_series_px:
            self.gap_min_px = min(self.gap_series_px)
        if self.gap_end_px is None and self.gap_series_px:
            self.gap_end_px = self.gap_series_px[-1]
        return self

    @property
    def gap_zero(self) -> bool:
        return self.gap_min_px is not None and self.gap_min_px <= 2.0


class EventCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    t_start: float = Field(ge=0.0)
    t_end: float = Field(ge=0.0)
    track_ids: list[int] = Field(default_factory=list)
    scene_route_id: str = ""
    source: str = "p1_window"
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: list[str] = Field(default_factory=list)


class EventDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: EventDecisionState
    event_type_id: str = "collision"
    primitive: str = "contact"
    party_track_ids: list[int] = Field(default_factory=list)
    t_start: float | None = Field(default=None, ge=0.0)
    t_end: float | None = Field(default=None, ge=0.0)
    t_contact_est: float | None = Field(default=None, ge=0.0)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    measurement: MeasurementEvidence
    limitations: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    vlm_ref: str | None = None
    human_review: bool = True

    @model_validator(mode="after")
    def _state_rules(self) -> EventDecision:
        m = self.measurement
        if self.state is EventDecisionState.CONFIRMED_COLLISION:
            if m.validity is not MeasurementValidity.VALID:
                raise ValueError("confirmed_collision 要求测量有效")
            if not m.impact_detected:
                raise ValueError("confirmed_collision 要求 impact_detected=true")
            if not m.post_impact_cue:
                raise ValueError("confirmed_collision 要求碰撞后证据非空")
            if len(set(self.party_track_ids)) < 2:
                raise ValueError("confirmed_collision 要求至少两个不同 track")
        if self.state is EventDecisionState.MEASUREMENT_INVALID:
            if m.validity is not MeasurementValidity.INVALID or m.invalid_reason is None:
                raise ValueError("measurement_invalid 要求 validity=invalid 且 invalid_reason 非空")
        if self.state is EventDecisionState.NEAR_MISS:
            self.t_contact_est = None
        return self


# ---------------------------------------------------------------------------
# 模型清单
# ---------------------------------------------------------------------------
class ModelEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    task: str = "detection"
    path: str = Field(min_length=1)
    sha256: str = Field(default="", pattern=r"^[a-f0-9]{0,64}$")
    license: str = "Apache-2.0"
    source: str = ""
    input_size: list[int] = Field(default_factory=lambda: [640, 640], min_length=2, max_length=2)
    class_map: dict[str, str] = Field(default_factory=dict)
    status: ModelStatus = ModelStatus.MISSING
    notes: list[str] = Field(default_factory=list)


class ModelManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    models: list[ModelEntry] = Field(default_factory=list)

    @property
    def perception_model(self) -> ModelEntry | None:
        for entry in self.models:
            if entry.task in ("detect", "road_user_detect") and entry.status is ModelStatus.AVAILABLE:
                return entry
        return None


# ---------------------------------------------------------------------------
# perception.json 根对象
# ---------------------------------------------------------------------------
class PerceptionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: str = "1.0"
    run_id: str
    video_id: str
    generated_at: str
    degraded: bool = False
    scene: SceneProfile
    calibration: CalibrationProfile = Field(default_factory=CalibrationProfile)
    tracks: list[RoadUserTrack] = Field(default_factory=list)
    measurements: list[MeasurementEvidence] = Field(default_factory=list)
    model_refs: list[dict] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
