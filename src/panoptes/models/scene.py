"""场景路由档案（spec 008）。

**为什么放在 models 而不是 perception**：`AnalysisPlan` 需要引用它，而 plan 是
P0 的产物、会被报告/观影包直接序列化。放在 perception 包会让 models 反向依赖
感知实现；这里只放**数据形状与校验**，分类算法在 `perception/scene.py`。

诚实降级是硬约束：判不出相机模式时 `camera_mode=unknown` 必须同时
`degraded=true` 且 `notes` 非空——不允许"默默按默认参数跑"。
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CameraMode(str, Enum):
    FIXED = "fixed"
    DASHCAM = "dashcam"
    PTZ = "ptz"
    DRONE = "drone"
    HANDHELD = "handheld"
    UNKNOWN = "unknown"


class SceneType(str, Enum):
    INTERSECTION = "intersection"
    HIGHWAY = "highway"
    TUNNEL = "tunnel"
    PARKING = "parking"
    OTHER = "other"
    UNKNOWN = "unknown"


class LensType(str, Enum):
    PINHOLE = "pinhole"
    FISHEYE = "fisheye"
    UNKNOWN = "unknown"


class DayNight(str, Enum):
    DAY = "day"
    NIGHT = "night"
    DUSK = "dusk"
    UNKNOWN = "unknown"


class CalibrationStatus(str, Enum):
    UNCALIBRATED = "uncalibrated"
    VALID = "valid"
    INVALID = "invalid"


class SceneSource(str, Enum):
    AUTO = "auto"
    CLI = "cli"
    PACK_DEFAULT = "pack_default"


class SceneProfile(BaseModel):
    """一次运行的场景路由结果。"""

    model_config = ConfigDict(extra="forbid")

    route_id: str = Field(min_length=1)
    camera_mode: CameraMode
    scene_type: SceneType
    day_night: DayNight = DayNight.UNKNOWN
    lens: LensType = LensType.UNKNOWN
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    calibration_status: CalibrationStatus = CalibrationStatus.UNCALIBRATED
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    degraded: bool = False
    source: SceneSource = SceneSource.AUTO
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _honest_unknown(self) -> SceneProfile:
        if self.camera_mode is CameraMode.UNKNOWN:
            self.degraded = True
            if not any(n.strip() for n in self.notes):
                raise ValueError("camera_mode=unknown 时必须写明路由失败原因（notes 非空）")
        if self.degraded and not any(n.strip() for n in self.notes):
            raise ValueError("degraded=true 时必须写明降级原因（notes 非空）")
        return self

    @property
    def camera_mode_label_zh(self) -> str:
        from ..i18n import strings as i18n

        return i18n.camera_mode_name(self.camera_mode.value, "zh")

    @property
    def camera_mode_label_en(self) -> str:
        from ..i18n import strings as i18n

        return i18n.camera_mode_name(self.camera_mode.value, "en")
