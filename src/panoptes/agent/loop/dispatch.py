"""A0–A4 唯一分发入口（033 T082 / T123 / 设计 §15 S1）：
`dispatch(TurnContext, Projection) -> RunPlan`。

**2026-11-11 已 cutover**：`agent/core.py::handle_turn` 直接调用本模块，不再自己算 level；
`planning.select_ladder` 与 core 内的开放探索降档已无调用方（T125 删除）。
本模块是**纯函数**：只读 TurnContext/Projection，不读 DB、不调模型、不写状态；
新增能力只能加入 TurnContext 的事实输入或 Projection，**不得**在这里加"问题类型 → 路径"分支。

三条边界：

1. **输入封闭（DI-2）**：只看 `TurnContext`（问题/视频数/显式档位/推理模式/是否有
   observe agent）与 `Projection`（可用能力/覆盖/Recipe 是否就绪）；不读 DB、不调模型、
   不写任何状态。意图仍由既有 L1 规则（`agent.intent.classify(..., allow_model=False)`）
   给出——影子层重写的是 **intent → level 的路由**，不是 NLU。
2. **词表单一来源**：deep 关键词、元数据词、报告词在 2026-11-11（T125）后**只在本模块
   存在一份**；`core` 通过本模块的公开函数读取，不再保留副本（旧设计让两端各持一份、
   用影子测试暴露漂移；cutover 后 dispatch 是唯一路由，重复副本只会漂移）。
   事件词/开放问法仍是本模块的副本（它们只参与"开放问题"这一条判断）。
3. **计划层降档不在本层**：A3/A4 缺 Recipe 时 `planning.plan_for` 会改 A2（执行期
   capability_gap）。影子层只给 `recipe_available` 提示（reason `recipe_gap_possible`），
   **不擅自改 level**；该降档属 T083/T086 的计划层等价重构。

`classify_mismatch(plan_level, oracle_level, context)` 给不一致分类（影子测试用），
分类集合见 `MISMATCH_CATEGORIES`。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Sequence

from .. import intent as intent_mod
from . import deliverables as deliverables_mod

LEVELS: tuple[str, ...] = ("A0", "A1", "A2", "A3", "A4")
SHADOW_VERSION = "dispatch.shadow@1"

#: 不一致分类（影子测试必须把每条不一致归入其一，不允许"未分类"）。
MISMATCH_CATEGORIES: tuple[str, ...] = (
    "explicit_level_priority",
    "deep_keyword_promotion",
    "force_deep_priority",
    "clarify_gate",
    "metadata_question",
    "general_question",
    "report_or_task",
    "open_exploration_downgrade",
    "intent_branch",
    "capability_gap_downgrade",
    "unclassified",
)

# -- 词表副本（故意独立；见模块文档第 2 条） ---------------------------
#: 显式深析措辞：`core.handle_turn` 与 `explicit_from_wording` 共用这一份。
DEEP_KEYWORDS = (
    "深度分析", "全流程", "完整报告",
    "deep analysis", "full analysis", "deep-dive",
)
#: 只问视频元数据（不需要看画面）的措辞；`agent.planning` 已不再持有副本。
METADATA_TERMS = (
    "时长", "多长", "分辨率", "摄像头", "地点", "帧率", "什么时候拍",
    "duration", "resolution", "camera", "location", "when was",
)
#: 明确要"产物/任务"而不是"回答问题"的措辞；`agent.planning` 已不再持有副本。
REPORT_TERMS = (
    "报告", "简报", "全流程", "完整报告", "提交分析", "发起分析", "导出",
    "report", "dossier", "export", "full analysis",
)
#: `core._EVENT_TERMS` 的副本（开放问题里"事件词"的那一半）。
_EVENT_TERMS = (
    "事故", "碰撞", "追尾", "撞车", "撞人", "相撞", "刮蹭", "剐蹭", "翻车", "侧翻",
    "摔倒", "倒地", "跌倒", "闯入", "侵入", "横穿", "进入轨道", "上轨道",
    "打架", "斗殴", "火灾", "冒烟", "起火", "异常", "危险", "违规", "逆行",
    "抛洒", "遗撒", "遗留物", "拥堵", "滞留", "积水", "塌方",
    "accident", "collision", "crash", "intrusion", "trespass", "fall", "fight", "fire",
)
#: `core._OPEN_PATTERNS` 的副本（开放问法的那一半）。
_OPEN_PATTERNS = (
    "有没有", "是否有", "是否发生", "有没有发生", "是否出现", "到底", "检查", "排查",
    "发生了什么", "什么问题", "什么异常", "有没有人", "有没有车", "有无",
    "is there", "did anything", "any accident", "check for", "any anomaly",
)


def _reason(code: str, zh: str, en: str) -> dict[str, str]:
    return {"reason_code": code, "zh": zh, "en": en}


@dataclass(frozen=True)
class TurnContext:
    """一轮对话里影响分发的事实（全部由调用方/既有 NLU 归一化后给入）。"""

    question: str = ""
    video_count: int = 0
    explicit_mode: str = ""
    reasoning: str = "auto"  # auto|deep（"deep" 时等价于 core 的 context.reasoning=deep）
    force_deep: bool = False
    observe_agent: bool = False
    open_exploration: bool = True
    task_id: str = ""
    lang: str = "zh"
    #: 真实运行时的分段索引可用性（None=未查询，False=没有索引）。
    has_index: bool | None = None
    #: 既有意图层给出的题型码（T1..T8）；空/NONE 表示未知，不据此降档。
    question_type: str = ""
    #: 单视频是否进同一条 Video Agent Loop（`should_use_agent_loop` 的纯函数结论）。
    #: `None` = 调用方没有判定（影子对比/离线脚本），不应用该策略。
    agent_loop_candidate: bool | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "question", str(self.question or "")[:4000])
        object.__setattr__(self, "video_count", max(0, int(self.video_count)))
        explicit = str(self.explicit_mode or "").strip().upper()
        if explicit and explicit not in LEVELS:
            raise ValueError(f"explicit_mode 必须是空或 {LEVELS}，收到 {self.explicit_mode!r}")
        object.__setattr__(self, "explicit_mode", explicit)
        object.__setattr__(self, "reasoning", str(self.reasoning or "auto").lower())
        object.__setattr__(self, "task_id", str(self.task_id or ""))
        if self.has_index is not None:
            object.__setattr__(self, "has_index", bool(self.has_index))
        object.__setattr__(self, "question_type", str(self.question_type or "").strip().upper())
        if self.agent_loop_candidate is not None:
            object.__setattr__(self, "agent_loop_candidate", bool(self.agent_loop_candidate))


@dataclass(frozen=True)
class Projection:
    """能力投影（DI-2 的"可用工具目录/素材状态"部分）；不参与 level，只影响 ops/声明。"""

    capacities: tuple[str, ...] = ()
    coverage_level: str = ""
    recipe_available: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "capacities",
                           tuple(dict.fromkeys(str(item) for item in self.capacities if str(item))))
        object.__setattr__(self, "coverage_level", str(self.coverage_level or "").lower())


@dataclass(frozen=True)
class RunPlan:
    """影子层的运行计划（level/ops/cost_hint/reasons），不含执行。"""

    level: str
    ops: tuple[str, ...] = ()
    #: v3：计划 = 工具计划。L1 阶段工具名与 `ops` 一一对应（name = op id），
    #: L2 起换成真实工具名；`args`/`why` 供执行器与轨迹使用。
    tools: tuple[Mapping[str, Any], ...] = ()
    #: v3：用户显式要求的交付物（安全网下限；模型可追加）。见 `loop/deliverables.py`。
    outputs: tuple[str, ...] = ()
    #: v3：本轮启用的场景 skill（暂空，见 T157）。
    skills: tuple[str, ...] = ()
    cost_hint: Mapping[str, Any] = field(default_factory=dict)
    reasons: tuple[Mapping[str, str], ...] = ()
    requires_confirmation: bool = False
    version: str = SHADOW_VERSION

    def __post_init__(self) -> None:
        level = str(self.level or "").upper()
        if level not in LEVELS:
            raise ValueError(f"level 必须是 {LEVELS}，收到 {self.level!r}")
        object.__setattr__(self, "level", level)
        object.__setattr__(self, "ops", tuple(str(item) for item in self.ops))
        object.__setattr__(self, "tools", tuple(dict(item) for item in self.tools))
        object.__setattr__(self, "outputs",
                           tuple(dict.fromkeys(str(item) for item in self.outputs)))
        object.__setattr__(self, "skills",
                           tuple(dict.fromkeys(str(item) for item in self.skills)))

    @property
    def reason_codes(self) -> tuple[str, ...]:
        return tuple(str(item.get("reason_code") or "") for item in self.reasons)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "level": self.level,
            "ops": list(self.ops),
            "tools": [dict(item) for item in self.tools],
            "outputs": list(self.outputs),
            "skills": list(self.skills),
            "cost_hint": dict(self.cost_hint),
            "reasons": [dict(item) for item in self.reasons],
            "reason_codes": list(self.reason_codes),
            "requires_confirmation": self.requires_confirmation,
        }


# -- 输入归一化（公开：core 也只读这里，不再各持一份词表） ----------------

def explicit_from_wording(question: str, *, video_count: int = 0,
                          reasoning: str = "auto") -> str:
    """用户措辞里的显式深析请求 → "A3"；没有就返回空串。

    与 `core.handle_turn` 的历史行为一致：只在"有视频 + 非显式 deep 模式"时生效。
    """
    if str(reasoning or "auto").lower() == "deep" or int(video_count or 0) <= 0:
        return ""
    low = str(question or "").lower()
    return "A3" if any(keyword in low for keyword in DEEP_KEYWORDS) else ""


def is_metadata_question(question: str, targets: Sequence[str] | None = None) -> bool:
    """问题是否只涉及视频元数据（不需要看画面）。"""
    text = (" ".join(str(item) for item in (targets or ())) + " " + str(question or "")).lower()
    return any(term in text for term in METADATA_TERMS)


def is_explicit_report(question: str) -> bool:
    """是否明确要"报告/全流程/导出"这类产物，而不是回答问题。"""
    return any(term in str(question or "").lower() for term in REPORT_TERMS)


def _normalized_explicit(context: TurnContext) -> tuple[str, str]:
    """显式档位 + 来源：用户给的优先；否则按深析措辞提升到 A3。"""
    if context.explicit_mode:
        return context.explicit_mode, "explicit_mode"
    wording = explicit_from_wording(context.question, video_count=context.video_count,
                                    reasoning=context.reasoning)
    if wording:
        return wording, "deep_keywords"
    return "", ""


def _is_open_question(text: str, *, intent: str, general_question: bool,
                      metadata_question: bool) -> bool:
    query = str(text or "").lower()
    if not query:
        return False
    if general_question or metadata_question:
        return False
    if not any(term in query for term in _EVENT_TERMS):
        return False
    return (any(pattern in query for pattern in _OPEN_PATTERNS)
            or str(intent or "") == "analyze")


def _intent_record(context: TurnContext):
    video_ids = [f"v{index}" for index in range(context.video_count)]
    return intent_mod.classify(
        context.question,
        context={"video_ids": video_ids, "task_id": context.task_id},
        lang=context.lang, image_count=0, prior=None,
        db=None, settings=None, box=None, allow_model=False,
    )


# -- 计划表 ------------------------------------------------------------

_LEVEL_COST: dict[str, dict[str, Any]] = {
    "A0": {"calls": 0, "cost_usd": 0.0, "duration_s": 1.0, "watched_frames": 0},
    "A1": {"calls": 1, "cost_usd": 0.002, "duration_s": 6.0, "watched_frames": 0},
    "A2": {"calls": 2, "cost_usd": 0.02, "duration_s": 20.0, "watched_frames": 4},
    "A3": {"calls": 40, "cost_usd": 1.0, "duration_s": 600.0, "watched_frames": 0},
    "A4": {"calls": 80, "cost_usd": 3.0, "duration_s": 900.0, "watched_frames": 0},
}

_DEEP_A2_COST = {"calls": 12, "cost_usd": 0.08, "duration_s": 180.0, "watched_frames": 45}


def _ops_for(level: str, *, metadata: bool, deep: bool,
             coverage: str) -> tuple[str, ...]:
    if level == "A0":
        return ("video.metadata.read", "answer.direct") if metadata else ("answer.direct",)
    if level == "A1":
        return ("retrieval.search", "answer.compose")
    if level == "A2":
        if deep:
            return ("temporal.index", "tool.evidence_loop", "answer.compose")
        return ("video.select_frames", "vlm.frame_qa", "answer.compose")
    if level == "A3":
        ops = ["retrieval.search"] if coverage in ("indexed", "sampled") else []
        return tuple(ops + ["signal.free.l0", "analysis.deep",
                            "evidence.bind", "report.compose"])
    return ("timeline.align", "retrieval.search", "investigation.link", "dossier.compose")


# -- 影子分发 ----------------------------------------------------------

def dispatch(context: TurnContext, projection: Projection | None = None) -> RunPlan:
    """影子分发：只读、确定性、无副作用。返回 `RunPlan`（不是回答、不执行任何 op）。"""
    projection = projection or Projection()
    record = _intent_record(context)
    intent = str(record.intent or "")
    general = bool(record.slots.general_question)
    metadata = is_metadata_question(str(record.slots.query or context.question),
                                    list(record.slots.targets or ()))
    report = is_explicit_report(str(record.slots.query or context.question))
    deep = bool(record.slots.deep_reasoning)
    need_clarification = bool(record.need_clarification)
    scope = str(record.slots.scope or "")
    task_id = str(record.slots.task_id or "")
    video_count = context.video_count
    open_question = _is_open_question(
        context.question, intent=intent, general_question=general,
        metadata_question=metadata)
    explicit, explicit_source = _normalized_explicit(context)
    force_deep = bool(context.force_deep or context.reasoning == "deep")
    reasons: list[dict[str, str]] = []

    def substantive() -> bool:
        query = str(record.slots.query or "").strip()
        return (video_count >= 1 and len(query) >= 8
                and not general and not metadata)

    # 顺序沿用已删除的旧路由（`planning.select_ladder`，T125）；每个分支只改 level 一次。
    early = False  # 旧路由的早返回分支语义：跳过末尾的显式档位覆盖
    if intent == "unsupported":
        level = "A0"
        early = True
        reasons.append(_reason(
            "unsupported", "请求超出平台能力范围（先说明边界）",
            "the request is outside the platform's capability boundary"))
    elif (force_deep and video_count == 1 and intent in ("observe", "analyze", "clarify")
          and not general and not metadata and not report):
        level = "A2"
        early = True
        reasons.append(_reason(
            "force_deep", "用户显式选择深推理：分层时间索引 + 有界取证（仍不做事件定性）",
            "deep reasoning explicitly selected: temporal index plus a bounded evidence loop "
            "(still not an event determination)"))
    elif (intent == "clarify" or need_clarification) and not substantive():
        level = "A0"
        early = True
        reasons.append(_reason(
            "clarify", "信息不足，先澄清（未查看视频）",
            "insufficient information; clarify first (no frames viewed)"))
    elif intent == "search":
        level = "A1"
        reasons.append(_reason(
            "search", "检索已有视频与产物，不启动深析",
            "retrieve existing videos/artifacts without deep analysis"))
    elif intent == "observe":
        if general or scope == "none":
            level = "A0"
            reasons.append(_reason(
                "general_question", "未查看视频，基于平台能力/元数据回答",
                "answer from platform capability/metadata without viewing video"))
        elif metadata:
            level = "A0"
            reasons.append(_reason(
                "metadata", "只读取视频元数据，未查看画面",
                "read video metadata only; no frames viewed"))
        elif deep and video_count == 1:
            level = "A2"
            reasons.append(_reason(
                "deep_reasoning_observe", "深推理：分层索引 + 有界取证；仍是观察档",
                "deep reasoning: temporal index plus a bounded evidence loop; still observation"))
        else:
            level = "A2"
            reasons.append(_reason(
                "observe", "只看指定帧/短片段，不做事件定性",
                "inspect specified frames/short clips only; no event determination"))
    elif intent == "compare":
        level = "A4"
        reasons.append(_reason(
            "compare", "多视频/多摄像头调查需要统一时间线",
            "multi-video/multi-camera investigation needs a unified timeline"))
    elif intent == "act":
        level = "A3"
        reasons.append(_reason(
            "act", "写操作提案，需用户确认后执行",
            "propose a write action; execute only after confirmation"))
    elif intent == "report" and task_id:
        level = "A1"
        reasons.append(_reason(
            "report_existing", "读取已有报告与证据，不重新分析",
            "read the existing report/evidence without re-analysis"))
    else:
        level = "A3"
        reasons.append(_reason(
            "analyze", "事件级判断需要 L0 + 测量 + 证据链",
            "event-level determination requires L0 + measurement + evidence chain"))

    if not early and explicit and explicit != level:
        level = explicit
        reasons.append(_reason(
            f"explicit_{explicit.lower()}",
            f"用户显式选择 {explicit} 档（覆盖自动判档）",
            f"user explicitly selected level {explicit} (overrides auto decision)"))

    # 028：开放问题可把 A3/A4 降为 A2；显式更深请求优先（宪法 IX）。
    if (context.observe_agent and level in ("A3", "A4")
            and explicit not in ("A3", "A4")
            and video_count == 1 and not report and context.open_exploration
            and open_question):
        level = "A2"
        reasons.append(_reason(
            "open_exploration", "开放问题：先粗看再精看；回答只作观察",
            "open question: scan then look closer; the answer stays observational"))

    # T-20261110-02 / T123：单视频默认进同一条 Video Agent Loop → A2 是"观察档"标签。
    # 多视频不在此列（外层 for-each 仍走 A4 计划），无视频/纯检索早已在上游分流。
    if (context.agent_loop_candidate is True and context.video_count == 1
            and level not in ("A0", "A1")):
        level = "A2"
        reasons.append(_reason(
            "video_agent_loop",
            "有视频：默认同一条 Video Agent Loop（粗看→定位→精看），不按题型切换引擎",
            "video attached: the same Video Agent Loop (coarse → locate → fine), "
            "not an engine switch by question type"))

    # core 的澄清闸门：旧路由判档之后仍可能把非 A2 的"缺信息"回答压回 A0
    # （与 handle_turn 的 `_query_substantive` 条件一致：有视频且问题 ≥8 字才放行）。
    query_text = str(record.slots.query or "").strip()
    substantive_core = video_count >= 1 and len(query_text) >= 8
    if ((need_clarification or intent == "clarify") and level != "A2"
            and not substantive_core and not general):
        if level != "A0":
            level = "A0"
            reasons.append(_reason(
                "clarify_gate", "core 澄清闸门：缺关键信息，先追问（未查看视频）",
                "core clarification gate: a key slot is missing; ask first (no frames viewed)"))

    # 投影只影响 ops/声明，不改 level（计划层降档属 T083/T086）。
    if level in ("A3", "A4") and not projection.recipe_available:
        reasons.append(_reason(
            "recipe_gap_possible",
            "投影显示 Recipe 未就绪：计划层可能按 capability_gap 改 A2（影子层不改 level）",
            "projection says the recipe is not ready: the plan layer may downgrade to A2 "
            "via capability_gap (the shadow layer does not change the level)"))
    if level in ("A2", "A3", "A4") and projection.capacities \
            and "vision" not in projection.capacities:
        reasons.append(_reason(
            "vision_missing", "视觉能力不可用：画面观察将标未完成",
            "vision is unavailable: frame observation will be marked incomplete"))

    # 深推理预算只属于「单视频 + 深推理」：多视频走 A4 外层 for-each，不用这份估值。
    # 2026-11-11 T125 对齐 cutover 前的 `select_ladder`：
    #   ① 用户显式点「深度推理」（force_deep）但问题里没有深析词 → 也按深推理估；
    #   ② 多视频的 observe 即便被意图层标了 deep，也只是普通 A2 抽样（2 次/4 帧）。
    deep_budget = force_deep or (deep and context.video_count == 1)
    cost = dict(_DEEP_A2_COST if (level == "A2" and deep_budget)
                else _LEVEL_COST[level])
    cost["level"] = level
    ops = _ops_for(level, metadata=metadata, deep=deep,
                   coverage=projection.coverage_level)
    first_reason = dict(reasons[0]) if reasons else {"zh": "", "en": ""}
    tools = tuple(
        {"name": op, "args": {},
         "why": {"zh": str(first_reason.get("zh") or ""),
                 "en": str(first_reason.get("en") or "")}}
        for op in ops)
    plan = RunPlan(
        level=level,
        ops=ops,
        tools=tools,
        outputs=deliverables_mod.requested(context.question),
        cost_hint=cost,
        reasons=tuple(reasons),
        requires_confirmation=level in ("A3", "A4"),
    )
    # T086（真实对话）：没有分段索引 + 题型是"某实体第一次/何时出现"（T2）时，
    # 既有运行时是"先单轮抽帧观察"（A2, index_missing），而不是硬做 A3 深推理。
    # 这是计划层降档的影子表达；has_index=None（未查询）时不猜、不降档。
    if (plan.level in ("A3", "A4") and context.has_index is False
            and context.question_type == "T2" and context.video_count == 1):
        plan = replace(
            plan, level="A2", requires_confirmation=False,
            reasons=(*plan.reasons, _reason(
                "capability_gap_downgrade",
                "该视频还没有分段索引：本轮降为单轮抽帧观察（A2）",
                "no segment index for this video: downgraded to a single observation pass (A2)")))
    return plan


def classify_mismatch(plan_level: str, oracle_level: str, context: TurnContext) -> str:
    """影子对比的不一致分类；一致时返回空串。分类必须落进 `MISMATCH_CATEGORIES`。"""
    plan = str(plan_level or "").upper()
    oracle = str(oracle_level or "").upper()
    if plan == oracle:
        return ""
    explicit, _ = _normalized_explicit(context)
    if explicit and ((plan == explicit) or (oracle == explicit)):
        return "explicit_level_priority"
    if context.reasoning == "deep" or context.force_deep:
        return "force_deep_priority"
    if {plan, oracle} == {"A2", "A3"} and context.observe_agent:
        return "open_exploration_downgrade"
    if {plan, oracle} == {"A2", "A3"} and context.explicit_mode == "A3":
        return "capability_gap_downgrade"
    if (plan in ("A3", "A4") and oracle == "A2"
            and context.has_index is False and context.question_type == "T2"):
        return "capability_gap_downgrade"
    if plan == "A0" or oracle == "A0":
        return "clarify_gate"
    if plan == "A4" or oracle == "A4":
        return "report_or_task"
    return "unclassified"


__all__ = [
    "LEVELS",
    "MISMATCH_CATEGORIES",
    "SHADOW_VERSION",
    "Projection",
    "RunPlan",
    "TurnContext",
    "DEEP_KEYWORDS",
    "METADATA_TERMS",
    "REPORT_TERMS",
    "classify_mismatch",
    "dispatch",
    "explicit_from_wording",
    "is_explicit_report",
    "is_metadata_question",
]
