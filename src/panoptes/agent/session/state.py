"""043 T011：可恢复 WorkingSet 快照及其领域引用。

WorkingSet 是由 041 Trace 与工具产物重放得到的不可变快照，不保存事件，
也不分配 ``last_seq``。revision 0 只属于尚无 WorkingSet 的会话头；首个
WorkingSet 必须在第一个 planned 已提交之后取得非空 Trace 游标。
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, Field, StringConstraints, model_serializer, model_validator

from .contracts import (
    DeliveryId,
    InvestigationId,
    LocalizedText,
    NonEmptyStr,
    QuestionGraph,
    QuestionId,
    Reason,
    ReasonCode,
    SessionContractModel,
    TaskContractId,
)

Sha256 = Annotated[str, StringConstraints(pattern=r"^[A-Fa-f0-9]{64}$")]
ContentHash = Annotated[str, StringConstraints(min_length=8)]
WorkingSetId = Annotated[str, StringConstraints(pattern=r"^wrk_[A-Za-z0-9_-]+$")]
BookmarkId = Annotated[str, StringConstraints(pattern=r"^bm_[A-Za-z0-9_-]+$")]
EntityGraphId = Annotated[str, StringConstraints(pattern=r"^eg_[A-Za-z0-9_-]+$")]
HypothesisSetId = Annotated[str, StringConstraints(pattern=r"^hs_[A-Za-z0-9_-]+$")]
RelationId = Annotated[str, StringConstraints(pattern=r"^rel_[A-Za-z0-9_-]+$")]
DeliveryStateId = Annotated[str, StringConstraints(pattern=r"^ds_[A-Za-z0-9_-]+$")]
EvidenceUnitId = Annotated[str, StringConstraints(pattern=r"^eu_[A-Za-z0-9_-]+$")]
HypothesisId = Annotated[str, StringConstraints(pattern=r"^hyp_[A-Za-z0-9_-]+$")]


class RevisionConflictError(ValueError):
    """快照 parent/revision 或 Trace 游标不连续。"""


class LateMergeError(RevisionConflictError):
    """迟到 invocation 试图合并到另一个有效输入 revision。"""


class UnapprovedMemoryError(ValueError):
    """未审批、已拒绝或已撤回的负记忆试图影响行为。"""


class TraceRef(SessionContractModel):
    """041 游标引用；空游标仅供 revision 0 会话头使用。"""

    trace_id: NonEmptyStr
    run_id: NonEmptyStr
    contract_version: NonEmptyStr = "panoptes.trace_event@1"
    last_event_id: NonEmptyStr | None
    last_seq: int | None = Field(ge=0)

    @model_validator(mode="after")
    def _empty_or_committed(self) -> TraceRef:
        if self.last_event_id is None:
            if self.last_seq != 0:
                raise ValueError("空游标必须 last_event_id=null,last_seq=0 / empty cursor")
        elif self.last_seq is None or self.last_seq < 1:
            raise ValueError("首个 planned 后的游标必须 last_seq>=1 / planned cursor")
        return self

    @classmethod
    def empty(
        cls,
        *,
        trace_id: str,
        run_id: str,
        contract_version: str = "panoptes.trace_event@1",
    ) -> TraceRef:
        return cls(
            trace_id=trace_id,
            run_id=run_id,
            contract_version=contract_version,
            last_event_id=None,
            last_seq=0,
        )

    @classmethod
    def after_planned(
        cls,
        *,
        trace_id: str,
        run_id: str,
        last_event_id: str,
        last_seq: int,
        contract_version: str = "panoptes.trace_event@1",
    ) -> TraceRef:
        """引用已经提交的 planned；seq 只能由调用方从 041 读取，绝不在此生成。"""

        return cls(
            trace_id=trace_id,
            run_id=run_id,
            contract_version=contract_version,
            last_event_id=last_event_id,
            last_seq=last_seq,
        )


class TaskContractRef(SessionContractModel):
    task_contract_id: TaskContractId
    revision: int = Field(ge=1)


class Fingerprint(SessionContractModel):
    source_id: NonEmptyStr
    content_hash: ContentHash
    timebase_version: NonEmptyStr
    index_version: NonEmptyStr
    criteria_version: NonEmptyStr
    model_profile_id: NonEmptyStr
    tool_versions: dict[str, NonEmptyStr] = Field(min_length=1)
    prompt_version: NonEmptyStr


class CountSemantics(SessionContractModel):
    detection_count: int | None = Field(default=None, ge=0)
    unique_tracklet_count: int | None = Field(default=None, ge=0)
    candidate_entity_count: int | None = Field(default=None, ge=0)
    dedupe_policy: NonEmptyStr
    fragmentation_policy: NonEmptyStr


class Entity(SessionContractModel):
    entity_id: NonEmptyStr
    video_id: NonEmptyStr
    cls: NonEmptyStr
    anonymous_label: LocalizedText
    first_t: float | None = Field(default=None, ge=0)
    last_t: float | None = Field(default=None, ge=0)
    tracklet_ids: tuple[NonEmptyStr, ...] = ()
    appearance_candidate_ids: tuple[NonEmptyStr, ...] = ()
    merged_into: NonEmptyStr | None = None
    continuity: Literal["continuous", "candidate", "broken", "unknown"]
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)
    identity_claim_prohibited: Literal[True] = True

    @model_validator(mode="after")
    def _ordered_and_unique(self) -> Entity:
        if self.first_t is not None and self.last_t is not None and self.last_t < self.first_t:
            raise ValueError("实体 last_t 不得早于 first_t")
        for values, label in (
            (self.tracklet_ids, "tracklet_ids"),
            (self.appearance_candidate_ids, "appearance_candidate_ids"),
        ):
            if len(set(values)) != len(values):
                raise ValueError(f"{label} 不得重复")
        return self


class TrackletPoint(SessionContractModel):
    t: float = Field(ge=0)
    frame_no: int | None = Field(default=None, ge=0)
    bbox: tuple[float, float, float, float]
    coordinate_space: Literal["normalized_xyxy", "pixel_xyxy"]

    @model_validator(mode="after")
    def _positive_box(self) -> TrackletPoint:
        x1, y1, x2, y2 = self.bbox
        if x2 <= x1 or y2 <= y1:
            raise ValueError("tracklet bbox 必须具有正面积")
        return self


class Tracklet(SessionContractModel):
    tracklet_id: NonEmptyStr
    entity_id: NonEmptyStr | None
    video_id: NonEmptyStr
    points: tuple[TrackletPoint, ...] = Field(min_length=1)
    observation_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)
    status: Literal["candidate", "active", "fragmented", "merged", "broken", "withdrawn"]
    continuity_candidates: tuple[dict[str, Any], ...] = ()

    @model_validator(mode="after")
    def _unique_observations_and_ordered_points(self) -> Tracklet:
        if len(set(self.observation_ids)) != len(self.observation_ids):
            raise ValueError("observation_ids 不得重复")
        times = [point.t for point in self.points]
        if times != sorted(times):
            raise ValueError("tracklet points 必须按媒体时间升序")
        return self


class EntityTimeline(SessionContractModel):
    entity_id: NonEmptyStr
    state: Literal["appearing", "visible", "occluded", "offscreen", "reappeared", "lost"]
    t: float = Field(ge=0)
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0, le=1)
    base_confidence: float | None = Field(default=None, ge=0, le=1)
    source: Literal["observed", "inferred"]
    cross_shot: bool
    note: Reason | None = None


class EntityGraph(SessionContractModel):
    """匿名实体投影；关系本体仅由 relation_ids 引用，不复制第二份关系图。"""

    entity_graph_id: EntityGraphId
    investigation_id: InvestigationId
    revision: int = Field(ge=1)
    as_of: AwareDatetime
    status: Literal["building", "active", "stale", "withdrawn"]
    entities: tuple[Entity, ...] = ()
    tracklets: tuple[Tracklet, ...] = ()
    regions: tuple[dict[str, Any], ...] = ()
    timelines: tuple[EntityTimeline, ...] = ()
    instances: tuple[dict[str, Any], ...] = ()
    relation_ids: tuple[RelationId, ...] = ()
    count_semantics: CountSemantics

    @model_validator(mode="after")
    def _consistent_anonymous_graph(self) -> EntityGraph:
        entities = {item.entity_id: item for item in self.entities}
        tracklets = {item.tracklet_id: item for item in self.tracklets}
        if len(entities) != len(self.entities) or len(tracklets) != len(self.tracklets):
            raise ValueError("entity_id 与 tracklet_id 必须各自唯一")
        for tracklet in self.tracklets:
            if tracklet.entity_id is not None:
                entity = entities.get(tracklet.entity_id)
                if entity is None:
                    raise ValueError(f"tracklet 指向不存在实体 / entity: {tracklet.entity_id}")
                if tracklet.video_id != entity.video_id:
                    raise ValueError("tracklet 与 entity 的 video_id 不一致")
        for entity in self.entities:
            for tracklet_id in entity.tracklet_ids:
                tracklet = tracklets.get(tracklet_id)
                if tracklet is None:
                    raise ValueError(f"实体指向不存在 tracklet / 轨迹: {tracklet_id}")
                if tracklet.entity_id != entity.entity_id:
                    raise ValueError("entity.tracklet_ids 与 tracklet.entity_id 不一致")
        if any(item.entity_id not in entities for item in self.timelines):
            raise ValueError("timeline 指向不存在实体")
        if len(set(self.relation_ids)) != len(self.relation_ids):
            raise ValueError("relation_ids 不得重复")
        return self


class HypothesisUnknown(SessionContractModel):
    code: ReasonCode
    text: LocalizedText


class HypothesisAction(SessionContractModel):
    action_id: NonEmptyStr
    capability_id: NonEmptyStr
    arguments: dict[str, Any]
    expected_evidence_gain: LocalizedText
    why: LocalizedText


class MechanismCandidate(SessionContractModel):
    subject_entity_id: NonEmptyStr | None
    object_entity_id: NonEmptyStr | None
    predicate: NonEmptyStr | None
    time_order: Literal["before", "overlap", "after", "unknown"]


class Hypothesis(SessionContractModel):
    hypothesis_id: HypothesisId
    question_id: QuestionId
    statement: LocalizedText
    status: Literal["proposed", "active", "supported", "falsified", "undetermined", "withdrawn"]
    support_evidence_ids: tuple[NonEmptyStr, ...] = ()
    counter_evidence_ids: tuple[NonEmptyStr, ...] = ()
    unknowns: tuple[HypothesisUnknown, ...] = ()
    alternative_hypothesis_ids: tuple[HypothesisId, ...] = ()
    next_actions: tuple[HypothesisAction, ...] = ()
    mechanism_candidate: MechanismCandidate | None = None
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @model_validator(mode="after")
    def _evidence_and_falsification_plan(self) -> Hypothesis:
        for values, label in (
            (self.support_evidence_ids, "support_evidence_ids"),
            (self.counter_evidence_ids, "counter_evidence_ids"),
            (self.alternative_hypothesis_ids, "alternative_hypothesis_ids"),
        ):
            if len(set(values)) != len(values):
                raise ValueError(f"{label} 不得重复")
        if self.hypothesis_id in self.alternative_hypothesis_ids:
            raise ValueError("假设不得把自身列为替代解释")
        if self.status == "supported" and not self.support_evidence_ids:
            raise ValueError("supported 必须有支持证据 / support evidence required")
        if self.status == "falsified" and not self.counter_evidence_ids:
            raise ValueError("falsified 必须有反证")
        if self.status == "undetermined" and not (self.unknowns and self.next_actions):
            raise ValueError("undetermined 必须同时列未知与可执行证伪动作 / unknowns and next_actions")
        action_ids = [item.action_id for item in self.next_actions]
        if len(set(action_ids)) != len(action_ids):
            raise ValueError("next_actions.action_id 不得重复")
        return self


class HypothesisSet(SessionContractModel):
    hypothesis_set_id: HypothesisSetId
    investigation_id: InvestigationId
    revision: int = Field(ge=1)
    as_of: AwareDatetime
    status: Literal["open", "settled", "stale", "withdrawn"]
    hypotheses: tuple[Hypothesis, ...] = ()
    supersedes_set_id: HypothesisSetId | None = None

    @model_validator(mode="after")
    def _consistent_alternatives_and_settlement(self) -> HypothesisSet:
        by_id = {item.hypothesis_id: item for item in self.hypotheses}
        if len(by_id) != len(self.hypotheses):
            raise ValueError("hypothesis_id 必须唯一")
        for hypothesis in self.hypotheses:
            missing = set(hypothesis.alternative_hypothesis_ids) - set(by_id)
            if missing:
                raise ValueError(f"替代假设不存在：{sorted(missing)}")
        if self.status == "settled" and any(
            item.status in {"proposed", "active", "undetermined"} for item in self.hypotheses
        ):
            raise ValueError("仍有开放假设时 HypothesisSet 不得 settled")
        return self

    def reopen(
        self,
        hypothesis_id: str,
        *,
        evidence_ids: tuple[str, ...],
        as_of: AwareDatetime | None = None,
    ) -> HypothesisSet:
        """新证据、撤回或复核拒绝使假设回到 active，并追加集合 revision。"""

        by_id = {item.hypothesis_id: item for item in self.hypotheses}
        if hypothesis_id not in by_id:
            raise KeyError(hypothesis_id)
        current = by_id[hypothesis_id]
        if current.status not in {"supported", "falsified", "undetermined"}:
            raise ValueError("只有 supported/falsified/undetermined 假设可重开")
        payload = current.model_dump(mode="python")
        payload.update({
            "status": "active",
            "counter_evidence_ids": tuple(dict.fromkeys((*current.counter_evidence_ids, *evidence_ids))),
            "updated_at": as_of or self.as_of,
        })
        changed = Hypothesis.model_validate(payload)
        set_payload = self.model_dump(mode="python")
        set_payload.update({
            "hypothesis_set_id": f"{self.hypothesis_set_id}_r{self.revision + 1}",
            "revision": self.revision + 1,
            "as_of": as_of or self.as_of,
            "status": "open",
            "supersedes_set_id": self.hypothesis_set_id,
            "hypotheses": tuple(
                changed if item.hypothesis_id == hypothesis_id else item for item in self.hypotheses
            ),
        })
        return HypothesisSet.model_validate(set_payload)


class EvidenceGraphRef(SessionContractModel):
    graph_id: NonEmptyStr
    revision: int = Field(ge=1)
    head_claim_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _unique_heads(self) -> EvidenceGraphRef:
        if len(set(self.head_claim_ids)) != len(self.head_claim_ids):
            raise ValueError("head_claim_ids 不得重复")
        return self


class EvidenceUnitRef(SessionContractModel):
    unit_id: EvidenceUnitId
    lookup_status: Literal["match", "mismatch", "stale"]
    reason: NonEmptyStr | None = None
    acceptance_policy_ref: NonEmptyStr


class NegativeMemoryRef(SessionContractModel):
    """待审负记忆的显式输入，不是 WorkingSet 的可执行跳过依据。"""

    unit_id: EvidenceUnitId
    approval_status: Literal["pending_review", "approved", "rejected"]
    acceptance_policy_ref: NonEmptyStr
    reason: NonEmptyStr | None = None
    withdrawn: bool = False

    def as_evidence_unit_ref(self) -> EvidenceUnitRef:
        if self.withdrawn:
            raise UnapprovedMemoryError("已撤回负记忆不得影响行为 / withdrawn memory")
        if self.approval_status != "approved":
            raise UnapprovedMemoryError("负记忆必须经人工 approved / 人工审批后才可生效")
        return EvidenceUnitRef(
            unit_id=self.unit_id,
            lookup_status="match",
            reason=self.reason,
            acceptance_policy_ref=self.acceptance_policy_ref,
        )


class ArtifactRef(SessionContractModel):
    artifact_id: NonEmptyStr
    kind: NonEmptyStr
    sha256: Sha256
    content_type: NonEmptyStr
    size_bytes: int = Field(ge=0)
    download_ref: NonEmptyStr


class DeliveryValidation(SessionContractModel):
    exists: bool
    schema_valid: bool
    content_valid: bool
    references_valid: bool
    bilingual_valid: bool
    checked_at: AwareDatetime | None
    error_codes: tuple[ReasonCode, ...] = ()

    @model_validator(mode="after")
    def _unique_errors(self) -> DeliveryValidation:
        if len(set(self.error_codes)) != len(self.error_codes):
            raise ValueError("error_codes 不得重复")
        return self


class DeliveryAlternative(SessionContractModel):
    capability_id: NonEmptyStr
    description: LocalizedText


class DeliveryItem(SessionContractModel):
    delivery_id: DeliveryId
    kind: Literal["screenshot", "clip", "list", "report", "annotation", "dossier"]
    requirement: Literal["required", "optional"]
    title: LocalizedText
    status: Literal[
        "pending",
        "queued",
        "building",
        "validating",
        "delivered",
        "missing",
        "failed",
        "cancelled",
        "superseded",
    ]
    requested_claim_ids: tuple[NonEmptyStr, ...] = ()
    artifact_refs: tuple[ArtifactRef, ...] = ()
    validation: DeliveryValidation
    missing_reason: Reason | None = None
    alternatives: tuple[DeliveryAlternative, ...] = ()
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @model_validator(mode="after")
    def _delivered_means_real_validated_artifact(self) -> DeliveryItem:
        if len(set(self.requested_claim_ids)) != len(self.requested_claim_ids):
            raise ValueError("requested_claim_ids 不得重复")
        artifact_ids = [item.artifact_id for item in self.artifact_refs]
        if len(set(artifact_ids)) != len(artifact_ids):
            raise ValueError("artifact_refs 不得重复")
        if self.status == "delivered":
            checks = (
                self.validation.exists,
                self.validation.schema_valid,
                self.validation.content_valid,
                self.validation.references_valid,
                self.validation.bilingual_valid,
            )
            if not self.artifact_refs:
                raise ValueError("delivered 必须引用真实 artifact / 产物")
            if not all(checks) or self.validation.checked_at is None or self.validation.error_codes:
                raise ValueError("delivered 必须通过全部适用 validation 且无 error_codes")
        if self.status in {"missing", "failed"} and self.missing_reason is None:
            raise ValueError(f"{self.status} 必须有双语 missing_reason")
        return self


class DeliveryState(SessionContractModel):
    delivery_state_id: DeliveryStateId
    investigation_id: InvestigationId
    revision: int = Field(ge=1)
    as_of: AwareDatetime
    contract_revision: int = Field(ge=1)
    items: tuple[DeliveryItem, ...] = ()
    status: Literal["pending", "partial", "complete", "cancelled"]

    @model_validator(mode="after")
    def _collection_status_matches_items(self) -> DeliveryState:
        ids = [item.delivery_id for item in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("DeliveryState 内 delivery_id 必须唯一")
        if self.status == "complete":
            missing_required = [
                item.delivery_id for item in self.items if item.requirement == "required" and item.status != "delivered"
            ]
            undeclared_optional = [
                item.delivery_id
                for item in self.items
                if item.requirement == "optional"
                and item.status not in {"delivered", "missing", "failed", "cancelled", "superseded"}
            ]
            if missing_required or undeclared_optional:
                raise ValueError(
                    f"complete 需要 required 全交付且 optional 缺口已声明 / delivery incomplete: "
                    f"{missing_required + undeclared_optional}",
                )
        elif self.status == "pending" and self.items and any(item.status != "pending" for item in self.items):
            raise ValueError("只有全部交付项未开始时集合才能 pending")
        elif self.status == "partial" and self.required_deliveries_complete and self._optional_gaps_declared:
            raise ValueError("required 全交付且 optional 已声明时不得标 partial")
        return self

    @property
    def required_deliveries_complete(self) -> bool:
        return all(item.status == "delivered" for item in self.items if item.requirement == "required")

    @property
    def _optional_gaps_declared(self) -> bool:
        return all(
            item.status in {"delivered", "missing", "failed", "cancelled", "superseded"}
            for item in self.items
            if item.requirement == "optional"
        )


class Invalidation(SessionContractModel):
    code: ReasonCode
    fingerprint_item: Literal[
        "content_hash",
        "timebase_version",
        "index_version",
        "criteria_version",
        "model_profile_id",
        "tool_versions",
        "prompt_version",
        "withdrawal",
    ]
    affected_refs: tuple[NonEmptyStr, ...] = Field(min_length=1)
    reason: LocalizedText
    as_of: AwareDatetime


class Compression(SessionContractModel):
    applied: bool = False
    dropped_counts: dict[str, int] = Field(default_factory=dict)
    declaration: Reason | None = None
    recovery_refs: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _compression_is_never_silent(self) -> Compression:
        if any(value < 0 for value in self.dropped_counts.values()):
            raise ValueError("dropped_counts 不得为负")
        dropped = sum(self.dropped_counts.values())
        if self.applied:
            if self.declaration is None:
                raise ValueError("压缩必须带双语 declaration / 压缩声明")
            if dropped <= 0:
                raise ValueError("applied=true 时 dropped_counts 必须记录真实丢弃数")
            if not self.recovery_refs:
                raise ValueError("压缩必须提供 recovery_refs / 恢复引用")
        elif dropped or self.declaration is not None or self.recovery_refs:
            raise ValueError("applied=false 不得携带静默压缩痕迹")
        return self


def _next_working_set_id(current: str, revision: int) -> str:
    base = re.sub(r"_r\d+$", "", current)
    return f"{base}_r{revision}"


def _assert_cursor_progress(before: TraceRef, after: TraceRef) -> None:
    if before.trace_id != after.trace_id or before.contract_version != after.contract_version:
        raise RevisionConflictError("WorkingSet revision 不得切换到另一 Trace 契约或 trace_id")
    if before.last_seq is None or after.last_seq is None or after.last_seq < before.last_seq:
        raise RevisionConflictError("trace_cursor.last_seq 必须单调不减 / 游标不得倒退")


class VisualBookmark(SessionContractModel):
    """059 T005：一等可疑点视觉书签，兼容挂载于 WorkingSet.bookmarks（默认 ()）。"""

    bookmark_id: BookmarkId
    source_id: NonEmptyStr
    t_start: float = Field(ge=0.0)
    t_end: float = Field(ge=0.0)
    roi: dict[str, Any] | None = None
    target_handle: str | None = None
    priority: Literal["high", "medium", "low"] = "high"
    status: Literal["open", "resolved", "dismissed"] = "open"
    reason_code: str = "suspect_anomaly"
    note: NonEmptyStr
    source_observation_id: str | None = None
    resolved_observation_ids: tuple[str, ...] = ()
    created_revision: int = Field(ge=1)
    resolved_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_interval(self) -> VisualBookmark:
        if self.t_end < self.t_start:
            raise ValueError("VisualBookmark.t_end 不得小于 t_start")
        return self


class WorkingSet(SessionContractModel):
    """单个不可变恢复快照；Coverage/Budget 本体由后续专门模块校验。"""

    working_set_id: WorkingSetId
    investigation_id: InvestigationId
    tenant_id: NonEmptyStr
    user_id: NonEmptyStr
    revision: int = Field(ge=1)
    parent_revision: int | None = Field(default=0, ge=0)
    as_of: AwareDatetime
    created_at: AwareDatetime
    trace_cursor: TraceRef
    task_contract_ref: TaskContractRef
    question_graph: QuestionGraph
    entity_graph: EntityGraph
    hypothesis_set: HypothesisSet
    evidence_graph_ref: EvidenceGraphRef
    coverage_cube: dict[str, Any]
    budget_ledger: dict[str, Any]
    delivery_state: DeliveryState
    source_joint_state: dict[str, Any]
    evidence_unit_refs: tuple[EvidenceUnitRef, ...] = ()
    bookmarks: tuple[VisualBookmark, ...] = ()
    fingerprints: tuple[Fingerprint, ...] = Field(min_length=1)
    invalidations: tuple[Invalidation, ...] = ()
    compression: Compression = Compression()
    status: Literal["current", "superseded", "invalidated", "restoring"]

    @model_validator(mode="after")
    def _snapshot_invariants(self) -> WorkingSet:
        expected_parent = self.revision - 1
        if self.parent_revision != expected_parent and not (self.revision == 1 and self.parent_revision is None):
            raise RevisionConflictError(
                f"revision=parent_revision+1 必须成立：{self.revision=} {self.parent_revision=}",
            )
        if self.trace_cursor.last_event_id is None or self.trace_cursor.last_seq is None:
            raise ValueError("首个 WorkingSet 必须在 planned 提交后取得非空游标 / planned cursor required")
        for name, investigation_id in (
            ("question_graph", self.question_graph.investigation_id),
            ("entity_graph", self.entity_graph.investigation_id),
            ("hypothesis_set", self.hypothesis_set.investigation_id),
            ("delivery_state", self.delivery_state.investigation_id),
        ):
            if investigation_id != self.investigation_id:
                raise ValueError(f"{name}.investigation_id 与 WorkingSet 会话不一致")
        if self.delivery_state.contract_revision != self.task_contract_ref.revision:
            raise ValueError("DeliveryState.contract_revision 必须匹配当前任务约定 / TaskContractRef")
        for name, value in (("coverage_cube", self.coverage_cube), ("budget_ledger", self.budget_ledger)):
            investigation_id = value.get("investigation_id")
            if investigation_id is not None and investigation_id != self.investigation_id:
                raise ValueError(f"{name}.investigation_id 与 WorkingSet 会话不一致")
            revision = value.get("revision")
            if revision is not None and (not isinstance(revision, int) or isinstance(revision, bool) or revision < 1):
                raise ValueError(f"{name}.revision 必须为 >=1 的整数")

        delivery_ids = {item.delivery_id for item in self.delivery_state.items}
        referenced_deliveries = {
            delivery_id for node in self.question_graph.questions for delivery_id in node.delivery_ids
        }
        if not referenced_deliveries <= delivery_ids:
            raise ValueError("QuestionGraph.delivery_ids 必须解析到 DeliveryState")
        question_ids = {node.question_id for node in self.question_graph.questions}
        if any(item.question_id not in question_ids for item in self.hypothesis_set.hypotheses):
            raise ValueError("Hypothesis.question_id 必须解析到当前 QuestionGraph")
        unit_ids = [item.unit_id for item in self.evidence_unit_refs]
        if len(set(unit_ids)) != len(unit_ids):
            raise ValueError("evidence_unit_refs.unit_id 不得重复")
        source_ids = [item.source_id for item in self.fingerprints]
        if len(set(source_ids)) != len(source_ids):
            raise ValueError("每个 source_id 只能有一份七项指纹")
        return self

    def as_superseded(self) -> WorkingSet:
        payload = self.model_dump(mode="python")
        payload["status"] = "superseded"
        return WorkingSet.model_validate(payload)

    @model_serializer(mode="wrap")
    def _serialize_working_set(self, handler: Any) -> dict[str, Any]:
        """Omit empty ``bookmarks`` to keep frozen 043 strict JSON Schema parity."""
        data = handler(self)
        if not self.bookmarks:
            data.pop("bookmarks", None)
        return data

    def next_revision(
        self,
        *,
        trace_cursor: TraceRef | None = None,
        as_of: AwareDatetime | None = None,
        new_working_set_id: str | None = None,
        **changes: Any,
    ) -> WorkingSet:
        """从当前快照派生下一 revision；调用方必须提供 041 已提交的新游标（若有）。"""

        if self.status != "current":
            raise RevisionConflictError("只有 current 快照可派生下一 revision")
        allowed = {
            "task_contract_ref",
            "question_graph",
            "entity_graph",
            "hypothesis_set",
            "evidence_graph_ref",
            "coverage_cube",
            "budget_ledger",
            "delivery_state",
            "source_joint_state",
            "evidence_unit_refs",
            "bookmarks",
            "fingerprints",
            "invalidations",
            "compression",
        }
        unknown = set(changes) - allowed
        if unknown:
            raise TypeError(f"不允许在状态合并中改写快照头或未知字段：{sorted(unknown)}")
        for field_name, replacement in changes.items():
            previous = getattr(self, field_name)
            previous_revision = (
                previous.get("revision") if isinstance(previous, dict) else getattr(previous, "revision", None)
            )
            replacement_revision = (
                replacement.get("revision") if isinstance(replacement, dict) else getattr(replacement, "revision", None)
            )
            if (
                isinstance(previous_revision, int)
                and isinstance(replacement_revision, int)
                and replacement_revision <= previous_revision
            ):
                raise RevisionConflictError(f"{field_name}.revision 必须递增，不得复用或倒退")
        revision = self.revision + 1
        cursor = trace_cursor or self.trace_cursor
        _assert_cursor_progress(self.trace_cursor, cursor)
        payload = self.model_dump(mode="python")
        payload.update(changes)
        payload.update({
            "working_set_id": new_working_set_id or _next_working_set_id(self.working_set_id, revision),
            "revision": revision,
            "parent_revision": self.revision,
            "as_of": as_of or self.as_of,
            "trace_cursor": cursor,
            "status": "current",
        })
        return WorkingSet.model_validate(payload)

    def merge_invocation_result(
        self,
        *,
        invocation_working_set_revision: int,
        updates: dict[str, Any] | None = None,
        trace_cursor: TraceRef | None = None,
        as_of: AwareDatetime | None = None,
        new_working_set_id: str | None = None,
    ) -> WorkingSet:
        """revision fencing：任何迟到/跨修订结果只能拒绝，不能覆盖当前状态。"""

        if self.status != "current" or invocation_working_set_revision != self.revision:
            raise LateMergeError(
                f"invocation working_set_revision={invocation_working_set_revision} "
                f"不等于当前有效 revision={self.revision}，拒绝 late merge",
            )
        return self.next_revision(
            trace_cursor=trace_cursor,
            as_of=as_of,
            new_working_set_id=new_working_set_id,
            **(updates or {}),
        )

    def include_negative_memory(
        self,
        memory: NegativeMemoryRef,
        *,
        trace_cursor: TraceRef | None = None,
        as_of: AwareDatetime | None = None,
    ) -> WorkingSet:
        """只有 approved 且未撤回负记忆才可成为 match 引用。"""

        reference = memory.as_evidence_unit_ref()
        if any(item.unit_id == reference.unit_id for item in self.evidence_unit_refs):
            raise ValueError(f"重复 evidence unit：{reference.unit_id}")
        return self.next_revision(
            evidence_unit_refs=(*self.evidence_unit_refs, reference),
            trace_cursor=trace_cursor,
            as_of=as_of,
        )


class WorkingSetHistory(SessionContractModel):
    """追加快照链的内存校验器，不是事件账、仓储或第二 Trace。"""

    snapshots: tuple[WorkingSet, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _single_current_and_contiguous_revisions(self) -> WorkingSetHistory:
        first = self.snapshots[0]
        if first.revision != 1 or first.parent_revision not in {None, 0}:
            raise RevisionConflictError("快照链必须从 revision 1 / parent_revision 0 开始")
        ids = [item.working_set_id for item in self.snapshots]
        if len(set(ids)) != len(ids):
            raise RevisionConflictError("working_set_id 不得重复")
        revisions = [item.revision for item in self.snapshots]
        if len(set(revisions)) != len(revisions):
            raise RevisionConflictError("(investigation_id,revision) 必须唯一")
        for previous, current in zip(self.snapshots, self.snapshots[1:], strict=False):
            if (
                current.investigation_id != previous.investigation_id
                or current.tenant_id != previous.tenant_id
                or current.user_id != previous.user_id
            ):
                raise RevisionConflictError("同一快照链的会话与租户边界不得变化")
            if current.revision != previous.revision + 1 or current.parent_revision != previous.revision:
                raise RevisionConflictError("快照 revision/parent_revision 必须逐项连续")
            _assert_cursor_progress(previous.trace_cursor, current.trace_cursor)
        current_items = [item for item in self.snapshots if item.status == "current"]
        if len(current_items) != 1:
            raise ValueError(f"同一会话必须且只能有一个 current 快照，实际 {len(current_items)}")
        if current_items[0] is not self.snapshots[-1]:
            raise ValueError("current 必须是快照链最新 revision")
        return self

    @property
    def current(self) -> WorkingSet:
        return self.snapshots[-1]

    def append(self, snapshot: WorkingSet) -> WorkingSetHistory:
        """追加新 current；旧 current 以新的可见性投影保留，原对象不被改写。"""

        latest = self.current
        if snapshot.revision != latest.revision + 1 or snapshot.parent_revision != latest.revision:
            raise RevisionConflictError("追加快照必须是 current.revision+1 且 parent 指向 current")
        _assert_cursor_progress(latest.trace_cursor, snapshot.trace_cursor)
        if snapshot.status != "current":
            raise ValueError("追加快照必须为 current")
        return WorkingSetHistory(
            snapshots=(*self.snapshots[:-1], latest.as_superseded(), snapshot),
        )


__all__ = [
    "ArtifactRef",
    "BookmarkId",
    "Compression",
    "CountSemantics",
    "DeliveryAlternative",
    "DeliveryItem",
    "DeliveryState",
    "DeliveryValidation",
    "Entity",
    "EntityGraph",
    "EntityTimeline",
    "EvidenceGraphRef",
    "EvidenceUnitRef",
    "Fingerprint",
    "Hypothesis",
    "HypothesisAction",
    "HypothesisSet",
    "HypothesisUnknown",
    "Invalidation",
    "LateMergeError",
    "MechanismCandidate",
    "NegativeMemoryRef",
    "RevisionConflictError",
    "TaskContractRef",
    "TraceRef",
    "Tracklet",
    "TrackletPoint",
    "UnapprovedMemoryError",
    "VisualBookmark",
    "WorkingSet",
    "WorkingSetHistory",
]
