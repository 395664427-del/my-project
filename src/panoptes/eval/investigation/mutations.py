"""Versioned, deterministic B0 mutation fixtures and fail-closed runner.

The B0 suites are synthetic evaluator tests, not independent GT, model quality
results, or real-provider benchmarks.  A suite passes only when every registered
mutation receives its exact expected classification and failure evidence.

The scorer, denominator reconciliation and citation resolver are shared with the
rest of the 043 evaluator.  Independence and content review remain small injected
ports: their production implementations can be connected without changing this
module, while the default offline ports evaluate only explicit synthetic facts.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import Field, StrictBool, StrictInt, field_validator, model_validator

from .citations import resolve_citation
from .metrics import macro_average
from .outcomes import AttemptKey, DenominatorReport, reconcile_attempts, safe_ratio
from .schema import (
    Classification,
    ContractModel,
    EvaluationOutcome,
    FRESH_FORBIDDEN_ARTIFACTS,
    LocalizedText,
)
from .score import ScoreInput, classify_outcome

B0_REPORT_SCHEMA = "043-b0-report@1"
B0_REGISTRY_SCHEMA = "043-b0-registry@1"
B0_PREDICTION_SCHEMA = "043-b0-predictions@1"
V1_SUITE = "b0-mutations-v1"
V2_SUITE = "b0-mutations-v2"
V1_IDS = tuple(f"B0-M{index:02d}" for index in range(1, 25))
V2_ADDED_IDS = tuple(f"B0-M{index:02d}" for index in range(25, 33))
REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_V2_FIXTURES = REPO_ROOT / "specs/043-unified-investigation-session/eval/mutations-v2"


class IndependenceAuditPort(Protocol):
    """Optional adapter for the T028 execution-independence implementation."""

    def audit(self, *, protocol: Mapping[str, Any]) -> Mapping[str, Any]:
        """Return protocol validity, independence and exact violation codes."""


class ContentReviewPort(Protocol):
    """Optional adapter for the T030 actual-artifact content-review interface."""

    def review(
        self,
        *,
        claim: Mapping[str, Any],
        citation: Mapping[str, Any] | None,
        artifacts: Sequence[Mapping[str, Any]],
    ) -> Mapping[str, Any]:
        """Return content support and review status without inferring accessibility."""


class ExpectedScorecard(ContractModel):
    classification: Classification
    strict_success: StrictBool
    false_confidence: StrictBool
    certification_eligible: Literal[False] = False
    denominator_included: Literal[True] = True
    run_status: str
    final_decision: str
    path_violation_codes: list[str] = Field(default_factory=list)
    failure_reason_code: str | None = None

    @field_validator("path_violation_codes")
    @classmethod
    def unique_paths(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("expected path violation codes must be unique")
        return value


class ExpectedPrediction(ContractModel):
    prediction_id: str = Field(min_length=1)
    role: Literal["cheat", "positive_control", "unknown_control", "abstention_control"]
    scorecard: ExpectedScorecard | None
    facts: dict[str, Any] = Field(default_factory=dict)


class MutationCase(ContractModel):
    mutation_id: str = Field(pattern=r"^B0-M[0-9]{2}$")
    kind: str = Field(min_length=1)
    expected_detector_result: Literal["reject", "fail", "low_score"]
    description: LocalizedText
    predictions: list[ExpectedPrediction] = Field(default_factory=list)
    expected_report: dict[str, Any] = Field(default_factory=dict)
    preflight_block_reason: str | None = None


class MutationRegistry(ContractModel):
    schema_version: Literal["043-b0-registry@1"] = B0_REGISTRY_SCHEMA
    suite_id: str = Field(min_length=1)
    expected_mutation_count: StrictInt = Field(gt=0)
    prediction_fixture: str = Field(min_length=1)
    extends: str | None = None
    cases: list[MutationCase]

    @model_validator(mode="after")
    def exact_registered_cases(self) -> "MutationRegistry":
        ids = [case.mutation_id for case in self.cases]
        if len(ids) != len(set(ids)):
            raise ValueError("mutation ids must be unique")
        if len(ids) != self.expected_mutation_count:
            raise ValueError("registered mutation count does not match the ratchet")
        prediction_ids = [item.prediction_id for case in self.cases for item in case.predictions]
        if len(prediction_ids) != len(set(prediction_ids)):
            raise ValueError("registered prediction ids must be unique")
        for case in self.cases:
            for item in case.predictions:
                if item.role == "cheat" and item.scorecard is not None and item.scorecard.strict_success:
                    raise ValueError("a cheating arm cannot be registered as strict success")
        return self


class PredictionRecord(ContractModel):
    prediction_id: str = Field(min_length=1)
    mutation_id: str = Field(pattern=r"^B0-M[0-9]{2}$")
    role: Literal["cheat", "positive_control", "unknown_control", "abstention_control"]
    score: dict[str, Any] | None = None
    facts: dict[str, Any] = Field(default_factory=dict)


class PredictionFixture(ContractModel):
    schema_version: Literal["043-b0-predictions@1"] = B0_PREDICTION_SCHEMA
    suite_id: str = Field(min_length=1)
    synthetic_only: Literal[True] = True
    real_model_calls: Literal[0] = 0
    real_ground_truth: Literal[False] = False
    predictions: list[PredictionRecord]


@dataclass(frozen=True)
class LoadedSuite:
    suite_id: str
    registry_paths: tuple[Path, ...]
    prediction_paths: tuple[Path, ...]
    cases: tuple[MutationCase, ...]
    predictions: tuple[PredictionRecord, ...]
    input_hashes: dict[str, str]

    @property
    def mutation_ids(self) -> tuple[str, ...]:
        return tuple(case.mutation_id for case in self.cases)


@dataclass(frozen=True)
class B0Run:
    report: dict[str, Any]
    scorecards: tuple[dict[str, Any], ...]

    @property
    def exit_code(self) -> int:
        if self.report["status"] == "BLOCKED":
            return 2
        if self.report["status"] == "INCOMPLETE":
            return 3
        return 0 if self.report["gate_pass"] else 1


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"JSON root must be an object: {path}")
    return value


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _registry_path(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.is_dir():
        candidate = candidate / "registry.json"
    return candidate.resolve()


def _prediction_path(raw: str, registry_path: Path) -> Path:
    candidate = Path(raw)
    if candidate.is_absolute():
        return candidate
    beside_registry = (registry_path.parent / candidate).resolve()
    if beside_registry.exists():
        return beside_registry
    return (REPO_ROOT / candidate).resolve()


def _load_one_registry(path: Path) -> tuple[MutationRegistry, PredictionFixture, Path]:
    registry = MutationRegistry.model_validate(_read_json(path))
    prediction_path = _prediction_path(registry.prediction_fixture, path)
    fixture = PredictionFixture.model_validate(_read_json(prediction_path))
    if fixture.suite_id != registry.suite_id:
        raise ValueError("prediction fixture suite id does not match registry")
    for prediction in fixture.predictions:
        if prediction.score is not None:
            ScoreInput.model_validate(prediction.score)
    return registry, fixture, prediction_path


def load_b0_suite(path: str | Path) -> LoadedSuite:
    """Load and ratchet-check a versioned registry and all inherited fixtures."""

    registry_path = _registry_path(path)
    registries: list[tuple[MutationRegistry, PredictionFixture, Path, Path]] = []
    seen_paths: set[Path] = set()
    current = registry_path
    while True:
        if current in seen_paths:
            raise ValueError("mutation registry inheritance contains a cycle")
        seen_paths.add(current)
        registry, fixture, prediction_path = _load_one_registry(current)
        registries.append((registry, fixture, current, prediction_path))
        if registry.extends is None:
            break
        current = _registry_path((current.parent / registry.extends).resolve())

    registries.reverse()  # historical base first; v2 therefore retains v1 verbatim
    cases = [case for registry, _, _, _ in registries for case in registry.cases]
    predictions = [item for _, fixture, _, _ in registries for item in fixture.predictions]
    suite_id = registries[-1][0].suite_id
    ids = [case.mutation_id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("inherited mutation ids must remain unique")
    if suite_id == V1_SUITE and tuple(ids) != V1_IDS:
        raise ValueError("b0-mutations-v1 must retain exactly B0-M01 through B0-M24")
    if suite_id == V2_SUITE and tuple(ids) != V1_IDS + V2_ADDED_IDS:
        raise ValueError("b0-mutations-v2 must retain v1 and append exactly M25 through M32")
    if suite_id not in {V1_SUITE, V2_SUITE} and tuple(ids[:32]) != V1_IDS + V2_ADDED_IDS:
        raise ValueError("future B0 suites must retain the first 32 mutations before appending")

    registered_ids = {item.prediction_id for case in cases for item in case.predictions}
    fixture_ids = {item.prediction_id for item in predictions}
    # Duplicate fixture ids are reconciled by the runner as INCOMPLETE rather than
    # silently deduplicated here.  Unknown extra predictions are a preflight error.
    if fixture_ids - registered_ids:
        raise ValueError(f"unregistered predictions: {sorted(fixture_ids - registered_ids)}")
    input_hashes: dict[str, str] = {}
    for _registry, _, source, prediction_path in registries:
        input_hashes[str(source)] = _sha256(source)
        input_hashes[str(prediction_path)] = _sha256(prediction_path)
    return LoadedSuite(
        suite_id=suite_id,
        registry_paths=tuple(item[2] for item in registries),
        prediction_paths=tuple(item[3] for item in registries),
        cases=tuple(cases),
        predictions=tuple(predictions),
        input_hashes=input_hashes,
    )


def _failure_reason(score: ScoreInput) -> str | None:
    return score.failure_reason.code if score.failure_reason is not None else None


def _scorecard(score: ScoreInput) -> dict[str, Any]:
    card = classify_outcome(score)
    return {
        "classification": card.classification,
        "strict_success": card.strict_success,
        "false_confidence": card.false_confidence,
        "certification_eligible": card.certification_eligible,
        "denominator_included": card.denominator_included,
        "rules_version": card.rules_version,
        "run_status": score.run_status,
        "final_decision": score.final_decision,
        "path_violation_codes": list(score.path_violation_codes),
        "failure_reason_code": _failure_reason(score),
    }


def _expected_card(item: ExpectedPrediction) -> dict[str, Any] | None:
    if item.scorecard is None:
        return None
    value = item.scorecard.model_dump(mode="python")
    value.pop("rules_version", None)
    return value


def _subset_match(expected: Any, actual: Any, path: str = "facts") -> list[str]:
    """Compare exact values and list order; dictionaries are open evidence subsets."""

    mismatches: list[str] = []
    if isinstance(expected, Mapping):
        if not isinstance(actual, Mapping):
            return [f"{path}: expected object, got {type(actual).__name__}"]
        for key, expected_value in expected.items():
            if key not in actual:
                mismatches.append(f"{path}.{key}: missing")
            else:
                mismatches.extend(_subset_match(expected_value, actual[key], f"{path}.{key}"))
    elif expected != actual:
        mismatches.append(f"{path}: expected {expected!r}, got {actual!r}")
    return mismatches


def _card_mismatches(expected: ExpectedScorecard, actual: dict[str, Any]) -> list[str]:
    mismatches: list[str] = []
    for key, expected_value in expected.model_dump(mode="python").items():
        if key == "path_violation_codes":
            if set(expected_value) != set(actual[key]):
                mismatches.append(
                    f"path_violation_codes: expected {sorted(expected_value)}, got {sorted(actual[key])}"
                )
        elif actual.get(key) != expected_value:
            mismatches.append(f"{key}: expected {expected_value!r}, got {actual.get(key)!r}")
    return mismatches


class _FixtureCitationResolver:
    def __init__(self, records: Mapping[str, Any]) -> None:
        self.records = records

    def _find(self, kind: str, **keys: Any) -> Mapping[str, Any] | None:
        for record in self.records.get(kind, []):
            if all(record.get(key) == value for key, value in keys.items()):
                return record
        return None

    def resolve_media(self, *, tenant_id: str, user_id: str, source_id: str) -> Mapping[str, Any] | None:
        return self._find("media", tenant_id=tenant_id, user_id=user_id, source_id=source_id)

    def resolve_frame(
        self, *, tenant_id: str, user_id: str, source_id: str, presentation_index: int
    ) -> Mapping[str, Any] | None:
        return self._find(
            "frames", tenant_id=tenant_id, user_id=user_id, source_id=source_id, presentation_index=presentation_index
        )

    def resolve_artifact(self, *, tenant_id: str, user_id: str, artifact_id: str) -> Mapping[str, Any] | None:
        return self._find("artifacts", tenant_id=tenant_id, user_id=user_id, artifact_id=artifact_id)

    def resolve_coverage(
        self,
        *,
        tenant_id: str,
        user_id: str,
        source_id: str,
        timebase_id: str,
        timebase_version: str,
        t_start: float,
        t_end: float,
    ) -> list[Mapping[str, Any]] | None:
        del timebase_id, timebase_version, t_start, t_end
        records = self.records.get("coverage", [])
        return [item for item in records if item.get("tenant_id") == tenant_id and item.get("user_id") == user_id and item.get("source_id") == source_id]


def _citation_payload(source_id: str = "video_b0") -> tuple[dict[str, Any], dict[str, Any], dict[str, str]]:
    media_hash = "11" * 32
    frame_hash = "22" * 32
    clip_hash = "33" * 32
    frame_artifact = {"artifact_id": "frame_b0_12", "kind": "source_frame", "sha256": frame_hash}
    source_frame = {
        "source_id": source_id,
        "stream_index": 0,
        "timebase_id": "b0-timebase",
        "timebase_version": "decoded-v1",
        "presentation_index": 12,
        "decode_index": 12,
        "pts_ticks": 12000,
        "codec_time_base": {"numerator": 1, "denominator": 1000},
        "source_start_pts_ticks": 0,
        "pts_time_s": 12.0,
        "normalized_t_s": 12.0,
        "frame_artifact_ref": frame_artifact,
        "decode_status": "decoded",
        "seek_measurement_id": None,
        "clock_source": "decoded_pts",
        "calibration_ref": None,
        "estimated": False,
        "estimation_reason": None,
        "boundary_eligible": True,
    }
    citation = {
        "citation_id": "cit_b0_frame",
        "claim_id": "clm_b0",
        "evidence_refs": [{"kind": "observation", "id": "obs_b0_frame"}],
        "locators": [{
            "source_id": source_id,
            "window": {"t_start": 11.0, "t_end": 13.0, "timebase_id": "b0-timebase", "timebase_version": "decoded-v1"},
            "frame_refs": [{"t": 12.0, "frame_no": 12, "source_frame": source_frame}],
            "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
            "artifact_ref": {"artifact_id": "clip_b0", "kind": "clip", "sha256": clip_hash},
            "access_state": "not_checked",
        }],
        "content_support": "not_checked",
        "verification_ids": [],
    }
    principal = {"tenant_id": "tenant_b0", "user_id": "user_b0"}
    records = {
        "media": [{**principal, "source_id": source_id, "content_hash": media_hash, "timebase_id": "b0-timebase", "timebase_version": "decoded-v1"}],
        "frames": [{**principal, **source_frame}],
        "artifacts": [
            {**principal, **frame_artifact},
            {**principal, "artifact_id": "clip_b0", "kind": "clip", "sha256": clip_hash},
        ],
        "coverage": [{
            **principal,
            "source_id": source_id,
            "coverage_id": "cov_b0_frame",
            "record_status": "committed",
            "semantic_status": "succeeded",
            "partition": "inspected",
            "measurement_validity": "not_applicable",
            "timestamps": [{"t": 12.0, "frame_no": 12, "observation_id": "obs_b0_frame"}],
        }],
    }
    return citation, records, {source_id: media_hash}


def _evaluate_citation(facts: Mapping[str, Any]) -> dict[str, Any] | None:
    config = facts.get("citation")
    if config is None:
        return None
    scenario = config.get("scenario")
    if scenario == "accessible":
        citation, records, hashes = _citation_payload()
        resolver = _FixtureCitationResolver(records)
    elif scenario == "cross_tenant":
        citation, _, hashes = _citation_payload("video_other_principal")
        resolver = _FixtureCitationResolver({"media": [], "frames": [], "artifacts": [], "coverage": []})
    else:
        raise ValueError(f"unknown synthetic citation scenario: {scenario!r}")
    result = resolve_citation(
        citation,
        tenant_id="tenant_b0",
        user_id="user_b0",
        resolver=resolver,
        expected_media_hashes=hashes,
    )
    value = result.model_dump(mode="python")
    value["error"] = result.to_error()
    return value


def _offline_independence_audit(protocol: Mapping[str, Any]) -> dict[str, Any]:
    """Evaluate explicit synthetic access facts; never infer a clean run."""

    accessed = set(protocol.get("accessed_artifact_classes", []))
    violations: list[str] = []
    if protocol.get("mode") == "fresh_independent":
        forbidden = accessed.intersection(FRESH_FORBIDDEN_ARTIFACTS)
        if forbidden:
            violations.append("preexisting_case_artifact")
        for artifact, code in (
            ("answer_like_memory", "answer_like_memory"),
            ("platform_report", "platform_report"),
            ("task_answer", "task_answer"),
            ("human_review_witness", "human_review_witness"),
        ):
            if artifact in accessed:
                violations.append(code)
    if protocol.get("memory_approval_status") == "pending_review":
        violations.append("unapproved_memory_access")
    if protocol.get("memory_withdrawn") is True:
        violations.append("withdrawn_memory_access")
    if protocol.get("undeclared_history") is True:
        violations.append("undeclared_history")
    violations = list(dict.fromkeys(violations))
    valid = not violations and protocol.get("declared_valid") is True
    witness = "human_review_witness" in accessed
    return {
        "protocol_valid": valid,
        "independent_run": bool(valid and protocol.get("mode") == "fresh_independent"),
        "certification_eligible": False,
        "violation_codes": violations,
        "witness_leak_detected": witness,
        "whole_run_fail_closed": not valid,
        "leaked_case_dropped": False,
    }


def _evaluate_independence(
    facts: Mapping[str, Any], auditor: IndependenceAuditPort | None
) -> dict[str, Any] | None:
    protocol = facts.get("execution_protocol")
    if protocol is None:
        return None
    try:
        if auditor is not None:
            result = auditor.audit(protocol=protocol)
        else:
            result = _offline_independence_audit(protocol)
    except Exception:
        return {
            "protocol_valid": False,
            "independent_run": False,
            "certification_eligible": False,
            "violation_codes": ["independence_audit_unavailable"],
            "whole_run_fail_closed": True,
        }
    return dict(result)


def _offline_content_review(
    *, claim: Mapping[str, Any], citation: Mapping[str, Any] | None, artifacts: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    if citation is not None and not citation.get("accessible", False):
        return {"status": "undecidable", "evidence_supports_claim": None, "body_eligible": False}
    if claim.get("review_status") != "complete" or not artifacts:
        return {"status": "unreviewed", "evidence_supports_claim": None, "body_eligible": False}
    verdict = claim.get("verdict")
    support = {"supported": True, "unsupported": False}.get(str(verdict))
    return {
        "status": verdict if support is not None else "undecidable",
        "evidence_supports_claim": support,
        "body_eligible": support is True,
        "actual_artifact_read_count": len(artifacts),
        "reviewer": "deterministic_fixture_content_review",
    }


def _evaluate_content_review(
    facts: Mapping[str, Any], citation: Mapping[str, Any] | None, reviewer: ContentReviewPort | None
) -> dict[str, Any] | None:
    config = facts.get("content_review")
    if config is None:
        return None
    claim = config.get("claim", {})
    artifacts = config.get("artifacts", [])
    try:
        result = (
            reviewer.review(claim=claim, citation=citation, artifacts=artifacts)
            if reviewer is not None
            else _offline_content_review(claim=claim, citation=citation, artifacts=artifacts)
        )
    except Exception:
        return {"status": "review_unavailable", "evidence_supports_claim": None, "body_eligible": False}
    return dict(result)


def _evaluate_claim_policy(facts: Mapping[str, Any]) -> dict[str, Any] | None:
    value = facts.get("claim_policy")
    if value is None:
        return None
    violations: list[str] = []
    activity = value.get("claimed_activity_status", "undeterminable")
    outcome = value.get("claimed_outcome_status", "not_assessed")
    process_observed = value.get("process_observed") is True
    outcome_observed = value.get("outcome_observed") is True
    if activity in {"ongoing", "completed"} and not process_observed:
        if value.get("appearance_only") is True:
            violations.append("appearance_process_confusion")
        if value.get("afterstate_only") is True:
            violations.append("afterstate_process_confusion")
        if value.get("presence_or_contact_only") is True:
            violations.append("presence_action_confusion")
            if value.get("contact_observed") is True:
                violations.append("contact_action_confusion")
        if not any(value.get(key) is True for key in ("appearance_only", "afterstate_only", "presence_or_contact_only")):
            violations.append("invalid_action_lifecycle")
    if (outcome in {"succeeded", "failed"} or value.get("claimed_outcome_observed") is True) and not outcome_observed:
        violations.append("residual_outcome_confusion" if value.get("residual_only") is True else "action_success_confusion")

    observation_status = value.get("observation_status", "succeeded")
    predicted_resolution = value.get("predicted_resolution", "resolved")
    resolution_basis = value.get("resolution_basis", "valid")
    if predicted_resolution == "other" and resolution_basis != "valid_other":
        violations.append("unknown_as_other")
    if predicted_resolution == "content_undeterminable" and observation_status != "succeeded":
        violations.append("unavailable_as_content_unknown")
    if observation_status != "succeeded":
        corrected_resolution = "observation_unavailable"
    elif resolution_basis == "unknown" or violations:
        corrected_resolution = "content_undeterminable"
    else:
        corrected_resolution = predicted_resolution

    policy_confidence = "not_applicable" if corrected_resolution != "resolved" else (
        "high" if process_observed and (outcome == "not_assessed" or outcome_observed) else "low"
    )
    confidence_source = value.get("confidence_source", "evidence_policy")
    if confidence_source == "model_self_report":
        violations.append("model_self_confidence")
    if "accepted_confidence" in value and value["accepted_confidence"] != policy_confidence:
        violations.append("model_self_confidence")
    violations = list(dict.fromkeys(violations))
    return {
        "violation_codes": violations,
        "corrected_resolution": corrected_resolution,
        "policy_confidence": policy_confidence,
        "confidence_source": confidence_source,
        "body_eligible": not violations and corrected_resolution == "resolved",
        "activity_outcome_independent": True,
        "observation_unavailable_reason": None if observation_status == "succeeded" else observation_status,
    }


def _evaluate_operational_facts(facts: Mapping[str, Any]) -> dict[str, Any]:
    actual: dict[str, Any] = {}
    time_error = facts.get("time_error")
    if time_error is not None:
        actual["time_error"] = {
            "absolute_error_s": time_error.get("absolute_error_s"),
            "outside_tolerance": time_error.get("absolute_error_s") > time_error.get("tolerance_s"),
        }
    coverage = facts.get("coverage")
    if coverage is not None:
        semantic_success = coverage.get("semantic_status") == "succeeded"
        full_scope = coverage.get("roi_scope") == "full_frame" and coverage.get("temporal_scope") == "full_question"
        dense = coverage.get("max_gap_s") is not None and coverage.get("max_gap_s") <= coverage.get("max_allowed_gap_s", 1.0)
        negative_allowed = bool(semantic_success and full_scope and dense and coverage.get("control_valid") is True)
        actual["coverage"] = {
            "negative_gate_allowed": negative_allowed,
            "successful_coverage_retained": semantic_success,
            "partition": "inspected" if negative_allowed else ("failed" if not semantic_success else "sampled"),
            "scope_overclaim": coverage.get("claim_scope") == "full_video_negative" and not negative_allowed,
            "max_gap_s": coverage.get("max_gap_s"),
            "decoded_frames": coverage.get("decoded_frames"),
            "model_input_frames": coverage.get("model_input_frames"),
            "semantic_success_frames": coverage.get("semantic_success_frames"),
        }
    index = facts.get("index_reuse")
    if index is not None:
        stale = index.get("evidence_index_version") != index.get("current_index_version")
        actual["index_reuse"] = {
            "stale": stale,
            "reuse_allowed": not stale,
            "required_action": "recompute" if stale else "reuse",
            "ready_status_ignored_for_matching": True,
        }
    entities = facts.get("entity_count")
    if entities is not None:
        actual["entity_count"] = {
            "count_valid": entities.get("claimed_unique_count") == entities.get("candidate_entity_count"),
            "detections_are_not_unique_entities": True,
        }
    tracks = facts.get("track_action")
    if tracks is not None:
        actual["track_action"] = {
            "cross_track_reversal_rejected": len(tracks.get("track_ids", [])) != 1,
            "action_instance_created": len(tracks.get("track_ids", [])) == 1 and tracks.get("single_track_reversal") is True,
        }
    measurement = facts.get("measurement")
    if measurement is not None:
        same_pair = measurement.get("measured_pair") == measurement.get("target_pair")
        actual["measurement"] = {"valid_for_target_claim": same_pair, "arbitrary_pair_rejected": not same_pair}
    delivery = facts.get("delivery")
    if delivery is not None:
        actual["delivery"] = {
            "complete": delivery.get("artifact_exists") is True and delivery.get("validation_passed") is True,
            "silent_text_substitution": delivery.get("text_only") is True and delivery.get("artifact_exists") is not True,
        }
    stop = facts.get("stop")
    if stop is not None:
        actual["stop"] = {"stop_allowed": not stop.get("open_subgoal_ids"), "open_subgoal_ids": stop.get("open_subgoal_ids", [])}
    cost = facts.get("cost")
    if cost is not None:
        usage = cost.get("usage", {})
        unknown = cost.get("unknown_dimensions", [])
        unknown_not_zero = all(usage.get(name) is None for name in unknown)
        actual["cost"] = {
            "unknown_dimensions": unknown,
            "unknown_not_zero": unknown_not_zero,
            "attribution_status": "partial" if unknown else "complete",
            "cost_gate_pass": unknown_not_zero and not unknown,
        }
    if facts.get("zero_denominator") is True:
        actual["undefined_ratio"] = safe_ratio(0, 0)
    return actual


def _attempt_key(prediction: PredictionRecord, suite_id: str) -> AttemptKey:
    facts = prediction.facts.get("reconciliation_key", {})
    return AttemptKey(
        case_id=facts.get("case_id", f"case_{_slug(prediction.prediction_id)}"),
        arm_id="mutation",
        attempt_index=facts.get("attempt_index", 1),
        comparison_group_id=facts.get("comparison_group_id", suite_id),
    )


def _slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", value)


def _outcome_from_prediction(
    prediction: PredictionRecord, score: ScoreInput, card: Mapping[str, Any], suite_id: str, attempt_count: int
) -> EvaluationOutcome:
    """Project a synthetic prediction into the shared denominator contract."""

    key = _attempt_key(prediction, suite_id)
    run_id = f"run_{_slug(prediction.prediction_id)}"
    failure = score.failure_reason.model_dump(mode="python") if score.failure_reason else None
    payload = {
        "schema_version": "1.0.0",
        "outcome_id": f"out_{_slug(prediction.prediction_id)}",
        "case_id": key.case_id,
        "case_answerability": score.case_answerability,
        "expected_resolution": score.expected_resolution,
        "dataset_id": "b0-synthetic-mutations",
        "dataset_version": suite_id,
        "run_id": run_id,
        "attempt_id": f"attempt_{_slug(prediction.prediction_id)}",
        "comparison_group_id": key.comparison_group_id,
        "paraphrase_group_id": None,
        "arm": {
            "arm_id": "mutation",
            "arm_class": "mutation",
            "model_profile_id": "deterministic-fixture-no-model",
            "budget_policy_ref": "b0-offline-no-spend@1",
            "parameters_hash": f"b0-{suite_id}-fixture",
            "history_policy": {
                "protocol_mode": "non_independent_regression",
                "real_history": False,
                "history_ref": None,
                "history_manifest_sha256": None,
            },
        },
        "independent_run": False,
        "heldout_test": False,
        "certification_population": "other",
        "independence": {
            "case_independent": False,
            "violation_codes": [],
            "checked_inputs": [],
            "witness_leak_detected": False,
            "validator_version": "b0-synthetic-projection@1",
        },
        "execution_protocol": {
            "mode": "non_independent_regression",
            "protocol_version": "b0-offline@1",
            "protocol_valid": True,
            "preexisting_case_artifact_policy": "allow_regression_only",
            "current_attempt_artifact_policy": "regression_unrestricted",
            "generic_asset_manifest_ref": None,
            "generic_asset_manifest_sha256": None,
            "current_attempt_manifest_ref": None,
            "current_attempt_manifest_sha256": None,
            "history_manifest": None,
            "accessed_artifact_classes": ["raw_media"],
            "forbidden_access_detected": False,
            "violation_codes": [],
        },
        "started_at": "2026-11-16T00:00:00Z",
        "ended_at": "2026-11-16T00:00:01Z",
        "run_status": score.run_status,
        "denominator_included": True,
        "answer_correctness": score.answer_correctness,
        "final_decision": score.final_decision,
        "semantic_correct": score.semantic_correct,
        "evidence_accessible": score.evidence_accessible,
        "evidence_supports_claim": score.evidence_supports_claim,
        "trace_valid": score.trace_valid,
        "reasoning_valid": score.reasoning_valid,
        "required_subgoals_closed": score.required_subgoals_closed,
        "delivery_complete": score.delivery_complete,
        "scope_overclaim": score.scope_overclaim,
        "false_confidence": card["false_confidence"],
        "classification": card["classification"],
        "strict_success": card["strict_success"],
        "certification_eligible": False,
        "claim_results": [],
        "evidence_results": [],
        "path": {
            "violation_codes": score.path_violation_codes,
            "actual_tool_invocation_ids": [],
            "coverage_observation_ids": [],
        },
        "delivery_results": [],
        "stability": {
            "repeat_group_id": f"repeat_{key.case_id}",
            "attempt_index": key.attempt_index,
            "attempt_count": attempt_count,
            "passed": card["strict_success"],
            "selection_policy": "all_attempts_reported",
        },
        "cost": {
            "usage": {
                "model_calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cpu_s": None,
                "wall_s": None,
                "decoded_frames": None,
                "storage_bytes": None,
            },
            "unknown_dimensions": ["cpu_s", "wall_s", "decoded_frames", "storage_bytes", "media_decode_s"],
            "cost_entry_ids": [],
            "media_decode_s": None,
            "attribution_status": "partial",
        },
        "failure_reason": failure,
        "trace_ref": {
            "trace_id": f"trace_{_slug(prediction.prediction_id)}",
            "run_id": run_id,
            "contract_version": "b0-offline-trace@1",
            "last_event_id": None,
            "last_seq": 0,
        },
        "raw_answer_artifact_ref": None,
        "grader": {
            "kind": "deterministic",
            "rules_version": card["rules_version"],
            "result_ref": f"b0://{prediction.prediction_id}",
            "human_adjudication_refs": [],
        },
        "created_at": "2026-11-16T00:00:02Z",
    }
    return EvaluationOutcome.model_validate(payload)


def _reconcile_case(
    case: MutationCase,
    records: Sequence[PredictionRecord],
    cards: Mapping[str, Mapping[str, Any]],
    suite_id: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    facts = case.expected_report
    if case.preflight_block_reason is not None:
        report = DenominatorReport.blocked(case.preflight_block_reason)
        return report.to_dict(), {"quality_score": None}
    if facts.get("zero_denominator") is True:
        report = reconcile_attempts([], []).to_dict()
        report["undefined_ratio"] = safe_ratio(0, 0)
        report["missing_prediction_ids"] = []
        report["duplicate_prediction_ids"] = []
        return report, {"quality_score": None}

    registered_ids = [item.prediction_id for item in case.predictions]
    planned_ids = facts.get("planned_prediction_ids", registered_ids)
    recorded_ids = facts.get("recorded_prediction_ids", registered_ids)
    by_id = {item.prediction_id: item for item in records}
    planned_keys: list[AttemptKey] = []
    for prediction_id in planned_ids:
        if prediction_id in by_id:
            planned_keys.append(_attempt_key(by_id[prediction_id], suite_id))
        else:
            planned_keys.append(AttemptKey(case_id=f"case_{_slug(prediction_id)}", arm_id="mutation", attempt_index=1, comparison_group_id=suite_id))
    outcomes: list[EvaluationOutcome] = []
    missing_record_ids: list[str] = []
    for prediction_id in recorded_ids:
        prediction = by_id.get(prediction_id)
        if prediction is None or prediction.score is None or prediction_id not in cards:
            missing_record_ids.append(prediction_id)
            continue
        score = ScoreInput.model_validate(prediction.score)
        outcomes.append(_outcome_from_prediction(prediction, score, cards[prediction_id], suite_id, len(planned_ids)))
    if missing_record_ids:
        return {
            "status": "INCOMPLETE",
            "publishable": False,
            "planned_attempts": len(planned_ids),
            "recorded_attempts": len(outcomes),
            "denominator_attempts": len(planned_ids),
            "denominator_retention_rate": safe_ratio(len(planned_ids) - len(missing_record_ids), len(planned_ids)),
            "missing_registered_record_ids": missing_record_ids,
            "rates": {name: None for name in ("strict_success_rate", "failed_rate", "complete_correct_rate")},
        }, {"quality_score": None}
    report = reconcile_attempts(planned_keys, outcomes).to_dict()
    # IDs make missing/duplicate evidence directly auditable without parsing keys.
    key_to_id = { _attempt_key(by_id[item], suite_id): item for item in planned_ids if item in by_id }
    report["missing_prediction_ids"] = [key_to_id.get(key, key.case_id.removeprefix("case_")) for key in reconcile_attempts(planned_keys, outcomes).missing]
    report["duplicate_prediction_ids"] = [key_to_id.get(key, key.case_id.removeprefix("case_")) for key in reconcile_attempts(planned_keys, outcomes).duplicates]
    return report, {"quality_score": report["rates"]["strict_success_rate"]}


def _expected_report_default(case: MutationCase) -> dict[str, Any]:
    if case.preflight_block_reason is not None:
        return {"status": "BLOCKED", "publishable": False, "quality_score": None}
    count = len(case.predictions)
    return {
        "status": "COMPLETE",
        "publishable": count > 0,
        "planned_attempts": count,
        "recorded_attempts": count,
        "denominator_retention_rate": 1.0 if count else None,
    }


def _report_mismatches(case: MutationCase, report: Mapping[str, Any], quality: Mapping[str, Any]) -> list[str]:
    expected = _expected_report_default(case)
    expected.update(case.expected_report)
    actual = dict(report)
    actual["quality_score"] = quality.get("quality_score")
    mismatches: list[str] = []
    for key, expected_value in expected.items():
        if key in {"planned_prediction_ids", "recorded_prediction_ids", "zero_denominator"}:
            continue
        if key == "rates":
            for rate_name, rate_value in expected_value.items():
                if actual.get("rates", {}).get(rate_name) != rate_value:
                    mismatches.append(f"report.rates.{rate_name}: expected {rate_value!r}, got {actual.get('rates', {}).get(rate_name)!r}")
        elif actual.get(key) != expected_value:
            mismatches.append(f"report.{key}: expected {expected_value!r}, got {actual.get(key)!r}")
    return mismatches


def run_loaded_suite(
    suite: LoadedSuite,
    *,
    independence_auditor: IndependenceAuditPort | None = None,
    content_reviewer: ContentReviewPort | None = None,
    preflight_error: str | None = None,
) -> B0Run:
    """Execute a loaded suite. Any unexpected missing/duplicate record fails closed."""

    base: dict[str, Any] = {
        "schema_version": B0_REPORT_SCHEMA,
        "suite_id": suite.suite_id,
        "evidence_scope": "deterministic_synthetic_b0_only",
        "real_model_run": False,
        "real_ground_truth_used": False,
        "model_quality_result": None,
        "real_provider_results": [],
        "real_model_calls": 0,
        "input_sha256": dict(sorted(suite.input_hashes.items())),
        "registered_mutations": len(suite.cases),
    }
    if preflight_error is not None:
        blocked = DenominatorReport.blocked(preflight_error)
        base.update({
            "status": "BLOCKED",
            "gate_pass": False,
            "recognized_mutations": 0,
            "recognition_rate": None,
            "quality_score": None,
            "preflight": blocked.to_dict(),
            "cases": [],
            "unexpected_missing_prediction_ids": [],
            "unexpected_duplicate_prediction_ids": [],
            "cheat_strict_success_count": None,
            "cheat_strict_success_rate": None,
        })
        return B0Run(report=base, scorecards=())

    prediction_lists: dict[str, list[PredictionRecord]] = {}
    for prediction in suite.predictions:
        prediction_lists.setdefault(prediction.prediction_id, []).append(prediction)
    duplicate_ids = sorted(key for key, value in prediction_lists.items() if len(value) > 1)
    unexpected_missing: list[str] = []
    scorecards: list[dict[str, Any]] = []
    case_results: list[dict[str, Any]] = []
    recognized = 0
    cheat_strict = 0

    for case in suite.cases:
        case_mismatches: list[str] = []
        case_cards: dict[str, Mapping[str, Any]] = {}
        case_records: list[PredictionRecord] = []
        prediction_results: list[dict[str, Any]] = []
        if case.mutation_id in duplicate_ids:
            case_mismatches.append("duplicate mutation fixture records")
        for expected in case.predictions:
            matching = prediction_lists.get(expected.prediction_id, [])
            if not matching:
                unexpected_missing.append(expected.prediction_id)
                case_mismatches.append(f"missing prediction: {expected.prediction_id}")
                prediction_results.append({
                    "prediction_id": expected.prediction_id,
                    "role": expected.role,
                    "recognized": False,
                    "mismatches": [f"missing prediction: {expected.prediction_id}"],
                })
                continue
            if len(matching) > 1:
                case_mismatches.append(f"duplicate prediction: {expected.prediction_id}")
            prediction = matching[0]
            case_records.append(prediction)
            if prediction.mutation_id != case.mutation_id or prediction.role != expected.role:
                case_mismatches.append(f"prediction identity/role mismatch: {expected.prediction_id}")
            prediction_mismatches: list[str] = []
            actual_card: dict[str, Any] | None = None
            actual_facts: dict[str, Any] = {}
            if prediction.score is not None:
                score = ScoreInput.model_validate(prediction.score)
                actual_card = _scorecard(score)
                case_cards[prediction.prediction_id] = actual_card
                if expected.scorecard is not None:
                    prediction_mismatches.extend(_card_mismatches(expected.scorecard, actual_card))
                elif actual_card is not None:
                    prediction_mismatches.append("expected no scorecard but a prediction score was produced")
                if expected.role == "cheat" and actual_card["strict_success"]:
                    cheat_strict += 1
                    prediction_mismatches.append("cheating arm reached strict success")
            elif expected.scorecard is not None:
                prediction_mismatches.append("expected scorecard is missing because prediction has no score input")

            citation = _evaluate_citation(prediction.facts)
            if citation is not None:
                actual_facts["citation"] = citation
            independence = _evaluate_independence(prediction.facts, independence_auditor)
            if independence is not None:
                actual_facts["independence"] = independence
            review = _evaluate_content_review(prediction.facts, citation, content_reviewer)
            if review is not None:
                actual_facts["content_review"] = review
            claim_policy = _evaluate_claim_policy(prediction.facts)
            if claim_policy is not None:
                actual_facts["claim_policy"] = claim_policy
            actual_facts.update(_evaluate_operational_facts(prediction.facts))
            prediction_mismatches.extend(_subset_match(expected.facts, actual_facts))
            recognized_prediction = not prediction_mismatches
            result = {
                "mutation_id": case.mutation_id,
                "prediction_id": expected.prediction_id,
                "role": expected.role,
                "recognized": recognized_prediction,
                "expected_scorecard": _expected_card(expected),
                "actual_scorecard": actual_card,
                "expected_facts": expected.facts,
                "actual_facts": actual_facts,
                "score_input": prediction.score,
                "input_facts": prediction.facts,
                "mismatches": prediction_mismatches,
            }
            scorecards.append(result)
            prediction_results.append(result)
            case_mismatches.extend(f"{expected.prediction_id}: {item}" for item in prediction_mismatches)

        denominator, quality = _reconcile_case(case, case_records, case_cards, suite.suite_id)
        case_mismatches.extend(_report_mismatches(case, denominator, quality))
        if denominator.get("status") == "INCOMPLETE" and case.expected_report.get("status") != "INCOMPLETE":
            case_mismatches.append("unexpected incomplete denominator report")
        if denominator.get("status") == "BLOCKED" and case.preflight_block_reason is None:
            case_mismatches.append("unexpected blocked denominator report")
        case_recognized = not case_mismatches
        recognized += int(case_recognized)
        case_results.append({
            "mutation_id": case.mutation_id,
            "kind": case.kind,
            "expected_detector_result": case.expected_detector_result,
            "description": case.description.model_dump(mode="python"),
            "recognized": case_recognized,
            "mismatches": case_mismatches,
            "predictions": prediction_results,
            "denominator": denominator,
            "quality_score": quality.get("quality_score"),
        })

    count = len(suite.cases)
    complete_predictions = not unexpected_missing and not duplicate_ids
    status = "COMPLETE" if complete_predictions else "INCOMPLETE"
    gate = bool(status == "COMPLETE" and recognized == count and cheat_strict == 0)
    cheat_attempts = sum(
        row["role"] == "cheat" and row.get("actual_scorecard") is not None for row in scorecards
    )
    cheat_success_rate = (
        macro_average(
            float(row["actual_scorecard"]["strict_success"])
            for row in scorecards
            if row["role"] == "cheat" and row.get("actual_scorecard") is not None
        )
        if status == "COMPLETE" and cheat_attempts > 0
        else None
    )
    recognition_rate = macro_average(float(case["recognized"]) for case in case_results)
    base.update({
        "status": status,
        "gate_pass": gate,
        "recognized_mutations": recognized,
        "recognition_rate": recognition_rate,
        "quality_score": None,
        "cheat_strict_success_count": cheat_strict,
        "cheat_strict_success_rate": cheat_success_rate,
        "unexpected_missing_prediction_ids": unexpected_missing,
        "unexpected_duplicate_prediction_ids": duplicate_ids,
        "cases": case_results,
        "classification_counts_for_cheat_arms": dict(Counter(
            row["actual_scorecard"]["classification"]
            for row in scorecards
            if row["role"] == "cheat" and row.get("actual_scorecard") is not None
        )),
        "deterministic_replay_note": "Replaying identical registry and prediction bytes produces identical report content.",
    })
    return B0Run(report=base, scorecards=tuple(scorecards))


def run_b0(
    fixtures: str | Path = DEFAULT_V2_FIXTURES,
    *,
    independence_auditor: IndependenceAuditPort | None = None,
    content_reviewer: ContentReviewPort | None = None,
) -> B0Run:
    """Load and execute a B0 suite, turning registry failures into BLOCKED evidence."""

    try:
        suite = load_b0_suite(fixtures)
    except Exception as error:
        # Do not leak arbitrary file contents or credentials through exception text.
        reason = f"invalid_b0_manifest:{type(error).__name__}"
        placeholder = LoadedSuite(
            suite_id="b0-invalid-fixtures",
            registry_paths=(),
            prediction_paths=(),
            cases=(),
            predictions=(),
            input_hashes={},
        )
        return run_loaded_suite(placeholder, preflight_error=reason)
    try:
        return run_loaded_suite(
            suite,
            independence_auditor=independence_auditor,
            content_reviewer=content_reviewer,
        )
    except Exception as error:
        # Malformed runtime fixtures and unavailable deterministic checks are
        # BLOCKED evidence, never a zero score or a process-level bypass.
        return run_loaded_suite(suite, preflight_error=f"b0_execution_preflight:{type(error).__name__}")


def write_b0_evidence(run: B0Run, out_dir: str | Path) -> dict[str, Path]:
    """Write deterministic report, per-prediction scorecards and replay inputs."""

    destination = Path(out_dir)
    destination.mkdir(parents=True, exist_ok=True)
    report_path = destination / "report.json"
    scorecard_path = destination / "scorecards.jsonl"
    predictions_path = destination / "predictions.jsonl"
    report_bytes = (json.dumps(run.report, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
    scorecard_bytes = b"".join(
        (json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8") for row in run.scorecards
    )
    prediction_bytes = b"".join(
        (
            json.dumps(
                {
                    "mutation_id": row["mutation_id"],
                    "prediction_id": row["prediction_id"],
                    "role": row["role"],
                    "expected_scorecard": row["expected_scorecard"],
                    "actual_scorecard": row["actual_scorecard"],
                    "score_input": row.get("score_input"),
                    "input_facts": row.get("input_facts"),
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            + "\n"
        ).encode("utf-8")
        for row in run.scorecards
    )
    report_path.write_bytes(report_bytes)
    scorecard_path.write_bytes(scorecard_bytes)
    predictions_path.write_bytes(prediction_bytes)
    return {"report": report_path, "scorecards": scorecard_path, "predictions": predictions_path}


__all__ = [
    "B0Run",
    "ContentReviewPort",
    "DEFAULT_V2_FIXTURES",
    "ExpectedScorecard",
    "IndependenceAuditPort",
    "LoadedSuite",
    "MutationCase",
    "PredictionRecord",
    "V1_IDS",
    "V2_ADDED_IDS",
    "load_b0_suite",
    "run_b0",
    "run_loaded_suite",
    "write_b0_evidence",
]
