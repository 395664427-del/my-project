"""043 T058 evidence gain and deterministic no-progress recovery.

The caller supplies before/after projections of the authoritative WorkingSet and
EvidenceGraph.  This module compares actual, valid evidence only; it never writes
those projections, executes a tool, chooses a window/method, or invokes a model.

``ProgressTracker`` keeps only invocation idempotency keys, semantic action-result
hashes and the consecutive no-gain count.  Its recovery output is an advisory
category for the existing ReAct loop, not a second planner.  ``StopPolicy`` remains
the sole owner of terminal and budget decisions through ``NoProgressSignal``.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from .contracts import LocalizedText, NonEmptyStr, Reason, SessionContractModel
from .stop import NoProgressSignal

RecoveryRecommendation = Literal["change_window", "change_method", "backtrack", "stop"]
ActionExecutionStatus = Literal["succeeded", "failed", "cancelled", "late_rejected"]
_EVIDENCE_CATEGORIES = ("observations", "coverage", "measurements", "independent_evidence")
_ID_FIELDS = {
    "observations": ("observation_id",),
    "coverage": ("coverage_id",),
    "measurements": ("measurement_id",),
    "independent_evidence": ("independent_evidence_id", "evidence_id", "observation_id"),
}
_DROP_COMMON = frozenset({
    "artifact_id",
    "as_of",
    "created_at",
    "recorded_at",
    "revision",
    "supersedes",
    "tool_invocation_id",
    "working_set_revision",
})
_DROP_BY_CATEGORY = {
    "observations": frozenset({"observation_id"}),
    "coverage": frozenset({
        "coverage_id", "measurement_id", "measurement_ids", "observation_id", "observation_ids",
    }),
    "measurements": frozenset({"evidence_ids", "measurement_id", "observation_id"}),
    "independent_evidence": frozenset({
        "claim_id", "citation_id", "evidence_id", "independent_evidence_id",
        "observation_id", "verification_id",
    }),
}
_SUCCESSFUL_COVERAGE = frozenset({"inspected", "measured", "sampled", "indexed"})


class ProgressError(ValueError):
    """A deterministic invocation replay or evidence-projection violation."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class EvidenceSnapshot(SessionContractModel):
    """Read-only evidence projection before or after one actual action.

    Records may be the existing typed Pydantic objects or equivalent mappings.
    ``independent_evidence`` must already have passed the independence policy;
    this module does not reclassify a repeated model answer as independent.
    """

    observations: tuple[Any, ...] = ()
    coverage: tuple[Any, ...] = ()
    measurements: tuple[Any, ...] = ()
    independent_evidence: tuple[Any, ...] = ()
    closed_question_ids: tuple[NonEmptyStr, ...] = ()


class ActionEvidenceUpdate(SessionContractModel):
    """One terminal invocation and its authoritative before/after projections."""

    invocation_id: NonEmptyStr
    question_id: NonEmptyStr
    capability_id: NonEmptyStr
    parameters: dict[str, Any] = Field(default_factory=dict)
    execution_status: ActionExecutionStatus
    before: EvidenceSnapshot
    after: EvidenceSnapshot
    working_set_revision: int | None = Field(default=None, ge=1)
    current_working_set_revision: int | None = Field(default=None, ge=1)
    late: bool = False


class EvidenceGain(SessionContractModel):
    """Set-valued additions, deduplicated by semantics rather than record ids."""

    new_observation_ids: tuple[NonEmptyStr, ...] = ()
    new_coverage_ids: tuple[NonEmptyStr, ...] = ()
    new_measurement_ids: tuple[NonEmptyStr, ...] = ()
    new_independent_evidence_ids: tuple[NonEmptyStr, ...] = ()
    newly_closed_question_ids: tuple[NonEmptyStr, ...] = ()

    @classmethod
    def empty(cls) -> EvidenceGain:
        return cls()

    @property
    def has_gain(self) -> bool:
        return bool(
            self.new_observation_ids
            or self.new_coverage_ids
            or self.new_measurement_ids
            or self.new_independent_evidence_ids
            or self.newly_closed_question_ids
        )

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((
            *self.new_observation_ids,
            *self.new_coverage_ids,
            *self.new_measurement_ids,
            *self.new_independent_evidence_ids,
        )))


