"""工具规格目录与角色装配表（spec 002 FR-042/043）。

这份目录是**唯一事实来源**：任何工具必须先在这里声明，才可能出现在某个角色的
可用能力里。它刻意不依赖 DB / FastAPI，引擎子进程与 API 进程都能安全导入。

三条纪律写在类型里，而不是靠评审记得：
- `cost` 只有 ``zero_token`` / ``model`` 两类——免费信号工具（L0/L4）永远是前者；
- `boundary` 必填——工具描述必须告诉模型"它不能做什么"（宪法 Principle II）；
- `write=True` 的工具永远不能被 ReAct 直接执行（FR-052），策略层会拒绝。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

ZERO_TOKEN = "zero_token"
MODEL = "model"


@dataclass(frozen=True)
class ToolSpec:
    """一个可被模型调用的工具规格。"""

    name: str
    description: str
    boundary: str
    cost: str = ZERO_TOKEN
    stage: str = "-"
    tier: str = "-"
    idempotent: bool = True
    write: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class RoleMeta:
    """角色身份与职责；`status` 如实标记实现了多少。"""

    id: str
    name_zh: str
    name_en: str
    responsibility_zh: str
    responsibility_en: str
    status: str = "active"  # active | partial | assembly_only
    model_tier: str = "fast"


_READ_ONLY = "Read-only. Scoped to tenant_id + user_id; never returns credentials or internal paths."

TOOL_SPECS: dict[str, ToolSpec] = {
    # -- 对话助手（已实现）--------------------------------------------------
    "get_conversation_context": ToolSpec(
        name="get_conversation_context",
        description=(
            "Return the task/video/event ids bound to the current chat page. Call this first "
            "when the user says 'this task' / '这个任务' and no id is obvious."
        ),
        boundary=_READ_ONLY + " Conversation context is client-supplied and may be empty.",
    ),
    "get_task_status": ToolSpec(
        name="get_task_status",
        description=(
            "Return factual status, stage, progress, elapsed time and token/call cost of one "
            "task. If task_id is omitted, use the task bound to this conversation, else the "
            "user's latest task. Never invent status or numbers."
        ),
        boundary=_READ_ONLY + " A task error is reported as task_error, not as a tool failure.",
    ),
    "get_task_events": ToolSpec(
        name="get_task_events",
        description=(
            "Return the candidate events of a task: time window, severity, confidence, state, "
            "evidence completeness, rationale, guidance, entities and measurement. If task_id "
            "is omitted, use the task bound to this conversation."
        ),
        boundary=_READ_ONLY + " Candidate events are not confirmed accidents.",
    ),
    "get_task_report": ToolSpec(
        name="get_task_report",
        description=(
            "Return the report text of a task (truncated). Use for questions about conclusions, "
            "limitations or report contents. If task_id is omitted, use the current task."
        ),
        boundary=_READ_ONLY + " Never present a truncated report as complete.",
    ),
    "list_my_videos": ToolSpec(
        name="list_my_videos",
        description=(
            "List the current user's videos (id, name, duration, size, task count). Use when the "
            "user asks what they uploaded or which video can be analyzed."
        ),
        boundary=_READ_ONLY,
    ),
    "list_my_tasks": ToolSpec(
        name="list_my_tasks",
        description=(
            "List the current user's recent analysis tasks (id, video name, status, mode, pack). "
            "Use when the user asks what has been analyzed or which task to open."
        ),
        boundary=_READ_ONLY,
    ),
    "list_scenario_packs": ToolSpec(
        name="list_scenario_packs",
        description=(
            "List the available scenario packs (id, version, bilingual name, event count). Use "
            "for questions about what the platform can inspect."
        ),
        boundary=_READ_ONLY,
    ),
    "inspect_evidence_frame": ToolSpec(
        name="inspect_evidence_frame",
        description=(
            "Run OCR + visual question answering on one evidence frame of a task. Use when the "
            "user asks what text, sign, vehicle, person or road marking is visible in a frame. "
            "Only available when the selected model profile supports image input; if unavailable, "
            "say so instead of guessing. Args: frame (file name from get_task_events frames), "
            "question, task_id (optional)."
        ),
        boundary=(
            "Reads one frame under this task's frames/ directory only. This is a single-frame "
            "observation, not an accident conclusion; it never overrides L4 measurement."
        ),
        cost=MODEL,
        stage="P5",
        tier="L2",
        idempotent=False,
    ),
    # -- Opsis（阶段内决策；本迭代只接 P2）---------------------------------
    "get_pack_policy": ToolSpec(
        name="get_pack_policy",
        description=(
            "Return the scenario pack id/version, thresholds, strictness and enabled event types "
            "for the current run. Use it to reason about what counts as low confidence or a "
            "near miss. It returns configuration, not evidence."
        ),
        boundary="Configuration only. It must not be used to invent candidate evidence.",
        stage="P0",
    ),
    "get_budget_state": ToolSpec(
        name="get_budget_state",
        description=(
            "Return calls used, call budget, input tokens used, token budget and the fixed "
            "degradation chain. Use it to avoid decisions that cannot be afforded."
        ),
        boundary="Accounting only; it does not grant extra budget.",
    ),
    "get_p2_evidence": ToolSpec(
        name="get_p2_evidence",
        description=(
            "Return every P2 candidate with its window, model verdict, confidence, dynamics, "
            "entities, Gap triggers, target attention tier, default rule decision and the set of "
            "decisions the harness will accept. Call this before deciding."
        ),
        boundary=(
            "Returns candidate evidence produced by P1/L0 and the P2 window call. It only yields "
            "candidates and supporting facts; it never declares an accident and never replaces "
            "L4 measurement. Overlap is not contact."
        ),
        stage="P2",
        tier="L2",
    ),
    "get_l0_signals": ToolSpec(
        name="get_l0_signals",
        description=(
            "Return the zero-token L0 free-signal summary for this run: full-duration "
            "coverage, motion energy and the strongest spike timestamps. Use it to judge "
            "whether a candidate has supporting motion evidence."
        ),
        boundary=(
            "Free signal only: it yields candidates and corroboration, never an event "
            "classification. It does not replace P2 model reading or L4 measurement. "
            "Overlap is not contact."
        ),
        stage="P1",
        tier="L0",
    ),
    "measure_candidate": ToolSpec(
        name="measure_candidate",
        description=(
            "Run the zero-token L4 quantitative measurement for one candidate window "
            "(displacement, relative motion, gap series) and return the measurement verdict."
        ),
        boundary=(
            "Measurement only. A collision may be confirmed only when the gap reaches zero "
            "and an impact turn is present; otherwise the candidate stays 'suspected'. "
            "This tool never classifies an event by itself and never overrides P2 evidence."
        ),
        stage="P4",
        tier="L4",
        idempotent=True,
    ),
    # -- Skopos（装配完成；数据面属 spec 004）------------------------------
    "search_videos_by_text": ToolSpec(
        name="search_videos_by_text",
        description=(
            "Search analyzed videos by a Chinese/English text query. Returns timestamp, score, "
            "source and a traceable reference per hit."
        ),
        boundary=(
            "Never fabricates hits. When the index is unavailable, returns service_unavailable, "
            "which is different from an empty result."
        ),
        cost=MODEL,
    ),
    "search_videos_by_image": ToolSpec(
        name="search_videos_by_image",
        description="Search analyzed videos by an image reference; same hit contract as text search.",
        boundary="Never fabricates hits; reports service_unavailable when the index is down.",
        cost=MODEL,
    ),
    "search_videos_by_video": ToolSpec(
        name="search_videos_by_video",
        description="Search analyzed videos by a video reference; same hit contract as text search.",
        boundary="Never fabricates hits; reports service_unavailable when the index is down.",
        cost=MODEL,
    ),
    "search_task_artifacts": ToolSpec(
        name="search_task_artifacts",
        description=(
            "Search inside one task's analysis artifacts (events, evidence, report) by query."
        ),
        boundary="Scoped to one task owned by the caller; never crosses tenant/user boundaries.",
        cost=MODEL,
    ),
    # -- Aletheia / Noesis（只读工具；既有范式衔接）------------------------
    "get_event_evidence": ToolSpec(
        name="get_event_evidence",
        description=(
            "Return one event's evidence triple (frames, measurement, model quotes), its current "
            "state and any second-opinion record. Use before reviewing an event."
        ),
        boundary=_READ_ONLY + " Evidence is presented as-is; no conclusion is added.",
        stage="P5",
    ),
    "get_report_facts": ToolSpec(
        name="get_report_facts",
        description=(
            "Return the structured facts behind a report: events, limitations, cost parameters, "
            "prompt version and pack id. Use to check that a report statement is traceable."
        ),
        boundary=_READ_ONLY + " Untraceable statements must not be emitted.",
        stage="P6",
    ),
}


ROLE_META: dict[str, RoleMeta] = {
    "assistant": RoleMeta(
        id="assistant",
        name_zh="平台助手",
        name_en="Platform Assistant",
        responsibility_zh="对话式查询任务、视频、事件、报告与场景包；只读。",
        responsibility_en="Conversational read-only access to tasks, videos, events and reports.",
        status="active",
    ),
    "opsis": RoleMeta(
        id="opsis",
        name_zh="Opsis · 深度分析",
        name_en="Opsis · Deep Analysis",
        responsibility_zh="P0–P6 阶段内裁决；本迭代接入 P2 三选一决策。",
        responsibility_en="In-stage decisions for P0–P6; this iteration wires P2 triage.",
        status="partial",
    ),
    "skopos": RoleMeta(
        id="skopos",
        name_zh="Skopos · 检索",
        name_en="Skopos · Retrieval",
        responsibility_zh="四类检索的工具装配；索引数据面待 spec 004。",
        responsibility_en="Tool assembly for four retrieval modes; data plane is spec 004.",
        status="assembly_only",
    ),
    "aletheia": RoleMeta(
        id="aletheia",
        name_zh="Aletheia · 第二意见",
        name_en="Aletheia · Second Opinion",
        responsibility_zh="事件证据读取与第二意见衔接；复核调用仍走既有 Verifier。",
        responsibility_en="Event evidence reading for second opinions; reviews use the existing Verifier.",
        status="assembly_only",
    ),
    "noesis": RoleMeta(
        id="noesis",
        name_zh="Noesis · 报告洞察",
        name_en="Noesis · Report Insight",
        responsibility_zh="报告事实读取与可回溯性检查；出稿仍走 P6。",
        responsibility_en="Report-fact reading for traceability checks; publishing stays in P6.",
        status="assembly_only",
    ),
}


ROLE_TOOLS: dict[str, tuple[str, ...]] = {
    "assistant": (
        "get_conversation_context",
        "get_task_status",
        "get_task_events",
        "get_task_report",
        "list_my_videos",
        "list_my_tasks",
        "list_scenario_packs",
        "inspect_evidence_frame",
    ),
    "opsis": ("get_pack_policy", "get_budget_state", "get_l0_signals",
              "get_p2_evidence"),
    "skopos": (
        "search_videos_by_text",
        "search_videos_by_image",
        "search_videos_by_video",
        "search_task_artifacts",
    ),
    "aletheia": ("get_event_evidence",),
    "noesis": ("get_report_facts",),
}
