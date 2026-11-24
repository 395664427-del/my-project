"""043 T120-T124 evidence-driven multi-source investigation.

The parent ReAct owns every source/window/modality choice.  This module only
validates those proposals, executes ``investigate_source`` through the existing
T017 invocation wrapper, and projects accepted facts into the parent WorkingSet.
A child uses the *same* runner, invocation wrapper and 041 trace as its parent;
no second planner, runtime, event table or budget authority is introduced.

Time semantics are explicit: camera-relative media seconds are never silently
compared with a shared timeline, and an unknown offset is never rewritten as 0.
Cross-source appearance links are anonymous candidates only.  Duplicate content
is corroboration, not independent evidence.  Local source failure is retained
without turning successful sibling output into a global failure or hiding the
failed range and its impact.
"""
from __future__ import annotations

import copy
import hashlib
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, model_validator

from ...evidence.graph import Claim, EvidenceGraph
from ..loop.camera_topology import CameraTopology, reid_candidates, unknown_offset
from .contracts import (
    LocalizedText,
    NonEmptyStr,
    QuestionGraph,
    Reason,
    SessionContractModel,
    Window,
)
from .invocation import (
    ExecutionOutcome,
    InvocationError,
    PlanRequest,
    ToolDescriptor,
    ToolExecutionError,
)
from .runtime import ToolObservationHook
from .state import EvidenceGraphRef as WorkingSetEvidenceGraphRef
from .state import HypothesisSet, TraceRef, WorkingSet

if False:  # pragma: no cover - typing only without a service import cycle
    from .service import InvestigationSession, SessionTurnContext

_MODALITIES = {"visual", "audio", "ocr", "asr", "metadata"}
_GAP_KINDS = {
    "time", "space", "entity", "modality", "measurement",
    "alternative_hypothesis", "verification", "delivery",
}
_ACCEPTED = {"succeeded", "failed"}
_FAILURES = {"failed", "cancelled", "late_rejected"}


class MultiSourceError(ValueError):
    """Safe, bilingual rejection of an invalid parent proposal."""

    def __init__(self, code: str, zh: str, en: str) -> None:
        self.code = code
        self.message = {"zh": zh, "en": en}
        super().__init__(code)


