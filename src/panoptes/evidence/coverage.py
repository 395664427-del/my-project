"""Actual-observation coverage facts and deterministic six-partition projection.

Only committed CoverageObservations participate in a projection.  Priority is
resolved *within one question + ROI + modality + source/timebase key*; a full-frame
visual success can never hide a failure for another ROI, question or modality.
``unknown`` is always the requested-window complement, never an input fact.

This is an offline domain library.  It deliberately contains no Store, media
decoder, model call or production-runtime adapter.
"""

from __future__ import annotations

import base64
import copy
import json
import math
import re
import zlib
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .graph import (
    Acquisition,
    EvidenceError,
    MethodRef,
    Observation,
    ObservedInstant,
    ROI,
    Window,
)

PARTITIONS: tuple[str, ...] = ("inspected", "measured", "sampled", "indexed", "failed", "unknown")
WRITABLE_PARTITIONS: tuple[str, ...] = PARTITIONS[:-1]
PRIORITY: tuple[str, ...] = WRITABLE_PARTITIONS
MAX_NEGATIVE_GAP_S = 2.0
EPS = 1e-9

Modality = Literal["visual", "audio", "ocr", "asr", "metadata"]
SemanticStatus = Literal["pending", "succeeded", "failed", "not_applicable", "unknown"]
MeasurementValidity = Literal["valid", "invalid", "not_applicable", "unknown"]


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Control(FrozenModel):

    status: Literal["not_required", "pending", "valid", "invalid", "unknown"]
    control_id: str | None
    evidence_ids: list[str] = Field(default_factory=list)
    reason_code: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,63}$")

    @model_validator(mode="after")
    def _validity_evidence(self) -> Control:
        if self.status == "valid" and (not self.control_id or not self.evidence_ids):
            raise ValueError("valid control requires control_id and evidence")
        if self.status in {"invalid", "unknown"} and not self.reason_code:
            raise ValueError("invalid/unknown control requires reason_code")
        return self


class CoverageObservation(FrozenModel):
    schema_version: Literal["1.1.0"] = "1.1.0"
    coverage_id: str = Field(pattern=r"^cov_[A-Za-z0-9_-]+$")
    investigation_id: str = Field(pattern=r"^inv_[A-Za-z0-9_-]+$")
    tenant_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    working_set_revision: int = Field(ge=1)
    question_id: str = Field(pattern=r"^q_[A-Za-z0-9_-]+$")
    observation_ids: list[str] = Field(default_factory=list)
    tool_invocation_id: str | None = Field(pattern=r"^call_[A-Za-z0-9_-]+$")
    source_id: str = Field(min_length=1)
    timebase_id: str = Field(min_length=1)
    window: Window
    timestamps: list[ObservedInstant] = Field(default_factory=list)
    max_gap_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    roi: ROI
    modality: Modality
    method: MethodRef
    partition: Literal["inspected", "measured", "sampled", "indexed", "failed", "unknown"]
    semantic_status: SemanticStatus
    semantic_failure_code: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,63}$")
    measurement_validity: MeasurementValidity
    measurement_ids: list[str] = Field(default_factory=list)
    control: Control
    record_status: Literal["staged", "committed", "withdrawn"]
    revision: int = Field(ge=1)
    supersedes: list[str] = Field(default_factory=list)
    as_of: AwareDatetime
    created_at: AwareDatetime
    derivation: Literal["tool_result", "compensation", "complement", "retry"]

    @model_validator(mode="after")
    def _actual_coverage_and_partition(self) -> CoverageObservation:
        if len(set(self.observation_ids)) != len(self.observation_ids):
            raise ValueError("observation_ids must be unique")
        if len(set(self.measurement_ids)) != len(self.measurement_ids):
            raise ValueError("measurement_ids must be unique")
        if len(set(self.supersedes)) != len(self.supersedes):
            raise ValueError("supersedes must be unique")
        if self.partition == "unknown":
            if (
                self.observation_ids
                or self.timestamps
                or self.max_gap_s is not None
                or self.derivation != "complement"
                or self.record_status != "committed"
                or self.semantic_status != "unknown"
                or self.measurement_validity != "unknown"
            ):
                raise ValueError("unknown coverage must be an empty committed complement")
            return self
        if self.derivation == "complement":
            raise ValueError("only unknown coverage may use complement derivation")
        if self.record_status == "committed" and (
            not self.observation_ids or not self.timestamps or self.max_gap_s is None
        ):
            raise ValueError("committed coverage requires actual observations, timestamps and max_gap_s")
        if self.semantic_status == "pending" and self.record_status != "staged":
            raise ValueError("pending semantic coverage must remain staged")
        if self.partition in {"inspected", "sampled"}:
            if self.semantic_status != "succeeded":
                raise ValueError("inspected/sampled coverage requires semantic success")
            if self.modality != "visual":
                raise ValueError("inspected/sampled coverage requires visual modality")
        if self.partition == "measured":
            if self.measurement_validity != "valid" or not self.measurement_ids:
                raise ValueError("measured coverage requires a valid measurement and measurement_ids")
            if self.semantic_status not in {"succeeded", "not_applicable"}:
                raise ValueError("measured coverage cannot have failed/unknown semantics")
        if self.partition == "indexed":
            if self.semantic_status not in {"succeeded", "not_applicable"}:
                raise ValueError("indexed coverage has invalid semantic state")
            if self.measurement_validity not in {"not_applicable", "unknown"}:
                raise ValueError("indexed coverage cannot claim a measurement")
            if self.derivation == "compensation":
                raise ValueError("indexed coverage cannot be a success compensation")
        if self.partition == "failed":
            if self.semantic_status not in {"failed", "unknown"} and self.measurement_validity not in {
                "invalid",
                "unknown",
            }:
                raise ValueError("failed coverage needs a semantic or measurement failure")
            if not self.semantic_failure_code:
                raise ValueError("failed coverage requires an explicit failure code")
        if self.semantic_status == "failed" and not self.semantic_failure_code:
            raise ValueError("failed semantic status requires semantic_failure_code")
        if self.derivation == "compensation" and not self.supersedes:
            raise ValueError("compensation must supersede the rolled-back coverage")
        if self.modality == "visual" and self.roi.kind == "not_applicable":
            raise ValueError("visual coverage requires an explicit spatial ROI")
        if self.modality == "audio" and self.roi.kind != "not_applicable":
            raise ValueError("audio coverage must use not_applicable ROI")

        for point in self.timestamps:
            if not self.window.t_start <= point.t < self.window.t_end:
                raise ValueError("coverage timestamp outside window")
            if point.observation_id not in self.observation_ids:
                raise ValueError("timestamp observation is not linked by observation_ids")
            frame = point.source_frame
            if frame is not None and (
                frame.source_id != self.source_id
                or frame.timebase_id != self.timebase_id
                or frame.timebase_version != self.window.timebase_version
            ):
                raise ValueError("coverage source frame and source/timebase mismatch")
        if self.timestamps and self.max_gap_s is not None:
            expected = actual_max_gap_s(self.window, self.timestamps)
            if expected is None or not math.isclose(self.max_gap_s, expected, rel_tol=0, abs_tol=EPS):
                raise ValueError("max_gap_s mismatch with actual timestamps and window ends")
        return self

    @property
    def legacy_unverified(self) -> bool:
        """Whether any actual point lacks a measured, boundary-eligible source frame.

        Null locators are retained for legacy observations only.  They are valid audit
        history, but neither a precise-boundary input nor strong-negative evidence.
        """
        for point in self.timestamps:
            frame = point.source_frame
            if (
                frame is None
                or frame.decode_status != "decoded"
                or not frame.boundary_eligible
                or frame.clock_source == "synthesized_unverified"
                or frame.normalized_t_s is None
                or not math.isclose(frame.normalized_t_s, point.t, rel_tol=0, abs_tol=EPS)
            ):
                return True
        return not self.timestamps

    @property
    def boundary_eligible(self) -> bool:
        """Conservative eligibility for T167-style precise boundary refinement."""
        if self.record_status != "committed" or self.legacy_unverified:
            return False
        if self.partition == "inspected":
            return self.semantic_status == "succeeded"
        if self.partition == "measured":
            return self.measurement_validity == "valid" and bool(self.measurement_ids)
        return False


