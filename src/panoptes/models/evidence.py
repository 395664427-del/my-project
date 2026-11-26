"""证据链模型：三元组证据、测量结果、实体锚定。

**核心不变量（宪法 Principle I，NON-NEGOTIABLE）**：
`Evidence` 的 `frames` / `measurement` / `model_quotes` 三者全部非空，事件才可进入
报告正文（`Event.reportable`）。任一为空 → 只能进报告的"已知局限"章节。
"""

from __future__ import annotations

import re
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ---------------------------------------------------------------------------
# 实体锚定词表（宪法 Principle I：禁止裸指代）
#
# 规则："方位 + 颜色/外观特征 + 车型/类别"三者齐备才算合法锚定。
# 场景包可通过 register_anchor_terms() 扩展词表（例如扶梯包加入"扶梯""行李"），
# 但**不得**放宽为"允许缺项"——缺项即裸指代。
# ---------------------------------------------------------------------------

_POSITION_TOKENS: set[str] = {
    # 中文
    "左上", "右上", "左下", "右下", "中上", "中下", "正中", "中央",
    "左侧", "右侧", "上方", "下方", "前方", "后方", "近处", "远处",
    "左前", "右前", "左后", "右后", "中间", "画面左", "画面右", "画面上", "画面下",
    # 英文
    "left", "right", "top", "bottom", "center", "centre", "upper", "lower",
    "foreground", "background", "top-left", "top-right", "bottom-left", "bottom-right",
    "middle",
}

_COLOR_TOKENS: set[str] = {
    # 中文（含"色"尾与裸字，覆盖"白色""白"两种写法）
    "白", "黑", "灰", "银", "红", "蓝", "绿", "黄", "橙", "紫", "棕", "褐", "金",
    "米色", "青色", "深色", "浅色", "深灰", "浅灰",
    # 英文
    "white", "black", "gray", "grey", "silver", "red", "blue", "green", "yellow",
    "orange", "purple", "brown", "gold", "golden", "dark", "light",
}

#: 颜色之外**同样可区分个体**的外观特征（反光背心、头盔、涂装等）。
#: 只认颜色会把"穿反光背心的电动车骑手"这类合法锚定误剔除，导致真正的
#: 冲突当事方从事件里消失；外观特征与颜色在锚定语义上等价。
_APPEARANCE_TOKENS: set[str] = {
    "反光", "背心", "荧光", "头盔", "雨衣", "制服", "工装", "外卖箱", "快递箱",
    "涂装", "贴纸", "广告", "车牌",
    "reflective", "vest", "helmet", "hi-vis", "hivis", "uniform", "livery",
    "delivery",
}

_TYPE_TOKENS: set[str] = {
    # 中文
    "轿车", "越野车", "面包车", "货车", "卡车", "客车", "公交车", "摩托", "电动车",
    "自行车", "三轮车", "行人", "出租车", "网约车", "车", "人", "物体",
    "扶梯", "行李", "轮椅",
    # 英文（含大小写敏感写法）
    "mpv", "suv", "sedan", "van", "truck", "car", "bus", "taxi", "motorcycle",
    "scooter", "bicycle", "bike", "pedestrian", "person", "vehicle",
    "object", "debris", "obstacle", "cargo",
}

_WHITESPACE_RE = re.compile(r"\s+")


def register_anchor_terms(
    positions: set[str] | None = None,
    colors: set[str] | None = None,
    types: set[str] | None = None,
) -> None:
    """供场景包扩展实体锚定词表（只增不减，符合 extend-never-rename 纪律）。"""
    if positions:
        _POSITION_TOKENS.update(positions)
    if colors:
        _COLOR_TOKENS.update(colors)
    if types:
        _TYPE_TOKENS.update(types)


