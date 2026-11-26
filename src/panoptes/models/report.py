"""报告模型：六章固定结构 + 降级记录 + 已知局限 + 双语。

章节固定（宪法 Principle V + 设计文档 §6.2）：执行摘要 / 事件时间线 /
逐事件证据链 / 已知局限 / 参数与成本 / 人工复核建议。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .budget import BudgetLedger
from .candidate import ControlWindowResult
from .event import Event
from .profile import AnalysisPlan, VideoProfile

#: 报告章节的固定顺序（渲染与校验共用）：(key, 中文标题, 英文标题)
REPORT_SECTIONS: list[tuple[str, str, str]] = [
    ("executive_summary", "执行摘要", "Executive Summary"),
    ("timeline", "事件时间线", "Event Timeline"),
    ("evidence_chains", "逐事件证据链", "Per-Event Evidence Chains"),
    ("limitations", "已知局限", "Known Limitations"),
    ("params_and_cost", "参数与成本", "Parameters & Cost"),
    ("human_review", "人工复核建议", "Human Review Recommendations"),
]


class ReportEventType(BaseModel):
    """报告里"本次检查范围"的一项：名称来自场景包，报告层不写死领域词汇。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    name_zh: str
    name_en: str
    label: str = ""


class RunStats(BaseModel):
    """运行级统计（可观测性：FR-049）。"""

    model_config = ConfigDict(extra="forbid")

    stage_durations_s: dict[str, float] = Field(default_factory=dict)
    total_duration_s: float = 0.0
    """已注册阶段合计；不包含未分阶段的进程启动/最终序列化开销。"""

    end_to_end_s: float | None = None
    """引擎墙钟端到端耗时（从 run_analysis 入口到产物落盘）。

    旧产物没有这个字段；报告必须回退到 `total_duration_s`，不能把阶段合计
    冒充成端到端耗时。
    """

    prompt_versions_used: list[str] = Field(default_factory=list)
    models_used: list[str] = Field(default_factory=list)
    l0_first_call_delta_s: float | None = None
    """首次模型调用相对 L0 完成的延迟——负值/None 表示 L0 未先行（SC-004）。"""

    def register_stage(self, stage: str, seconds: float) -> None:
        self.stage_durations_s[stage] = round(seconds, 3)
        self.total_duration_s = round(sum(self.stage_durations_s.values()), 3)


class Report(BaseModel):
    """六章报告的结构化对象；Markdown/HTML/中英版本共用同一份数据。"""

    model_config = ConfigDict(extra="forbid")

    lang: str = "zh"
    profile: VideoProfile
    plan: AnalysisPlan
    events: list[Event] = Field(default_factory=list)
    ledger: BudgetLedger

    limitations: list[str] = Field(default_factory=list)
    """已知局限：低置信度项、伪影嫌疑、被跳过的阶段、未完成定量验证的疑似项。"""

    control: ControlWindowResult = Field(default_factory=ControlWindowResult)
    """对照窗与假阳率基线（宪法 Principle VI）——「未检出」结论的可信度依据。"""

    human_review_suggestions: list[str] = Field(default_factory=list)
    stats: RunStats = Field(default_factory=RunStats)

    scenario_pack: str = ""
    #: 本次场景包启用的全部事件类型（名称来自场景包）。报告用它写"检查范围/未检出"，
    #: 没有事件时也能明确回答"查了哪些类型、哪些没检出"。
    checked_event_types: list[ReportEventType] = Field(default_factory=list)
    generated_at: str = ""

    @property
    def reportable_events(self) -> list[Event]:
        """可进入正文的事件——三元组证据齐备者（SC-007）。"""
        return [e for e in self.events if e.reportable]

    @property
    def non_reportable_events(self) -> list[Event]:
        """三元组不全的事件——只能进"已知局限"。"""
        return [e for e in self.events if not e.reportable]

    @property
    def suspected_events(self) -> list[Event]:
        return [e for e in self.events if e.state.value == "suspected"]

    def section_titles(self) -> list[str]:
        """按当前语言返回六章标题（双语同源，宪法 Principle IV）。"""
        idx = 1 if self.lang == "zh" else 2
        return [sec[idx] for sec in REPORT_SECTIONS]

    def section_titles_for(self, lang: str) -> list[str]:
        idx = 1 if lang == "zh" else 2
        return [sec[idx] for sec in REPORT_SECTIONS]