class CoverageSegment(FrozenModel):
    t_start: float = Field(ge=0, allow_inf_nan=False)
    t_end: float = Field(gt=0, allow_inf_nan=False)
    question_id: str
    coverage_ids: list[str] = Field(default_factory=list)
    timestamps: list[ObservedInstant] = Field(default_factory=list)
    max_gap_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    roi: ROI
    modality: Modality
    semantic_status: SemanticStatus
    measurement_validity: MeasurementValidity
    source_id: str
    timebase_id: str
    timebase_version: str

    @model_validator(mode="after")
    def _ordered(self) -> CoverageSegment:
        if self.t_end <= self.t_start:
            raise ValueError("coverage segment must be non-empty")
        return self


class CoverageProjection(FrozenModel):
    window: Window
    question_id: str
    roi: ROI
    modality: Modality
    source_id: str
    partitions: dict[str, list[CoverageSegment]]
    active_records: list[CoverageObservation] = Field(default_factory=list)
    failed_history: list[CoverageObservation] = Field(default_factory=list)

    @model_validator(mode="after")
    def _exactly_six(self) -> CoverageProjection:
        if set(self.partitions) != set(PARTITIONS):
            raise ValueError("coverage projection must contain exactly six partitions")
        return self


class NegativeAssessment(FrozenModel):
    question_id: str
    claim_id: str
    time_ok: bool
    space_ok: bool
    entity_ok: bool
    modality_ok: bool
    density_ok: bool
    control_ok: bool
    unknown_failed_clear: bool
    allowed: bool
    blockers: list[str] = Field(default_factory=list)

    @property
    def negative_ready(self) -> bool:
        """Strong-negative readiness; ``allowed`` remains the serialized compatibility field."""
        return self.allowed


def actual_max_gap_s(window: Window, timestamps: list[ObservedInstant]) -> float | None:
    """Maximum empty interval, including window-start and window-end holes."""
    points = sorted(point.t for point in timestamps)
    if not points:
        return None
    gaps = [points[0] - window.t_start]
    gaps.extend(right - left for left, right in zip(points, points[1:], strict=False))
    gaps.append(window.t_end - points[-1])
    return max(0.0, max(gaps))


def coverage_from_observation(
    observation: Observation,
    *,
    coverage_id: str,
    question_id: str,
    partition: Literal["inspected", "measured", "sampled", "indexed", "failed"],
    working_set_revision: int = 1,
    measurement_validity: MeasurementValidity | None = None,
    measurement_ids: list[str] | None = None,
    semantic_failure_code: str | None = None,
    control: Control | None = None,
    record_status: Literal["staged", "committed", "withdrawn"] = "committed",
    revision: int = 1,
    supersedes: list[str] | None = None,
    derivation: Literal["tool_result", "compensation", "retry"] = "tool_result",
    as_of: datetime | None = None,
) -> CoverageObservation:
    """Project one actual typed Observation into a CoverageObservation.

    Acquisition remains on the Observation (the frozen coverage schema has no
    acquisition field).  ``CoverageCube.commit`` retains that typed association so
    decoded/model-input/semantic-success counts cannot be collapsed into one number.
    """
    if measurement_validity is None:
        measurement_validity = "valid" if partition == "measured" else (
            "unknown" if partition == "failed" else "not_applicable"
        )
    return CoverageObservation(
        coverage_id=coverage_id,
        investigation_id=observation.investigation_id,
        tenant_id=observation.tenant_id,
        user_id=observation.user_id,
        working_set_revision=working_set_revision,
        question_id=question_id,
        observation_ids=[observation.observation_id],
        tool_invocation_id=observation.tool_invocation_id,
        source_id=observation.source_id,
        timebase_id=observation.timebase_id,
        window=observation.window,
        timestamps=list(observation.timestamps),
        max_gap_s=actual_max_gap_s(observation.window, observation.timestamps),
        roi=observation.roi,
        modality=observation.modality,
        method=observation.method,
        partition=partition,
        semantic_status=observation.semantic_status,
        semantic_failure_code=semantic_failure_code,
        measurement_validity=measurement_validity,
        measurement_ids=list(measurement_ids or []),
        control=control or Control(
            status="not_required", control_id=None, evidence_ids=[], reason_code=None,
        ),
        record_status=record_status,
        revision=revision,
        supersedes=list(supersedes or []),
        as_of=as_of or observation.created_at,
        created_at=observation.created_at,
        derivation=derivation,
    )


