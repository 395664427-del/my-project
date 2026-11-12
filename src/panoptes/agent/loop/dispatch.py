"""唯一分发入口（033 T082 / T143–T145）：`dispatch(TurnContext, Projection) -> RunPlan`。

**v3（2026-11-11）起这里不再有档位**：一轮对话的产物是**工具计划**（`tools[]` +
预算 + 确认要求 + 理由），不是"A 几"。执行器只读 `plan.tools` / `plan.cost_hint` /
`plan.requires_confirmation`，不读档位。

三条边界：

1. **输入封闭（DI-2）**：只看 `TurnContext`（问题事实/视频数/显式选择器/推理模式/
   是否有 observe agent）与 `Projection`（可用能力/覆盖/Recipe 是否就绪）；不读 DB、
   不调模型、不写状态。问题事实（意图/元数据/报告/开放问法）来自 NLU 层
   （`agent.intent` + `loop.question_facts`），本模块不持有词表。
2. **纯函数**：同一输入两次结果完全一致；不依赖时间/随机/环境。
3. **计划层降档不在本层**：A3/A4 缺 Recipe 时 `planning.plan_for` 会在计划层给
   `capability_gap`；本层只给 `recipe_gap_possible` 提示，不改工具集。

`legacy_label` 只给旧记录/旧界面读（FR-110）：它由工具集反推，是**输出标签**，
不是输入分支。新代码不得再以它为条件做执行决策。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .. import intent as intent_mod
from . import deliverables as deliverables_mod
from . import question_facts

SHADOW_VERSION = "dispatch.toolplan@2"

#: 计划里出现过的全部 op（工具名）；`RunPlan.tools[].name` 必须落在这个集合里。
OPS: tuple[str, ...] = (
    "answer.direct",
    "answer.clarify",
    "answer.compose",
    "video.metadata.read",
    "video.select_frames",
    "vlm.frame_qa",
    "retrieval.search",
    "report.read",
    "temporal.index",
    "tool.evidence_loop",
    "signal.free.l0",
    "analysis.deep",
    "evidence.bind",
    "report.compose",
    "timeline.align",
    "investigation.link",
    "dossier.compose",
)

#: 会花钱/耗时的工具（确认阈值之外的第二道判据，SC-029）。
SPEND_OPS: frozenset[str] = frozenset({"analysis.deep", "timeline.align",
                                       "signal.free.l0", "report.compose", "evidence.bind"})

#: 估算调用数达到这个阈值就要求人工确认（FR-116：按工具成本，不按档位）。
CONFIRM_CALL_THRESHOLD = 20

#: 旧界面选择器 → 工具集（兼容输入；只映射，不参与执行分支）。
_SELECTOR_OPS: dict[str, tuple[str, ...]] = {
    "A0": ("answer.direct",),
    "A1": ("retrieval.search", "answer.compose"),
    "A2": ("video.select_frames", "vlm.frame_qa", "answer.compose"),
    "A3": ("signal.free.l0", "analysis.deep", "evidence.bind", "report.compose"),
    "A4": ("timeline.align", "retrieval.search", "investigation.link", "dossier.compose"),
}

#: 计划形状 → 启发式代价（与旧 `_LEVEL_COST` 的口径一致，便于对比旧记录）。
_SHAPE_COST: dict[str, dict[str, Any]] = {
    "answer": {"calls": 0, "cost_usd": 0.0, "duration_s": 1.0, "watched_frames": 0},
    "clarify": {"calls": 0, "cost_usd": 0.0, "duration_s": 1.0, "watched_frames": 0},
    "search": {"calls": 1, "cost_usd": 0.002, "duration_s": 6.0, "watched_frames": 0},
    "observe": {"calls": 2, "cost_usd": 0.02, "duration_s": 20.0, "watched_frames": 4},
    "observe_deep": {"calls": 12, "cost_usd": 0.08, "duration_s": 180.0,
                     "watched_frames": 45},
    "loop": {"calls": 4, "cost_usd": 0.03, "duration_s": 120.0, "watched_frames": 24},
    "multi_loop": {"calls": 8, "cost_usd": 0.03, "duration_s": 180.0,
                   "watched_frames": 24},
    "pipeline": {"calls": 40, "cost_usd": 1.0, "duration_s": 600.0, "watched_frames": 0},
    "multi": {"calls": 80, "cost_usd": 3.0, "duration_s": 900.0, "watched_frames": 0},
}

#: 旧记录的标签（只用于 `legacy_label` 输出，不得作为执行条件）。
_LEGACY_BY_SHAPE: dict[str, str] = {
    "answer": "A0", "clarify": "A0", "search": "A1", "observe": "A2",
    "observe_deep": "A2", "loop": "A2", "multi_loop": "A4",
    "pipeline": "A3", "multi": "A4",
}


def _reason(code: str, zh: str, en: str) -> dict[str, str]:
    return {"reason_code": code, "zh": zh, "en": en}


@dataclass(frozen=True)
class TurnContext:
    """一轮对话里影响分发的**事实**（由调用方归一化后给入）。"""

    question: str = ""
    video_count: int = 0
    #: 旧界面的显式选择器（"A2"/"A3"/"A4"）：只映射到工具集，不参与执行分支。
    requested: str = ""
    reasoning: str = "auto"  # auto|deep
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
    agent_loop_candidate: bool | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "question", str(self.question or "")[:4000])
        object.__setattr__(self, "video_count", max(0, int(self.video_count)))
        requested = str(self.requested or "").strip().upper()
        if requested and requested not in _SELECTOR_OPS:
            raise ValueError(
                f"requested 必须是空或旧选择器之一 {tuple(_SELECTOR_OPS)}，收到 {self.requested!r}")
        object.__setattr__(self, "requested", requested)
        object.__setattr__(self, "reasoning", str(self.reasoning or "auto").lower())
        object.__setattr__(self, "task_id", str(self.task_id or ""))
        if self.has_index is not None:
            object.__setattr__(self, "has_index", bool(self.has_index))
        object.__setattr__(self, "question_type", str(self.question_type or "").strip().upper())
        if self.agent_loop_candidate is not None:
            object.__setattr__(self, "agent_loop_candidate", bool(self.agent_loop_candidate))


@dataclass(frozen=True)
class Projection:
    """能力投影（DI-2 的"可用工具目录/素材状态"部分）；只影响 ops/声明。"""

    capacities: tuple[str, ...] = ()
    coverage_level: str = ""
    recipe_available: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "capacities",
                           tuple(dict.fromkeys(str(item) for item in self.capacities if str(item))))
        object.__setattr__(self, "coverage_level", str(self.coverage_level or "").lower())


@dataclass(frozen=True)
class RunPlan:
    """一轮的工具计划（不含执行）：tools + 预算 + 确认 + 理由。"""

    tools: tuple[Mapping[str, Any], ...] = ()
    #: 用户显式要求的交付物（安全网下限；模型可追加）。见 `loop/deliverables.py`。
    outputs: tuple[str, ...] = ()
    #: 本轮启用的场景 skill（见 T157）。
    skills: tuple[str, ...] = ()
    cost_hint: Mapping[str, Any] = field(default_factory=dict)
    reasons: tuple[Mapping[str, str], ...] = ()
    requires_confirmation: bool = False
    version: str = SHADOW_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(self, "tools", tuple(dict(item) for item in self.tools))
        object.__setattr__(self, "outputs",
                           tuple(dict.fromkeys(str(item) for item in self.outputs)))
        object.__setattr__(self, "skills",
                           tuple(dict.fromkeys(str(item) for item in self.skills)))

    @property
    def ops(self) -> tuple[str, ...]:
        """工具名序列（兼容旧调用点；等价于 `tools[].name`）。"""
        return tuple(str(item.get("name") or "") for item in self.tools)

    @property
    def shape(self) -> str:
        return str((self.cost_hint or {}).get("shape") or "")

    @property
    def legacy_label(self) -> str:
        """旧标签（A0–A4）：只给旧记录/旧界面读，**不是**执行条件。"""
        return _LEGACY_BY_SHAPE.get(self.shape, "A2")

    @property
    def reason_codes(self) -> tuple[str, ...]:
        return tuple(str(item.get("reason_code") or "") for item in self.reasons)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "tools": [dict(item) for item in self.tools],
            "ops": list(self.ops),
            "outputs": list(self.outputs),
            "skills": list(self.skills),
            "cost_hint": dict(self.cost_hint),
            "reasons": [dict(item) for item in self.reasons],
            "reason_codes": list(self.reason_codes),
            "requires_confirmation": self.requires_confirmation,
            "legacy_label": self.legacy_label,
        }


def _tool(name: str, reason: Mapping[str, str]) -> dict[str, Any]:
    return {"name": name, "args": {},
            "why": {"zh": str(reason.get("zh") or ""), "en": str(reason.get("en") or "")}}


def _shape_cost(shape: str) -> dict[str, Any]:
    cost = dict(_SHAPE_COST.get(shape) or _SHAPE_COST["observe"])
    cost["shape"] = shape
    return cost


def legacy_label_for_shape(shape: str) -> str:
    """计划形状 → 旧标签；只给兼容层用。"""
    return _LEGACY_BY_SHAPE.get(str(shape), "A2")


def _intent_record(context: TurnContext):
    video_ids = [f"v{index}" for index in range(context.video_count)]
    return intent_mod.classify(
        context.question,
        context={"video_ids": video_ids, "task_id": context.task_id},
        lang=context.lang, image_count=0, prior=None,
        db=None, settings=None, box=None, allow_model=False,
    )


def _observe_ops(*, deep: bool, general: bool, metadata: bool) -> tuple[str, ...]:
    if general:
        return ("answer.direct",)
    if metadata:
        return ("video.metadata.read", "answer.direct")
    if deep:
        return ("temporal.index", "tool.evidence_loop", "answer.compose")
    return ("video.select_frames", "vlm.frame_qa", "answer.compose")


def _selector_ops(selector: str, *, deep: bool, general: bool, metadata: bool,
                  task_id: str) -> tuple[str, ...]:
    """旧选择器 → 工具集。选择器只是"用户想要哪种工具组合"的快捷方式。"""
    if selector == "A0":
        return _observe_ops(deep=False, general=general, metadata=metadata)
    if selector == "A1":
        return ("report.read", "answer.compose") if task_id else _SELECTOR_OPS["A1"]
    if selector == "A2":
        return _observe_ops(deep=deep, general=False, metadata=metadata)
    return _SELECTOR_OPS[selector]


def dispatch(context: TurnContext, projection: Projection | None = None) -> RunPlan:
    """一轮的工具计划：只读、确定性、无副作用。"""
    projection = projection or Projection()
    record = _intent_record(context)
    intent = str(record.intent or "")
    slots = record.slots
    query = str(slots.query or context.question)
    general = bool(slots.general_question)
    metadata = question_facts.asks_metadata(query, list(slots.targets or ()))
    report = question_facts.requests_report(query)
    deep = bool(slots.deep_reasoning)
    need_clarification = bool(record.need_clarification)
    scope = str(slots.scope or "")
    task_id = str(slots.task_id or context.task_id or "")
    video_count = context.video_count
    open_question = question_facts.asks_open_question(
        context.question, intent=intent, general_question=general, metadata_question=metadata)
    force_deep = bool(context.force_deep or context.reasoning == "deep")
    reasons: list[dict[str, str]] = []

    def substantive() -> bool:
        return (video_count >= 1 and len(query.strip()) >= 8
                and not general and not metadata)

    shape = "observe"
    ops: tuple[str, ...] = ()
    early = False  # 早返回分支：跳过末尾的显式选择器覆盖

    if intent == "unsupported":
        ops, shape, early = ("answer.direct",), "answer", True
        reasons.append(_reason(
            "unsupported", "请求超出平台能力范围（先说明边界）",
            "the request is outside the platform's capability boundary"))
    elif (force_deep and video_count == 1 and intent in ("observe", "analyze", "clarify")
          and not general and not metadata and not report):
        ops, shape, early = ("temporal.index", "tool.evidence_loop", "answer.compose"), \
            "observe_deep", True
        reasons.append(_reason(
            "force_deep", "用户显式选择深推理：分层时间索引 + 有界取证（仍不做事件定性）",
            "deep reasoning explicitly selected: temporal index plus a bounded evidence loop "
            "(still not an event determination)"))
    elif (intent == "clarify" or need_clarification) and not substantive():
        ops, shape, early = ("answer.clarify",), "clarify", True
        reasons.append(_reason(
            "clarify", "信息不足，先澄清（未查看视频）",
            "insufficient information; clarify first (no frames viewed)"))
    elif intent == "search":
        ops, shape = ("retrieval.search", "answer.compose"), "search"
        reasons.append(_reason(
            "search", "检索已有视频与产物，不启动深析",
            "retrieve existing videos/artifacts without deep analysis"))
    elif intent == "observe":
        if general or scope == "none":
            ops, shape = ("answer.direct",), "answer"
            reasons.append(_reason(
                "general_question", "未查看视频，基于平台能力/元数据回答",
                "answer from platform capability/metadata without viewing video"))
        elif metadata:
            ops, shape = ("video.metadata.read", "answer.direct"), "answer"
            reasons.append(_reason(
                "metadata", "只读取视频元数据，未查看画面",
                "read video metadata only; no frames viewed"))
        elif deep and video_count == 1:
            ops, shape = ("temporal.index", "tool.evidence_loop", "answer.compose"), \
                "observe_deep"
            reasons.append(_reason(
                "deep_reasoning_observe", "深推理：分层索引 + 有界取证；仍是观察档",
                "deep reasoning: temporal index plus a bounded evidence loop; still observation"))
        else:
            ops, shape = ("video.select_frames", "vlm.frame_qa", "answer.compose"), "observe"
            reasons.append(_reason(
                "observe", "只看指定帧/短片段，不做事件定性",
                "inspect specified frames/short clips only; no event determination"))
    elif intent == "compare":
        ops, shape = ("timeline.align", "retrieval.search", "investigation.link",
                      "dossier.compose"), "multi"
        reasons.append(_reason(
            "compare", "多视频/多摄像头调查需要统一时间线",
            "multi-video/multi-camera investigation needs a unified timeline"))
    elif intent == "act":
        ops, shape = ("signal.free.l0", "analysis.deep", "evidence.bind", "report.compose"), \
            "pipeline"
        reasons.append(_reason(
            "act", "写操作提案，需用户确认后执行",
            "propose a write action; execute only after confirmation"))
    elif intent == "report" and task_id:
        ops, shape = ("report.read", "answer.compose"), "search"
        reasons.append(_reason(
            "report_existing", "读取已有报告与证据，不重新分析",
            "read the existing report/evidence without re-analysis"))
    else:
        ops, shape = ("signal.free.l0", "analysis.deep", "evidence.bind", "report.compose"), \
            "pipeline"
        reasons.append(_reason(
            "analyze", "事件级判断需要 L0 + 测量 + 证据链",
            "event-level determination requires L0 + measurement + evidence chain"))

    # 旧选择器（兼容输入）：用户想指定工具组合时覆盖自动选择。A3/A4 显式请求优先于
    # 开放问题降档（宪法 IX：显式请求不能被自动规则吃掉）。
    selector = context.requested
    if not early and selector:
        override = _selector_ops(selector, deep=deep, general=general,
                                 metadata=metadata, task_id=task_id)
        if override != ops:
            ops = override
            shape = {"A0": "answer", "A1": "search", "A2": "observe_deep" if deep else "observe",
                     "A3": "pipeline", "A4": "multi"}[selector]
            reasons.append(_reason(
                "explicit_selector",
                f"用户显式选择旧选择器 {selector}（只映射到工具集，不参与执行分支）",
                f"user selected legacy selector {selector} (mapped to tools only)"))

    # 028：开放问题可把管线/多视频计划降为一次有界取证（仍如实说明只看了一部分）。
    if (context.observe_agent and shape in ("pipeline", "multi")
            and selector not in ("A3", "A4")
            and video_count == 1 and not report and context.open_exploration
            and open_question):
        ops = _observe_ops(deep=deep, general=False, metadata=False)
        shape = "observe_deep" if deep else "observe"
        reasons.append(_reason(
            "open_exploration", "开放问题：先粗看再精看；回答只作观察",
            "open question: scan then look closer; the answer stays observational"))

    # T-20261110-02：有视频就进同一条 Video Agent Loop（粗看→定位→精看）；
    # 多视频时它是同一条循环的 for-each（A4 口径），不是第二套引擎。
    # 旧 core 的等价时序：有视频进同一条循环时，**覆盖**澄清早返回（T-20261110-02
    # 修的就是"缺 targets 槽就弹回追问"）。所以这条不受 `early` 限制。
    if context.agent_loop_candidate is True:
        ops = _observe_ops(deep=deep, general=False, metadata=metadata)
        shape = "multi_loop" if video_count > 1 else "loop"
        reasons.append(_reason(
            "video_agent_loop",
            "有视频：默认同一条 Video Agent Loop（粗看→定位→精看），不按题型切换引擎",
            "video attached: the same Video Agent Loop (coarse → locate → fine), "
            "not an engine switch by question type"))

    # core 的澄清闸门：缺关键信息、问题又不成句时先追问（与旧条件一致）。
    substantive_core = video_count >= 1 and len(query.strip()) >= 8
    if ((need_clarification or intent == "clarify") and shape != "observe"
            and not substantive_core and not general
            and shape not in ("loop", "multi_loop")):
        if shape != "answer":
            ops, shape = ("answer.clarify",), "clarify"
            reasons.append(_reason(
                "clarify_gate", "缺关键信息，先追问（未查看视频）",
                "a key slot is missing; ask first (no frames viewed)"))

    # 投影只影响工具集/声明：有索引就先把检索放进计划，没有就不声称先检索。
    if shape in ("pipeline", "multi"):
        indexed = projection.coverage_level in ("indexed", "sampled")
        has = "retrieval.search" in ops
        if indexed and not has:
            ops = ("retrieval.search", *ops)
        elif not indexed and has:
            ops = tuple(op for op in ops if op != "retrieval.search")
            reasons.append(_reason(
                "index_missing", "没有可用索引：本轮不声称先检索",
                "no usable index: the plan does not claim retrieval first"))
    if shape in ("pipeline", "multi") and not projection.recipe_available:
        reasons.append(_reason(
            "recipe_gap_possible",
            "投影显示 Recipe 未就绪：计划层可能按 capability_gap 降为单轮观察（本层不改工具集）",
            "projection says the recipe is not ready: the plan layer may fall back to a single "
            "observation pass via capability_gap (this layer does not change the tools)"))
    if shape in ("observe", "observe_deep", "loop", "multi_loop", "pipeline", "multi") \
            and projection.capacities and "vision" not in projection.capacities:
        reasons.append(_reason(
            "vision_missing", "视觉能力不可用：画面观察将标未完成",
            "vision is unavailable: frame observation will be marked incomplete"))

    # T086：没有分段索引 + "某实体何时出现"（T2）时，先用单轮观察，不硬做管线。
    if (shape in ("pipeline", "multi") and context.has_index is False
            and context.question_type == "T2" and video_count == 1):
        ops = _observe_ops(deep=deep, general=False, metadata=False)
        shape = "observe_deep" if deep else "observe"
        reasons.append(_reason(
            "capability_gap_downgrade",
            "该视频还没有分段索引：本轮降为单轮抽帧观察",
            "no segment index for this video: downgraded to a single observation pass"))

    cost = _shape_cost(shape)
    requires_confirmation = (cost["calls"] >= CONFIRM_CALL_THRESHOLD
                             or bool(set(ops) & SPEND_OPS and cost["calls"] >= 1
                                     and shape in ("pipeline", "multi")))
    tools = tuple(_tool(op, dict(reasons[0]) if reasons else {}) for op in ops)
    return RunPlan(
        tools=tools,
        outputs=deliverables_mod.requested(context.question),
        cost_hint=cost,
        reasons=tuple(reasons),
        requires_confirmation=requires_confirmation,
    )


#: 不一致分类（旧影子对比脚本用；集合必须覆盖所有取值）。
MISMATCH_CATEGORIES: tuple[str, ...] = (
    "explicit_selector_priority",
    "deep_priority",
    "clarify_gate",
    "metadata_question",
    "general_question",
    "report_or_task",
    "open_exploration_downgrade",
    "intent_branch",
    "capability_gap_downgrade",
    "unclassified",
)


def classify_mismatch(plan_label: str, oracle_label: str, context: TurnContext) -> str:
    """旧记录对比：把两个**标签**的差异归入类别；一致返回空串。

    新代码不用它做路由；它只服务于 `scripts/dispatch_compare.py` 的历史对比。
    """
    plan = str(plan_label or "").upper()
    oracle = str(oracle_label or "").upper()
    if plan == oracle:
        return ""
    if context.requested and (plan == context.requested or oracle == context.requested):
        return "explicit_selector_priority"
    if context.reasoning == "deep" or context.force_deep:
        return "deep_priority"
    if {plan, oracle} == {"A2", "A3"} and context.observe_agent:
        return "open_exploration_downgrade"
    if (plan in ("A3", "A4") and oracle == "A2"
            and context.has_index is False and context.question_type == "T2"):
        return "capability_gap_downgrade"
    if plan == "A0" or oracle == "A0":
        return "clarify_gate"
    if plan == "A4" or oracle == "A4":
        return "report_or_task"
    return "unclassified"


__all__ = [
    "CONFIRM_CALL_THRESHOLD",
    "MISMATCH_CATEGORIES",
    "OPS",
    "Projection",
    "RunPlan",
    "SHADOW_VERSION",
    "SPEND_OPS",
    "TurnContext",
    "classify_mismatch",
    "dispatch",
    "legacy_label_for_shape",
]
