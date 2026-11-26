"""运行产物模型（与 `specs/016-video-agent-superpod/contracts/*.schema.json` 逐字对齐）。

**为什么要有两份**：JSON Schema 是对外契约（测试与前端/集成方读），pydantic 是运行时
写入前的守门人。两者的枚举与条件必须一字不差；`tests/contract/test_superpod_contracts.py`
用同一批样例同时校验两边，防止漂移。

条件规则（缺一即拒，不是提示）：
- `granularity=frame` → `frame_justification` 必填（FR-065）；
- `L3.frame_verify` → `sub_question` + `roi` + `trigger`（FR-015）；
- vision + `status=ok` → `model_quotes` 非空且 `prompt_version` 非空（FR-066）；
- 非 ok → `claims` 必须为空；`not_found` → 双语缺口说明；
- `level=fine` → `frames_seen≥1`；`level=unscanned` → `frames_seen=0`；
- `negation_eligible=true` ⇔ `negation_reason=eligible` 且至少一条负发现；
- `affine`/`crs` 任一缺失 → `geo=null`（FR-067）。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

RunStatus = Literal["queued", "planning", "running", "merging", "succeeded", "partial", "failed", "cancelled"]
NodeKind = Literal[
    "L0.scan", "index_reuse", "L1.segment", "L2.window", "L3.frame_verify",
    "measure", "tile.scan", "tile.detect", "merge",
]
ScopeKind = Literal["video", "segment", "window", "frame", "tile"]
WorkerKind = Literal["perception", "vision", "measure", "merge", "index"]
WorkerStatus = Literal[
    "ok", "unavailable", "not_found", "parse_error", "timeout",
    "budget_exceeded", "cancelled", "rate_limited",
]
CostStatus = Literal["exact", "estimated", "unavailable"]
CoverageLevel = Literal["fine", "index_only", "unscanned"]
Granularity = Literal["segment", "3s", "1s", "frame"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Scope(_Model):
    t0: float | None = Field(default=None, ge=0)
    t1: float | None = Field(default=None, ge=0)
    tile_id: str | None = None
    x: int | None = Field(default=None, ge=0)
    y: int | None = Field(default=None, ge=0)
    w: int | None = Field(default=None, ge=1)
    h: int | None = Field(default=None, ge=1)

    def time_range(self) -> tuple[float, float] | None:
        if self.t0 is None or self.t1 is None:
            return None
        return (self.t0, self.t1)

    def as_dict(self) -> dict:
        return {k: v for k, v in self.model_dump().items() if v is not None}


class FrameJustification(_Model):
    sub_question: str = Field(min_length=1)
    roi: dict[str, Any]
    trigger: str = Field(min_length=1)
    budget_override: dict[str, Any]
    ablation_ref: str | None = None


class RunBudget(_Model):
    max_calls: int = Field(ge=1)
    max_input_tokens: int | None = Field(default=None, ge=1)
    max_usd: float | None = Field(default=None, ge=0)
    deadline_s: int = Field(ge=1)


class CoveragePct(_Model):
    fine_pct: float = Field(ge=0, le=100)
    index_only_pct: float = Field(ge=0, le=100)
    unscanned_pct: float = Field(ge=0, le=100)


class CoverageSummary(_Model):
    by_scope: dict[str, CoveragePct] = Field(default_factory=dict)
    by_camera: dict[str, dict] = Field(default_factory=dict)
    unscanned: list[dict] = Field(default_factory=list)


class Degradation(_Model):
    code: Literal[
        "rate_limited", "timeout", "unavailable", "budget_exceeded", "parse_error",
        "downgraded_fps", "skipped_l2", "skipped_l3", "index_missing",
        "detector_unverified",
    ]
    detail_zh: str = Field(min_length=1)
    detail_en: str = Field(min_length=1)
    at: str


class RunError(_Model):
    code: str
    message_zh: str
    message_en: str


class Versions(_Model):
    workers: dict[str, str] = Field(default_factory=dict)
    models: dict[str, str] = Field(default_factory=dict)
    prompts: dict[str, str] = Field(default_factory=dict)
    seed: int | None = None


class PackRef(_Model):
    id: str = Field(min_length=1)
    version: str = Field(min_length=1)


class Estimate(_Model):
    calls: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    usd: float | None = Field(default=None, ge=0)
    wall_s: float = Field(ge=0)
    coverage_pct: float = Field(ge=0, le=100)


class Actual(_Model):
    calls: int = Field(ge=0)
    input_tokens: int | None = None
    usd: float | None = None
    wall_s: float = Field(ge=0)


class SuperpodRun(_Model):
    schema_version: Literal[1] = 1
    run_id: str = Field(pattern=r"^spr_[A-Za-z0-9_-]{6,}$")
    tenant_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    task_id: str | None = None
    media_kind: Literal["video", "image"]
    media_id: str = Field(min_length=1)
    media_path_digest: str | None = Field(default=None, min_length=8)
    mode: Literal["scan", "focus", "satellite"]
    question: str = Field(min_length=1, max_length=2000)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{16,64}$")
    granularity: Granularity
    frame_justification: FrameJustification | None = None
    budget: RunBudget
    status: RunStatus
    started_at: str | None = None
    finished_at: str | None = None
    first_evidence_at: str | None = None
    cost_total: float | None = None
    cost_status: CostStatus
    coverage_summary: CoverageSummary
    degradations: list[Degradation] = Field(default_factory=list)
    versions: Versions
    pack: PackRef
    index_reuse: Literal["reuse", "partial", "off"]
    index_reuse_reason: str | None = None
    estimated: Estimate
    actual: Actual | None = None
    error: RunError | None = None
    index_stale: bool | None = None
    created_at: str
    updated_at: str | None = None

    @model_validator(mode="after")
    def _rules(self) -> "SuperpodRun":
        terminal = {"succeeded", "partial", "failed", "cancelled"}
        if self.status in terminal and not self.finished_at:
            raise ValueError("terminal status requires finished_at")
        if self.granularity == "frame" and self.frame_justification is None:
            raise ValueError("granularity=frame requires frame_justification (FR-065)")
        if self.index_reuse == "off" and not (self.index_reuse_reason or "").strip():
            raise ValueError("index_reuse=off requires index_reuse_reason (FR-064)")
        if self.status == "succeeded":
            if self.degradations:
                raise ValueError("succeeded cannot carry degradations")
            if self.error is not None:
                raise ValueError("succeeded cannot carry error")
        return self


class QuestionContract(_Model):
    question: str = Field(min_length=1, max_length=2000)
    question_type: str = Field(min_length=1)
    time_range: dict[str, float] | None = None
    negation_eligible: bool = False
    required_coverage: CoverageLevel = "fine"


class PoolsSpec(_Model):
    perception_workers: int = Field(ge=1)
    vision_workers: int = Field(ge=1)
    queue_limit: int = Field(ge=1)


class PlanNode(_Model):
    node_id: str = Field(min_length=3)
    parent_id: str | None = None
    kind: NodeKind
    scope_kind: ScopeKind
    scope: Scope
    camera_id: str | None = None
    tile_id: str | None = None
    worker_id: str | None = None
    worker_version: str | None = None
    sub_question: str | None = None
    roi: dict[str, Any] | None = None
    trigger: str | None = None
    est_calls: int = Field(default=0, ge=0)
    est_cost_usd: float | None = Field(default=None, ge=0)
    priority: float = 0.0

    @model_validator(mode="after")
    def _rules(self) -> "PlanNode":
        if self.kind == "L3.frame_verify":
            if not self.sub_question or self.roi is None or not self.trigger:
                raise ValueError("L3.frame_verify requires sub_question/roi/trigger (FR-015)")
        if self.kind == "L1.segment" and self.scope.time_range() is None:
            raise ValueError("L1.segment requires t0/t1")
        return self


class SuperpodPlan(_Model):
    schema_version: Literal[1] = 1
    run_id: str = Field(pattern=r"^spr_")
    plan_id: str = Field(min_length=3)
    plan_hash: str = Field(pattern=r"^[0-9a-f]{16,64}$")
    mode: Literal["scan", "focus", "satellite"]
    granularity: Granularity
    frame_justification: FrameJustification | None = None
    question_contract: QuestionContract
    nodes: list[PlanNode] = Field(min_length=1)
    pools: PoolsSpec
    index_reuse: Literal["reuse", "partial", "off"]
    index_reuse_reason: str | None = None
    estimated: Estimate
    created_at: str

    @model_validator(mode="after")
    def _rules(self) -> "SuperpodPlan":
        if self.granularity == "frame" and self.frame_justification is None:
            raise ValueError("granularity=frame requires frame_justification (FR-065)")
        if self.index_reuse == "off" and not (self.index_reuse_reason or "").strip():
            raise ValueError("index_reuse=off requires index_reuse_reason (FR-064)")
        roots = [n for n in self.nodes if n.parent_id is None]
        l0 = [n for n in roots if n.kind == "L0.scan"]
        if len(l0) != 1:
            raise ValueError("plan requires exactly one L0.scan root (FR-061)")
        return self


class AnalysisTask(_Model):
    schema_version: Literal[1] = 1
    run_id: str = Field(pattern=r"^spr_")
    node_id: str = Field(min_length=3)
    parent_id: str | None = None
    kind: NodeKind
    scope_kind: ScopeKind
    scope: Scope
    camera_id: str | None = None
    tile_id: str | None = None
    state: Literal["pending", "ready", "running", "done", "failed", "skipped", "cancelled"]
    skip_reason: Literal[
        None, "budget_exceeded", "upstream_failed", "unavailable", "cancelled_by_user"
    ] = None
    attempts: int = Field(default=0, ge=0, le=3)
    worker_id: str | None = None
    worker_version: str | None = None
    deadline_at: str | None = None
    budget: dict[str, int | None] | None = None
    input_digest: str | None = None
    output_ref: str | None = None
    cost: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    started_at: str | None = None
    finished_at: str | None = None
    sub_question: str | None = None
    roi: dict[str, Any] | None = None
    trigger: str | None = None

    @model_validator(mode="after")
    def _rules(self) -> "AnalysisTask":
        if self.kind == "L3.frame_verify":
            if not self.sub_question or self.roi is None or not self.trigger:
                raise ValueError("L3.frame_verify requires sub_question/roi/trigger (FR-015)")
        if self.state == "skipped" and not self.skip_reason:
            raise ValueError("skipped requires skip_reason")
        if self.state in {"done", "failed", "cancelled"} and not self.finished_at:
            raise ValueError("terminal node state requires finished_at")
        return self


class Entity(_Model):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    track_id: str = Field(min_length=1)
    #: 契约字段名是 `class`（Python 关键字）；序列化时用 `by_alias=True` 写回原样。
    entity_class: str = Field(alias="class", min_length=1)
    bbox: list[float] | None = None
    first_seen: float | None = None
    last_seen: float | None = None


class Measurement(_Model):
    name: str = ""
    value: float = 0.0
    unit: str = ""
    method: str = ""
    uncertainty: float | None = None


class ModelQuote(_Model):
    text: str = Field(min_length=1, max_length=2000)
    lang: Literal["zh", "en"]
    model: str = Field(min_length=1)
    version: str | None = None


class Confidence(_Model):
    value: float = Field(ge=0, le=1)
    basis: str = ""
    calibrated: bool = False


class ObservationNote(_Model):
    kind: Literal["activity", "change_point", "object", "text", "note"]
    t0: float | None = Field(default=None, ge=0)
    t1: float | None = Field(default=None, ge=0)
    score: float
    text_zh: str | None = None
    text_en: str | None = None
    payload: dict[str, Any] | None = None


class Claim(_Model):
    claim_id: str
    statement_zh: str = Field(min_length=1)
    statement_en: str = Field(min_length=1)
    status: Literal["unverified", "suspected", "confirmed", "refuted"]
    evidence_result_ids: list[str] = Field(min_length=1)
    coverage_level: CoverageLevel | None = None
    conflict_id: str | None = None


class CacheInfo(_Model):
    hit: bool
    key: str = Field(min_length=8)
    source_run_id: str | None = None


class ResultCost(_Model):
    calls: int = Field(default=0, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    frames: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, ge=0)
    amount: float | None = None
    amount_status: CostStatus = "unavailable"


class WorkerResult(_Model):
    schema_version: Literal[1] = 1
    result_id: str = Field(min_length=3)
    run_id: str = Field(pattern=r"^spr_")
    node_id: str = Field(min_length=3)
    worker_id: str = Field(min_length=3)
    worker_version: str = Field(min_length=1)
    worker_kind: WorkerKind
    status: WorkerStatus
    scope: Scope
    camera_id: str | None = None
    entities: list[Entity] = Field(default_factory=list)
    measurement: Measurement | None = None
    model_quotes: list[ModelQuote] = Field(default_factory=list)
    confidence: Confidence | None = None
    observations: list[ObservationNote] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    cache: CacheInfo | None = None
    cost: ResultCost
    notes_zh: str | None = None
    notes_en: str | None = None
    started_at: str
    finished_at: str
    deterministic: bool
    prompt_version: str | None = None
    source_frames: list[float] = Field(default_factory=list)
    created_at: str | None = None

    @model_validator(mode="after")
    def _rules(self) -> "WorkerResult":
        if self.worker_kind == "vision" and self.status == "ok":
            if not self.model_quotes:
                raise ValueError("vision worker with status=ok requires model_quotes (FR-066)")
            if not (self.prompt_version or "").strip():
                raise ValueError("vision worker with status=ok requires prompt_version (FR-013)")
        if self.status != "ok" and self.claims:
            raise ValueError("non-ok result cannot carry claims")
        if self.status == "not_found":
            if not (self.notes_zh or "").strip() or not (self.notes_en or "").strip():
                raise ValueError("not_found requires bilingual notes")
        return self


class CoverageEntry(_Model):
    scope_kind: ScopeKind
    scope_id: str = Field(min_length=1)
    t0: float | None = Field(default=None, ge=0)
    t1: float | None = Field(default=None, ge=0)
    tile_id: str | None = None
    camera_id: str = Field(default="default", min_length=1)
    level: CoverageLevel
    frames_seen: int = Field(default=0, ge=0)
    frames_dedup: int = Field(default=0, ge=0)
    max_gap_s: float = Field(default=0.0, ge=0)
    negative_finding_id: str | None = None
    sources: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _rules(self) -> "CoverageEntry":
        if self.level == "fine" and self.frames_seen < 1:
            raise ValueError("level=fine requires frames_seen>=1")
        if self.level == "unscanned" and self.frames_seen != 0:
            raise ValueError("level=unscanned requires frames_seen=0")
        if self.scope_kind == "tile" and not self.tile_id:
            raise ValueError("tile scope requires tile_id")
        return self


class NegativeFinding(_Model):
    id: str = Field(min_length=1)
    scope_id: str = Field(min_length=1)
    method: str = Field(min_length=1)
    coverage_level: Literal["fine", "index_only"] | None = None
    created_at: str


class CoverageLedger(_Model):
    schema_version: Literal[1] = 1
    run_id: str = Field(pattern=r"^spr_")
    duration_s: float | None = Field(default=None, ge=0)
    entries: list[CoverageEntry] = Field(default_factory=list)
    evidence_status: Literal["pending", "sufficient", "insufficient", "contradicted"] = "pending"
    negation_eligible: bool = False
    negation_reason: Literal[
        "eligible", "not_applicable", "insufficient_fine_coverage", "sampling_gap",
        "index_stale", "decode_gap", "model_unavailable", "budget_exhausted",
        "control_invalid", "no_negative_finding",
    ] = "not_applicable"
    negative_findings: list[NegativeFinding] = Field(default_factory=list)
    by_camera: dict[str, CoveragePct] = Field(default_factory=dict)
    notes_zh: str | None = None
    notes_en: str | None = None
    created_at: str | None = None

    @model_validator(mode="after")
    def _rules(self) -> "CoverageLedger":
        if self.negation_eligible:
            if self.negation_reason != "eligible":
                raise ValueError("negation_eligible=true requires negation_reason=eligible")
            if not self.negative_findings:
                raise ValueError("negation_eligible=true requires at least one negative finding")
        else:
            if self.negation_reason == "eligible":
                raise ValueError("negation_reason=eligible requires negation_eligible=true")
            if self.negative_findings:
                raise ValueError("negation_eligible=false must not carry negative findings")
        return self


class TileGeo(_Model):
    origin_x: float
    origin_y: float
    crs: str = Field(min_length=2)
    pixel_size_x: float | None = None
    pixel_size_y: float | None = None


class TileSpec(_Model):
    schema_version: Literal[1] = 1
    run_id: str = Field(pattern=r"^spr_")
    tile_id: str = Field(min_length=1)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1, le=1024)
    h: int = Field(ge=1, le=1024)
    overlap_px: int = Field(ge=0)
    parent_width: int = Field(ge=1)
    parent_height: int = Field(ge=1)
    affine: list[float] | None = None
    crs: str | None = None
    geo: TileGeo | None = None
    state: Literal["pending", "done", "failed", "skipped"] = "pending"
    source_digest: str | None = None

    @model_validator(mode="after")
    def _rules(self) -> "TileSpec":
        if self.affine is not None and len(self.affine) != 6:
            raise ValueError("affine must be [a,b,c,d,e,f]")
        if (self.affine is None or not self.crs) and self.geo is not None:
            raise ValueError("geo must be null when affine or crs is missing (FR-067)")
        if self.x + self.w > self.parent_width or self.y + self.h > self.parent_height:
            raise ValueError("tile outside parent bounds")
        return self


class ConflictRecord(_Model):
    schema_version: Literal[1] = 1
    conflict_id: str = Field(min_length=3)
    run_id: str = Field(pattern=r"^spr_")
    a_result_id: str = Field(min_length=3)
    b_result_id: str = Field(min_length=3)
    node_a_id: str | None = None
    node_b_id: str | None = None
    axis: Literal["time", "entity", "verdict", "measurement"]
    resolution: Literal["unresolved", "measurement_wins", "human_review", "dropped"]
    review_status: Literal["not_required", "pending", "approved", "rejected"]
    scope: Scope | None = None
    a_summary_zh: str | None = None
    b_summary_zh: str | None = None
    notes_zh: str = Field(min_length=1)
    notes_en: str = Field(min_length=1)
    created_at: str

    @model_validator(mode="after")
    def _rules(self) -> "ConflictRecord":
        if self.resolution == "unresolved" and self.review_status == "not_required":
            raise ValueError("unresolved conflict requires review (FR-022)")
        if self.resolution == "measurement_wins" and self.axis not in {"measurement", "time"}:
            raise ValueError("measurement_wins only valid on measurement/time axis")
        return self


CONTRACT_MODELS: dict[str, type[BaseModel]] = {
    "superpod-run": SuperpodRun,
    "superpod-plan": SuperpodPlan,
    "analysis-task": AnalysisTask,
    "worker-result": WorkerResult,
    "coverage-ledger": CoverageLedger,
    "tile-spec": TileSpec,
    "conflict-record": ConflictRecord,
}