class ProgressAssessment(SessionContractModel):
    """One auditable progress result; recovery never contains executable args."""

    invocation_id: NonEmptyStr
    accepted: bool
    gain: EvidenceGain
    duplicate_result: bool = False
    idempotent_replay: bool = False
    consecutive_no_gain: int = Field(ge=0)
    recovery_recommended: RecoveryRecommendation | None = None
    reason: Reason

    @property
    def has_gain(self) -> bool:
        return self.gain.has_gain

    @property
    def no_progress(self) -> NoProgressSignal:
        """Project directly into T019 without changing StopPolicy."""

        return NoProgressSignal(
            consecutive_no_gain=self.consecutive_no_gain,
            recovery_recommended=self.recovery_recommended,
            reason=self.reason if self.recovery_recommended is not None else None,
        )

    @property
    def no_progress_signal(self) -> NoProgressSignal:
        return self.no_progress


_REASON_TEXT: dict[str, tuple[str, str]] = {
    "new_evidence_gain": (
        "动作产生了新的有效证据、独立佐证或子目标闭合增量。",
        "The action produced new valid evidence, independent support, or a subgoal-closure delta.",
    ),
    "no_new_evidence": (
        "动作没有产生新的有效证据或子目标闭合增量。",
        "The action produced no new valid evidence or subgoal-closure delta.",
    ),
    "duplicate_action_result": (
        "相同参数产生了已经见过的相同语义结果；新记录 ID 不构成新证据。",
        "The same parameters produced an already-seen semantic result; new record ids are not new evidence.",
    ),
    "action_failed_no_gain": (
        "动作失败，其输出不得计为证据增益。",
        "The action failed, so its output cannot count as evidence gain.",
    ),
    "action_cancelled": (
        "动作已取消，不推进证据增益或连续无进展计数。",
        "The action was cancelled; neither evidence gain nor the no-progress streak advances.",
    ),
    "late_result_ignored": (
        "迟到或跨修订结果仅可审计，不得合入证据增益或推进无进展计数。",
        "A late or stale-revision result is audit-only and cannot change evidence gain or the no-progress streak.",
    ),
    "no_gain_change_window": (
        "连续无新增证据已达恢复阈值；建议由同一 ReAct 改选时间窗或 ROI，避免机械重复当前窗口。",
        "The no-gain threshold was reached; the same ReAct should consider another window or ROI instead of repeating this one.",
    ),
    "no_gain_change_method": (
        "连续无新增证据持续存在；建议由同一 ReAct 改换观察或测量方法，而不是重复同参数调用。",
        "No-gain actions persist; the same ReAct should consider another observation or measurement method, not repeat the same call.",
    ),
    "no_gain_backtrack": (
        "换窗和换法后仍无新增证据；建议回到最近有证据增益的状态，重新核对未闭合子目标和替代假设。",
        "No gain followed window and method changes; backtrack to the last productive state and review open subgoals and alternatives.",
    ),
    "no_gain_stop": (
        "连续无新增证据已达停止阈值；建议保留部分结果，并交由 StopPolicy 判定终态。",
        "The no-gain stop threshold was reached; preserve partial results and let StopPolicy decide the terminal state.",
    ),
}


def _reason(code: str, evidence_ids: tuple[str, ...] = ()) -> Reason:
    zh, en = _REASON_TEXT[code]
    return Reason(
        code=code,
        text=LocalizedText(zh=zh, en=en),
        evidence_ids=tuple(sorted(set(evidence_ids))),
    )


def _plain(value: Any) -> Any:
    """Convert typed evidence to deterministic JSON-safe values, failing closed."""

    if hasattr(value, "model_dump"):
        return _plain(value.model_dump(mode="python"))
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        items = [_plain(item) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False))
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ProgressError("invalid_evidence_number")
        return value
    if value is None or isinstance(value, (str, int, bool)):
        return value
    raise ProgressError("invalid_evidence_record")