def _roi_key(roi: ROI) -> str:
    data = roi.model_dump(mode="json")
    data["target_entity_ids"] = sorted(data["target_entity_ids"])
    data["target_tracklet_ids"] = sorted(data["target_tracklet_ids"])
    return repr(data)


def _segment_gap(start: float, end: float, timestamps: list[ObservedInstant]) -> float:
    if not timestamps:
        return end - start
    return actual_max_gap_s(Window(
        t_start=start,
        t_end=end,
        timebase_id="segment",
        timebase_version="1",
    ), timestamps) or 0.0


def _combined_status(values: set[str], *, measurement: bool = False) -> str:
    if len(values) == 1:
        return next(iter(values))
    return "unknown"


class CoverageCube:
    """Append-only in-memory facts plus pure projections for requested scopes."""

    def __init__(self, *, coverage_cube_id: str, investigation_id: str) -> None:
        if not coverage_cube_id or not re.fullmatch(r"inv_[A-Za-z0-9_-]+", investigation_id):
            raise ValueError("invalid CoverageCube identity")
        self.coverage_cube_id = coverage_cube_id
        self.investigation_id = investigation_id
        self.revision = 1
        self.as_of: datetime | None = None
        self.observation_ids: list[str] = []
        self.partitions: dict[str, list[CoverageSegment]] = {name: [] for name in PARTITIONS}
        self.negative_assessments: list[NegativeAssessment] = []
        self._records: list[CoverageObservation] = []
        self._failed_history: list[CoverageObservation] = []
        self._source_observations: dict[str, Observation] = {}
        self.question_texts: dict[str, str] = {}
        self._tenant_id: str | None = None
        self._user_id: str | None = None

    @property
    def records(self) -> list[CoverageObservation]:
        return list(self._records)

    @classmethod
    def from_snapshot(cls, snapshot: Mapping[str, Any]) -> CoverageCube:
        """Restore typed records for authoritative gates, never legacy seconds alone.

        A partition-only/legacy snapshot intentionally restores an empty cube: its
        seconds may remain displayable, but cannot prove a new strong negative.
        """
        snapshot = hydrate_coverage_snapshot(snapshot)
        cube = cls(
            coverage_cube_id=str(snapshot.get("coverage_cube_id") or "cc_legacy"),
            investigation_id=str(snapshot.get("investigation_id") or ""),
        )
        raw_sources = snapshot.get("source_observations", {})
        if not isinstance(raw_sources, Mapping):
            raise ValueError("coverage source_observations must be a mapping")
        sources = raw_sources
        for raw in snapshot.get("records", ()) or ():
            record = raw if isinstance(raw, CoverageObservation) else CoverageObservation.model_validate(raw)
            raw_source = sources.get(record.coverage_id)
            if raw_source is None and record.supersedes:
                raw_source = sources.get(record.supersedes[-1])
            source = raw_source if isinstance(raw_source, Observation) else (
                Observation.model_validate(raw_source) if raw_source is not None else None
            )
            cube.append(record, source_observation=source)
        raw_question_texts = snapshot.get("question_texts", {}) or {}
        if not isinstance(raw_question_texts, Mapping):
            raise ValueError("coverage question_texts must be a mapping")
        cube.question_texts.update({
            str(key): str(value) for key, value in raw_question_texts.items()
        })
        for raw in snapshot.get("negative_assessments", ()) or ():
            assessment = raw if isinstance(raw, NegativeAssessment) else NegativeAssessment.model_validate(raw)
            cube.negative_assessments.append(assessment)
        cube.revision = max(cube.revision, int(snapshot.get("revision", cube.revision) or cube.revision))
        raw_as_of = snapshot.get("as_of")
        if isinstance(raw_as_of, str) and raw_as_of:
            cube.as_of = datetime.fromisoformat(raw_as_of.replace("Z", "+00:00"))
        elif isinstance(raw_as_of, datetime):
            cube.as_of = raw_as_of
        return cube

    @property
    def failed_history(self) -> list[CoverageObservation]:
        """Failed facts are immutable history, even after a successful retry."""
        return list(self._failed_history)

    def _effective_records(self) -> list[CoverageObservation]:
        superseded = {
            old_id
            for item in self._records
            if item.record_status in {"committed", "withdrawn"}
            for old_id in item.supersedes
        }
        return [
            item
            for item in self._records
            if item.record_status == "committed" and item.coverage_id not in superseded
        ]

    @property
    def source_observations(self) -> dict[str, Observation]:
        """Typed source Observations keyed by CoverageObservation id."""
        return dict(self._source_observations)

    def acquisition_for(self, coverage_id: str) -> Acquisition | None:
        source = self._source_observations.get(coverage_id)
        return source.payload.acquisition if source is not None else None

    @staticmethod
    def _validate_source_observation(
        coverage: CoverageObservation,
        source: Observation,
    ) -> None:
        if source.observation_id not in coverage.observation_ids:
            raise EvidenceError("coverage_source_observation_not_linked")
        if (
            source.investigation_id != coverage.investigation_id
            or source.tenant_id != coverage.tenant_id
            or source.user_id != coverage.user_id
            or source.source_id != coverage.source_id
            or source.timebase_id != coverage.timebase_id
            or source.window != coverage.window
            or (
                source.semantic_status != coverage.semantic_status
                and coverage.derivation != "compensation"
            )
        ):
            raise EvidenceError("coverage_source_observation_mismatch")
        expected = {
            (point.t, point.observation_id): point
            for point in source.timestamps
        }
        for point in coverage.timestamps:
            actual = expected.get((point.t, point.observation_id))
            if actual is None:
                raise EvidenceError("coverage_point_not_in_source_observation")
            left = point.source_frame.model_dump(mode="json") if point.source_frame else None
            right = actual.source_frame.model_dump(mode="json") if actual.source_frame else None
            if left != right:
                raise EvidenceError("coverage_source_frame_mismatch")
        acquisition = source.payload.acquisition
        if acquisition is None:
            return
        decoded = acquisition.decoded_frame_count
        model_input = acquisition.model_input_frame_count
        semantic_success = acquisition.semantic_success_frame_count
        if semantic_success is not None and model_input is not None and semantic_success > model_input:
            raise EvidenceError("semantic_success_exceeds_model_input")
        if decoded is not None and decoded < 0:  # Pydantic already guards this; keep the domain error explicit.
            raise EvidenceError("invalid_decoded_frame_count")
        if (
            coverage.partition in {"inspected", "sampled"}
            and coverage.record_status == "committed"
            and (
                model_input is None
                or semantic_success is None
                or semantic_success != len(source.timestamps)
            )
        ):
            raise EvidenceError("visual_success_requires_actual_semantic_frame_counts")

    def append(
        self,
        observation: CoverageObservation,
        *,
        source_observation: Observation | None = None,
    ) -> None:
        if observation.partition == "unknown":
            raise EvidenceError("unknown_is_derived")
        if observation.investigation_id != self.investigation_id:
            raise EvidenceError("coverage_investigation_mismatch")
        if self._tenant_id is None:
            self._tenant_id = observation.tenant_id
            self._user_id = observation.user_id
        if observation.tenant_id != self._tenant_id or observation.user_id != self._user_id:
            raise EvidenceError("coverage_owner_mismatch")
        if observation.coverage_id in {item.coverage_id for item in self._records}:
            raise EvidenceError("duplicate_coverage_id")
        known = {item.coverage_id for item in self._records}
        if observation.coverage_id in observation.supersedes:
            raise EvidenceError("coverage_self_supersession")
        if any(old_id not in known for old_id in observation.supersedes):
            raise EvidenceError("unknown_superseded_coverage")
        if source_observation is not None:
            self._validate_source_observation(observation, source_observation)
        self._records.append(observation)
        if source_observation is not None:
            self._source_observations[observation.coverage_id] = source_observation
        if observation.partition == "failed" and observation.record_status == "committed":
            self._failed_history.append(observation)
        for observation_id in observation.observation_ids:
            if observation_id not in self.observation_ids:
                self.observation_ids.append(observation_id)
        self.revision += 1
        if self.as_of is None or observation.as_of > self.as_of:
            self.as_of = observation.as_of

    append_observation = append

    def commit(
        self,
        observation: Observation,
        *,
        coverage_id: str,
        question_id: str,
        partition: Literal["inspected", "measured", "sampled", "indexed", "failed"],
        question_text: str = "",
        working_set_revision: int = 1,
        measurement_validity: MeasurementValidity | None = None,
        measurement_ids: list[str] | None = None,
        semantic_failure_code: str | None = None,
        control: Control | None = None,
        record_status: Literal["staged", "committed", "withdrawn"] = "committed",
        revision: int = 1,
        supersedes: list[str] | None = None,
        derivation: Literal["tool_result", "compensation", "retry"] = "tool_result",
        as_of: datetime | None = None,
    ) -> CoverageObservation:
        """Append actual coverage together with its typed Observation and acquisition."""
        if (
            partition in {"inspected", "sampled"}
            and record_status == "committed"
            and observation.payload.acquisition is None
        ):
            raise EvidenceError("visual_success_requires_acquisition")
        coverage = coverage_from_observation(
            observation,
            coverage_id=coverage_id,
            question_id=question_id,
            partition=partition,
            working_set_revision=working_set_revision,
            measurement_validity=measurement_validity,
            measurement_ids=measurement_ids,
            semantic_failure_code=semantic_failure_code,
            control=control,
            record_status=record_status,
            revision=revision,
            supersedes=supersedes,
            derivation=derivation,
            as_of=as_of,
        )
        self.append(coverage, source_observation=observation)
        if question_text.strip():
            self.question_texts[question_id] = question_text.strip()
        return coverage

    commit_observation = commit

    @staticmethod
    def _matches(
        record: CoverageObservation,
        *,
        window: Window,
        question_id: str,
        roi: ROI,
        modality: Modality,
        source_id: str,
    ) -> bool:
        return (
            record.question_id == question_id
            and _roi_key(record.roi) == _roi_key(roi)
            and record.modality == modality
            and record.source_id == source_id
            and record.timebase_id == window.timebase_id
            and record.window.timebase_version == window.timebase_version
            and record.window.t_start < window.t_end
            and record.window.t_end > window.t_start
        )

    def project(
        self,
        *,
        window: Window,
        question_id: str,
        roi: ROI,
        modality: Modality,
        source_id: str,
    ) -> CoverageProjection:
        matching = [
            item
            for item in self._effective_records()
            if self._matches(
                item,
                window=window,
                question_id=question_id,
                roi=roi,
                modality=modality,
                source_id=source_id,
            )
        ]
        failed_history = [
            item
            for item in self._failed_history
            if self._matches(
                item,
                window=window,
                question_id=question_id,
                roi=roi,
                modality=modality,
                source_id=source_id,
            )
        ]
        boundaries = {window.t_start, window.t_end}
        for record in matching:
            boundaries.add(max(window.t_start, record.window.t_start))
            boundaries.add(min(window.t_end, record.window.t_end))
        ordered = sorted(boundaries)
        partitions: dict[str, list[CoverageSegment]] = {name: [] for name in PARTITIONS}

        for start, end in zip(ordered, ordered[1:], strict=False):
            if end - start <= EPS:
                continue
            midpoint = start + (end - start) / 2
            active = [
                record
                for record in matching
                if record.window.t_start <= midpoint < record.window.t_end
            ]
            lane = next(
                (candidate for candidate in PRIORITY if any(item.partition == candidate for item in active)),
                "unknown",
            )
            contributors = sorted(
                (item for item in active if item.partition == lane),
                key=lambda item: item.coverage_id,
            ) if lane != "unknown" else []
            points_by_key: dict[tuple[float, str], ObservedInstant] = {}
            for record in contributors:
                for point in record.timestamps:
                    if start <= point.t < end:
                        points_by_key[(point.t, point.observation_id)] = point
            points = sorted(points_by_key.values(), key=lambda item: (item.t, item.observation_id))
            if lane == "unknown":
                semantic_status: SemanticStatus = "unknown"
                measurement_validity: MeasurementValidity = "unknown"
                max_gap = None
            else:
                semantic_status = _combined_status({item.semantic_status for item in contributors})
                measurement_validity = _combined_status(
                    {item.measurement_validity for item in contributors}, measurement=True
                )
                max_gap = _segment_gap(start, end, points)
            segment = CoverageSegment(
                t_start=start,
                t_end=end,
                question_id=question_id,
                coverage_ids=[item.coverage_id for item in contributors],
                timestamps=points,
                max_gap_s=max_gap,
                roi=roi,
                modality=modality,
                semantic_status=semantic_status,
                measurement_validity=measurement_validity,
                source_id=source_id,
                timebase_id=window.timebase_id,
                timebase_version=window.timebase_version,
            )
            partitions[lane].append(segment)

        result = CoverageProjection(
            window=window,
            question_id=question_id,
            roi=roi,
            modality=modality,
            source_id=source_id,
            partitions=partitions,
            active_records=matching,
            failed_history=failed_history,
        )
        self.partitions = partitions
        return result

    def compensate_failure(
        self,
        target_coverage_id: str,
        *,
        coverage_id: str,
        failure_code: str,
        as_of: datetime | str,
        semantic_status: Literal["failed", "unknown", "succeeded", "not_applicable"] = "failed",
        measurement_validity: Literal["invalid", "unknown"] = "unknown",
        rollback: Literal["failed", "unknown"] = "failed",
    ) -> CoverageObservation:
        """Append compensation and remove the old success from the active projection.

        ``rollback='failed'`` commits an explicit failed fact.  ``'unknown'`` uses a
        withdrawn compensation, leaving the requested-window complement (unknown);
        it never fabricates an unknown Observation, which remains derived-only.
        """
        current = {item.coverage_id: item for item in self._effective_records()}
        if target_coverage_id not in {item.coverage_id for item in self._records}:
            raise EvidenceError("unknown_coverage_id")
        if rollback not in {"failed", "unknown"}:
            raise ValueError("rollback must be failed or unknown")
        if target_coverage_id not in current:
            raise EvidenceError("coverage_already_superseded")
        old = current[target_coverage_id]
        if old.partition == "failed":
            raise EvidenceError("coverage_already_failed")
        at = datetime.fromisoformat(as_of.replace("Z", "+00:00")) if isinstance(as_of, str) else as_of
        compensation = CoverageObservation(
            **{
                **old.model_dump(),
                "coverage_id": coverage_id,
                "partition": "failed",
                "semantic_status": semantic_status,
                "semantic_failure_code": failure_code,
                "measurement_validity": measurement_validity,
                "record_status": "committed" if rollback == "failed" else "withdrawn",
                "revision": old.revision + 1,
                "supersedes": [old.coverage_id],
                "as_of": at,
                "created_at": at,
                "derivation": "compensation",
            }
        )
        self.append(
            compensation,
            source_observation=self._source_observations.get(old.coverage_id),
        )
        return compensation

    compensate = compensate_failure

    @staticmethod
    def _record_seconds(records: list[CoverageObservation], window: Window) -> float:
        """Union, rather than sum, of actual successful record windows."""
        intervals = sorted({
            (max(window.t_start, item.window.t_start), min(window.t_end, item.window.t_end))
            for item in records
            if item.window.t_start < window.t_end and item.window.t_end > window.t_start
        })
        merged: list[list[float]] = []
        for start, end in intervals:
            if end - start <= EPS:
                continue
            if merged and start <= merged[-1][1] + EPS:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        return sum(end - start for start, end in merged)

    @staticmethod
    def _record_segment(record: CoverageObservation, window: Window) -> CoverageSegment | None:
        """Clip one measured record for a density check hidden by priority projection."""
        start = max(window.t_start, record.window.t_start)
        end = min(window.t_end, record.window.t_end)
        if end - start <= EPS:
            return None
        points = sorted(
            (point for point in record.timestamps if start <= point.t < end),
            key=lambda item: (item.t, item.observation_id),
        )
        return CoverageSegment(
            t_start=start,
            t_end=end,
            question_id=record.question_id,
            coverage_ids=[record.coverage_id],
            timestamps=points,
            max_gap_s=_segment_gap(start, end, points),
            roi=record.roi,
            modality=record.modality,
            semantic_status=record.semantic_status,
            measurement_validity=record.measurement_validity,
            source_id=record.source_id,
            timebase_id=record.timebase_id,
            timebase_version=record.window.timebase_version,
        )

    @staticmethod
    def _verified_negative_frame(point: ObservedInstant, *, source_id: str, window: Window) -> bool:
        frame = point.source_frame
        return bool(
            frame is not None
            and frame.decode_status == "decoded"
            and frame.boundary_eligible
            and not (frame.clock_source == "synthesized_unverified")
            and frame.source_id == source_id
            and frame.timebase_id == window.timebase_id
            and frame.timebase_version == window.timebase_version
            and frame.normalized_t_s is not None
            and math.isclose(frame.normalized_t_s, point.t, rel_tol=0, abs_tol=EPS)
        )

    def assess_negative(
        self,
        *,
        claim_id: str,
        window: Window,
        question_id: str,
        roi: ROI,
        modality: Modality,
        source_id: str,
        required_entity_ids: list[str] | None = None,
        required_tracklet_ids: list[str] | None = None,
        max_allowed_gap_s: float = 1.0,
        require_measurement: bool = False,
        require_control: bool = True,
    ) -> NegativeAssessment:
        """Evaluate all strong-negative gates; partition accounting alone is insufficient."""
        projection = self.project(
            window=window,
            question_id=question_id,
            roi=roi,
            modality=modality,
            source_id=source_id,
        )
        duration = window.t_end - window.t_start
        inspected = projection.partitions["inspected"]
        measured = projection.partitions["measured"]
        successful_records = sorted(
            (
                item for item in projection.active_records
                if item.partition in {"inspected", "measured"}
            ),
            key=lambda item: item.coverage_id,
        )
        measured_records = [item for item in successful_records if item.partition == "measured"]
        coverage_time_ok = math.isclose(
            self._record_seconds(successful_records, window), duration, rel_tol=0, abs_tol=EPS,
        )
        measurement_time_ok = not require_measurement or math.isclose(
            self._record_seconds(measured_records, window), duration, rel_tol=0, abs_tol=EPS,
        )
        time_ok = coverage_time_ok and measurement_time_ok

        successful_segments = [*inspected, *measured]
        if require_measurement:
            # A higher-priority inspected lane must not hide a missing/sparse
            # required measurement.  Check each actual measured record as well.
            successful_segments = [
                *inspected,
                *(segment for item in measured_records if (segment := self._record_segment(item, window)) is not None),
            ]
        space_ok = bool(successful_records) and (modality != "visual" or roi.kind != "not_applicable")
        entities = roi.target_entity_ids if required_entity_ids is None else required_entity_ids
        tracklets = roi.target_tracklet_ids if required_tracklet_ids is None else required_tracklet_ids
        entity_ok = bool(successful_records) and all(
            set(entities).issubset(set(record.roi.target_entity_ids))
            and set(tracklets).issubset(set(record.roi.target_tracklet_ids))
            for record in successful_records
        )
        modality_ok = bool(successful_records) and modality != "metadata" and all(
            record.modality == modality for record in successful_records
        )

        blockers: list[str] = []
        density_ok = bool(successful_segments)
        if not successful_segments and projection.partitions["sampled"]:
            blockers.append("sampling_gap_too_large")
        if max_allowed_gap_s <= 0:
            raise ValueError("max_allowed_gap_s must be positive")
        gap_limit = min(max_allowed_gap_s, MAX_NEGATIVE_GAP_S)
        for segment in successful_segments:
            if not segment.timestamps or segment.max_gap_s is None or segment.max_gap_s > gap_limit + EPS:
                density_ok = False
                if "sampling_gap_too_large" not in blockers:
                    blockers.append("sampling_gap_too_large")
            if any(
                not self._verified_negative_frame(point, source_id=source_id, window=window)
                for point in segment.timestamps
            ):
                density_ok = False
                if "source_frame_unverified" not in blockers:
                    blockers.append("source_frame_unverified")

        for record in successful_records:
            if record.partition == "measured" and record.semantic_status == "not_applicable":
                continue  # Deterministic measurement does not invent VLM frame semantics.
            source = self._source_observations.get(record.coverage_id)
            if source is None:
                density_ok = False
                if "model_input_unverified" not in blockers:
                    blockers.append("model_input_unverified")
                continue
            acquisition = source.payload.acquisition
            if (
                acquisition is None
                or acquisition.model_input_frame_count is None
                or acquisition.semantic_success_frame_count is None
                or acquisition.semantic_success_frame_count > acquisition.model_input_frame_count
                or acquisition.semantic_success_frame_count != len(source.timestamps)
            ):
                density_ok = False
                if "model_input_unverified" not in blockers:
                    blockers.append("model_input_unverified")

        if require_control:
            control_ok = bool(successful_records) and all(
                record.control.status == "valid" for record in successful_records
            )
        else:
            control_ok = all(
                record.control.status in {"valid", "not_required"} for record in successful_records
            )
        unknown_failed_clear = not projection.partitions["unknown"] and not projection.partitions["failed"]

        if not coverage_time_ok:
            blockers.append("time_coverage_insufficient")
        if not measurement_time_ok:
            blockers.append("measurement_required")
        if not space_ok:
            blockers.append("roi_coverage_insufficient")
        if not entity_ok:
            blockers.append("entity_coverage_insufficient")
        if not modality_ok:
            blockers.append("modality_coverage_insufficient")
        if not control_ok:
            blockers.append("control_invalid")
        if not unknown_failed_clear:
            blockers.append("unknown_or_failed_present")
        allowed = all((time_ok, space_ok, entity_ok, modality_ok, density_ok, control_ok, unknown_failed_clear))
        assessment = NegativeAssessment(
            question_id=question_id,
            claim_id=claim_id,
            time_ok=time_ok,
            space_ok=space_ok,
            entity_ok=entity_ok,
            modality_ok=modality_ok,
            density_ok=density_ok,
            control_ok=control_ok,
            unknown_failed_clear=unknown_failed_clear,
            allowed=allowed,
            blockers=blockers,
        )
        self.negative_assessments.append(assessment)
        return assessment


