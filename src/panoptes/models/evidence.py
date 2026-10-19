"""证据链模型：三元组证据、测量结果、实体锚定。

**核心不变量（宪法 Principle I，NON-NEGOTIABLE）**：
`Evidence` 的 `frames` / `measurement` / `model_quotes` 三者全部非空，事件才可进入
报告正文（`Event.reportable`）。任一为空 → 只能进报告的"已知局限"章节。
"""

from __future__ import annotations

import re
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

# ---------------------------------------------------------------------------
# 实体锚定词表（宪法 Principle I：禁止裸指代）
#
# 规则："方位 + 颜色 + 车型/类别"三者齐备才算合法锚定。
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

_TYPE_TOKENS: set[str] = {
    # 中文
    "轿车", "越野车", "面包车", "货车", "卡车", "客车", "公交车", "摩托", "电动车",
    "自行车", "三轮车", "行人", "出租车", "网约车", "车", "人", "物体",
    "扶梯", "行李", "轮椅",
    # 英文（含大小写敏感写法）
    "mpv", "suv", "sedan", "van", "truck", "car", "bus", "taxi", "motorcycle",
    "scooter", "bicycle", "bike", "pedestrian", "person", "vehicle",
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
    """返回描述缺失的锚定要素列表；空列表表示合法（方位+颜色+类型齐备）。"""
    low = _WHITESPACE_RE.sub("", desc).lower()
    missing: list[str] = []
    if not any(tok in low for tok in _POSITION_TOKENS):
        missing.append("方位")
    if not any(tok in low for tok in _COLOR_TOKENS):
        missing.append("颜色")
    if not any(tok in low for tok in _TYPE_TOKENS):
        missing.append("类别")
    return missing


def is_anchored(desc: str) -> bool:
    """实体描述是否满足"方位 + 颜色 + 车型/类别"锚定。"""
    return not anchor_deficiencies(desc)


class MeasurementVerdict(str, Enum):
    """L4 测量的物理判据结论（宪法 Principle I 的收口依据）。"""

    COLLISION = "collision"
    """位移曲线存在冲击型转折 **且** 间隙归零。"""

    NEAR_MISS = "near_miss"
    """间隙未归零但急剧缩小。"""

    NORMAL = "normal"
    """平滑无突变。"""


class Measurement(BaseModel):
    """L4 定量测量结果——不依赖模型口供的硬数据。"""

    model_config = ConfigDict(extra="forbid")

    method: str = Field(description="phase_correlate | template_match | gap_scan")
    verdict: MeasurementVerdict
    dx_series: list[float] = Field(default_factory=list)
    """逐帧位移/相对位移序列（像素）。"""
    gap_series: list[float] = Field(default_factory=list)
    """间隙-时间曲线（像素）。"""
    gap_px_end: float | None = None
    """终点间隙（像素）；≈0 表示归零。"""
    impact_detected: bool = False
    """位移曲线是否检出冲击型转折。"""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    notes: str = ""

    @property
    def is_decisive(self) -> bool:
        """测量是否给出了可用结论（有曲线或终值）。"""
        return bool(self.dx_series or self.gap_series) or self.gap_px_end is not None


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
                f"实体描述必须用'方位+颜色+车型/类别'锚定，禁止裸指代；"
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
        """三元组是否齐备。"""
        return bool(self.frames) and self.measurement is not None and bool(self.model_quotes)

    @property
    def missing_parts(self) -> list[str]:
        parts: list[str] = []
        if not self.frames:
            parts.append("frames")
        if self.measurement is None:
            parts.append("measurement")
        if not self.model_quotes:
            parts.append("model_quotes")
        return parts