def anchor_deficiencies(desc: str) -> list[str]:
    """返回描述缺失的锚定要素列表；空列表表示合法（方位+颜色/外观+类型齐备）。"""
    low = _WHITESPACE_RE.sub("", desc).lower()
    missing: list[str] = []
    if not any(tok in low for tok in _POSITION_TOKENS):
        missing.append("方位")
    if not any(tok in low for tok in _COLOR_TOKENS | _APPEARANCE_TOKENS):
        missing.append("颜色/外观特征")
    if not any(tok in low for tok in _TYPE_TOKENS):
        missing.append("类别")
    return missing


def is_anchored(desc: str) -> bool:
    """实体描述是否满足"方位 + 颜色/外观特征 + 车型/类别"锚定。"""
    return not anchor_deficiencies(desc)


class MeasurementVerdict(str, Enum):
    """L4 测量的物理判据结论（宪法 Principle I 的收口依据）。

    `INVALID` 是 008 的新增值：它只表示"这次测量不能用于定性"，**不表示没有碰撞**。
    旧事件不含该值；读取器不得把未知值映射为 `NORMAL`（宪法 Principle V）。
    """

    COLLISION = "collision"
    """位移曲线存在冲击型转折 **且** 间隙归零。"""

    NEAR_MISS = "near_miss"
    """间隙未归零但急剧缩小。"""

    NORMAL = "normal"
    """测量有效且平滑无突变。"""

    INVALID = "invalid"
    """测量无效：身份不可分/覆盖不足/间隙扫描退化/标定缺失等。"""


class MeasurementValidity(str, Enum):
    """测量有效性（008）。`UNKNOWN` 用于旧产物与感知未运行。"""

    VALID = "valid"
    INVALID = "invalid"
    UNKNOWN = "unknown"


class InvalidReason(str, Enum):
    IDENTITY_NOT_DISTINCT = "identity_not_distinct"
    SCALE_JUMP = "scale_jump"
    INSUFFICIENT_TRACK_COVERAGE = "insufficient_track_coverage"
    GAP_SCAN_DEGENERATE = "gap_scan_degenerate"
    CALIBRATION_MISSING = "calibration_missing"
    CAMERA_MOTION_UNCOMPENSATED = "camera_motion_uncompensated"
    MODEL_UNAVAILABLE = "model_unavailable"
    BUDGET_SKIPPED = "budget_skipped"


class PostImpactCue(str, Enum):
    """碰撞后证据。空数组不得 confirmed collision（event v3 §3.1）。"""

    DECELERATION = "deceleration"
    YAW_CHANGE = "yaw_change"
    FALL_ASPECT = "fall_aspect"
    STOP = "stop"
    DEBRIS = "debris"
    SUSTAINED_CONTACT = "sustained_contact"
    """两车框/掩码间隙持续贴零（≥0.4s）且双方仍在运动：追尾/推挤的物理证据。"""

    LOSS_OF_CONTROL = "loss_of_control"
    """单方高速行驶中航向突变 >60° 且横向位移 >1.2 倍车宽：撞固定物/失控。"""


class ReviewTrace(BaseModel):
    """大模型复核的可追溯字段（hazard 链路）。

    与 `Measurement` 放在一起，是因为它们回答同一个问题：这个事件凭什么被采信。
    旧产物没有这些字段时全部为空，报告渲染必须回退到 notes/原话解析，不能编造。
    """

    model_config = ConfigDict(extra="forbid")

    model: str = ""
    prompt_version: str = ""
    verdict: str = ""
    """hazard | rejected | failed（与 Event 是否进正文相互独立地记录）。"""
    severity: str = ""
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    latency_s: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reason: str = ""
    """复核理由（双语标记文本）。"""
    error: str = ""