def _encode_digest_compact(hex_digest: Any) -> str | None:
    text = str(hex_digest or "").strip()
    if len(text) == 64:
        try:
            return base64.b64encode(bytes.fromhex(text)).decode("ascii")
        except ValueError:
            return text
    return text or None


def _decode_digest_compact(encoded: Any) -> str | None:
    text = str(encoded or "").strip()
    if not text:
        return None
    if len(text) == 64:
        return text.lower()
    try:
        raw = base64.b64decode(text.encode("ascii"), validate=True)
        if len(raw) == 32:
            return raw.hex()
    except Exception:  # noqa: BLE001
        pass
    return text


_LEGACY_UNVERIFIED_REASON = {
    "code": "legacy_unverified",
    "text": {
        "zh": "旧工具只有估计时刻，没有可验证的源帧 PTS",
        "en": "Legacy tool timestamp without verifiable source-frame PTS",
    },
}


def _pack_frames_meta(entries: list[list[Any]]) -> str:
    """Compact binary+zlib+base64 packing for per-frame artifact & PTS metadata."""
    buf = bytearray()
    for entry in entries:
        p_idx = int(entry[0]) if entry[0] is not None else -1
        art_b = str(entry[1] or "").encode("utf-8")
        sha_hex = str(entry[2] or "").strip().lower()
        has_sha = len(sha_hex) == 64
        try:
            sha_b = bytes.fromhex(sha_hex) if has_sha else sha_hex.encode("utf-8")
        except ValueError:
            has_sha = False
            sha_b = sha_hex.encode("utf-8")
        has_pts = len(entry) >= 5 and (entry[3] is not None or entry[4] is not None)
        fits_i64 = -(1 << 63) <= p_idx < (1 << 63)
        flags = (1 if has_sha else 0) | (2 if has_pts else 0) | (4 if fits_i64 else 8)
        buf.extend(flags.to_bytes(1, "big"))
        if fits_i64:
            buf.extend(p_idx.to_bytes(8, "big", signed=True))
        else:
            p_txt = str(p_idx).encode("ascii")
            buf.extend(len(p_txt).to_bytes(2, "big"))
            buf.extend(p_txt)
        buf.extend(len(art_b).to_bytes(2, "big"))
        buf.extend(art_b)
        if has_sha:
            buf.extend(sha_b)
        else:
            buf.extend(len(sha_b).to_bytes(2, "big"))
            buf.extend(sha_b)
        if has_pts:
            pts_json = json.dumps([entry[3], entry[4]], separators=(",", ":")).encode("utf-8")
            buf.extend(len(pts_json).to_bytes(2, "big"))
            buf.extend(pts_json)
    return base64.b64encode(zlib.compress(bytes(buf), level=6)).decode("ascii")