def _digest(value: Any) -> str:
    encoded = json.dumps(
        _plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _semantic_record(category: str, record: Any) -> Any:
    dropped = _DROP_COMMON | _DROP_BY_CATEGORY[category]

    def strip(value: Any) -> Any:
        plain = _plain(value)
        if isinstance(plain, dict):
            return {
                key: strip(item)
                for key, item in plain.items()
                if key not in dropped
            }
        if isinstance(plain, list):
            return [strip(item) for item in plain]
        return plain

    if isinstance(record, str):
        return record
    return strip(record)


def _semantic_fingerprint(category: str, record: Any) -> str:
    return _digest(_semantic_record(category, record))


def _mapping(record: Any) -> Mapping[str, Any]:
    plain = _plain(record)
    return plain if isinstance(plain, Mapping) else {}


def _validity_state(record: Mapping[str, Any]) -> str:
    validity = record.get("validity")
    if isinstance(validity, Mapping):
        return str(validity.get("state", "unknown"))
    if validity is None:
        return "unknown"
    return str(validity)


def _eligible(category: str, record: Any) -> bool:
    if category == "independent_evidence" and isinstance(record, str):
        return bool(record.strip())
    item = _mapping(record)
    if not item or item.get("record_status") == "withdrawn" or item.get("lifecycle_state") == "withdrawn":
        return False
    if category == "observations":
        return _validity_state(item) == "valid" and item.get("semantic_status") in {
            "succeeded", "not_applicable",
        }
    if category == "coverage":
        if item.get("record_status") != "committed" or item.get("partition") not in _SUCCESSFUL_COVERAGE:
            return False
        if item.get("semantic_status") not in {"succeeded", "not_applicable"}:
            return False
        return item.get("partition") != "measured" or item.get("measurement_validity") == "valid"
    if category == "measurements":
        if item.get("validity") != "valid":
            return False
        values = item.get("values")
        return isinstance(values, list) and any(
            isinstance(value, Mapping)
            and isinstance(value.get("value"), (int, float))
            and not isinstance(value.get("value"), bool)
            and math.isfinite(float(value["value"]))
            for value in values
        )
    if item.get("independent") is False:
        return False
    independence = item.get("independence")
    if isinstance(independence, Mapping) and independence.get("status") == "not_independent":
        return False
    validity = item.get("validity")
    return validity is None or _validity_state(item) == "valid"


def _record_id(category: str, record: Any, fingerprint: str) -> str:
    if isinstance(record, str) and record.strip():
        return record
    item = _mapping(record)
    for field in _ID_FIELDS[category]:
        value = item.get(field)
        if isinstance(value, str) and value.strip():
            return value
    prefix = {
        "observations": "obs",
        "coverage": "cov",
        "measurements": "mea",
        "independent_evidence": "evd",
    }[category]
    return f"{prefix}_semantic_{fingerprint[:16]}"


def _eligible_index(category: str, records: tuple[Any, ...]) -> dict[str, str]:
    """Map semantic fingerprint to a stable audit id, collapsing duplicate ids."""

    result: dict[str, str] = {}
    for record in records:
        if not _eligible(category, record):
            continue
        fingerprint = _semantic_fingerprint(category, record)
        evidence_id = _record_id(category, record, fingerprint)
        previous = result.get(fingerprint)
        if previous is None or evidence_id < previous:
            result[fingerprint] = evidence_id
    return result


def _compute_gain(
    before: EvidenceSnapshot,
    after: EvidenceSnapshot,
) -> tuple[EvidenceGain, str]:
    new_ids: dict[str, tuple[str, ...]] = {}
    result_projection: dict[str, tuple[str, ...]] = {}
    for category in _EVIDENCE_CATEGORIES:
        before_index = _eligible_index(category, getattr(before, category))
        after_index = _eligible_index(category, getattr(after, category))
        additions = sorted(set(after_index) - set(before_index))
        # The action-result fingerprint describes the semantic after-projection,
        # not newly allocated ids.  Repeating the same call with obs_2 in place of
        # obs_1 therefore remains the same result even when the delta is empty.
        result_projection[category] = tuple(sorted(after_index))
        new_ids[category] = tuple(sorted({after_index[fingerprint] for fingerprint in additions}))
    closed = tuple(sorted(set(after.closed_question_ids) - set(before.closed_question_ids)))
    result_projection["closed_question_ids"] = tuple(sorted(after.closed_question_ids))
    gain = EvidenceGain(
        new_observation_ids=new_ids["observations"],
        new_coverage_ids=new_ids["coverage"],
        new_measurement_ids=new_ids["measurements"],
        new_independent_evidence_ids=new_ids["independent_evidence"],
        newly_closed_question_ids=closed,
    )
    return gain, _digest(result_projection)


def compute_evidence_gain(
    before: EvidenceSnapshot | Mapping[str, Any],
    after: EvidenceSnapshot | Mapping[str, Any],
) -> EvidenceGain:
    """Return positive set deltas only; reopening/removal is not negative gain."""

    before_snapshot = EvidenceSnapshot.model_validate(before)
    after_snapshot = EvidenceSnapshot.model_validate(after)
    gain, _result_fingerprint = _compute_gain(before_snapshot, after_snapshot)
    return gain


class ProgressTracker:
    """Detect repeated no-gain actions and emit bounded recovery categories.

    Defaults: streak 2 -> change_window, 3 -> change_method, 4 -> backtrack,
    5 -> stop.  Thresholds are configuration, not model- or domain-specific rules.
    The tracker deliberately exposes no next tool, next arguments or next window.
    """

    def __init__(self, *, recovery_threshold: int = 2, stop_threshold: int = 5) -> None:
        if (
            isinstance(recovery_threshold, bool)
            or not isinstance(recovery_threshold, int)
            or recovery_threshold < 1
            or isinstance(stop_threshold, bool)
            or not isinstance(stop_threshold, int)
            or stop_threshold < recovery_threshold + 3
        ):
            raise ValueError("thresholds require 1 <= recovery_threshold and stop_threshold >= recovery_threshold + 3")
        self.recovery_threshold = recovery_threshold
        self.stop_threshold = stop_threshold
        self._consecutive_no_gain = 0
        self._invocations: dict[str, tuple[str, ProgressAssessment]] = {}
        self._action_results: set[str] = set()

    @property
    def consecutive_no_gain(self) -> int:
        return self._consecutive_no_gain

    def _recovery(self, streak: int) -> RecoveryRecommendation | None:
        if streak < self.recovery_threshold:
            return None
        if streak >= self.stop_threshold:
            return "stop"
        if streak >= self.recovery_threshold + 2:
            return "backtrack"
        if streak >= self.recovery_threshold + 1:
            return "change_method"
        return "change_window"

    def _cache(
        self,
        update: ActionEvidenceUpdate,
        update_fingerprint: str,
        assessment: ProgressAssessment,
    ) -> ProgressAssessment:
        self._invocations[update.invocation_id] = (update_fingerprint, assessment)
        return assessment

    def record(
        self,
        update: ActionEvidenceUpdate | Mapping[str, Any],
    ) -> ProgressAssessment:
        """Assess one terminal action; exact invocation replay has no side effect."""

        normalized = ActionEvidenceUpdate.model_validate(update)
        update_fingerprint = _digest(normalized)
        previous = self._invocations.get(normalized.invocation_id)
        if previous is not None:
            if previous[0] != update_fingerprint:
                raise ProgressError("invocation_replay_conflict")
            return previous[1].model_copy(update={"idempotent_replay": True})

        late = (
            normalized.late
            or normalized.execution_status == "late_rejected"
            or (
                normalized.working_set_revision is not None
                and normalized.current_working_set_revision is not None
                and normalized.working_set_revision != normalized.current_working_set_revision
            )
        )
        if late:
            assessment = ProgressAssessment(
                invocation_id=normalized.invocation_id,
                accepted=False,
                gain=EvidenceGain.empty(),
                consecutive_no_gain=self._consecutive_no_gain,
                reason=_reason("late_result_ignored"),
            )
            return self._cache(normalized, update_fingerprint, assessment)

        if normalized.execution_status == "cancelled":
            assessment = ProgressAssessment(
                invocation_id=normalized.invocation_id,
                accepted=False,
                gain=EvidenceGain.empty(),
                consecutive_no_gain=self._consecutive_no_gain,
                reason=_reason("action_cancelled"),
            )
            return self._cache(normalized, update_fingerprint, assessment)

        failed = normalized.execution_status == "failed"
        raw_gain = EvidenceGain.empty()
        result_fingerprint = _digest({})
        if not failed:
            raw_gain, result_fingerprint = _compute_gain(normalized.before, normalized.after)

        action_signature = _digest({
            "question_id": normalized.question_id,
            "capability_id": normalized.capability_id,
            "parameters": normalized.parameters,
            "result": result_fingerprint,
        })
        duplicate = not failed and action_signature in self._action_results
        if not failed:
            self._action_results.add(action_signature)

        if failed or duplicate or not raw_gain.has_gain:
            self._consecutive_no_gain += 1
            gain = EvidenceGain.empty()
            reason_code = (
                "action_failed_no_gain"
                if failed
                else "duplicate_action_result" if duplicate else "no_new_evidence"
            )
        else:
            self._consecutive_no_gain = 0
            gain = raw_gain
            reason_code = "new_evidence_gain"

        recovery = self._recovery(self._consecutive_no_gain)
        if recovery is not None:
            reason_code = f"no_gain_{recovery}"
        assessment = ProgressAssessment(
            invocation_id=normalized.invocation_id,
            accepted=True,
            gain=gain,
            duplicate_result=duplicate,
            consecutive_no_gain=self._consecutive_no_gain,
            recovery_recommended=recovery,
            reason=_reason(reason_code, raw_gain.evidence_ids),
        )
        return self._cache(normalized, update_fingerprint, assessment)


__all__ = [
    "ActionEvidenceUpdate",
    "ActionExecutionStatus",
    "EvidenceGain",
    "EvidenceSnapshot",
    "ProgressAssessment",
    "ProgressError",
    "ProgressTracker",
    "RecoveryRecommendation",
    "compute_evidence_gain",
]