class Measurement(BaseModel):
    """L4 定量测量结果——不依赖模型口供的硬数据。

    hazard 链路复用本模型承载 L1 小模型轨迹指标；`method=smallmodel_track` 时
    `verdict` 只是"险情"语义，**不是** L4 碰撞收口。`metrics` 保存结构化指标，
    报告据此生成表格，避免把整段 JSON 塞进正文。
    """

    model_config = ConfigDict(extra="forbid")

    method: str = Field(description="phase_correlate | template_match | gap_scan | smallmodel_track")
    verdict: MeasurementVerdict
    dx_series: list[float] = Field(default_factory=list)
    """逐帧位移/相对位移序列（像素）。"""
    gap_series: list[float] = Field(default_factory=list)
    """间隙-时间曲线（像素）。"""
    gap_px_end: float | None = None
    """终点间隙（像素）；≈0 表示归零。"""
    gap_px_min: float | None = None
    """全程最小间隙（像素）；碰撞后两车分开时，用最小间隙而不是终点间隙收口。"""
    impact_detected: bool = False
    """位移曲线是否检出冲击型转折。"""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: str = ""
    engine: str = ""
    """小模型引擎（如 white_blob / bright_blob）；L4 测量留空。"""
    trigger: str = ""
    """小模型触发规则（如 white_static / rapid_approach）；L4 测量留空。"""
    metrics: dict[str, float | int | str] = Field(default_factory=dict)
    """结构化小模型指标；报告表格直接吃这些键值。"""
    review: ReviewTrace | None = None
    """大模型复核记录；没有复核时为空。"""

    # ---- 008 感知测量字段（全部加法；旧产物缺省即 unknown/false/空）----
    validity: MeasurementValidity = MeasurementValidity.UNKNOWN
    invalid_reason: InvalidReason | None = None
    track_ids: list[int] = Field(default_factory=list)
    pair_labels: list[str] = Field(default_factory=list, max_length=2)
    """L4 选中轨迹对的类别（与 `track_ids` 同序，如 ["car", "car"]）。

    当事方分类以这里为准，而不是扫描模型自由文本：固定机位里画面边缘常有
    行人，文本里一旦出现"行人"就会把两车碰撞误写成"机动车—行人碰撞"。
    """
    track_motion: list[str] = Field(default_factory=list, max_length=2)
    """接触前运动状态（moving | stationary | unknown），与 `pair_labels` 同序。

    用于结论里的运动关系（如"行驶车辆 × 静止/停放车辆"）；轨迹太短时为
    unknown，不得据此编造谁在动。
    """
    metric_gap_min_m: float | None = Field(default=None, ge=0.0)
    metric_gap_end_m: float | None = Field(default=None, ge=0.0)
    ttc_min_s: float | None = Field(default=None, ge=0.0)
    pet_s: float | None = Field(default=None, ge=0.0)
    metric_valid: bool = False
    track_coverage: float | None = Field(default=None, ge=0.0, le=1.0)
    identity_distinct: bool | None = None
    post_impact_cue: list[PostImpactCue] = Field(default_factory=list)
    impact_kind: str = ""
    """确定性碰撞形态：rear_end | barrier | rollover | single_vehicle（空=未判定）。

    由轨迹运动学给出，不依赖 VLM 自由文本；taxonomy 优先用它决定事故形态与
    当事方（撞固定物/翻车/追尾），避免文本没写清楚时结论退化成“形态待定”。
    """

    @model_validator(mode="after")
    def _v3_consistency(self) -> Measurement:
        if self.validity is MeasurementValidity.INVALID and self.invalid_reason is None:
            raise ValueError("validity=invalid 时必须给出 invalid_reason")
        if self.metric_valid and self.metric_gap_min_m is None:
            raise ValueError("metric_valid=true 时必须给出 metric_gap_min_m（不得声称有米制测量）")
        if self.validity is MeasurementValidity.VALID:
            if self.identity_distinct is not True:
                raise ValueError("validity=valid 要求 identity_distinct=true")
            if self.track_coverage is None or self.track_coverage < 0.70:
                raise ValueError("validity=valid 要求 track_coverage≥0.70")
            if not self.gap_series and not self.deterministic_impact:
                raise ValueError("validity=valid 要求 gap_series 非空（单方确定性冲击除外）")
        return self

    @property
    def is_decisive(self) -> bool:
        """测量是否给出了可用结论（有曲线/终值，或单方确定性冲击）。"""
        return (
            bool(self.dx_series or self.gap_series)
            or self.gap_px_end is not None
            or self.deterministic_impact
        )

    @property
    def deterministic_impact(self) -> bool:
        return self.impact_kind in ("barrier", "rollover", "single_vehicle")

    @property
    def collision_gate_passed(self) -> bool:
        """v3 confirmed collision 的硬条件（不含证据三元组，三元组由 Event 检查）。

        **必须有强碰撞后证据**（急减速/停止/倒地/抛洒物/持续贴零/单方失控）。
        仅有偏航常见于正常转弯/变道；若把它算作碰撞后证据，会把"车辆从另一车道
        驶过"确认成碰撞（jilin 固定机位回归：正常驶过的出租车/SUV 只有 yaw_change）。
        """
        strong_cue = any(
            c in (
                PostImpactCue.DECELERATION,
                PostImpactCue.STOP,
                PostImpactCue.FALL_ASPECT,
                PostImpactCue.DEBRIS,
                PostImpactCue.LOSS_OF_CONTROL,
            )
            for c in self.post_impact_cue
        ) or (
            PostImpactCue.SUSTAINED_CONTACT in self.post_impact_cue
            and self.impact_kind == "rear_end"
        )
        return (
            self.verdict is MeasurementVerdict.COLLISION
            and self.validity is MeasurementValidity.VALID
            and self.impact_detected
            and strong_cue
            and self.identity_distinct is True
            and (self.track_coverage or 0.0) >= 0.70
            and self.confidence >= 0.50
        )