def _unpack_frames_meta(blob: str) -> list[list[Any]]:
    raw = zlib.decompress(base64.b64decode(blob.encode("ascii")))
    pos = 0
    out: list[list[Any]] = []
    n = len(raw)
    while pos < n:
        flags = raw[pos]
        pos += 1
        if flags & 8:
            p_len = int.from_bytes(raw[pos:pos + 2], "big")
            pos += 2
            p_idx = int(raw[pos:pos + p_len].decode("ascii"))
            pos += p_len
        elif flags & 4:
            p_idx = int.from_bytes(raw[pos:pos + 8], "big", signed=True)
            pos += 8
        else:
            p_idx = int.from_bytes(raw[pos:pos + 4], "big", signed=True)
            pos += 4
        art_len = int.from_bytes(raw[pos:pos + 2], "big")
        pos += 2
        art_id = raw[pos:pos + art_len].decode("utf-8")
        pos += art_len
        if flags & 1:
            sha_hex: str | None = raw[pos:pos + 32].hex()
            pos += 32
        else:
            s_len = int.from_bytes(raw[pos:pos + 2], "big")
            pos += 2
            sha_hex = raw[pos:pos + s_len].decode("utf-8") or None
            pos += s_len
        entry: list[Any] = [None if p_idx < 0 else p_idx, art_id or None, sha_hex]
        if flags & 2:
            p_len = int.from_bytes(raw[pos:pos + 2], "big")
            pos += 2
            pts_pair = json.loads(raw[pos:pos + p_len].decode("utf-8"))
            pos += p_len
            entry.extend(pts_pair)
        out.append(entry)
    return out


