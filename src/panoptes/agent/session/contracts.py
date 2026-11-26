"""043 T010：目标约定、子目标 DAG 与验收状态的确定性模型。

本模块只描述用户目标、范围和子问题验收，不选择执行器、工具或固定步骤。
所有对象均为不可变 Pydantic 模型；状态迁移返回新 revision，旧图保持可回放。
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
InvestigationId = Annotated[str, StringConstraints(pattern=r"^inv_[A-Za-z0-9_-]+$")]
TaskContractId = Annotated[str, StringConstraints(pattern=r"^tsc_[A-Za-z0-9_-]+$")]
QuestionId = Annotated[str, StringConstraints(pattern=r"^q_[A-Za-z0-9_-]+$")]
QuestionGraphId = Annotated[str, StringConstraints(pattern=r"^qg_[A-Za-z0-9_-]+$")]
DeliveryId = Annotated[str, StringConstraints(pattern=r"^del_[A-Za-z0-9_-]+$")]
ReasonCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,63}$")]

QuestionStatus = Literal[
    "pending",
    "investigating",
    "satisfied",
    "falsified",
    "undeterminable",
    "capability_blocked",
    "cancelled",
]
TerminalQuestionStatus = Literal["satisfied", "falsified", "undeterminable"]


class IllegalTransitionError(ValueError):
    """子目标或图状态迁移违反已登记状态机。"""


class SessionContractModel(BaseModel):
    """严格、不可变且不含运行时副作用的契约基类。"""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        validate_assignment=True,
        allow_inf_nan=False,
    )


class LocalizedText(SessionContractModel):
    zh: NonEmptyStr
    en: NonEmptyStr


class Reason(SessionContractModel):
    code: ReasonCode
    text: LocalizedText
    evidence_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _unique_evidence(self) -> Reason:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("evidence_ids 不得重复")
        return self


class Goal(SessionContractModel):
    original_text: NonEmptyStr
    lang: Literal["zh", "en"]
    zh: NonEmptyStr
    en: NonEmptyStr


class Window(SessionContractModel):
    t_start: float = Field(ge=0)
    t_end: float = Field(gt=0)
    timebase_id: NonEmptyStr
    timebase_version: NonEmptyStr

    @model_validator(mode="after")
    def _ordered(self) -> Window:
        if self.t_end <= self.t_start:
            raise ValueError("Window 必须满足 0 <= t_start < t_end")
        return self


class ROI(SessionContractModel):
    kind: Literal["full_frame", "bounding_box", "polygon", "not_applicable"]
    coordinate_space: Literal[
        "normalized_xyxy",
        "pixel_xyxy",
        "normalized_polygon",
        "pixel_polygon",
        "srid",
        "not_applicable",
    ]
    bbox: tuple[float, float, float, float] | None = None
    polygon: tuple[tuple[float, float], ...] | None = None
    frame_width: int | None = Field(default=None, gt=0)
    frame_height: int | None = Field(default=None, gt=0)
    srid: int | None = Field(default=None, gt=0)
    target_entity_ids: tuple[NonEmptyStr, ...] = ()
    target_tracklet_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _shape_matches_kind(self) -> ROI:
        if self.kind == "bounding_box":
            if self.bbox is None or self.coordinate_space not in {"normalized_xyxy", "pixel_xyxy"}:
                raise ValueError("bounding_box ROI 必须带 bbox 与 xyxy 坐标基准")
            x1, y1, x2, y2 = self.bbox
            if x2 <= x1 or y2 <= y1:
                raise ValueError("ROI bbox 必须具有正面积")
        elif self.kind == "polygon":
            if (
                self.polygon is None
                or len(self.polygon) < 3
                or self.coordinate_space not in {"normalized_polygon", "pixel_polygon", "srid"}
            ):
                raise ValueError("polygon ROI 必须带至少三个点与坐标基准")
        elif self.bbox is not None or self.polygon is not None:
            raise ValueError("full_frame/not_applicable ROI 不得携带 bbox 或 polygon")
        if len(set(self.target_entity_ids)) != len(self.target_entity_ids):
            raise ValueError("target_entity_ids 不得重复")
        if len(set(self.target_tracklet_ids)) != len(self.target_tracklet_ids):
            raise ValueError("target_tracklet_ids 不得重复")
        return self


class Scope(SessionContractModel):
    source_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)
    windows: tuple[Window, ...] = Field(min_length=1)
    rois: tuple[ROI, ...] = Field(min_length=1)
    included_modalities: tuple[Literal["visual", "audio", "ocr", "asr", "metadata"], ...] = Field(
        min_length=1,
    )
    excluded_modalities: tuple[Literal["visual", "audio", "ocr", "asr", "metadata"], ...] = ()
    target_entity_ids: tuple[NonEmptyStr, ...] = ()
    target_tracklet_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _consistent_scope(self) -> Scope:
        for values, label in (
            (self.source_ids, "source_ids"),
            (self.included_modalities, "included_modalities"),
            (self.excluded_modalities, "excluded_modalities"),
            (self.target_entity_ids, "target_entity_ids"),
            (self.target_tracklet_ids, "target_tracklet_ids"),
        ):
            if len(set(values)) != len(values):
                raise ValueError(f"{label} 不得重复")
        overlap = set(self.included_modalities) & set(self.excluded_modalities)
        if overlap:
            raise ValueError(f"模态不能同时包含与排除：{sorted(overlap)}")
        return self


class HardConstraint(SessionContractModel):
    constraint_id: NonEmptyStr
    kind: Literal[
        "observation_only",
        "no_external_side_effect",
        "time_scope",
        "spatial_scope",
        "target_scope",
        "delivery_required",
        "evidence_strictness",
        "other",
    ]
    value: dict[str, Any]
    text: LocalizedText


class Preferences(SessionContractModel):
    language: Literal["zh", "en"]
    model_profile_id: NonEmptyStr
    budget_preset: Literal["fast", "standard", "thorough"]


class BudgetUsage(SessionContractModel):
    """七个成本维度；None 是未设置/未知，绝不以零代替。"""

    model_calls: float | None = Field(default=None, ge=0)
    input_tokens: float | None = Field(default=None, ge=0)
    output_tokens: float | None = Field(default=None, ge=0)
    cpu_s: float | None = Field(default=None, ge=0)
    wall_s: float | None = Field(default=None, ge=0)
    decoded_frames: float | None = Field(default=None, ge=0)
    storage_bytes: float | None = Field(default=None, ge=0)


class DeliveryRequirement(SessionContractModel):
    delivery_id: DeliveryId
    kind: Literal["screenshot", "clip", "list", "report", "annotation", "dossier"]
    requirement: Literal["required", "optional"]
    title: LocalizedText
    validation_policy_ref: NonEmptyStr


class ClaimPolicy(SessionContractModel):
    claim_type: Literal[
        "scene_attribute",
        "temporal_localization",
        "unique_entity_count",
        "action_count_attribution",
        "holding_handover",
        "mechanism",
        "cross_source_association",
        "negative",
        "high_risk_event",
        "other",
    ]
    policy_ref: NonEmptyStr
    measurement_requirement: Literal["required", "optional", "not_applicable"]
    measurement_not_applicable_reason: Reason | None = None
    content_verification_required: bool
    independent_verification_required: bool

    @model_validator(mode="after")
    def _not_applicable_has_reason(self) -> ClaimPolicy:
        if self.measurement_requirement == "not_applicable" and self.measurement_not_applicable_reason is None:
            raise ValueError("measurement_requirement=not_applicable 必须给双语理由")
        return self


class EvidencePolicy(SessionContractModel):
    policy_id: NonEmptyStr
    version: NonEmptyStr
    strictness: Literal["observation", "standard", "strict"]
    negative_policy_ref: NonEmptyStr
    claim_policies: tuple[ClaimPolicy, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_claim_types(self) -> EvidencePolicy:
        kinds = [item.claim_type for item in self.claim_policies]
        if len(set(kinds)) != len(kinds):
            raise ValueError("每种 claim_type 只能有一条政策")
        return self


class TaskContract(SessionContractModel):
    """不可变任务约定；extra=forbid 同时拒绝 executor/route/fixed_steps 等旁路。"""

    task_contract_id: TaskContractId
    investigation_id: InvestigationId
    tenant_id: NonEmptyStr
    user_id: NonEmptyStr
    revision: int = Field(ge=1)
    supersedes: tuple[TaskContractId, ...] = ()
    as_of: AwareDatetime
    goal: Goal
    scope: Scope
    hard_constraints: tuple[HardConstraint, ...] = ()
    preferences: Preferences
    evidence_policy: EvidencePolicy
    delivery_requirements: tuple[DeliveryRequirement, ...] = ()
    budget_limits: BudgetUsage
    status: Literal["draft", "active", "superseded", "fulfilled", "blocked", "cancelled"]
    created_by: Literal["user", "system", "reviewer"]
    created_at: AwareDatetime

    @model_validator(mode="after")
    def _unique_references(self) -> TaskContract:
        if len(set(self.supersedes)) != len(self.supersedes):
            raise ValueError("supersedes 不得重复")
        delivery_ids = [item.delivery_id for item in self.delivery_requirements]
        if len(set(delivery_ids)) != len(delivery_ids):
            raise ValueError("delivery_requirements 的 delivery_id 不得重复")
        constraint_ids = [item.constraint_id for item in self.hard_constraints]
        if len(set(constraint_ids)) != len(constraint_ids):
            raise ValueError("constraint_id 不得重复")
        return self


class AcceptanceCriterion(SessionContractModel):
    criterion_id: NonEmptyStr
    kind: Literal["answer", "evidence", "coverage", "measurement", "delivery", "refutation"]
    description: LocalizedText
    evidence_policy_ref: NonEmptyStr
    expression_ref: NonEmptyStr | None = None


class RequiredEvidence(SessionContractModel):
    claim_types: tuple[NonEmptyStr, ...] = Field(min_length=1)
    observation_kinds: tuple[
        Literal["visual", "detection", "tracking", "ocr", "asr", "retrieval", "human", "tool_output"],
        ...,
    ] = ()
    measurement_requirement: Literal["required", "optional", "not_applicable"]
    measurement_not_applicable_reason: Reason | None = None
    control_policy_ref: NonEmptyStr | None = None
    min_independent_sources: int = Field(ge=1)

    @model_validator(mode="after")
    def _not_applicable_has_reason(self) -> RequiredEvidence:
        if self.measurement_requirement == "not_applicable" and self.measurement_not_applicable_reason is None:
            raise ValueError("measurement_requirement=not_applicable 必须给双语理由")
        return self


class QuestionNode(SessionContractModel):
    question_id: QuestionId
    parent_id: QuestionId | None
    text: LocalizedText
    requirement: Literal["required", "optional"]
    dependencies: tuple[QuestionId, ...] = ()
    acceptance_criteria: tuple[AcceptanceCriterion, ...] = Field(min_length=1)
    required_evidence: RequiredEvidence
    delivery_ids: tuple[DeliveryId, ...] = ()
    allowed_terminal_states: tuple[TerminalQuestionStatus, ...] = Field(
        default=("satisfied", "falsified"),
        min_length=1,
    )
    status: QuestionStatus
    status_reason: Reason | None = None
    reopened_from_question_id: QuestionId | None = None
    evidence_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _validate_acceptance_and_terminal_evidence(self) -> QuestionNode:
        if self.question_id in self.dependencies:
            raise ValueError("子问题不得依赖自身")
        for values, label in (
            (self.dependencies, "dependencies"),
            (self.delivery_ids, "delivery_ids"),
            (self.allowed_terminal_states, "allowed_terminal_states"),
            (self.evidence_ids, "evidence_ids"),
        ):
            if len(set(values)) != len(values):
                raise ValueError(f"{label} 不得重复")
        criterion_ids = [item.criterion_id for item in self.acceptance_criteria]
        if len(set(criterion_ids)) != len(criterion_ids):
            raise ValueError("同一子问题内 criterion_id 不得重复")

        if "undeterminable" in self.allowed_terminal_states:
            proves_undeterminability = any(
                item.kind == "refutation" and item.expression_ref is not None
                for item in self.acceptance_criteria
            )
            if not proves_undeterminability:
                raise ValueError(
                    "允许 undeterminable 完整结案必须有证明不可判定的 refutation 判据与 expression_ref",
                )

        reason_evidence = self.status_reason.evidence_ids if self.status_reason else ()
        if self.status in {"falsified", "undeterminable"} and not (self.evidence_ids or reason_evidence):
            raise ValueError(f"{self.status} 必须有证据或明确缺失证据记录 / evidence required")
        return self


_TRANSITIONS: dict[QuestionStatus, frozenset[QuestionStatus]] = {
    "pending": frozenset({"investigating", "cancelled"}),
    "investigating": frozenset({
        "satisfied",
        "falsified",
        "undeterminable",
        "capability_blocked",
        "cancelled",
    }),
    "capability_blocked": frozenset({"investigating"}),
    "satisfied": frozenset(),
    "falsified": frozenset(),
    "undeterminable": frozenset(),
    "cancelled": frozenset(),
}


def _next_graph_id(current: str, revision: int) -> str:
    base = re.sub(r"_r\d+$", "", current)
    return f"{base}_r{revision}"


class QuestionGraph(SessionContractModel):
    question_graph_id: QuestionGraphId
    investigation_id: InvestigationId
    revision: int = Field(ge=1)
    as_of: AwareDatetime
    supersedes_graph_id: QuestionGraphId | None = None
    root_question_ids: tuple[QuestionId, ...] = Field(min_length=1)
    questions: tuple[QuestionNode, ...] = Field(min_length=1)
    status: Literal["open", "closed", "blocked", "cancelled"]

    @model_validator(mode="after")
    def _validate_dag_and_closure(self) -> QuestionGraph:
        by_id = {node.question_id: node for node in self.questions}
        if len(by_id) != len(self.questions):
            raise ValueError("question_id 必须唯一")
        if len(set(self.root_question_ids)) != len(self.root_question_ids):
            raise ValueError("root_question_ids 不得重复")
        missing_roots = set(self.root_question_ids) - set(by_id)
        if missing_roots:
            raise ValueError(f"根问题不存在：{sorted(missing_roots)}")

        adjacency: dict[str, list[str]] = {question_id: [] for question_id in by_id}
        indegree = {question_id: 0 for question_id in by_id}
        for node in self.questions:
            if node.parent_id is not None and node.parent_id not in by_id:
                raise ValueError(f"父问题不存在：{node.parent_id}")
            if node.parent_id == node.question_id:
                raise ValueError("子问题不得作为自己的父节点")
            for dependency in node.dependencies:
                if dependency not in by_id:
                    raise ValueError(f"不存在的依赖 / unknown dependency: {dependency}")
            predecessors = list(node.dependencies)
            if node.parent_id is not None:
                predecessors.append(node.parent_id)
            for predecessor in predecessors:
                adjacency[predecessor].append(node.question_id)
                indegree[node.question_id] += 1

        ready = sorted(question_id for question_id, degree in indegree.items() if degree == 0)
        visited: list[str] = []
        while ready:
            current = ready.pop(0)
            visited.append(current)
            for child in sorted(adjacency[current]):
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)
                    ready.sort()
        if len(visited) != len(by_id):
            raise ValueError("QuestionGraph 依赖图存在环 / dependency cycle")

        reachable = set(self.root_question_ids)
        queue = sorted(reachable)
        while queue:
            current = queue.pop(0)
            for child in adjacency[current]:
                if child not in reachable:
                    reachable.add(child)
                    queue.append(child)
        unreachable = [
            node.question_id
            for node in self.questions
            if node.requirement == "required" and node.question_id not in reachable
        ]
        if unreachable:
            raise ValueError(f"必需子问题从根节点不可达 / unreachable required questions: {unreachable}")
        for root_id in self.root_question_ids:
            if by_id[root_id].parent_id is not None:
                raise ValueError("根问题的 parent_id 必须为 null")

        if self.status == "closed" and self.required_open_question_ids:
            raise ValueError(f"必需子问题未闭合，不能 closed / required questions open: {self.required_open_question_ids}")
        return self

    @property
    def required_open_question_ids(self) -> tuple[str, ...]:
        """仅投影子问题门；不代表 Claim、覆盖、预算或交付的全局停止门。"""

        return tuple(
            node.question_id
            for node in self.questions
            if node.requirement == "required"
            and node.status not in node.allowed_terminal_states
            and not (
                node.status == "cancelled"
                and getattr(node.status_reason, "code", None) == "superseded_by_new_goal"
            )
        )

    @property
    def required_questions_closed(self) -> bool:
        return not self.required_open_question_ids

    def _new_revision(
        self,
        *,
        questions: tuple[QuestionNode, ...],
        status: Literal["open", "closed", "blocked", "cancelled"],
        as_of: AwareDatetime | None,
        new_graph_id: str | None,
    ) -> QuestionGraph:
        revision = self.revision + 1
        payload = self.model_dump(mode="python")
        payload.update({
            "question_graph_id": new_graph_id or _next_graph_id(self.question_graph_id, revision),
            "revision": revision,
            "as_of": as_of or self.as_of,
            "supersedes_graph_id": self.question_graph_id,
            "questions": questions,
            "status": status,
        })
        return QuestionGraph.model_validate(payload)

    def transition(
        self,
        question_id: str,
        status: QuestionStatus,
        *,
        reason: Reason | None = None,
        evidence_ids: tuple[str, ...] = (),
        as_of: AwareDatetime | None = None,
        new_graph_id: str | None = None,
    ) -> QuestionGraph:
        """按状态机追加一次子目标迁移；终态重开必须显式调用 reopen。"""

        by_id = {node.question_id: node for node in self.questions}
        if question_id not in by_id:
            raise KeyError(question_id)
        current = by_id[question_id]
        if status not in _TRANSITIONS[current.status]:
            raise IllegalTransitionError(
                f"不允许 {current.status} → {status}；终态重开请使用 reopen",
            )
        node_payload = current.model_dump(mode="python")
        node_payload.update({
            "status": status,
            "status_reason": reason,
            "evidence_ids": tuple(dict.fromkeys((*current.evidence_ids, *evidence_ids))),
            "reopened_from_question_id": None,
        })
        changed = QuestionNode.model_validate(node_payload)
        questions = tuple(changed if node.question_id == question_id else node for node in self.questions)
        required = [node for node in questions if node.requirement == "required"]
        graph_status: Literal["open", "blocked", "cancelled"]
        if required and all(node.status == "cancelled" for node in required):
            graph_status = "cancelled"
        elif any(node.status == "capability_blocked" for node in required):
            graph_status = "blocked"
        else:
            graph_status = "open"
        return self._new_revision(
            questions=questions,
            status=graph_status,
            as_of=as_of,
            new_graph_id=new_graph_id,
        )

    def close(
        self,
        *,
        as_of: AwareDatetime | None = None,
        new_graph_id: str | None = None,
    ) -> QuestionGraph:
        if self.required_open_question_ids:
            raise ValueError(f"必需子问题未闭合 / required questions open: {self.required_open_question_ids}")
        return self._new_revision(
            questions=self.questions,
            status="closed",
            as_of=as_of,
            new_graph_id=new_graph_id,
        )

    def reopen(
        self,
        question_id: str,
        *,
        reason: Reason,
        evidence_ids: tuple[str, ...],
        as_of: AwareDatetime | None = None,
        new_graph_id: str | None = None,
    ) -> QuestionGraph:
        """复核拒绝、撤回或反证触发的显式后退边，绝不原地改写旧图。"""

        by_id = {node.question_id: node for node in self.questions}
        if question_id not in by_id:
            raise KeyError(question_id)
        current = by_id[question_id]
        if current.status not in {"satisfied", "falsified", "undeterminable"}:
            raise IllegalTransitionError("只有 satisfied/falsified/undeterminable 可显式重开 / reopen")
        node_payload = current.model_dump(mode="python")
        node_payload.update({
            "status": "investigating",
            "status_reason": reason,
            "evidence_ids": tuple(dict.fromkeys((*current.evidence_ids, *evidence_ids))),
            "reopened_from_question_id": current.question_id,
        })
        changed = QuestionNode.model_validate(node_payload)
        questions = tuple(changed if node.question_id == question_id else node for node in self.questions)
        return self._new_revision(
            questions=questions,
            status="open",
            as_of=as_of,
            new_graph_id=new_graph_id,
        )


__all__ = [
    "AcceptanceCriterion",
    "AwareDatetime",
    "BudgetUsage",
    "ClaimPolicy",
    "DeliveryId",
    "DeliveryRequirement",
    "EvidencePolicy",
    "Goal",
    "HardConstraint",
    "IllegalTransitionError",
    "InvestigationId",
    "LocalizedText",
    "NonEmptyStr",
    "Preferences",
    "QuestionGraph",
    "QuestionGraphId",
    "QuestionId",
    "QuestionNode",
    "QuestionStatus",
    "ROI",
    "Reason",
    "ReasonCode",
    "RequiredEvidence",
    "Scope",
    "SessionContractModel",
    "TaskContract",
    "TaskContractId",
    "TerminalQuestionStatus",
    "Window",
]
