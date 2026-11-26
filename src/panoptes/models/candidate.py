"""窗口、候选、注意力阶梯与 Gap 触发器模型。"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class WindowKind(str, Enum):
    """窗口在初筛中的角色。"""

    HIT = "hit"
    """模型判为"有事件"的命中窗。"""

    MISS = "miss"
    """模型判为"无事件"的未命中窗。"""

    CONTROL = "control"
    """对照窗——用于标定本条视频的假阳率基线（宪法 Principle VI）。"""


class CandidateSource(str, Enum):
    """候选的来源。免费信号来源的候选**不带定性**（宪法 Principle II）。"""

    FREE_SIGNAL = "free_signal"
    MODEL_SWEEP = "model_sweep"
    SECOND_PASS = "second_pass"
    TRIAGE = "triage"
    """初筛"可疑但未定性"：模型判无异常，但动态描述里出现接触/急刹/遮挡等线索。

    人看监控不会把"这一眼没看清"当成"没事"；低帧率初筛的 False 只代表
    "这一档看不出来"，必须交给更高密度的一档复核（2026-11-02 实测：
    42.58s 追尾在 2fps 初筛被判无异常，冷跑 17/17 窗全 False）。"""


class LadderLevel(str, Enum):
    """成本有序注意力阶梯（宪法 Principle III）。升级必须逐级，不得跳档。"""

    L0 = "L0"
    """免费信号：帧差、运动统计、规则。零 token，永远先跑。"""

    L1 = "L1"
    """粗筛：低分辨率 + 低 fps + 紧凑提示词（V-sweep）。召回优先。"""

    L2 = "L2"
    """聚焦审问：中分辨率 + 高 fps + 专用提示词（V-gap）。"""

    L3A = "L3a"
    """注意力引导·源重采样：ROI 裁切放大（受源分辨率上限约束）。"""

    L3B = "L3b"
    """注意力引导·超分：super-resolution 后再审。"""

    L3C = "L3c"
    """注意力引导·视觉提示增强：检测/分割框叠加后再问。"""

    L4 = "L4"
    """定量测量：位移/间距/姿态曲线。零 token 最终裁决。"""


# 阶梯顺序——升级校验用；L3b/L3c 同属 L3 层的不同手段，可并列选用。
LADDER_ORDER: list[LadderLevel] = [
    LadderLevel.L0,
    LadderLevel.L1,
    LadderLevel.L2,
    LadderLevel.L3A,
    LadderLevel.L3B,
    LadderLevel.L3C,
    LadderLevel.L4,
]


class GapTrigger(str, Enum):
    """升级触发器：什么信号触发升档、升到哪档（设计文档 §2.3 表）。"""

    SIGNAL_DISAGREEMENT = "signal_disagreement"
    """快慢信号结论分歧 → L2。"""

    LOW_CONFIDENCE = "low_confidence"
    """置信度低于阈值 → L2。"""

    PARSE_FAILED = "parse_failed"
    """输出截断/解析失败 → L2。"""

    ENTITY_UNCLEAR = "entity_unclear"
    """实体归属不清 → L2 + 实体锚定复核。"""

    GAP_APPROACHING_ZERO = "gap_approaching_zero"
    """间隙趋零但未判定 → L3a + L4。"""

    MOTION_SPIKE = "motion_spike"
    """L0 强突变与模型窗口分歧（模型判无异常、帧差却有显著变化）→ L3a + L4。

    小目标/背景里的事故在低分辨率滑窗里经常被前景人物吸走注意力，模型判"无异常"；
    但零 token 的帧差已经标出了真实运动突变。此时不能由模型单方面否决，必须让
    确定性测量对候选窗做收口（宪法 Principle I：测量优先于口供）。
    """

    OVERLAP_AMBIGUITY = "overlap_ambiguity"
    """画面重叠歧义（教训 11）→ L3a → L3c + L4。"""

    SMALL_TARGET_CROWDED = "small_target_crowded"
    """小目标 + 拥挤/低分辨率画面 → L3b/L3c。"""

    ARTIFACT_SUSPECTED = "artifact_suspected"
    """伪影嫌疑（静态反光/水印类）→ 降档排除 + 报告标注。"""

    USER_STRICTNESS = "user_strictness"
    """用户声明高严格度 → 全线阈值收紧一档。"""


#: 每个 Gap 触发器对应的目标档位（升级决策必须落在这些档位上，不得跳档）
TRIGGER_TARGET: dict[GapTrigger, LadderLevel] = {
    GapTrigger.SIGNAL_DISAGREEMENT: LadderLevel.L2,
    GapTrigger.LOW_CONFIDENCE: LadderLevel.L2,
    GapTrigger.PARSE_FAILED: LadderLevel.L2,
    GapTrigger.ENTITY_UNCLEAR: LadderLevel.L2,
    GapTrigger.GAP_APPROACHING_ZERO: LadderLevel.L3A,
    GapTrigger.MOTION_SPIKE: LadderLevel.L3A,
    GapTrigger.OVERLAP_AMBIGUITY: LadderLevel.L3C,
    GapTrigger.SMALL_TARGET_CROWDED: LadderLevel.L3C,
    GapTrigger.ARTIFACT_SUSPECTED: LadderLevel.L0,
    GapTrigger.USER_STRICTNESS: LadderLevel.L2,
}


class Window(BaseModel):
    """一次抽帧与模型调用的时间单元。"""

    model_config = ConfigDict(extra="forbid")

    t_start: float = Field(ge=0.0)
    t_end: float = Field(gt=0.0)
    kind: WindowKind = WindowKind.MISS
    verdict: bool | None = None
    """模型判定：True=有事件 / False=无事件 / None=未判或解析失败。"""

    parse_failed: bool = False
    """解析失败必须与"无事件"区分（宪法 Principle V）。"""

    text: str = ""
    latency_s: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    from_cache: bool = False
    fps: int = 0
    prompt_version: str = ""

    control_role: str = ""
    """对照窗角色，三态之一：

    - `"negative"`：**阴性对照**——把模型判为"无事件"的窗口用 P1 配置复跑，
      用来标定本条视频的假阳率基线；
    - `"positive"`：**阳性对照**——把最强命中窗用 P2 配置复跑，用来证明"这一档配置
      在本视频上确实抓得住"（无外部真值时的**代理**对照，note 里如实标注）；
    - `""`：非对照窗。

    为什么单独有这个字段（而不是靠 `kind` 推）：`kind=CONTROL` 只说明"这是对照窗"，
    但两类对照的**用途与读法完全相反**——阴性对照用来算假阳率，阳性对照用来算有效性；
    早先靠 `kind=MISS` 统计阴性对照数量的做法，在实现把对照窗标成 `CONTROL` 之后
    永远数出 0，于是报告会写"（0 个阴性对照窗）"、`valid` 恒为 False——**报告说了假话**。
    角色必须显式记录，不能被推断。
    """

    @property
    def duration_s(self) -> float:
        return max(0.0, self.t_end - self.t_start)

    @property
    def is_control(self) -> bool:
        return self.kind is WindowKind.CONTROL


class Candidate(BaseModel):
    """待查时刻/区间（由免费信号或模型初筛产出）。"""

    model_config = ConfigDict(extra="forbid")

    t_start: float = Field(ge=0.0)
    t_end: float = Field(gt=0.0)
    source: CandidateSource
    dynamics: str = ""
    """关键动态描述。免费信号来源时只描述"哪里变了"，不含定性。"""

    decision: str | None = None
    """三选一：escalate | near_miss | reject。"""

    reject_reason: str = ""
    trigger: GapTrigger | None = None
    target_level: LadderLevel | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    artifact_suspected: bool = False
    motion_strength: float = Field(default=0.0, ge=0.0)
    """候选窗内 L0 突变峰值（免费信号原始强度）。仅免费信号候选会填。

    用途：P2 在模型判"无异常"时判断是否存在足以要求测量收口的运动证据，
    避免背景/小目标事故被低分辨率滑窗单方面否决。
    """

    @property
    def center_s(self) -> float:
        return (self.t_start + self.t_end) / 2.0

    def upgrade_is_legal(self) -> bool:
        """升级目标必须与触发器规定一致（不跳档、不越档）。"""
        if self.trigger is None or self.target_level is None:
            return True
        return TRIGGER_TARGET[self.trigger] is self.target_level


class ControlWindowResult(BaseModel):
    """对照窗结果与由此标定的假阳率基线（宪法 Principle VI）。"""

    model_config = ConfigDict(extra="forbid")

    windows: list[Window] = Field(default_factory=list)
    false_positive_baseline: float = Field(default=0.0, ge=0.0, le=1.0)
    """未命中对照窗中被判为"有事件"的比例——本条视频的假阳率基线。"""

    positive_control_passed: bool | None = None
    """已知命中窗在本档配置下是否仍被检出——"该档配置有效"的证明。"""

    positive_control_note: str = ""
    """阳性对照的说明（含"代理对照"的如实标注：无外部真值时用最强命中窗替代）。"""

    notes: list[str] = Field(default_factory=list)

    @property
    def negative_control_windows(self) -> list[Window]:
        """阴性对照窗（假阳率基线的样本）。"""
        return [w for w in self.windows if w.control_role == "negative"]

    @property
    def negative_control_count(self) -> int:
        return len(self.negative_control_windows)

    @property
    def positive_control_window(self) -> Window | None:
        """阳性对照窗（代理对照的那一次复跑）。"""
        for w in self.windows:
            if w.control_role == "positive":
                return w
        return None

    @property
    def valid(self) -> bool:
        """至少 2 个阴性对照窗（FR-009 / SC-005）。

        判据只看**真的跑过的阴性对照**——对照窗不足以支撑"未检出"结论时，
        界面的"未检出"必须附带"配置有效性证明缺失"（宪法 Principle VI）。
        """
        return self.negative_control_count >= 2