def compact_coverage_record_and_source(
    record: Mapping[str, Any],
    source: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Strip 3x timestamp and per-frame estimation_reason duplication for snapshot storage (054 FR-005).

    All schema fields remain valid under 043 `WorkingSet` / `CoverageCube` contracts,
    while ``CoverageCube.from_snapshot`` transparently rehydrates full locators.
    """
    rec = dict(record)
    rec_ts = [dict(pt) for pt in (rec.get("timestamps") or ()) if isinstance(pt, Mapping)]
    first_sf: dict[str, Any] | None = None
    for pt in rec_ts:
        sf = pt.get("source_frame")
        if isinstance(sf, Mapping):
            first_sf = dict(sf)
            break

    compact_ts: list[dict[str, Any]] = []
    frames_meta: list[list[Any]] = []
    art_kind = "frame_jpeg"
    for idx, pt in enumerate(rec_ts):
        sf = pt.get("source_frame") if isinstance(pt.get("source_frame"), Mapping) else None
        p_idx = int(sf.get("presentation_index", idx)) if sf is not None else pt.get("frame_no")
        point_obj: dict[str, Any] = {
            "t": pt.get("t"),
            "observation_id": pt.get("observation_id"),
            "source_frame": None,
        }
        if p_idx is not None and p_idx != idx:
            point_obj["frame_no"] = p_idx
        compact_ts.append(point_obj)
        if sf is not None:
            art_ref = sf.get("frame_artifact_ref") if isinstance(sf.get("frame_artifact_ref"), Mapping) else None
            if art_ref and art_ref.get("kind"):
                art_kind = str(art_ref["kind"])
            art_id = str(art_ref.get("artifact_id") or "") if art_ref else ""
            sha_hex = str(art_ref.get("sha256") or "") if art_ref else ""
            entry: list[Any] = [p_idx, art_id, sha_hex]
            if sf.get("pts_ticks") is not None or sf.get("pts_time_s") is not None:
                entry.extend([sf.get("pts_ticks"), sf.get("pts_time_s")])
            frames_meta.append(entry)

    rec["timestamps"] = compact_ts
    if source is None:
        return rec, None

    src = dict(source)
    payload = dict(src.get("payload") or {})
    fields = dict(payload.get("fields") or {})
    for dup_key in ("timestamps", "window", "roi", "method", "modality", "tool_invocation_id"):
        fields.pop(dup_key, None)
    if first_sf is not None:
        clock_prof: dict[str, Any] = {}
        if first_sf.get("decode_status") not in (None, "decoded"):
            clock_prof["decode_status"] = first_sf["decode_status"]
        if first_sf.get("clock_source") not in (None, "synthesized_unverified"):
            clock_prof["clock_source"] = first_sf["clock_source"]
        if not bool(first_sf.get("estimated", True)):
            clock_prof["estimated"] = False
        if bool(first_sf.get("boundary_eligible", False)):
            clock_prof["boundary_eligible"] = True
        if art_kind != "frame_jpeg":
            clock_prof["artifact_kind"] = art_kind
        if first_sf.get("stream_index"):
            clock_prof["stream_index"] = int(first_sf["stream_index"])
        ctb = first_sf.get("codec_time_base")
        if ctb and ctb != {"numerator": 1, "denominator": 1000}:
            clock_prof["codec_time_base"] = copy.deepcopy(ctb)
        if first_sf.get("source_start_pts_ticks") is not None:
            clock_prof["source_start_pts_ticks"] = first_sf["source_start_pts_ticks"]
        if first_sf.get("calibration_ref") is not None:
            clock_prof["calibration_ref"] = first_sf["calibration_ref"]
        est_reason = first_sf.get("estimation_reason")
        if est_reason is not None and est_reason != _LEGACY_UNVERIFIED_REASON:
            clock_prof["estimation_reason"] = copy.deepcopy(est_reason)
        elif est_reason is None and clock_prof.get("clock_source", "synthesized_unverified") != "synthesized_unverified":
            clock_prof["no_estimation_reason"] = True
        if clock_prof:
            fields["cp"] = clock_prof
    if frames_meta:
        fields["fmz"] = _pack_frames_meta(frames_meta)
    fields["_ccv"] = 1
    payload["fields"] = fields
    src["payload"] = payload
    src["raw_artifact_refs"] = []
    src["timestamps"] = [dict(compact_ts[0])] if compact_ts else list(src.get("timestamps") or ())
    return rec, src


def hydrate_coverage_snapshot(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Expand compacted 054 snapshots into full Pydantic-valid records/sources; pass legacy snapshots through."""
    raw_sources = snapshot.get("source_observations", {})
    raw_records = snapshot.get("records", ()) or ()
    if not isinstance(raw_sources, Mapping) or not any(
        isinstance(s, Mapping)
        and isinstance((s.get("payload") or {}).get("fields"), Mapping)
        and (
            (s.get("payload") or {}).get("fields", {}).get("_ccv") == 1
            or (s.get("payload") or {}).get("fields", {}).get("_compact_cube_v") == 1
        )
        for s in raw_sources.values()
    ):
        return snapshot if isinstance(snapshot, dict) else dict(snapshot)

    hydrated = dict(snapshot)
    new_sources = {k: (dict(v) if isinstance(v, Mapping) else v) for k, v in raw_sources.items()}
    new_records: list[Any] = []
    for raw_rec in raw_records:
        if not isinstance(raw_rec, Mapping):
            new_records.append(raw_rec)
            continue
        rec = dict(raw_rec)
        cov_id = str(rec.get("coverage_id") or "")
        src = new_sources.get(cov_id)
        if not isinstance(src, Mapping):
            new_records.append(rec)
            continue
        src = dict(src)
        payload = dict(src.get("payload") or {})
        fields = dict(payload.get("fields") or {})
        if fields.get("_ccv") != 1 and fields.get("_compact_cube_v") != 1:
            new_records.append(rec)
            continue
        clock = fields.get("cp") if isinstance(fields.get("cp"), Mapping) else (
            fields.get("clock_profile") if isinstance(fields.get("clock_profile"), Mapping) else {}
        )
        frames_meta: Any = ()
        if isinstance(fields.get("fmz"), str):
            try:
                frames_meta = _unpack_frames_meta(fields["fmz"])
            except Exception:  # noqa: BLE001
                frames_meta = ()
        elif isinstance(fields.get("frames_meta"), list):
            frames_meta = fields["frames_meta"]
        elif isinstance(fields.get("frames_meta_z"), str):
            try:
                raw_fm = zlib.decompress(base64.b64decode(fields["frames_meta_z"].encode("ascii")))
                loaded_fm = json.loads(raw_fm.decode("utf-8"))
                if isinstance(loaded_fm, list):
                    frames_meta = loaded_fm
            except Exception:  # noqa: BLE001
                frames_meta = ()
        ts_list = [dict(pt) for pt in (rec.get("timestamps") or ()) if isinstance(pt, Mapping)]
        if ts_list:
            art_kind = str(clock.get("artifact_kind") or "frame_jpeg")
            rec_win = rec.get("window") if isinstance(rec.get("window"), Mapping) else {}
            tb_ver = str(clock.get("timebase_version") or rec_win.get("timebase_version") or "legacy")
            clk_src = str(clock.get("clock_source") or "synthesized_unverified")
            est_reason = (
                None
                if clock.get("no_estimation_reason")
                else copy.deepcopy(clock.get("estimation_reason") or (_LEGACY_UNVERIFIED_REASON if clk_src == "synthesized_unverified" else None))
            )
            rebuilt_ts: list[dict[str, Any]] = []
            for idx, pt in enumerate(ts_list):
                meta = frames_meta[idx] if idx < len(frames_meta) and isinstance(frames_meta[idx], list) else []
                p_idx = int(meta[0]) if len(meta) >= 1 and meta[0] is not None else int(pt.get("frame_no") if pt.get("frame_no") is not None else idx)
                art_id = meta[1] if len(meta) >= 2 else None
                sha_hex = _decode_digest_compact(meta[2]) if len(meta) >= 3 else None
                pts_ticks = meta[3] if len(meta) >= 4 else None
                pts_time_s = meta[4] if len(meta) >= 5 else None
                art_ref = (
                    {"artifact_id": str(art_id), "kind": art_kind, "sha256": sha_hex}
                    if art_id and sha_hex
                    else None
                )
                t_val = pt.get("t")
                sf = {
                    "source_id": clock.get("source_id") or rec.get("source_id"),
                    "stream_index": int(clock.get("stream_index") or 0),
                    "timebase_id": clock.get("timebase_id") or rec.get("timebase_id"),
                    "timebase_version": tb_ver,
                    "presentation_index": p_idx,
                    "decode_index": None,
                    "pts_ticks": pts_ticks,
                    "codec_time_base": copy.deepcopy(clock.get("codec_time_base") or {"numerator": 1, "denominator": 1000}),
                    "source_start_pts_ticks": clock.get("source_start_pts_ticks"),
                    "pts_time_s": pts_time_s,
                    "normalized_t_s": float(t_val) if t_val is not None else None,
                    "frame_artifact_ref": art_ref,
                    "decode_status": clock.get("decode_status") or "decoded",
                    "seek_measurement_id": None,
                    "clock_source": clk_src,
                    "calibration_ref": clock.get("calibration_ref"),
                    "estimated": bool(clock.get("estimated", True)),
                    "estimation_reason": copy.deepcopy(est_reason),
                    "boundary_eligible": bool(clock.get("boundary_eligible", False)),
                }
                rebuilt_ts.append({
                    "t": t_val,
                    "frame_no": pt.get("frame_no"),
                    "observation_id": pt.get("observation_id"),
                    "source_frame": sf,
                })
            rec["timestamps"] = rebuilt_ts
        src["timestamps"] = [dict(pt) for pt in rec.get("timestamps") or ()]
        new_sources[cov_id] = src
        new_records.append(rec)

    hydrated["records"] = new_records
    hydrated["source_observations"] = new_sources
    return hydrated


__all__ = [
    "Control",
    "CoverageCube",
    "CoverageObservation",
    "CoverageProjection",
    "CoverageSegment",
    "MAX_NEGATIVE_GAP_S",
    "NegativeAssessment",
    "PARTITIONS",
    "PRIORITY",
    "WRITABLE_PARTITIONS",
    "actual_max_gap_s",
    "compact_coverage_record_and_source",
    "coverage_from_observation",
    "hydrate_coverage_snapshot",
]