class Entity(BaseModel):
    """涉事实体：以"方位 + 颜色 + 车型/类别"锚定，附 bbox 轨迹。"""

    model_config = ConfigDict(extra="forbid")

    role: str
    """角色标签，如 "A车" / "B车"。

    **不得**使用责任归属类措辞（如"责任方""被撞方"）——角色只标识"哪个目标"，
    不表达过错或因果，产品红线禁止责任认定（宪法「产品红线」）。
    """
    desc: str
    """锚定描述，如 "画面左上的白色 MPV"。"""
    bbox_track: list[list[float]] = Field(default_factory=list)
    """[t, x, y, w, h] 序列。"""

    @field_validator("desc")
    @classmethod
    def _desc_must_be_anchored(cls, v: str) -> str:
        missing = anchor_deficiencies(v)
        if missing:
            raise ValueError(
                f"实体描述必须用'方位+颜色/外观特征+车型/类别'锚定，禁止裸指代；"
                f"{v!r} 缺失：{'/'.join(missing)}"
            )
        return v


class Evidence(BaseModel):
    """证据链三元组：帧区间 + 测量值 + 模型原话。

    三元组是事件进入报告正文的准入条件（宪法 Principle I）。
    """

    model_config = ConfigDict(extra="forbid")

    frames: list[str] = Field(default_factory=list)
    """帧引用（相对产物目录的路径或帧号字符串）。"""
    measurement: Measurement | None = None
    model_quotes: list[str] = Field(default_factory=list)
    """模型原话（应带提示词版本与模型名，如 "…（v-gap@1.0, deepseek-v4.1-flash）"）。"""

    @property
    def is_complete(self) -> bool:
        """证据是否齐备。

        单方撞固定物/翻车由轨迹运动学收口：测量本身 + 帧即可，不强求模型原话——
        否则 VLM 没写出“撞护栏/翻车”时，确定性证据反而进不了报告正文。
        """
        deterministic = self.measurement is not None and self.measurement.deterministic_impact
        return bool(self.frames) and self.measurement is not None and (
            bool(self.model_quotes) or deterministic
        )

    @property
    def missing_parts(self) -> list[str]:
        parts: list[str] = []
        deterministic = self.measurement is not None and self.measurement.deterministic_impact
        if not self.frames:
            parts.append("frames")
        if self.measurement is None:
            parts.append("measurement")
        if not self.model_quotes and not deterministic:
            parts.append("model_quotes")
        return parts
