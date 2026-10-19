"""场景包结构（宪法 Principle VII：领域差异的**唯一**合法入口）。

一个场景包 = 事件清单 + 严重度分级 + 免费信号（L0）+ 专用提示词版本 + 测量器（L4）判据
+ GT 回归集 + 升级阈值 + 双语字段。

**强制双语**（宪法 Principle IV）：`*_zh` 与 `*_en` 任一为空即校验失败——
"缺翻"必须在加载期就被拦下，而不是等用户切到英文才发现。

**extend, never rename**（宪法 Principle VII）：扩展既有包只增不改名。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EventTypeSpec(BaseModel):
    """一个事件类型的定义（含强制双语）。

    `core_type` 把领域名词映射到事件 JSON 传输层的 `type` 取值
    （设计文档 §6.1：collision | scratch | near_miss | abnormal_stop）。
    设计文档 §2.4 的"通用事件原语"机制（原语 + 行业名词映射）由 spec 006 落地；
    M1 用本字段承载映射，属**临时实现**，已在 traffic 包中登记为待演进项。
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    name_zh: str
    name_en: str
    guidance_zh: str
    guidance_en: str
    core_type: str = Field(
        default="",
        description="映射到传输层 type；留空则等于 id（要求 id 本身是核心类型）",
    )
    label: str = Field(default="event", description="event | near_miss（两级标签）")
    severity: str = Field(default="medium", description="high | medium | low")

    @model_validator(mode="after")
    def _require_bilingual(self) -> EventTypeSpec:
        missing = [
            k
            for k, v in (
                ("name_zh", self.name_zh),
                ("name_en", self.name_en),
                ("guidance_zh", self.guidance_zh),
                ("guidance_en", self.guidance_en),
            )
            if not (v or "").strip()
        ]
        if missing:
            raise ValueError(
                f"事件类型 {self.id} 双语字段缺失：{missing}"
                f"（宪法 Principle IV 硬约束：可见字符串必须中英双份）"
            )
        if self.label not in ("event", "near_miss"):
            raise ValueError(f"事件类型 {self.id} 的 label 非法：{self.label}")
        core = self.core_type or self.id
        if core not in _CORE_TYPES:
            raise ValueError(
                f"事件类型 {self.id} 的 core_type={core!r} 不是传输层核心类型之一："
                f"{sorted(_CORE_TYPES)}"
            )
        return self

    @property
    def resolved_core_type(self) -> str:
        return self.core_type or self.id


_CORE_TYPES: frozenset[str] = frozenset(
    {"collision", "scratch", "near_miss", "abnormal_stop"}
)


class FreeSignalSpec(BaseModel):
    """一个 L0/L4 免费信号的定义。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    kind: str = Field(description="frame_diff | motion_stat | rule | measure")
    description_zh: str
    description_en: str
    enabled: bool = True
    params: dict = Field(default_factory=dict)

    @model_validator(mode="after")
    def _require_bilingual(self) -> FreeSignalSpec:
        if not (self.description_zh or "").strip() or not (self.description_en or "").strip():
            raise ValueError(f"免费信号 {self.id} 的双语描述缺失（宪法 Principle IV）")
        return self


class MeasureCriteria(BaseModel):
    """L4 测量判据（宪法 Principle I 的收口规则）。"""

    model_config = ConfigDict(extra="forbid")

    gap_zero_tol: float = Field(default=2.0, ge=0.0, description="间隙归零容忍（像素）")
    impact_k: float = Field(default=3.0, gt=0.0, description="冲击转折的稳健倍数")
    impact_min_delta: float = Field(default=1.0, ge=0.0, description="冲击最小变化量（像素）")
    shrink_ratio: float = Field(default=0.5, gt=0.0, le=1.0, description="险情的最小收缩比例")


class ScenarioPack(BaseModel):
    """场景包。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    version: str
    name_zh: str
    name_en: str
    description_zh: str = ""
    description_en: str = ""

    event_types: list[EventTypeSpec]
    free_signals: list[FreeSignalSpec] = Field(default_factory=list)
    prompts: dict[str, str] = Field(default_factory=dict)
    """阶段 → 提示词带版本引用，如 {"P1": "v-sweep@1.0", "P2": "v-gap@1.1"}。"""

    measure_criteria: MeasureCriteria = Field(default_factory=MeasureCriteria)
    thresholds: dict[str, float] = Field(default_factory=dict)
    gt_ref: str = ""
    """GT 回归集引用（如 "eval/seed/gt_v2.yaml"）。"""

    domain_terms_zh: list[str] = Field(default_factory=list)
    domain_terms_en: list[str] = Field(default_factory=list)
    """注入提示词 `{domain_terms}` 的领域名词——**提示词模板保持领域无关**。"""

    anchor_terms: dict[str, list[str]] = Field(default_factory=dict)
    """扩展实体锚定词表：{"positions": [...], "colors": [...], "types": [...]}。"""

    @model_validator(mode="after")
    def _require_bilingual_and_refs(self) -> ScenarioPack:
        if not (self.name_zh or "").strip() or not (self.name_en or "").strip():
            raise ValueError(f"场景包 {self.id} 缺少双语名称（宪法 Principle IV）")
        if not self.event_types:
            raise ValueError(f"场景包 {self.id} 的事件清单为空")
        if not self.prompts.get("P1") or not self.prompts.get("P2"):
            raise ValueError(
                f"场景包 {self.id} 必须声明 P1 与 P2 的提示词版本引用"
                f"（否则无法追溯'本次用的哪一版提示词'，宪法 Principle VI）"
            )
        # 事件类型 id 唯一
        ids = [e.id for e in self.event_types]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"场景包 {self.id} 事件类型 id 重复：{dup}")
        return self

    # -- 便捷查询 ---------------------------------------------------------
    def spec_of(self, type_id: str) -> EventTypeSpec | None:
        for spec in self.event_types:
            if spec.id == type_id:
                return spec
        return None

    def domain_terms(self, lang: str = "zh") -> str:
        terms = self.domain_terms_zh if lang == "zh" else self.domain_terms_en
        if terms:
            return "、".join(terms) if lang == "zh" else ", ".join(terms)
        # 退路：用事件类型的名字（仍保持双语正确）
        return "、".join(
            (e.name_zh if lang == "zh" else e.name_en) for e in self.event_types
        )

    def label_of(self, type_id: str) -> str:
        spec = self.spec_of(type_id)
        return spec.label if spec else "event"

    def name_of(self, type_id: str, lang: str = "zh") -> str:
        spec = self.spec_of(type_id)
        if not spec:
            return type_id
        return spec.name_zh if lang == "zh" else spec.name_en

    def guidance_of(self, type_id: str, lang: str = "zh") -> str:
        spec = self.spec_of(type_id)
        if not spec:
            return ""
        return spec.guidance_zh if lang == "zh" else spec.guidance_en