def _text(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _json(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return {str(key): _json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(item) for item in value]
    return copy.deepcopy(value)


class SharedWindow(SessionContractModel):
    """Best available shared-time projection, with unknowns left explicit."""

    camera_window: Window
    timebase_id: NonEmptyStr | None
    timebase_version: NonEmptyStr | None
    t_start: float | None = Field(default=None, ge=0)
    t_end: float | None = Field(default=None, gt=0)
    lower_t_start: float | None
    upper_t_end: float | None
    uncertainty_s: float | None = Field(default=None, ge=0)
    alignment: Literal["shared", "measured", "unknown"]
    wall_start: datetime | None
    wall_end: datetime | None

    @model_validator(mode="after")
    def _known_range_is_ordered(self) -> SharedWindow:
        if self.t_start is not None and self.t_end is not None and self.t_end <= self.t_start:
            raise ValueError("shared window must be ordered")
        return self


class SourceSpec(SessionContractModel):
    """Source identity plus the timing/topology metadata absent from SourceRef."""

    source_id: NonEmptyStr
    content_hash: NonEmptyStr = Field(min_length=8)
    timebase_id: NonEmptyStr
    timebase_version: NonEmptyStr
    media_kind: NonEmptyStr
    duplicate_of: NonEmptyStr | None
    independence_group_id: NonEmptyStr
    camera_id: NonEmptyStr
    timezone: NonEmptyStr = "UTC"
    time_semantics: Literal["camera_relative", "shared"] = "camera_relative"
    clock_offset_s: float | None = None
    clock_uncertainty_s: float | None = Field(default=None, ge=0)
    topology_ref: NonEmptyStr | None = None
    shared_timebase_id: NonEmptyStr | None = None
    shared_timebase_version: NonEmptyStr | None = None
    media_start_wall_time: datetime | None = None

    @model_validator(mode="after")
    def _validate_clock(self) -> SourceSpec:
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"timezone must be a valid IANA name: {self.timezone}") from exc
        if self.duplicate_of == self.source_id:
            raise ValueError("a source cannot be a duplicate of itself")
        if self.media_start_wall_time is not None and self.media_start_wall_time.tzinfo is None:
            raise ValueError("media_start_wall_time must be timezone-aware")
        if self.time_semantics == "shared" and self.clock_offset_s not in {None, 0.0}:
            raise ValueError("a shared-time source cannot carry a camera-relative offset")
        return self

    def as_ref(self) -> dict[str, Any]:
        """Project to the unchanged 043 SourceRef contract."""

        return {
            "source_id": self.source_id,
            "content_hash": self.content_hash,
            "timebase_id": self.timebase_id,
            "timebase_version": self.timebase_version,
            "media_kind": self.media_kind,
            "duplicate_of": self.duplicate_of,
            "independence_group_id": self.independence_group_id,
        }

    def _wall_time(self, value: float) -> datetime | None:
        if self.media_start_wall_time is None:
            return None
        local = self.media_start_wall_time.astimezone(ZoneInfo(self.timezone))
        return (local + timedelta(seconds=value)).astimezone(UTC)

    def to_shared_window(self, window: Window) -> SharedWindow:
        if window.timebase_id != self.timebase_id or window.timebase_version != self.timebase_version:
            raise MultiSourceError(
                "source_timebase_mismatch",
                "请求窗口必须使用该来源自己的时基，不能混用另一机位时间。",
                "The request window must use this source's own timebase; camera time cannot be mixed.",
            )
        if self.time_semantics == "shared":
            return SharedWindow(
                camera_window=window,
                timebase_id=self.timebase_id,
                timebase_version=self.timebase_version,
                t_start=window.t_start,
                t_end=window.t_end,
                lower_t_start=(
                    window.t_start - self.clock_uncertainty_s
                    if self.clock_uncertainty_s is not None else None
                ),
                upper_t_end=(
                    window.t_end + self.clock_uncertainty_s
                    if self.clock_uncertainty_s is not None else None
                ),
                uncertainty_s=self.clock_uncertainty_s,
                alignment="shared",
                wall_start=self._wall_time(window.t_start),
                wall_end=self._wall_time(window.t_end),
            )
        if self.clock_offset_s is None or self.clock_uncertainty_s is None:
            offset = self.clock_offset_s or 0.0
            uncertainty = self.clock_uncertainty_s
            return SharedWindow(
                camera_window=window,
                timebase_id=self.shared_timebase_id,
                timebase_version=self.shared_timebase_version,
                t_start=None,
                t_end=None,
                lower_t_start=(
                    window.t_start + offset - uncertainty if uncertainty is not None else None
                ),
                upper_t_end=(
                    window.t_end + offset + uncertainty if uncertainty is not None else None
                ),
                uncertainty_s=uncertainty,
                alignment="unknown",
                wall_start=None,
                wall_end=None,
            )
        start = window.t_start + self.clock_offset_s
        end = window.t_end + self.clock_offset_s
        return SharedWindow(
            camera_window=window,
            timebase_id=self.shared_timebase_id,
            timebase_version=self.shared_timebase_version,
            t_start=start,
            t_end=end,
            lower_t_start=start - self.clock_uncertainty_s,
            upper_t_end=end + self.clock_uncertainty_s,
            uncertainty_s=self.clock_uncertainty_s,
            alignment="measured",
            wall_start=self._wall_time(start),
            wall_end=self._wall_time(end),
        )


class NextSourceRequest(SessionContractModel):
    """One model-owned next-source proposal and its structural dependencies."""

    source_id: NonEmptyStr
    question_id: NonEmptyStr
    hypothesis_id: NonEmptyStr | None = None
    window: Window
    modality: Literal["visual", "audio", "ocr", "asr", "metadata"]
    target_entity_ids: tuple[NonEmptyStr, ...] = ()
    target_tracklet_ids: tuple[NonEmptyStr, ...] = ()
    depends_on_evidence_ids: tuple[NonEmptyStr, ...] = ()
    depends_on_hypothesis_revision: int | None = Field(default=None, ge=1)
    depends_on_invocation_id: NonEmptyStr | None = None
    why: LocalizedText
    expected_evidence_gain: LocalizedText
    gap_kind: NonEmptyStr = "time"
    estimated_usage: dict[str, Any]
    idempotency_key: NonEmptyStr = Field(min_length=8)
    source: SourceSpec | None = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def _valid_proposal(self) -> NextSourceRequest:
        if self.gap_kind not in _GAP_KINDS:
            raise ValueError("unsupported evidence gap kind")
        for values in (
            self.target_entity_ids,
            self.target_tracklet_ids,
            self.depends_on_evidence_ids,
        ):
            if len(set(values)) != len(values):
                raise ValueError("target/dependency ids must be unique")
        return self

    def arguments(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "question_id": self.question_id,
            "hypothesis_id": self.hypothesis_id,
            "window": self.window.model_dump(mode="json"),
            "modality": self.modality,
            "target_entity_ids": list(self.target_entity_ids),
            "target_tracklet_ids": list(self.target_tracklet_ids),
            "depends_on_evidence_ids": list(self.depends_on_evidence_ids),
            "depends_on_hypothesis_revision": self.depends_on_hypothesis_revision,
            "depends_on_invocation_id": self.depends_on_invocation_id,
        }


class SourceFailure(SessionContractModel):
    source_id: NonEmptyStr
    code: NonEmptyStr
    reason: LocalizedText
    impact: LocalizedText
    failed_ranges: tuple[Window, ...]
    local_only: Literal[True] = True
    invocation_id: NonEmptyStr | None = None
    execution_status: NonEmptyStr
    audit_only_cost_entry_ids: tuple[NonEmptyStr, ...] = ()


class JointSource(SessionContractModel):
    source_id: NonEmptyStr
    child_investigation_id: NonEmptyStr | None
    status: Literal["pending", "running", "completed", "partial", "failed", "cancelled"]
    clock_offset_s: float | None
    clock_uncertainty_s: float | None = Field(ge=0)
    topology_ref: NonEmptyStr | None
    evidence_ids: tuple[NonEmptyStr, ...] = ()
    failed_ranges: tuple[Window, ...] = ()
    content_hash: NonEmptyStr
    independence_group_id: NonEmptyStr
    camera_id: NonEmptyStr
    timezone: NonEmptyStr
    time_semantics: Literal["camera_relative", "shared"]
    claims: tuple[Claim, ...] = ()
    trace_refs: tuple[TraceRef, ...] = ()
    cost_entry_ids: tuple[NonEmptyStr, ...] = ()
    audit_only_cost_entry_ids: tuple[NonEmptyStr, ...] = ()

    def projection(self) -> dict[str, Any]:
        """Only the unchanged SourceJointState JSON Schema fields."""

        return {
            "source_id": self.source_id,
            "child_investigation_id": self.child_investigation_id,
            "status": self.status,
            "clock_offset_s": self.clock_offset_s,
            "clock_uncertainty_s": self.clock_uncertainty_s,
            "topology_ref": self.topology_ref,
            "evidence_ids": list(self.evidence_ids),
            "failed_ranges": [item.model_dump(mode="json") for item in self.failed_ranges],
        }


class SelectionRecord(SessionContractModel):
    request: NextSourceRequest
    source_id: NonEmptyStr
    invocation_id: NonEmptyStr | None
    execution_status: NonEmptyStr
    trace_ref: TraceRef
    parent_working_set_revision: int = Field(ge=1)
    depends_on_evidence_ids: tuple[NonEmptyStr, ...] = ()
    depends_on_hypothesis_revision: int | None = Field(default=None, ge=1)
    depends_on_invocation_id: NonEmptyStr | None = None
    cost_entry_ids: tuple[NonEmptyStr, ...] = ()
    audit_only_cost_entry_ids: tuple[NonEmptyStr, ...] = ()


class SourceJointState(SessionContractModel):
    """Rich trace projection; ``working_set()`` is the strict schema subset."""

    sources: tuple[JointSource, ...]
    selection_reason: Reason | None
    conflict_ids: tuple[NonEmptyStr, ...] = ()
    failures: tuple[SourceFailure, ...] = ()
    selection_history: tuple[SelectionRecord, ...] = ()

    @property
    def duplicate_evidence_ids(self) -> tuple[str, ...]:
        seen_hashes: set[str] = set()
        seen_groups: set[str] = set()
        duplicates: list[str] = []
        for source in self.sources:
            if not source.evidence_ids:
                continue
            duplicate_source = (
                source.content_hash in seen_hashes
                or source.independence_group_id in seen_groups
            )
            if duplicate_source:
                duplicates.extend(source.evidence_ids)
            else:
                seen_hashes.add(source.content_hash)
                seen_groups.add(source.independence_group_id)
        return tuple(dict.fromkeys(duplicates))

    @property
    def independent_evidence_count(self) -> int:
        seen_hashes: set[str] = set()
        seen_groups: set[str] = set()
        count = 0
        for source in self.sources:
            if not source.evidence_ids:
                continue
            if source.content_hash in seen_hashes or source.independence_group_id in seen_groups:
                continue
            seen_hashes.add(source.content_hash)
            seen_groups.add(source.independence_group_id)
            count += 1
        return count

    @property
    def status(self) -> str:
        if self.sources and all(source.status in {"failed", "cancelled"} for source in self.sources):
            if not any(source.evidence_ids for source in self.sources):
                return "failed"
        if any(source.status in {"failed", "cancelled", "partial", "pending", "running"} for source in self.sources):
            return "partial"
        return "completed"

    @property
    def global_failure(self) -> bool:
        return self.status == "failed"

    def working_set(self) -> dict[str, Any]:
        return {
            "sources": [source.projection() for source in self.sources],
            "selection_reason": (
                self.selection_reason.model_dump(mode="json") if self.selection_reason else None
            ),
            "conflict_ids": list(self.conflict_ids),
        }


@dataclass(frozen=True)
class SourceStepResult:
    request: NextSourceRequest
    invocation_id: str | None
    execution_status: str
    trace_ref: TraceRef
    cost_entry_ids: tuple[str, ...] = ()
    audit_only_cost_entry_ids: tuple[str, ...] = ()
    failure: SourceFailure | None = None


@dataclass(frozen=True)
class MultiSourceResult:
    investigation_id: str
    question_graph: QuestionGraph
    hypothesis_set: HypothesisSet
    working_set: WorkingSet
    state: SourceJointState

    @property
    def budget_ledger(self) -> dict[str, Any]:
        return copy.deepcopy(self.working_set.budget_ledger)

    @property
    def status(self) -> str:
        return self.state.status

    @property
    def global_failure(self) -> bool:
        return self.state.global_failure


def investigate_source_descriptor() -> ToolDescriptor:
    """Catalog entry only; the coordinator binds the current parent runner."""

    window_schema = {
        "type": "object",
        "required": ["t_start", "t_end", "timebase_id", "timebase_version"],
        "properties": {
            "t_start": {"type": "number", "minimum": 0},
            "t_end": {"type": "number", "exclusiveMinimum": 0},
            "timebase_id": {"type": "string", "minLength": 1},
            "timebase_version": {"type": "string", "minLength": 1},
        },
        "additionalProperties": False,
    }
    dependency = {"type": "array", "items": {"type": "string", "minLength": 1}, "uniqueItems": True}
    return ToolDescriptor(
        capability_id="investigate_source",
        capability_version="1.0.0",
        provider_id="builtin.session.multisource",
        provider_version="1.0.0",
        input_schema={
            "type": "object",
            "required": [
                "source_id", "question_id", "window", "modality",
                "depends_on_evidence_ids", "depends_on_hypothesis_revision",
                "depends_on_invocation_id",
            ],
            "properties": {
                "source_id": {"type": "string", "minLength": 1},
                "question_id": {"type": "string", "pattern": "^q_[A-Za-z0-9_-]+$"},
                "hypothesis_id": {"type": ["string", "null"], "pattern": "^hyp_[A-Za-z0-9_-]+$"},
                "window": window_schema,
                "modality": {"enum": sorted(_MODALITIES)},
                "target_entity_ids": dependency,
                "target_tracklet_ids": dependency,
                "depends_on_evidence_ids": dependency,
                "depends_on_hypothesis_revision": {"type": ["integer", "null"], "minimum": 1},
                "depends_on_invocation_id": {"type": ["string", "null"], "pattern": "^call_[A-Za-z0-9_-]+$"},
            },
            "additionalProperties": False,
        },
        handler=None,
        permission="read",
        engine="openjiuwen.ReActAgent",
    )


def source_specs_from_videos(
    videos: Iterable[Mapping[str, Any]],
    *,
    calibrations: Mapping[str, Mapping[str, Any]] | None = None,
    topology_ref: str | None = None,
) -> tuple[SourceSpec, ...]:
    """055 T006：把 videos 行 + V35 时钟标定映射为真实 SourceSpec。

    - camera_id 读 videos.camera_id，缺则 video_id 兜底（NonEmptyStr，显式可追溯）。
    - timebase 读视频实测字段，缺则 honest ``legacy-unverified`` 声明（不伪造已校准）。
    - 时钟偏移读最新标定：unknown⇒offset_s=None（绝不写 0）；measured⇒offset/uncertainty；
      shared⇒time_semantics=shared。无标定⇒offset/uncertainty=None（to_shared_window 按 ±60s unknown）。
    - capture_time 存在⇒tz-aware media_start_wall_time（墙钟投影）；缺⇒None（声明未对齐）。
    纯映射，无模型调用；供 MultiSourceCoordinator 与区域融合消费。
    """
    cals = calibrations or {}
    specs: list[SourceSpec] = []
    for video in videos:
        video_id = str(video.get("id") or "")
        if not video_id:
            continue
        raw_hash = str(video.get("sha256") or "")
        content_hash = raw_hash or f"legacy-unverified:{video_id}"
        if raw_hash and not raw_hash.startswith("sha256:"):
            content_hash = f"sha256:{raw_hash}"
        timezone = str(video.get("timezone") or "UTC")
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError, KeyError):
            timezone = "UTC"
        camera_id = str(video.get("camera_id") or "") or video_id
        cal = cals.get(video_id) or {}
        alignment = str(cal.get("alignment") or "unknown")
        time_semantics = "shared" if alignment == "shared" else "camera_relative"
        offset_s = None if alignment in {"unknown", "shared"} else cal.get("offset_s")
        uncertainty_s = cal.get("uncertainty_s")
        if uncertainty_s is not None:
            uncertainty_s = max(0.0, float(uncertainty_s))
        wall_time = _parse_capture_time(video.get("capture_time"), timezone)
        specs.append(SourceSpec(
            source_id=video_id,
            content_hash=content_hash,
            timebase_id=str(video.get("timebase_id") or f"tb_{video_id}"),
            timebase_version=str(video.get("timebase_version") or "legacy-unverified"),
            media_kind=str(video.get("media_kind") or "video"),
            duplicate_of=None,
            independence_group_id=content_hash,
            camera_id=camera_id,
            timezone=timezone,
            time_semantics=time_semantics,
            clock_offset_s=None if offset_s is None else float(offset_s),
            clock_uncertainty_s=uncertainty_s,
            topology_ref=topology_ref,
            media_start_wall_time=wall_time,
        ))
    return tuple(specs)


