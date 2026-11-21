"""TaskContract extraction plus legacy NLU compatibility facts.

The session-facing API in this module extracts only the user's goal, scope,
hard constraints, preferences, requested deliveries and evidence strictness.
It never returns a tool sequence, executor or execution path; those decisions
belong to the model-led investigation loop.

The small boolean helpers at the bottom are compatibility shims for the legacy
033 dispatcher.  They are not used by :func:`extract_task_contract` and must not
be used as a session planner.  Keeping them here avoids changing the legacy
callers while 043 is still offline-only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from panoptes.agent.session.contracts import (
    AwareDatetime,
    BudgetUsage,
    DeliveryRequirement,
    EvidencePolicy,
    Goal,
    HardConstraint,
    Preferences,
    Scope,
    SessionContractModel,
    TaskContract,
)

class TaskContractExtraction(SessionContractModel):
    """The complete, path-free semantic output accepted from an NLU provider.

    Identity, ownership, revision and timestamps are supplied by the trusted
    session adapter rather than generated from untrusted natural language.
    ``extra=forbid`` rejects attempted ``ops``, ``path``, ``tools``,
    ``executor``, ``route`` and ``fixed_steps`` side channels.
    """

    goal: Goal
    scope: Scope
    hard_constraints: tuple[HardConstraint, ...] = ()
    preferences: Preferences
    delivery_requirements: tuple[DeliveryRequirement, ...] = ()
    evidence_policy: EvidencePolicy


def extract_task_contract(
    extraction: TaskContractExtraction | Mapping[str, Any],
    *,
    task_contract_id: str,
    investigation_id: str,
    tenant_id: str,
    user_id: str,
    as_of: AwareDatetime,
    revision: int = 1,
    supersedes: Sequence[str] = (),
    status: Literal["draft", "active", "superseded", "fulfilled", "blocked", "cancelled"] = "draft",
    created_by: Literal["user", "system", "reviewer"] = "system",
    created_at: AwareDatetime | None = None,
    budget_limits: BudgetUsage | None = None,
) -> TaskContract:
    """Validate NLU facts and assemble an immutable :class:`TaskContract`.

    This function deliberately performs no tool selection and emits no budget-
    derived execution route.  Budget limits remain nullable TaskContract facts;
    they are not converted into an operation list.
    """

    facts = (
        extraction
        if isinstance(extraction, TaskContractExtraction)
        else TaskContractExtraction.model_validate(extraction)
    )
    return TaskContract(
        task_contract_id=task_contract_id,
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        revision=revision,
        supersedes=tuple(supersedes),
        as_of=as_of,
        goal=facts.goal,
        scope=facts.scope,
        hard_constraints=facts.hard_constraints,
        preferences=facts.preferences,
        evidence_policy=facts.evidence_policy,
        delivery_requirements=facts.delivery_requirements,
        budget_limits=budget_limits or BudgetUsage(),
        status=status,
        created_by=created_by,
        created_at=created_at or as_of,
    )


# ---------------------------------------------------------------------------
# Legacy 033 compatibility only.  No session code should consume these facts as
# an execution plan.  They remain until the separately scoped dispatcher work.
# ---------------------------------------------------------------------------

#: 显式深析措辞。
DEEP_KEYWORDS = (
    "深度分析", "全流程", "完整报告",
    "deep analysis", "full analysis", "deep-dive",
)

#: 只问视频元数据（不需要看画面）的措辞。
METADATA_TERMS = (
    "时长", "多长", "分辨率", "摄像头", "地点", "帧率", "什么时候拍",
    "duration", "resolution", "camera", "location", "when was",
)

#: 明确要"产物/任务"而不是"回答问题"的措辞。
REPORT_TERMS = (
    "报告", "简报", "全流程", "完整报告", "提交分析", "发起分析", "导出",
    "report", "dossier", "export", "full analysis",
)

#: 开放问题里"事件词"的那一半。
#: 052 D8a：补齐公共安全常见同义词（车祸/暴力/持刀/伤人/打人/群殴/袭击/抢劫/坠落/
#: 人流/客流 及英文对应），只增不改不删（extend-never-rename）——"有没有车祸/暴力"
#: 与"有没有撞车/打架"此前走不同路径。
EVENT_TERMS = (
    "事故", "碰撞", "追尾", "撞车", "撞人", "相撞", "刮蹭", "剐蹭", "翻车", "侧翻",
    "摔倒", "倒地", "跌倒", "闯入", "侵入", "横穿", "进入轨道", "上轨道",
    "打架", "斗殴", "火灾", "冒烟", "起火", "异常", "危险", "违规", "逆行",
    "抛洒", "遗撒", "遗留物", "拥堵", "滞留", "积水", "塌方",
    "车祸", "暴力", "持刀", "伤人", "打人", "群殴", "袭击", "抢劫", "坠落",
    "人流", "客流",
    "accident", "collision", "crash", "intrusion", "trespass", "fall", "fight", "fire",
    "car accident", "violence", "armed with", "knife", "assault", "attack", "robbery",
    "brawl", "fall from height", "crowd flow", "passenger flow",
)

#: 开放问题里"开放问法"的那一半。
OPEN_PATTERNS = (
    "有没有", "是否有", "是否发生", "有没有发生", "是否出现", "到底", "检查", "排查",
    "发生了什么", "什么问题", "什么异常", "有没有人", "有没有车", "有无",
    "is there", "did anything", "any accident", "check for", "any anomaly",
)


def requests_pipeline(question: str) -> bool:
    """是否在措辞里明确要"全流程/深度分析/完整报告"。"""
    low = str(question or "").lower()
    return any(keyword in low for keyword in DEEP_KEYWORDS)


def asks_metadata(question: str, targets: Sequence[str] | None = None) -> bool:
    """问题是否只涉及视频元数据（不需要看画面）。"""
    text = (" ".join(str(item) for item in (targets or ())) + " " + str(question or "")).lower()
    return any(term in text for term in METADATA_TERMS)


def requests_report(question: str) -> bool:
    """是否明确要"报告/全流程/导出"这类产物，而不是回答问题。"""
    return any(term in str(question or "").lower() for term in REPORT_TERMS)


def mentions_event(question: str) -> bool:
    """句子里是否出现事件词（不判断是否"开放问法"）。"""
    query = str(question or "").lower()
    return any(term in query for term in EVENT_TERMS)


def asks_open_question(text: str, *, intent: str, general_question: bool,
                       metadata_question: bool) -> bool:
    """开放问法（有没有/到底/检查…）是否指向一次"先看看"的取证。"""
    query = str(text or "").lower()
    if not query or general_question or metadata_question:
        return False
    if not any(term in query for term in EVENT_TERMS):
        return False
    return (any(pattern in query for pattern in OPEN_PATTERNS)
            or str(intent or "") == "analyze")


__all__ = [
    "DEEP_KEYWORDS",
    "EVENT_TERMS",
    "METADATA_TERMS",
    "OPEN_PATTERNS",
    "REPORT_TERMS",
    "TaskContractExtraction",
    "asks_metadata",
    "asks_open_question",
    "extract_task_contract",
    "mentions_event",
    "requests_pipeline",
    "requests_report",
]
