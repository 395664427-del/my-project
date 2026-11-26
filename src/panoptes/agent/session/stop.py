"""043 T019 deterministic stop gates for a unified investigation session.

The model may propose a stop, but it cannot declare a complete answer.  This
module consumes the already validated QuestionGraph, HypothesisSet,
DeliveryState, BudgetLedger, EvidenceGraph and CoverageCube facts.  It never
executes a tool, invokes a model, writes a trace, or mutates an input snapshot.

``answered`` requires every gate in data-model §12.1.  Resource exhaustion,
unknown balances and missing state fail closed to partial/unknown/blocked.
Review/withdrawal/falsification failures emit explicit reopen directives;
``apply_reopen`` is the small, idempotent state-transition helper for the later
session service.  No-progress *detection* belongs to T058; this module only
accepts its typed signal so recovery cannot accidentally become full success.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Literal

from pydantic import Field, model_validator

from ...evidence.coverage import CoverageCube, Modality, NegativeAssessment
from ...evidence.graph import Claim, EvidenceError, EvidenceGraph
from .budget import BudgetLedger
from .contracts import LocalizedText, QuestionGraph, QuestionNode, Reason, SessionContractModel
from .state import DeliveryState, HypothesisSet, WorkingSet

SessionStopStatus = Literal["answered", "partial_verified", "partial", "unknown", "blocked"]
ANSWER_STOP_REASONS = frozenset({"goal_closed_low_gain", "user_requested_stop"})
_RESOURCE_STOP_REASONS = {
    "budget_exhausted": "budget_limit_reached",
    "budget_limit_reached": "budget_limit_reached",
    "iteration_limit_reached": "iteration_limit_reached",
    "time_limit_reached": "time_limit_reached",
    "deadline_reached": "time_limit_reached",
}
_KNOWN_NON_ANSWER_REASONS = frozenset({
    *_RESOURCE_STOP_REASONS,
    "capability_blocked",
    "no_progress_stop",
})
_TERMINAL_QUESTION_STATES = frozenset({"satisfied", "falsified", "undeterminable"})
# 051 L3.1: claim-level failure codes. A body-eligible Claim referenced by none of
# these is a *verified* proposition; the verified subset lets the stop status report
# ``partial_verified`` (some propositions verified, the rest explicitly rejected/open)
# instead of a blanket ``partial``. This refines granularity only — it never relaxes a
# gate: ``answered`` still requires zero findings (Constitution V).
_FAILURE_CLAIM_CODES = frozenset({
    "body_claim_policy_failed",
    "verification_rejected",
    "verification_not_performed",
    "verification_undecidable",
    "content_read_required",
    "negative_coverage_missing",
    "negative_coverage_insufficient",
})
_OPEN_HYPOTHESIS_STATES = frozenset({"proposed", "active", "undetermined"})
_DECLARED_OPTIONAL_DELIVERY_STATES = frozenset({
    "delivered", "missing", "failed", "cancelled", "superseded",
})


class NoProgressSignal(SessionContractModel):
    """Reserved T058 input; detection and recovery selection stay outside StopPolicy."""

    consecutive_no_gain: int = Field(ge=0)
    recovery_recommended: Literal["change_window", "change_method", "backtrack", "stop"] | None = None
    reason: Reason | None = None

    @model_validator(mode="after")
    def _recovery_is_explained(self) -> NoProgressSignal:
        if self.recovery_recommended is not None and self.reason is None:
            raise ValueError("no-progress recovery requires a bilingual reason")
        return self


class ReopenDirective(SessionContractModel):
    question_id: str
    reason: Reason


class StopDecision(SessionContractModel):
    status: SessionStopStatus
    stop_reason: str
    reasons: tuple[Reason, ...] = ()
    reopen_directives: tuple[ReopenDirective, ...] = ()
    continue_investigation: bool = False
    open_question_ids: tuple[str, ...] = ()
    no_progress: NoProgressSignal | None = None
    #: 051 L3.1: body-eligible Claims that passed every applicable verification gate.
    #: Mirrors the answer's "verified / [Unverified·Reopened]" split so the status is
    #: auditable at proposition granularity. Empty for answered/partial/unknown/blocked
    #: unless a verified subset coexists with explicit failures (partial_verified).
    verified_claim_ids: tuple[str, ...] = ()

    @property
    def answered(self) -> bool:
        return self.status == "answered"

    @property
    def reason_codes(self) -> tuple[str, ...]:
        return tuple(item.code for item in self.reasons)

    @property
    def reopen_question_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.question_id for item in self.reopen_directives))


_REASON_TEXT: dict[str, tuple[str, str]] = {
    "question_graph_empty": (
        "没有非空子问题图，不能证明规划或回答已经完成。",
        "The question graph is empty; neither planning nor a complete answer is proven.",
    ),
    "required_questions_missing": (
        "子问题图没有必需子问题，不能把空验收集合当作完整成功。",
        "The graph has no required questions; an empty acceptance set is not complete success.",
    ),
    "required_questions_open": (
        "仍有必需子问题未达到各自允许的终态。",
        "Required questions have not all reached their explicitly allowed terminal states.",
    ),
    "capability_blocked": (
        "必需子问题或图处于能力阻塞/取消状态，不能完整回答。",
        "A required question or the graph is capability-blocked/cancelled, so a complete answer is forbidden.",
    ),
    "budget_limit_reached": (
        "预算已触顶，只能保留部分结果，不能标记完整回答。",
        "The budget limit was reached; only a partial result is allowed.",
    ),
    "iteration_limit_reached": (
        "迭代上限已到达，不能据此宣称目标完成。",
        "The iteration limit was reached; that does not prove goal completion.",
    ),
    "time_limit_reached": (
        "时间上限已到达，不能据此宣称目标完成。",
        "The time limit was reached; that does not prove goal completion.",
    ),
    "budget_balance_unknown": (
        "预算余额未知，不得按仍有余量或完整成功处理。",
        "The budget balance is unknown; it cannot be treated as available budget or complete success.",
    ),
    "evidence_graph_empty": (
        "没有可核对的证据图头部结论，完整回答状态未知。",
        "No verifiable head Claim exists in the evidence graph; completion is unknown.",
    ),
    "body_claim_missing": (
        "没有可进入正文的有效 Claim，不能形成完整回答。",
        "No active body-eligible Claim exists, so a complete answer cannot be formed.",
    ),
    "body_claim_policy_failed": (
        "正文 Claim 未满足其类型证据政策或引用门。",
        "A body Claim failed its type-specific evidence policy or citation gate.",
    ),
    "verification_not_performed": (
        "正文 Claim 所需的形式、内容或推理复核未执行。",
        "Required formal, content, or reasoning verification for a body Claim was not performed.",
    ),
    "verification_rejected": (
        "形式、内容或推理复核不支持正文 Claim，相关子问题必须重开。",
        "Formal, content, or reasoning verification rejected a body Claim; its questions must reopen.",
    ),
    "verification_undecidable": (
        "复核无法判定正文 Claim 是否受支持，不得视为通过。",
        "Verification could not decide whether a body Claim is supported; this is not a pass.",
    ),
    "content_read_required": (
        "内容复核缺少对实际证据或产物的读取，不能仅核对文本和指针。",
        "Content verification lacks an actual evidence/artifact read; text and pointers alone are insufficient.",
    ),
    # 051 T019/L4 (A1): the review actually ran and explicitly recorded that the
    # reviewer is not independent (e.g. single-model deployment).  Body propositions
    # may still be presented with mandatory disclosure, but the turn is never a
    # complete ``answered`` success without independent endorsement (Constitution V).
    "independent_review_unavailable": (
        "正文命题已通过形式/内容/推理复核，但复核与作答为同一模型或缺少独立复核，不构成独立背书；只能按部分验证交付。",
        "Body propositions passed formal/content/reasoning review, but the reviewer is the same model as the producer or independent review is missing; no independent endorsement exists, so delivery stays partial.",
    ),
    "negative_coverage_missing": (
        "否定 Claim 缺少对应问题的覆盖评估。",
        "A negative Claim has no assessment for its corresponding question and scope.",
    ),
    "negative_coverage_insufficient": (
        "否定 Claim 的时间、空间、对象、模态、密度或对照覆盖不足。",
        "A negative Claim lacks required time, space, entity, modality, density, or control coverage.",
    ),
    "alternative_hypotheses_unresolved": (
        "仍有未处理替代解释，不得静默丢弃后完整结案。",
        "Unresolved alternative explanations remain and cannot be silently discarded.",
    ),
    "critical_hypothesis_falsified": (
        "关键假设已被否证，相关子问题必须重开。",
        "A critical hypothesis was falsified; the related question must reopen.",
    ),
    "evidence_withdrawn": (
        "结论依赖的证据已撤回，相关子问题必须重开。",
        "Evidence supporting a conclusion was withdrawn; dependent questions must reopen.",
    ),
    "evidence_graph_stale": (
        "证据图已过期，不能沿用旧正文结论完整结案。",
        "The evidence graph is stale; old body Claims cannot support complete closure.",
    ),
    "hypothesis_state_unknown": (
        "假设集合缺失，无法证明替代解释已经处理。",
        "The HypothesisSet is missing, so alternative-explanation handling is unknown.",
    ),
    "delivery_state_missing": (
        "交付状态缺失，无法证明必需产物已经交付。",
        "DeliveryState is missing, so required artifact completion cannot be proven.",
    ),
    "required_delivery_incomplete": (
        "必需交付物不存在、未交付或未通过真实校验。",
        "A required delivery is absent, undelivered, or has not passed real validation.",
    ),
    "optional_delivery_undeclared": (
        "可选交付物的缺口尚未明确声明。",
        "An optional delivery gap has not been explicitly declared.",
    ),
    "illegal_stop_reason": (
        "停止理由不成立；模型自称完成或资源上限都不是合法完整停止理由。",
        "The stop reason is invalid; model self-declaration or a resource cap is not a legal complete-stop reason.",
    ),
    "no_progress_stop": (
        "后续进度评估要求因连续无新增证据而停止，不得包装为完整回答。",
        "The progress assessment requests a no-progress stop; it must not be presented as a complete answer.",
    ),
}


def _reason(code: str, evidence_ids: Iterable[str] = ()) -> Reason:
    zh, en = _REASON_TEXT[code]
    return Reason(
        code=code,
        text=LocalizedText(zh=zh, en=en),
        evidence_ids=tuple(sorted(set(evidence_ids))),
    )


class _Findings:
    """Stable code/question aggregation; input ordering cannot change the decision."""

    def __init__(self) -> None:
        self.evidence_by_code: dict[str, set[str]] = {}
        self.reopen: dict[tuple[str, str], set[str]] = {}

    def add(
        self,
        code: str,
        *,
        evidence_ids: Iterable[str] = (),
        reopen_questions: Iterable[str] = (),
        reopen_code: str | None = None,
    ) -> None:
        self.evidence_by_code.setdefault(code, set()).update(evidence_ids)
        for question_id in reopen_questions:
            key = (question_id, reopen_code or code)
            self.reopen.setdefault(key, set()).update(evidence_ids)

    def reasons(self) -> tuple[Reason, ...]:
        return tuple(
            _reason(code, self.evidence_by_code[code])
            for code in sorted(self.evidence_by_code)
        )

    def directives(self) -> tuple[ReopenDirective, ...]:
        return tuple(
            ReopenDirective(question_id=question_id, reason=_reason(code, evidence_ids))
            for (question_id, code), evidence_ids in sorted(self.reopen.items())
        )


def _as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, BudgetLedger):
        return value.snapshot()
    return {}


def _layer(record: Any, path: tuple[str | int, ...]) -> Mapping[str, Any] | None:
    value = record
    for part in path:
        if isinstance(value, (list, tuple)) and isinstance(part, int):
            value = value[part] if part < len(value) else None
        elif isinstance(value, Mapping):
            value = value.get(part)
        else:
            value = getattr(value, part, None)
        if value is None:
            return None
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "model_dump"):
        dumped = value.model_dump(mode="python")
        return dumped if isinstance(dumped, Mapping) else None
    return None


def _verification_paths(record: Any) -> list[tuple[str | int, ...]]:
    paths = [("formal",), ("content",), ("reasoning",)]
    aspects = record.get("aspects", []) if isinstance(record, Mapping) else getattr(record, "aspects", [])
    for index, _aspect in enumerate(aspects or []):
        paths.extend((("aspects", index, "formal"), ("aspects", index, "content"), ("aspects", index, "reasoning")))
    return paths


def _actual_read(layer: Mapping[str, Any]) -> bool:
    for read in layer.get("reads", []) or []:
        if isinstance(read, Mapping) and read.get("read_status") == "read":
            return True
        if getattr(read, "read_status", None) == "read":
            return True
    return False


def _aspect_reopen_ids(record: Any) -> set[str]:
    aspects = record.get("aspects", []) if isinstance(record, Mapping) else getattr(record, "aspects", [])
    result: set[str] = set()
    for aspect in aspects or []:
        values = aspect.get("reopen_question_ids", []) if isinstance(aspect, Mapping) else getattr(
            aspect, "reopen_question_ids", [],
        )
        result.update(str(item) for item in values or [])
    return result


def _body_claims(graph: EvidenceGraph) -> tuple[list[Claim], list[Claim], bool]:
    by_id = {item.claim_id: item for item in graph.claims}
    heads: list[Claim] = []
    valid = True
    for claim_id in graph.head_claim_ids:
        claim = by_id.get(claim_id)
        if claim is None:
            valid = False
            continue
        heads.append(claim)
    body = [item for item in heads if item.lifecycle_state == "active" and item.body_eligible]
    return heads, body, valid


_OBSERVATION_MODALITY: dict[str, Modality] = {
    "visual": "visual",
    "detection": "visual",
    "tracking": "visual",
    "ocr": "ocr",
    "asr": "asr",
    "retrieval": "metadata",
    "human": "metadata",
}


def _negative_modalities(
    claim: Claim,
    question: QuestionNode,
    evidence_graph: EvidenceGraph,
) -> tuple[Modality, ...]:
    """Map required Observation kinds to explicit, non-composite coverage lanes."""
    evidence_ids = set(claim.evidence_ids)
    evidence_ids.update(
        item.observation_id for item in evidence_graph.measurements
        if item.measurement_id in claim.evidence_ids
    )
    linked = [
        item for item in evidence_graph.observations if item.observation_id in evidence_ids
    ]
    kinds = question.required_evidence.observation_kinds
    if not kinds:
        return tuple(sorted({item.modality for item in linked}))
    modalities: set[Modality] = set()
    for kind in kinds:
        if kind == "tool_output":
            modalities.update(item.modality for item in linked if item.observation_type == kind)
            continue
        if kind == "asr":
            # The adapter's legacy ASR lane is ``audio``; either spelling must be
            # explicit in the actual Observation, never inferred from visual data.
            actual = {
                item.modality for item in linked
                if item.observation_type == "asr" and item.modality in {"asr", "audio"}
            }
            modalities.update(actual or {"asr"})
            continue
        modality = _OBSERVATION_MODALITY.get(kind)
        if modality is not None:
            modalities.add(modality)
    return tuple(sorted(modalities))


def _assess_negative_claim(
    cube: CoverageCube,
    claim: Claim,
    question: QuestionNode | None,
    evidence_graph: EvidenceGraph,
) -> tuple[list[NegativeAssessment], tuple[str, ...]]:
    """Project Claim/QuestionGraph policies onto the domain negative gate."""
    if question is None:
        return [], ("question_policy_missing",)
    if claim.claim_type not in question.required_evidence.claim_types:
        return [], ("question_claim_policy_mismatch",)
    if not claim.evidence_policy.negative_assessment_ref:
        return [], ("negative_policy_missing",)
    modalities = _negative_modalities(claim, question, evidence_graph)
    if not modalities:
        return [], ("modality_requirement_unresolved",)
    require_measurement = (
        claim.evidence_policy.triplet_required
        or claim.evidence_policy.measurement_requirement == "required"
        or question.required_evidence.measurement_requirement == "required"
    )
    assessments: list[NegativeAssessment] = []
    for source_id in claim.scope.source_ids:
        for window in claim.scope.windows:
            for roi in claim.scope.rois:
                for modality in modalities:
                    assessments.append(cube.assess_negative(
                        claim_id=claim.claim_id,
                        window=window,
                        question_id=question.question_id,
                        roi=roi,
                        modality=modality,
                        source_id=source_id,
                        required_entity_ids=list(roi.target_entity_ids),
                        required_tracklet_ids=list(roi.target_tracklet_ids),
                        require_measurement=require_measurement,
                        # Every body-eligible negative names a negative policy;
                        # its configured positive control must be valid.  The
                        # lower-level flag remains only for legacy/direct calls.
                        require_control=True,
                    ))
    return assessments, ()


class StopPolicy:
    """Pure deterministic stop adjudicator; no runtime/model/storage side effects."""

    def evaluate_working_set(
        self,
        working_set: WorkingSet,
        *,
        evidence_graph: EvidenceGraph | None,
        coverage_cube: CoverageCube | Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> StopDecision:
        """Project a WorkingSet without copying it into a second state authority."""

        cube = working_set.coverage_cube if coverage_cube is None else coverage_cube
        if isinstance(cube, CoverageCube):
            negative_assessments = cube.negative_assessments
            coverage_records = cube.records
        else:
            negative_assessments = cube.get("negative_assessments", ()) if isinstance(cube, Mapping) else ()
            coverage_records = cube.get("records", ()) if isinstance(cube, Mapping) else ()

        withdrawn = set(kwargs.pop("withdrawn_evidence_ids", ()) or ())
        for invalidation in working_set.invalidations:
            if invalidation.fingerprint_item == "withdrawal":
                withdrawn.update(invalidation.affected_refs)
        for record in coverage_records:
            status = record.get("record_status") if isinstance(record, Mapping) else getattr(record, "record_status", None)
            if status == "withdrawn":
                observation_ids = (
                    record.get("observation_ids", ())
                    if isinstance(record, Mapping)
                    else getattr(record, "observation_ids", ())
                )
                withdrawn.update(observation_ids)

        return self.evaluate(
            question_graph=working_set.question_graph,
            evidence_graph=evidence_graph,
            hypothesis_set=working_set.hypothesis_set,
            delivery_state=working_set.delivery_state,
            budget_ledger=working_set.budget_ledger,
            negative_assessments=negative_assessments,
            coverage_cube=cube,
            withdrawn_evidence_ids=withdrawn,
            **kwargs,
        )

    def evaluate(
        self,
        *,
        question_graph: QuestionGraph | None,
        evidence_graph: EvidenceGraph | None,
        hypothesis_set: HypothesisSet | None,
        delivery_state: DeliveryState | None,
        budget_ledger: BudgetLedger | Mapping[str, Any] | None,
        negative_assessments: Iterable[NegativeAssessment | Mapping[str, Any]] = (),
        coverage_cube: CoverageCube | Mapping[str, Any] | None = None,
        stop_reason: str = "goal_closed_low_gain",
        iteration_limit_reached: bool = False,
        time_limit_reached: bool = False,
        withdrawn_evidence_ids: Iterable[str] = (),
        critical_hypothesis_ids: Iterable[str] = (),
        no_progress: NoProgressSignal | Mapping[str, Any] | None = None,
    ) -> StopDecision:
        findings = _Findings()
        resource_limited = False
        unknown = False
        blocked = False

        required_nodes = [] if question_graph is None else [
            item for item in question_graph.questions
            if item.requirement == "required"
            and not (
                item.status == "cancelled"
                and getattr(item.status_reason, "code", None) == "superseded_by_new_goal"
            )
        ]
        required_ids = tuple(item.question_id for item in required_nodes)
        open_question_ids = () if question_graph is None else question_graph.required_open_question_ids
        if question_graph is None or not question_graph.questions:
            findings.add("question_graph_empty")
            unknown = True
        elif not required_nodes:
            findings.add("required_questions_missing")
            unknown = True
        elif open_question_ids:
            findings.add("required_questions_open", evidence_ids=open_question_ids)

        if question_graph is not None and (
            question_graph.status in {"blocked", "cancelled"}
            or any(item.status in {"capability_blocked", "cancelled"} for item in required_nodes)
        ):
            findings.add("capability_blocked", evidence_ids=open_question_ids)
            blocked = True

        budget = _as_mapping(budget_ledger)
        balance_state = budget.get("balance_state", "unknown")
        budget_stopped = bool(budget.get("stopped_by_budget", False))
        budget_stopped = budget_stopped or budget.get("status") == "exhausted" or balance_state == "exhausted"
        if stop_reason in _RESOURCE_STOP_REASONS:
            code = _RESOURCE_STOP_REASONS[stop_reason]
            findings.add(code)
            resource_limited = True
        if budget_stopped:
            findings.add("budget_limit_reached")
            resource_limited = True
        if iteration_limit_reached:
            findings.add("iteration_limit_reached")
            resource_limited = True
        if time_limit_reached:
            findings.add("time_limit_reached")
            resource_limited = True
        if stop_reason == "capability_blocked":
            findings.add("capability_blocked", evidence_ids=open_question_ids)
            blocked = True
        if stop_reason == "no_progress_stop":
            findings.add("no_progress_stop")

        limits_map = budget.get("limits") if isinstance(budget.get("limits"), Mapping) else None
        if not budget:
            unknown_balance = True
        elif balance_state == "unknown" and isinstance(limits_map, Mapping):
            bounded_dims = [
                dim_info
                for dim_info in limits_map.values()
                if isinstance(dim_info, Mapping) and dim_info.get("limit") is not None
            ]
            has_unbounded_dim = any(
                isinstance(dim_info, Mapping) and dim_info.get("limit") is None
                for dim_info in limits_map.values()
            )
            if has_unbounded_dim and bounded_dims:
                unknown_balance = any(dim_info.get("remaining") is None for dim_info in bounded_dims)
            else:
                unknown_balance = True
        else:
            unknown_balance = balance_state == "unknown"
        if unknown_balance:
            findings.add("budget_balance_unknown")
            unknown = True

        progress = NoProgressSignal.model_validate(no_progress) if no_progress is not None else None
        if progress is not None and progress.recovery_recommended == "stop":
            findings.add("no_progress_stop")

        heads: list[Claim] = []
        body_claims: list[Claim] = []
        if evidence_graph is None:
            findings.add("evidence_graph_empty")
            unknown = True
        else:
            heads, body_claims, heads_valid = _body_claims(evidence_graph)
            if not heads_valid or not heads:
                findings.add("evidence_graph_empty")
                unknown = True
            if evidence_graph.status == "withdrawn":
                affected = {question for claim in heads for question in claim.question_ids} or set(required_ids)
                findings.add("evidence_withdrawn", reopen_questions=affected)
            elif evidence_graph.status == "stale":
                affected = {question for claim in heads for question in claim.question_ids} or set(required_ids)
                findings.add("evidence_graph_stale", reopen_questions=affected)
            for claim in heads:
                if claim.lifecycle_state == "withdrawn":
                    findings.add(
                        "evidence_withdrawn",
                        evidence_ids=(claim.claim_id,),
                        reopen_questions=claim.question_ids,
                    )
            if not body_claims and not any(item.lifecycle_state == "withdrawn" for item in heads):
                findings.add("body_claim_missing")
                unknown = True

        assessments: list[NegativeAssessment] = []
        invalid_assessment = False
        authoritative_cube: CoverageCube | None = None
        if coverage_cube is not None:
            try:
                authoritative_cube = (
                    coverage_cube if isinstance(coverage_cube, CoverageCube)
                    else CoverageCube.from_snapshot(coverage_cube)
                )
            except (EvidenceError, KeyError, TypeError, ValueError):
                # A malformed authority cannot be replaced by a precomputed pass.
                invalid_assessment = True
        if authoritative_cube is None:
            # Compatibility for old callers that persist only NegativeAssessment.
            # This path never imports or promotes loop.coverage.is_negative_ready.
            for assessment in negative_assessments:
                try:
                    assessments.append(
                        assessment if isinstance(assessment, NegativeAssessment)
                        else NegativeAssessment.model_validate(assessment)
                    )
                except ValueError:
                    invalid_assessment = True

        questions_by_id = {} if question_graph is None else {
            item.question_id: item for item in question_graph.questions
        }

        for claim in body_claims:
            assert evidence_graph is not None  # narrowed by the body-claim construction above
            try:
                # Reuse the evidence graph's single body-policy implementation.
                evidence_graph._validate_body_claim(claim)
            except (EvidenceError, KeyError):
                findings.add(
                    "body_claim_policy_failed",
                    evidence_ids=(claim.claim_id,),
                    reopen_questions=claim.question_ids,
                )

            linked_records = [
                record for record in evidence_graph.verifications
                if record.get("verification_id") in claim.verification_ids
                and record.get("claim_id") == claim.claim_id
            ]
            verification_reopen = set(claim.question_ids)
            for record in linked_records:
                verification_reopen.update(_aspect_reopen_ids(record))
            if not linked_records:
                findings.add(
                    "verification_not_performed",
                    evidence_ids=(claim.claim_id,),
                    reopen_questions=verification_reopen,
                )
            else:
                unsupported = False
                not_performed = False
                undecidable = False
                missing_content_read = False
                for record in linked_records:
                    for path in _verification_paths(record):
                        layer = _layer(record, path)
                        if layer is None or layer.get("execution_status") != "performed":
                            not_performed = True
                            continue
                        verdict = layer.get("verdict")
                        if verdict == "unsupported":
                            unsupported = True
                        elif verdict != "supported":
                            undecidable = True
                        if path[-1] == "content" and verdict == "supported" and not _actual_read(layer):
                            missing_content_read = True
                if unsupported:
                    findings.add(
                        "verification_rejected",
                        evidence_ids=(claim.claim_id,),
                        reopen_questions=verification_reopen,
                    )
                if not_performed:
                    findings.add(
                        "verification_not_performed",
                        evidence_ids=(claim.claim_id,),
                        reopen_questions=verification_reopen,
                    )
                if undecidable:
                    findings.add(
                        "verification_undecidable",
                        evidence_ids=(claim.claim_id,),
                        reopen_questions=verification_reopen,
                    )
                if missing_content_read:
                    findings.add(
                        "content_read_required",
                        evidence_ids=(claim.claim_id,),
                        reopen_questions=verification_reopen,
                    )
                # 051 T019/L4 (A1): a performed independence layer that does not
                # support independence is an honest, known limitation — not an
                # unknown balance and not a claim rejection.  It keeps the turn
                # partial/partial_verified (never ``answered``) without reopening
                # questions that a re-entry cannot fix (the deployment has no
                # second model).  ``not_performed`` independence stays untouched:
                # legacy/no-reviewer records are governed by the existing gates.
                latest_record = linked_records[-1]
                independent_layer = _layer(latest_record, ("independent",))
                if (
                    independent_layer is not None
                    and independent_layer.get("execution_status") == "performed"
                    and independent_layer.get("verdict") != "supported"
                ):
                    findings.add(
                        "independent_review_unavailable",
                        evidence_ids=(claim.claim_id,),
                    )

            if claim.claim_type == "negative":
                for question_id in claim.question_ids:
                    if authoritative_cube is not None:
                        matching, policy_blockers = _assess_negative_claim(
                            authoritative_cube,
                            claim,
                            questions_by_id.get(question_id),
                            evidence_graph,
                        )
                        if policy_blockers:
                            findings.add(
                                "negative_coverage_insufficient",
                                evidence_ids=(claim.claim_id, *policy_blockers),
                                reopen_questions=(question_id,),
                            )
                        elif not matching:
                            findings.add(
                                "negative_coverage_missing",
                                evidence_ids=(claim.claim_id,),
                                reopen_questions=(question_id,),
                            )
                        elif not all(item.negative_ready for item in matching):
                            blockers = tuple(dict.fromkeys(
                                blocker for item in matching for blocker in item.blockers
                            ))
                            findings.add(
                                "negative_coverage_insufficient",
                                evidence_ids=(claim.claim_id, *blockers),
                                reopen_questions=(question_id,),
                            )
                        continue

                    matching = [
                        item for item in assessments
                        if item.claim_id == claim.claim_id and item.question_id == question_id
                    ]
                    if not matching or invalid_assessment:
                        findings.add(
                            "negative_coverage_missing",
                            evidence_ids=(claim.claim_id,),
                            reopen_questions=(question_id,),
                        )
                    elif not matching[-1].negative_ready:
                        findings.add(
                            "negative_coverage_insufficient",
                            evidence_ids=(claim.claim_id, *matching[-1].blockers),
                            reopen_questions=(question_id,),
                        )

        # A rejected Claim may already have been filtered out of the body.  Its
        # rejection still reopens the question; only the other verification
        # requirements are scoped to Claims currently proposed for the body.
        for claim in heads:
            if claim.lifecycle_state != "active" or claim.body_eligible:
                continue
            assert evidence_graph is not None
            linked_records = [
                record for record in evidence_graph.verifications
                if record.get("verification_id") in claim.verification_ids
                and record.get("claim_id") == claim.claim_id
            ]
            rejected = any(
                layer is not None
                and layer.get("execution_status") == "performed"
                and layer.get("verdict") == "unsupported"
                for record in linked_records
                for path in _verification_paths(record)
                for layer in [_layer(record, path)]
            )
            if rejected:
                reopen = set(claim.question_ids)
                for record in linked_records:
                    reopen.update(_aspect_reopen_ids(record))
                findings.add(
                    "verification_rejected",
                    evidence_ids=(claim.claim_id,),
                    reopen_questions=reopen,
                )

        cancelled_qids = {
            item.question_id
            for item in (() if question_graph is None else question_graph.questions)
            if item.status == "cancelled"
        }
        hypotheses = () if hypothesis_set is None else hypothesis_set.hypotheses
        hypothesis_by_id = {item.hypothesis_id: item for item in hypotheses}
        if hypothesis_set is None:
            findings.add("hypothesis_state_unknown")
            unknown = True
        else:
            unresolved = [
                item for item in hypotheses
                if item.status in _OPEN_HYPOTHESIS_STATES and item.question_id not in cancelled_qids
            ]
            if hypothesis_set.status in {"stale", "withdrawn"}:
                unresolved.extend(
                    item for item in hypotheses
                    if item not in unresolved and item.question_id not in cancelled_qids
                )
            for hypothesis in unresolved:
                findings.add(
                    "alternative_hypotheses_unresolved",
                    evidence_ids=(hypothesis.hypothesis_id,),
                    reopen_questions=(hypothesis.question_id,),
                )
            if hypothesis_set.status == "withdrawn" and not hypotheses:
                findings.add(
                    "alternative_hypotheses_unresolved",
                    reopen_questions=required_ids,
                )

            for hypothesis in hypotheses:
                if hypothesis.question_id in cancelled_qids:
                    continue
                for alternative_id in hypothesis.alternative_hypothesis_ids:
                    alternative = hypothesis_by_id.get(alternative_id)
                    if alternative is None or alternative.status in {"falsified", "withdrawn"}:
                        continue
                    listed_in_body = any(
                        hypothesis.question_id in claim.question_ids
                        and alternative_id in claim.alternative_hypothesis_ids
                        for claim in body_claims
                    )
                    if not listed_in_body:
                        findings.add(
                            "alternative_hypotheses_unresolved",
                            evidence_ids=(hypothesis.hypothesis_id, alternative_id),
                            reopen_questions=(hypothesis.question_id,),
                        )

        critical_ids = set(critical_hypothesis_ids)
        for hypothesis_id in sorted(critical_ids):
            hypothesis = hypothesis_by_id.get(hypothesis_id)
            if hypothesis is not None and hypothesis.status == "falsified":
                findings.add(
                    "critical_hypothesis_falsified",
                    evidence_ids=(hypothesis.hypothesis_id, *hypothesis.counter_evidence_ids),
                    reopen_questions=(hypothesis.question_id,),
                )

        withdrawn = set(withdrawn_evidence_ids)
        if withdrawn:
            affected: set[str] = set()
            for node in required_nodes:
                if withdrawn.intersection(node.evidence_ids):
                    affected.add(node.question_id)
            for claim in heads:
                if withdrawn.intersection(claim.evidence_ids):
                    affected.update(claim.question_ids)
            for hypothesis in hypotheses:
                if withdrawn.intersection(hypothesis.support_evidence_ids + hypothesis.counter_evidence_ids):
                    affected.add(hypothesis.question_id)
            if not affected:
                affected.update(required_ids)
            findings.add(
                "evidence_withdrawn",
                evidence_ids=withdrawn,
                reopen_questions=affected,
            )

        if delivery_state is None:
            findings.add("delivery_state_missing")
            unknown = True
        else:
            missing_required = {
                item.delivery_id for item in delivery_state.items
                if item.requirement == "required" and item.status != "delivered"
            }
            if missing_required:
                affected = {
                    node.question_id for node in required_nodes
                    if missing_required.intersection(node.delivery_ids)
                }
                findings.add(
                    "required_delivery_incomplete",
                    evidence_ids=missing_required,
                    reopen_questions=affected,
                )
            undeclared_optional = {
                item.delivery_id for item in delivery_state.items
                if item.requirement == "optional" and item.status not in _DECLARED_OPTIONAL_DELIVERY_STATES
            }
            if undeclared_optional:
                findings.add("optional_delivery_undeclared", evidence_ids=undeclared_optional)

        if stop_reason not in ANSWER_STOP_REASONS and stop_reason not in _KNOWN_NON_ANSWER_REASONS:
            findings.add("illegal_stop_reason")

        # 051 L3.1: a body-eligible Claim untouched by any claim-level failure code is
        # a verified proposition. ``partial_verified`` mirrors the answer's
        # "verified / [Unverified·Reopened]" split: it requires BOTH a verified subset
        # AND at least one proposition that failed verification (failed_claim_ids).
        # Delivery/open-question/hypothesis/withdrawal findings alone stay ``partial``;
        # a single rejected proposition with no verified remainder stays ``partial``.
        # Granularity only — no gate is relaxed; ``answered`` still needs zero findings.
        failed_claim_ids: set[str] = set()
        for code in _FAILURE_CLAIM_CODES:
            failed_claim_ids.update(findings.evidence_by_code.get(code, ()))
        verified_claim_ids = tuple(
            claim.claim_id for claim in body_claims if claim.claim_id not in failed_claim_ids
        )

        if resource_limited:
            status: SessionStopStatus = "partial"
        elif unknown:
            status = "unknown"
        elif blocked:
            status = "blocked"
        elif findings.evidence_by_code:
            status = "partial_verified" if (verified_claim_ids and failed_claim_ids) else "partial"
        else:
            status = "answered"

        reopen_question_ids = {question for question, _code in findings.reopen}
        work_question_ids = reopen_question_ids | set(open_question_ids)
        has_executable_action = any(
            hypothesis.question_id in work_question_ids and hypothesis.next_actions
            for hypothesis in hypotheses
        )
        can_continue = bool(
            work_question_ids
            and has_executable_action
            and not resource_limited
            and not unknown_balance
            and not blocked
            and (progress is None or progress.recovery_recommended != "stop")
        )

        return StopDecision(
            status=status,
            stop_reason=stop_reason,
            reasons=findings.reasons(),
            reopen_directives=findings.directives(),
            continue_investigation=can_continue,
            open_question_ids=open_question_ids,
            no_progress=progress,
            verified_claim_ids=verified_claim_ids if status == "partial_verified" else (),
        )


def apply_reopen(question_graph: QuestionGraph, decision: StopDecision) -> QuestionGraph:
    """Append required reopen transitions; already-open questions are idempotent."""

    reopened = question_graph
    completed: set[str] = set()
    for directive in decision.reopen_directives:
        question_id = directive.question_id
        if question_id in completed:
            continue
        current = next(item for item in reopened.questions if item.question_id == question_id)
        if current.status not in _TERMINAL_QUESTION_STATES:
            completed.add(question_id)
            continue
        reopened = reopened.reopen(
            question_id,
            reason=directive.reason,
            evidence_ids=directive.reason.evidence_ids,
        )
        completed.add(question_id)
    return reopened


__all__ = [
    "ANSWER_STOP_REASONS",
    "NoProgressSignal",
    "ReopenDirective",
    "SessionStopStatus",
    "StopDecision",
    "StopPolicy",
    "apply_reopen",
]