def _parse_capture_time(value: Any, timezone: str) -> datetime | None:
    """把 videos.capture_time（TEXT ISO8601）解析为 tz-aware 墙钟；缺/非法⇒None（不伪造）。"""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is None:
        try:
            parsed = parsed.replace(tzinfo=ZoneInfo(timezone))
        except (ZoneInfoNotFoundError, ValueError, KeyError):
            parsed = parsed.replace(tzinfo=UTC)
    return parsed


def next_source_request_from_flat(
    *,
    source_id: str,
    source: SourceSpec,
    question_id: str,
    question_zh: str = "",
    question_en: str = "",
    start_s: float = 0.0,
    end_s: float = 0.0,
    duration_s: float = 0.0,
    depends_on_evidence_ids: Iterable[str] = (),
    modality: str = "visual",
    hypothesis_id: str | None = None,
    depends_on_invocation_id: str | None = None,
    why_zh: str = "",
    why_en: str = "",
    estimated_usage: Mapping[str, Any] | None = None,
    idempotency_key: str = "",
) -> NextSourceRequest:
    """055 T017：把生产扁平 investigate_source 参数适配为 typed NextSourceRequest。

    模型面扁平 schema 不变（保分发指纹）；本适配在工具入口补全
    question_id/window/why/estimated_usage/idempotency_key。窗口必须使用该源
    自己的时基（SourceSpec.timebase_id/version），跨源混用时基由
    ``to_shared_window`` 结构拒绝。未知时钟不伪造偏移（SourceSpec 已保证）。
    """

    sid = str(source_id or "").strip()
    if not sid or sid != source.source_id:
        raise MultiSourceError(
            "unknown_source",
            "下一动作指向未登记来源。",
            "The proposed source is not registered.",
        )
    qid = str(question_id or "").strip()
    if not qid:
        raise MultiSourceError(
            "child_context_required",
            "跨源子调查必须绑定一个父问题。",
            "A cross-source child investigation must bind to a parent question.",
        )
    if modality not in _MODALITIES:
        raise MultiSourceError(
            "invalid_modality",
            "子调查模态必须是 visual/audio/ocr/asr/metadata 之一。",
            "Child modality must be one of visual/audio/ocr/asr/metadata.",
        )
    try:
        duration = max(0.0, float(duration_s or 0.0))
        t0 = max(0.0, float(start_s or 0.0))
        t1 = float(end_s or 0.0)
    except (TypeError, ValueError):
        duration, t0, t1 = 0.0, 0.0, 0.0
    if duration > 0.0:
        t0 = min(t0, max(0.0, duration - 0.001))
        t1 = min(t1, duration) if t1 > 0.0 else 0.0
        if t1 <= t0:
            t1 = min(duration, t0 + 2.0)
        if t1 <= t0:
            t0 = max(0.0, duration - 2.0)
            t1 = duration
    if t1 <= t0:
        t1 = t0 + max(1.0, 2.0)
    window = Window(
        t_start=round(t0, 3),
        t_end=round(t1, 3),
        timebase_id=source.timebase_id,
        timebase_version=source.timebase_version,
    )
    deps = tuple(dict.fromkeys(str(v) for v in (depends_on_evidence_ids or ()) if str(v)))
    question_text_zh = str(question_zh or "").strip()
    question_text_en = str(question_en or "").strip() or question_text_zh
    why = _text(
        str(why_zh or "").strip() or (
            f"父调查线索驱动的跨源核查：{question_text_zh or sid}"
        ),
        str(why_en or "").strip() or (
            f"Clue-driven cross-source check from the parent investigation: {question_text_en or sid}"
        ),
    )
    key = str(idempotency_key or "").strip()
    if len(key) < 8:
        digest = hashlib.sha256(
            f"{sid}|{qid}|{window.t_start}|{window.t_end}|{question_text_zh}|{question_text_en}".encode("utf-8")
        ).hexdigest()[:24]
        key = f"flat.{digest}"
    usage = dict(estimated_usage or {}) or {"model_calls": 1}
    return NextSourceRequest(
        source_id=sid,
        question_id=qid,
        hypothesis_id=hypothesis_id or None,
        window=window,
        modality=modality,
        target_entity_ids=(),
        target_tracklet_ids=(),
        depends_on_evidence_ids=deps,
        depends_on_hypothesis_revision=None,
        depends_on_invocation_id=depends_on_invocation_id or None,
        why=why,
        expected_evidence_gain=_text(
            "取得该源在请求窗口的独立观察证据，供父调查交叉核对。",
            "Gain independent observation evidence in the requested window for parent cross-checking.",
        ),
        gap_kind="space",
        estimated_usage=usage,
        idempotency_key=key,
        source=source,
    )


def empty_parent_graph(
    *,
    investigation_id: str,
    tenant_id: str,
    user_id: str,
    policy_version: str = "043.claim-policy@1",
) -> EvidenceGraph:
    """055 T019：父图尚不存在时的空壳（同一属主/会话身份）。

    只用于让 ``merge_source_graph`` 真实执行；不预置任何命题/观察，
    子结论仍出生 suspected/body_eligible=False（SubagentRail 强制）。
    """

    return EvidenceGraph(
        evidence_graph_id=f"evg_{uuid.uuid4().hex[:20]}",
        investigation_id=investigation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        revision=1,
        as_of=datetime.now(UTC),
        status="building",
        policy_version=policy_version,
    )


def _normalize_sources(values: Iterable[SourceSpec | Mapping[str, Any]]) -> tuple[SourceSpec, ...]:
    sources = tuple(value if isinstance(value, SourceSpec) else SourceSpec.model_validate(value) for value in values)
    if not sources:
        raise MultiSourceError("sources_required", "至少需要一个调查来源。", "At least one source is required.")
    by_id: dict[str, SourceSpec] = {}
    by_hash: dict[str, SourceSpec] = {}
    for source in sources:
        if source.source_id in by_id:
            raise MultiSourceError("duplicate_source_id", "来源 ID 必须唯一。", "Source IDs must be unique.")
        if source.duplicate_of is not None:
            original = by_id.get(source.duplicate_of)
            if original is None or original.content_hash != source.content_hash:
                raise MultiSourceError(
                    "duplicate_provenance_invalid",
                    "副本必须指向具有相同内容哈希的已登记来源。",
                    "A duplicate must reference an earlier source with the same content hash.",
                )
        previous = by_hash.get(source.content_hash)
        if previous is not None and previous.independence_group_id != source.independence_group_id \
                and source.duplicate_of is None:
            raise MultiSourceError(
                "independence_violation",
                "相同内容哈希不得登记成新的独立证据来源。",
                "Identical content hashes cannot be registered as independent evidence.",
            )
        by_id[source.source_id] = source
        by_hash[source.content_hash] = source
    return sources


def anonymous_associations(
    sources: Iterable[SourceSpec | Mapping[str, Any]],
    appearances: Iterable[Mapping[str, Any]],
    *,
    topology: CameraTopology | None = None,
) -> dict[str, Any]:
    """Return only anonymous appearance/topology candidates, never identities."""

    specs = _normalize_sources(sources)
    appearances = tuple(appearances)
    by_id = {source.source_id: source for source in specs}
    normalized: list[dict[str, Any]] = []
    for index, raw in enumerate(appearances):
        source_id = str(raw.get("source_id") or "")
        if source_id not in by_id:
            raise MultiSourceError("unknown_appearance_source", "外观记录指向未知来源。", "An appearance references an unknown source.")
        source = by_id[source_id]
        normalized.append({
            **dict(raw),
            "camera_id": source.camera_id,
            "track_id": str(raw.get("track_id") or f"trk_{source_id}_{index}"),
            "evidence": list(raw.get("evidence") or (f"obs_{source_id}",)),
        })
    offsets: dict[str, Any] = {}
    for left in specs:
        for right in specs:
            if left.source_id == right.source_id:
                continue
            if left.clock_offset_s is None or right.clock_offset_s is None:
                uncertainty = max(
                    left.clock_uncertainty_s or 60.0,
                    right.clock_uncertainty_s or 60.0,
                )
                offsets[f"{left.camera_id}->{right.camera_id}"] = unknown_offset(
                    window_ms=uncertainty * 1000.0,
                )
            else:
                uncertainty = max(
                    left.clock_uncertainty_s or 0.0,
                    right.clock_uncertainty_s or 0.0,
                )
                offsets[f"{left.camera_id}->{right.camera_id}"] = {
                    "offset_ms": (right.clock_offset_s - left.clock_offset_s) * 1000.0,
                    "confidence": 0.0 if uncertainty else 0.9,
                    "window_ms": uncertainty * 1000.0,
                    "source": "measured",
                }
    result = reid_candidates(normalized, topology=topology, offsets=offsets)
    used_source_ids = {str(raw.get("source_id") or "") for raw in appearances}
    non_independent: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()
    seen_groups: set[str] = set()
    independent_count = 0
    for source in specs:
        if source.source_id not in used_source_ids:
            continue
        if source.content_hash in seen_hashes or source.independence_group_id in seen_groups:
            non_independent.append({
                "source_id": source.source_id,
                "content_hash": source.content_hash,
                "independence_group_id": source.independence_group_id,
                "reason": _text("重复媒体或同一独立组只作非独立佐证。", "Duplicate media/group is corroboration only.").model_dump(mode="json"),
            })
            continue
        seen_hashes.add(source.content_hash)
        seen_groups.add(source.independence_group_id)
        independent_count += 1
    result.update({
        "candidate_only": True,
        "identity_claim": False,
        "non_independent": non_independent,
        "independent_evidence_count": independent_count,
        "source_time_semantics": {
            source.source_id: {
                "kind": source.time_semantics,
                "timezone": source.timezone,
                "clock_offset_s": source.clock_offset_s,
                "clock_uncertainty_s": source.clock_uncertainty_s,
            }
            for source in specs
        },
    })
    return result


class MultiSourceCoordinator:
    """Execute model-proposed source calls inside one parent Session turn."""

    def __init__(
        self,
        service: InvestigationSession,
        context: SessionTurnContext,
        sources: Iterable[SourceSpec | Mapping[str, Any]],
        *,
        topology: CameraTopology | None = None,
        joint_state: SourceJointState | Mapping[str, Any] | None = None,
    ) -> None:
        if service.turn_runner is None:
            raise MultiSourceError("provider_unavailable", "缺少当前 ReAct runner。", "The current ReAct runner is unavailable.")
        self.service = service
        self.context = context
        self.turn_runner = service.turn_runner
        self.sources = _normalize_sources(sources)
        self.by_id = {source.source_id: source for source in self.sources}
        self.topology = topology
        descriptor = context.invocations.tools.get("investigate_source")
        if descriptor is None:
            raise MultiSourceError(
                "capability_not_found",
                "当前统一工具目录缺少 investigate_source。",
                "The shared tool catalogue does not contain investigate_source.",
            )
        context.invocations.tools["investigate_source"] = replace(descriptor, handler=self._run_child)
        joint_sources = tuple(
            JointSource(
                source_id=source.source_id,
                child_investigation_id=f"{context.investigation_id}_source_{source.source_id}",
                status="pending",
                clock_offset_s=source.clock_offset_s,
                clock_uncertainty_s=source.clock_uncertainty_s,
                topology_ref=source.topology_ref,
                content_hash=source.content_hash,
                independence_group_id=source.independence_group_id,
                camera_id=source.camera_id,
                timezone=source.timezone,
                time_semantics=source.time_semantics,
            )
            for source in self.sources
        )
        if joint_state is None:
            self.state = SourceJointState(
                sources=joint_sources,
                selection_reason=None,
            )
        else:
            self.state = (
                joint_state if isinstance(joint_state, SourceJointState)
                else SourceJointState.model_validate(joint_state)
            )
        self._steps: list[SourceStepResult] = []
        self._pending: list[NextSourceRequest] = []
        self._active_request: NextSourceRequest | None = None
        self._child_graphs: dict[str, EvidenceGraph] = {}
        self._evidence_graph = service.evidence_graph_loader(context.working_set.evidence_graph_ref)
        for record in self.state.selection_history:
            request = self._request(record.request)
            failure = next(
                (item for item in self.state.failures if item.invocation_id == record.invocation_id),
                None,
            )
            accepted = record.execution_status in _ACCEPTED
            self._steps.append(SourceStepResult(
                request=request,
                invocation_id=record.invocation_id or "",
                execution_status=record.execution_status,
                trace_ref=record.trace_ref,
                cost_entry_ids=record.cost_entry_ids if accepted else (),
                audit_only_cost_entry_ids=record.audit_only_cost_entry_ids,
                failure=failure,
            ))

    @property
    def working_set(self) -> WorkingSet:
        current = self.service.store.current_working_set(self.context.investigation_id)
        if current is None:
            raise MultiSourceError("session_state_invalid", "父 WorkingSet 不存在。", "The parent WorkingSet is missing.")
        self.context.working_set = current
        return current

    @property
    def question_graph(self) -> QuestionGraph:
        return self.working_set.question_graph

    @property
    def hypothesis_set(self) -> HypothesisSet:
        return self.working_set.hypothesis_set

    @property
    def budget_ledger(self) -> dict[str, Any]:
        return copy.deepcopy(self.working_set.budget_ledger)

    @property
    def claims(self) -> tuple[Claim, ...]:
        return tuple(claim for source in self.state.sources for claim in source.claims)

    @property
    def trace_refs(self) -> tuple[TraceRef, ...]:
        return tuple(step.trace_ref for step in self._steps)

    @property
    def pending_selections(self) -> tuple[NextSourceRequest, ...]:
        return tuple(self._pending)

    @property
    def result(self) -> MultiSourceResult:
        return MultiSourceResult(
            investigation_id=self.context.investigation_id,
            question_graph=self.question_graph,
            hypothesis_set=self.hypothesis_set,
            working_set=self.working_set,
            state=self.state,
        )

    def _request(self, value: NextSourceRequest | Mapping[str, Any]) -> NextSourceRequest:
        request = value if isinstance(value, NextSourceRequest) else NextSourceRequest.model_validate(value)
        source = self.by_id.get(request.source_id)
        if source is None:
            raise MultiSourceError("unknown_source", "下一动作指向未登记来源。", "The proposed source is not registered.")
        return request.model_copy(update={"source": source})

    def _validate(self, request: NextSourceRequest) -> None:
        current = self.working_set
        if request.question_id not in {node.question_id for node in current.question_graph.questions}:
            raise MultiSourceError("unknown_question", "下一动作指向未知父问题。", "The proposal references an unknown parent question.")
        hypotheses = {item.hypothesis_id for item in current.hypothesis_set.hypotheses}
        if request.hypothesis_id is not None and request.hypothesis_id not in hypotheses:
            raise MultiSourceError("unknown_hypothesis", "下一动作指向未知全局假设。", "The proposal references an unknown global hypothesis.")
        if request.depends_on_hypothesis_revision is not None \
                and request.depends_on_hypothesis_revision != current.hypothesis_set.revision:
            raise MultiSourceError(
                "stale_hypothesis_revision",
                "下一动作基于旧全局假设修订，必须重新评估当前证据。",
                "The proposal uses a stale global-hypothesis revision; re-evaluate current evidence.",
            )
        known_evidence = {
            evidence_id
            for source in self.state.sources
            for evidence_id in source.evidence_ids
        }
        if self._evidence_graph is not None:
            known_evidence.update(self._evidence_graph._evidence_index())
        missing = set(request.depends_on_evidence_ids) - known_evidence
        if missing:
            raise MultiSourceError(
                "unknown_dependency_evidence",
                f"下一动作依赖不存在的证据：{sorted(missing)}。",
                f"The proposal depends on unknown evidence: {sorted(missing)}.",
            )
        if request.depends_on_invocation_id is not None and request.depends_on_invocation_id not in {
            step.invocation_id for step in self._steps if step.execution_status in _ACCEPTED
        }:
            raise MultiSourceError(
                "unknown_dependency_invocation",
                "下一动作依赖不存在或已隔离的调用。",
                "The proposal depends on an unknown or quarantined invocation.",
            )

    def _outcome(self, raw: Any, request: NextSourceRequest) -> ExecutionOutcome:
        if isinstance(raw, ExecutionOutcome):
            outcome = raw
        else:
            candidate = getattr(raw, "execution_outcome", None)
            if candidate is None and isinstance(raw, Mapping):
                candidate = raw.get("execution_outcome")
            if isinstance(candidate, ExecutionOutcome):
                outcome = candidate
            elif isinstance(candidate, Mapping):
                outcome = ExecutionOutcome(**dict(candidate))
            else:
                raise ToolExecutionError("child_outcome_required")
        result = dict(outcome.result or {})
        graph = result.pop("evidence_graph", None)
        updates = getattr(raw, "updates", None)
        if updates is None and isinstance(raw, Mapping):
            updates = raw.get("updates")
        if updates:
            result["parent_updates"] = _json(updates)
        raw_graph = getattr(raw, "evidence_graph", None)
        if raw_graph is not None:
            graph = raw_graph
        elif graph is None and isinstance(raw, Mapping):
            graph = raw.get("evidence_graph")
        if graph is not None:
            typed_graph = graph if isinstance(graph, EvidenceGraph) else EvidenceGraph.model_validate(graph)
            self._child_graphs[request.idempotency_key] = typed_graph
            result["evidence_graph_ref"] = {
                "graph_id": typed_graph.evidence_graph_id,
                "revision": typed_graph.revision,
                "head_claim_ids": list(typed_graph.head_claim_ids),
            }
        result.setdefault("source_id", request.source_id)
        return replace(outcome, result=result)

    def _run_child(self, arguments: dict[str, Any]) -> ExecutionOutcome:
        request = self._active_request
        if request is None or request.arguments() != arguments:
            raise ToolExecutionError("child_context_required")
        child_context = replace(
            self.context,
            working_set=self.working_set,
            source_request=request,
        )
        try:
            raw = self.turn_runner(child_context)
            return self._outcome(raw, request)
        except ToolExecutionError:
            raise
        except Exception as exc:
            outcome = ExecutionOutcome(result={
                "source_id": request.source_id,
                "local_status": "failed",
                "failure": {
                    "code": "child_react_failed",
                    "reason": _text(
                        "该来源的 ReAct 子调查失败；其他来源可继续。",
                        "This source's ReAct child investigation failed; sibling sources may continue.",
                    ).model_dump(mode="json"),
                    "impact": _text(
                        "该来源范围保持未覆盖，相关全局结论必须降级。",
                        "This source remains uncovered and dependent global conclusions are limited.",
                    ).model_dump(mode="json"),
                },
            })
            raise ToolExecutionError("child_react_failed", outcome=outcome) from exc

    @staticmethod
    def _coverage_intent(request: NextSourceRequest) -> dict[str, Any]:
        return {
            "question_id": request.question_id,
            "partition": "sampled",
            "window": request.window.model_dump(mode="json"),
            "roi": {
                "kind": "full_frame",
                "coordinate_space": "not_applicable",
                "bbox": None,
                "polygon": None,
                "frame_width": None,
                "frame_height": None,
                "srid": None,
                "target_entity_ids": list(request.target_entity_ids),
                "target_tracklet_ids": list(request.target_tracklet_ids),
            },
            "modality": request.modality,
            "max_gap_target_s": None,
            "semantic_required": request.modality != "metadata",
            "measurement_required": False,
        }

    def _failure(
        self,
        request: NextSourceRequest,
        terminal: Mapping[str, Any],
        result: Mapping[str, Any],
        audit_cost_ids: tuple[str, ...],
    ) -> SourceFailure | None:
        status = str(terminal["execution_status"])
        execution = terminal.get("execution") or {}
        local_status = str(result.get("local_status") or "")
        if status not in _FAILURES and local_status not in {"failed", "partial"}:
            return None
        raw_failure = result.get("failure") if isinstance(result.get("failure"), Mapping) else {}
        code = (
            "late_rejected" if status == "late_rejected"
            else str(raw_failure.get("code") or (execution.get("error") or {}).get("code") or local_status or status)
        )
        error_text = (execution.get("error") or {}).get("text")
        reason = raw_failure.get("reason") or error_text or _text(
            "该来源未完成调查；失败不得解释为未检出。",
            "This source did not complete; failure is not a negative finding.",
        ).model_dump(mode="json")
        impact = raw_failure.get("impact") or _text(
            "该来源的未覆盖范围仍限制全局结论，其他来源结果保留。",
            "This source's uncovered range limits global conclusions; sibling evidence is retained.",
        ).model_dump(mode="json")
        ranges = raw_failure.get("failed_ranges") or [request.window.model_dump(mode="json")]
        return SourceFailure(
            source_id=request.source_id,
            code=code,
            reason=reason if isinstance(reason, LocalizedText) else LocalizedText.model_validate(reason),
            impact=impact if isinstance(impact, LocalizedText) else LocalizedText.model_validate(impact),
            failed_ranges=tuple(Window.model_validate(item) for item in ranges),
            invocation_id=terminal["invocation_id"],
            execution_status=status,
            audit_only_cost_entry_ids=audit_cost_ids,
        )

    def _merge_graph(self, request: NextSourceRequest, result: Mapping[str, Any]) -> dict[str, Any]:
        raw = self._child_graphs.get(request.idempotency_key)
        if raw is None:
            return {"claim_statuses": [], "claim_ids": [], "conflict_ids": [], "merged_claims": []}
        if self._evidence_graph is None:
            raise MultiSourceError(
                "evidence_graph_required",
                "父证据图不可用，不能合并子结论。",
                "The parent evidence graph is unavailable; child claims cannot be merged.",
            )
        graph = raw if isinstance(raw, EvidenceGraph) else EvidenceGraph.model_validate(raw)
        return self._evidence_graph.merge_source_graph(graph)

    def _apply(
        self,
        request: NextSourceRequest,
        terminal: Mapping[str, Any],
        merge: ToolObservationHook,
        result: Mapping[str, Any],
        graph_summary: Mapping[str, Any],
        failure: SourceFailure | None,
        cost_ids: tuple[str, ...],
        audit_ids: tuple[str, ...],
    ) -> None:
        current = merge.working_set
        accepted = terminal["execution_status"] in _ACCEPTED
        evidence_ids = tuple(
            str(value)
            for value in ((terminal.get("execution") or {}).get("observation_ids") or ())
            if accepted
        )
        old_sources = {source.source_id: source for source in self.state.sources}
        old = old_sources[request.source_id]
        local_status = str(result.get("local_status") or "")
        if terminal["execution_status"] == "late_rejected":
            source_status = "failed"
        elif terminal["execution_status"] == "cancelled":
            source_status = "cancelled"
        elif terminal["execution_status"] == "failed" or local_status == "failed":
            source_status = "failed"
        elif local_status == "partial":
            source_status = "partial"
        else:
            source_status = "completed"
        merged_claims = tuple(graph_summary.get("merged_claims") or ())
        updated = old.model_copy(update={
            "status": source_status,
            "evidence_ids": tuple(dict.fromkeys((*old.evidence_ids, *evidence_ids))),
            "failed_ranges": (
                failure.failed_ranges if failure is not None else old.failed_ranges
            ),
            "claims": (*old.claims, *merged_claims),
            "trace_refs": (
                (*old.trace_refs, TraceRef.model_validate(terminal["trace_ref"]))
                if accepted else old.trace_refs
            ),
            "cost_entry_ids": tuple(dict.fromkeys((*old.cost_entry_ids, *cost_ids))),
            "audit_only_cost_entry_ids": tuple(dict.fromkeys((*old.audit_only_cost_entry_ids, *audit_ids))),
        })
        conflict_ids = tuple(dict.fromkeys((
            *self.state.conflict_ids,
            *(str(value) for value in graph_summary.get("conflict_ids", ())),
        )))
        failures = (*self.state.failures, failure) if failure is not None else self.state.failures
        selection_reason = Reason(
            code="source_selected_by_parent_react",
            text=request.why,
            evidence_ids=request.depends_on_evidence_ids,
        )
        selection = SelectionRecord(
            request=request,
            source_id=request.source_id,
            invocation_id=terminal["invocation_id"],
            execution_status=str(terminal["execution_status"]),
            trace_ref=TraceRef.model_validate(terminal["trace_ref"]),
            parent_working_set_revision=current.revision,
            depends_on_evidence_ids=request.depends_on_evidence_ids,
            depends_on_hypothesis_revision=request.depends_on_hypothesis_revision,
            depends_on_invocation_id=request.depends_on_invocation_id,
            cost_entry_ids=cost_ids,
            audit_only_cost_entry_ids=audit_ids,
        )
        self.state = self.state.model_copy(update={
            "sources": tuple(updated if source.source_id == request.source_id else source for source in self.state.sources),
            "selection_reason": selection_reason,
            "conflict_ids": conflict_ids,
            "failures": failures,
            "selection_history": (*self.state.selection_history, selection),
        })
        updates: dict[str, Any] = {
            "source_joint_state": self.state.working_set(),
        }
        if accepted:
            updates["evidence_graph_ref"] = WorkingSetEvidenceGraphRef(
                graph_id=current.evidence_graph_ref.graph_id,
                revision=max(current.evidence_graph_ref.revision + 1, self._evidence_graph.revision if self._evidence_graph else 0),
                head_claim_ids=tuple(self._evidence_graph.head_claim_ids) if self._evidence_graph else current.evidence_graph_ref.head_claim_ids,
            )
            parent_updates = result.get("parent_updates") or {}
            if not isinstance(parent_updates, Mapping):
                raise MultiSourceError("invalid_parent_update", "父状态更新必须是对象。", "Parent updates must be an object.")
            unknown = set(parent_updates) - {"question_graph", "hypothesis_set"}
            if unknown:
                raise MultiSourceError(
                    "invalid_parent_update",
                    f"子调查不得改写未授权父字段：{sorted(unknown)}。",
                    f"A child may not update unauthorized parent fields: {sorted(unknown)}.",
                )
            updates.update(parent_updates)
        persisted = self.service.apply_multisource_update(
            self.context,
            updates=updates,
            joint_state=self.state,
            selection_reason=selection_reason,
            idempotency_key=request.idempotency_key,
        )
        self.context.working_set = persisted

    def _terminal_result(self, invocation_id: str) -> dict[str, Any]:
        """Read the provider result from 041; T017's summary has no result field."""

        for event in reversed(self.context.invocations._events()):
            if event.get("invocation_id") != invocation_id:
                continue
            if event["event_type"] == "finished" and event["payload"].get("scope") == "invocation":
                return dict(event["payload"].get("result") or {})
            if event["event_type"] == "rejected" and event["payload"].get("rejection_kind") == "late_result":
                return dict(event["payload"]["late_result"].get("result") or {})
        return {}

    def _local_rejection(
        self,
        request: NextSourceRequest,
        current: WorkingSet,
        invocation_id: str | None,
        error: InvocationError,
    ) -> SourceStepResult:
        """Retain a pre-terminal local rejection without inventing cost or evidence."""

        code = error.code
        reason = getattr(error, "message", None) or _text(
            "该来源调用被拒绝，其他来源可继续。",
            "The source invocation was rejected; sibling sources may continue.",
        ).model_dump(mode="json")
        terminal = {
            "invocation_id": invocation_id,
            "execution_status": "failed",
            "trace_ref": current.trace_cursor.model_dump(mode="json"),
            "execution": {
                "observation_ids": [],
                "cost_entry_ids": [],
                "error": {"code": code, "text": reason},
            },
        }
        result = {
            "source_id": request.source_id,
            "local_status": "failed",
            "failure": {
                "code": code,
                "reason": _json(reason),
                "impact": _text(
                    "该来源没有形成有效执行或有效成本，相关范围仍是缺口。",
                    "The source produced no valid execution or accepted cost; its range remains a gap.",
                ).model_dump(mode="json"),
            },
        }
        merge = ToolObservationHook(
            invocations=self.context.invocations,
            working_set=current,
            writer=self.context.working_set_writer,
        )
        failure = self._failure(request, terminal, result, ())
        self._apply(request, terminal, merge, result, {}, failure, (), ())
        step = SourceStepResult(
            request=request,
            invocation_id=invocation_id,
            execution_status="failed",
            trace_ref=current.trace_cursor,
            failure=failure,
        )
        self._steps.append(step)
        return step

    def investigate_source(self, value: NextSourceRequest | Mapping[str, Any]) -> SourceStepResult:
        """Plan/execute one child and merge only its accepted terminal facts."""

        request = self._request(value)
        for previous in self._steps:
            if previous.request.idempotency_key != request.idempotency_key:
                continue
            if previous.request.arguments() != request.arguments() \
                    or previous.request.why != request.why \
                    or previous.request.expected_evidence_gain != request.expected_evidence_gain \
                    or previous.request.estimated_usage != request.estimated_usage:
                raise MultiSourceError(
                    "idempotency_conflict",
                    "同一 investigate_source 幂等键不能对应不同请求。",
                    "The same investigate_source key cannot identify a different request.",
                )
            return previous
        self._validate(request)
        current = self.working_set
        invocation_id: str | None = None
        try:
            planned = self.context.invocations.plan(PlanRequest(
                working_set_revision=current.revision,
                question_id=request.question_id,
                hypothesis_id=request.hypothesis_id,
                parent_invocation_id=request.depends_on_invocation_id,
                capability_id="investigate_source",
                arguments=request.arguments(),
                why=request.why.model_dump(mode="json"),
                expected_evidence_gain=request.expected_evidence_gain.model_dump(mode="json"),
                gap_kind=request.gap_kind,
                estimated_usage=copy.deepcopy(request.estimated_usage),
                coverage_intent=self._coverage_intent(request),
                idempotency_key=request.idempotency_key,
            ))
            invocation_id = str(planned["invocation_id"])
            self._active_request = request
            terminal = self.context.invocations.execute(
                invocation_id,
                current_working_set_revision=current.revision,
                gap_kind=request.gap_kind,
                hypothesis_id=request.hypothesis_id,
            )
        except InvocationError as exc:
            if exc.code in {
                "idempotency_conflict", "revision_conflict", "invocation_cancelled",
                "confirmation_required", "invalid_arguments",
            }:
                raise
            return self._local_rejection(request, current, invocation_id, exc)
        finally:
            self._active_request = None
        merge = ToolObservationHook(
            invocations=self.context.invocations,
            working_set=current,
            writer=self.context.working_set_writer,
        )
        merge.observe(invocation_id)
        status = str(terminal["execution_status"])
        execution = terminal.get("execution") or {}
        cost_ids = tuple(str(value) for value in execution.get("cost_entry_ids") or ())
        accepted_cost = cost_ids if status in _ACCEPTED else ()
        audit_cost = () if status in _ACCEPTED else cost_ids
        result = self._terminal_result(invocation_id)
        if not isinstance(result, Mapping):
            result = {}
        graph_summary = self._merge_graph(request, result) if status in _ACCEPTED else {
            "claim_statuses": [], "claim_ids": [], "conflict_ids": [], "merged_claims": [],
        }
        failure = self._failure(request, terminal, result, audit_cost)
        self._apply(
            request,
            terminal,
            merge,
            result,
            graph_summary,
            failure,
            accepted_cost,
            audit_cost,
        )
        if status in _ACCEPTED:
            for raw in result.get("next_requests") or ():
                self._pending.append(self._request(raw))
        step = SourceStepResult(
            request=request,
            invocation_id=invocation_id,
            execution_status=status,
            trace_ref=TraceRef.model_validate(terminal["trace_ref"]),
            cost_entry_ids=accepted_cost,
            audit_only_cost_entry_ids=audit_cost,
            failure=failure,
        )
        self._steps.append(step)
        return step

    def select_next(self) -> NextSourceRequest:
        """Return the current ReAct's oldest unconsumed evidence-linked proposal."""

        if not self._pending:
            raise MultiSourceError(
                "next_selection_required",
                "当前 ReAct 尚未给出由子证据驱动的下一动作。",
                "The current ReAct has not proposed an evidence-linked next action.",
            )
        request = self._pending.pop(0)
        self._validate(request)
        if request.depends_on_invocation_id is None:
            accepted = [step for step in self._steps if step.execution_status in _ACCEPTED]
            if accepted and not request.depends_on_evidence_ids:
                raise MultiSourceError(
                    "cross_source_dependency_required",
                    "后续来源必须显式依赖先前子证据。",
                    "A follow-up source must explicitly depend on prior child evidence.",
                )
        return request


__all__ = [
    "JointSource",
    "MultiSourceCoordinator",
    "MultiSourceError",
    "MultiSourceResult",
    "NextSourceRequest",
    "SelectionRecord",
    "SharedWindow",
    "SourceFailure",
    "SourceJointState",
    "SourceSpec",
    "SourceStepResult",
    "anonymous_associations",
    "empty_parent_graph",
    "investigate_source_descriptor",
    "next_source_request_from_flat",
    "source_specs_from_videos",
]
