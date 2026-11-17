"""043 T167 measured boundary refinement models and offline policy.

A candidate transition is only a search hint.  ``localized`` requires three real,
valid Observations in presentation order (before state, process, after state),
with source-frame timing verified against the T166 manifest.  Revisions retain
the actual observations and every narrowed neighborhood.  Any acquisition or
semantic failure rolls back to the preceding wider interval and can never make
successful coverage eligible.

This module is a domain library only: it does not decode media, invoke a model,
write coverage, persist state, or connect to the production runtime.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, model_validator

from ...evidence.graph import Observation
from ...media.source_frames import SourceFrameLocator, SourceFrameLocatorManifest
from .contracts import LocalizedText, NonEmptyStr, Reason, SessionContractModel, Window

BoundaryId = Annotated[str, StringConstraints(pattern=r"^bnd_[A-Za-z0-9_-]+$")]
ReviewId = Annotated[str, StringConstraints(pattern=r"^brev_[A-Za-z0-9_-]+$")]
ObservationId = Annotated[str, StringConstraints(pattern=r"^obs_[A-Za-z0-9_-]+$")]
Phase = Literal["before_state", "process", "after_state", "unknown"]
Visibility = Literal["visible", "occluded", "outside_clip", "cut", "unknown"]
ExecutionStatus = Literal["performed", "not_performed", "failed"]
Decision = Literal["localized", "rejected", "undeterminable"]
EPS = 1e-6


def _same_float(left: float, right: float) -> bool:
    return math.isclose(left, right, rel_tol=0.0, abs_tol=EPS)


def _frame_key(frame: SourceFrameLocator) -> tuple[str, str, str, int, int]:
    return (
        frame.source_id,
        frame.timebase_id,
        frame.timebase_version,
        frame.stream_index,
        frame.presentation_index,
    )


def _frame_issue(frame: SourceFrameLocator) -> Literal["decode_failed", "unverified_timing"] | None:
    """Only T166 measured PTS or explicitly verified CFR may bound a transition."""
    if frame.decode_status != "decoded":
        return "decode_failed"
    if (
        frame.normalized_t_s is None
        or not frame.boundary_eligible
        or frame.clock_source == "synthesized_unverified"
        or (frame.estimated and frame.clock_source != "verified_cfr")
    ):
        return "unverified_timing"
    return None


def _artifact_matches(frame: SourceFrameLocator, observation: Observation) -> bool:
    artifact = frame.frame_artifact_ref
    if artifact is None:
        return frame.decode_status != "decoded"
    expected = artifact.model_dump(mode="json")
    return any(item.model_dump(mode="json") == expected for item in observation.raw_artifact_refs)


class CandidateBoundary(SessionContractModel):
    """A producer hint, never boundary truth by itself."""

    boundary_id: BoundaryId
    kind: Literal["start", "end", "transition"]
    provisional_t_s: float = Field(ge=0)
    candidate_neighborhood: Window
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _candidate_is_inside_neighborhood(self) -> CandidateBoundary:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("candidate evidence_ids must be unique")
        neighborhood = self.candidate_neighborhood
        if not neighborhood.t_start <= self.provisional_t_s < neighborhood.t_end:
            raise ValueError("provisional transition must lie inside its candidate neighborhood")
        return self


class BoundaryUncertainty(SessionContractModel):
    """Inclusive possible interval; scalar times and source frames are dual representations."""

    lower_s: float | None = Field(default=None, ge=0)
    upper_s: float | None = Field(default=None, ge=0)
    lower_frame: SourceFrameLocator | None
    upper_frame: SourceFrameLocator | None
    review_id: ReviewId | None
    unknown_reason: Reason | None

    @model_validator(mode="after")
    def _ordered_and_measured(self) -> BoundaryUncertainty:
        if (self.lower_s is None) != (self.upper_s is None):
            raise ValueError("uncertainty lower/upper seconds must both be known or both be null")
        if self.lower_s is not None and self.upper_s is not None and self.lower_s > self.upper_s:
            raise ValueError("uncertainty lower_s must not exceed upper_s")
        if self.review_id is None and self.unknown_reason is None:
            raise ValueError("unreviewed uncertainty requires a bilingual unknown reason")
        if self.review_id is not None:
            required = (self.lower_s, self.upper_s, self.lower_frame, self.upper_frame)
            if any(value is None for value in required):
                raise ValueError("reviewed uncertainty requires seconds and lower/upper source frames")
        for seconds, frame in ((self.lower_s, self.lower_frame), (self.upper_s, self.upper_frame)):
            if frame is not None:
                if seconds is None or frame.normalized_t_s is None:
                    raise ValueError("uncertainty frame and scalar time must both be known")
                if not _same_float(seconds, frame.normalized_t_s):
                    raise ValueError("uncertainty scalar time does not match its source frame")
        if self.lower_frame is not None and self.upper_frame is not None:
            if self.lower_frame.presentation_index > self.upper_frame.presentation_index:
                raise ValueError("uncertainty frames must be in presentation order")
        return self


class BoundaryObservation(SessionContractModel):
    """An actual typed Observation bound to exactly one manifest source frame."""

    observation: Observation
    source_frame: SourceFrameLocator
    phase: Phase
    visibility: Visibility
    candidate_supported: bool | None

    @model_validator(mode="after")
    def _observation_actually_read_this_frame(self) -> BoundaryObservation:
        expected = self.source_frame.model_dump(mode="json")
        matches = []
        for point in self.observation.timestamps:
            frame = point.source_frame
            if frame is None or frame.presentation_index != self.source_frame.presentation_index:
                continue
            if point.observation_id != self.observation.observation_id:
                raise ValueError("observed instant belongs to a different Observation")
            if frame.model_dump(mode="json") != expected:
                raise ValueError("Observation source-frame locator differs from the reviewed frame")
            matches.append(point)
        if len(matches) != 1:
            raise ValueError("BoundaryObservation requires exactly one actual matching source-frame read")
        if not _artifact_matches(self.source_frame, self.observation):
            raise ValueError("Observation raw artifacts do not contain the actual decoded source frame")
        return self


class BoundaryRevision(SessionContractModel):
    """One attempted review and the neighborhood justified after that attempt."""

    iteration: int = Field(ge=1)
    target_t_s: float = Field(ge=0)
    revised_neighborhood: Window
    before: BoundaryObservation | None
    center: BoundaryObservation | None
    after: BoundaryObservation | None
    uncertainty: BoundaryUncertainty | None

    @property
    def actual_observations(self) -> tuple[BoundaryObservation, ...]:
        return tuple(item for item in (self.before, self.center, self.after) if item is not None)


_REVIEW_FIELDS = (
    "review_id",
    "candidate_boundary_id",
    "execution_status",
    "decision",
    "before_frame",
    "center_frame",
    "after_frame",
    "observation_ids",
    "refined_boundary",
    "uncertainty",
    "iterations",
    "stop_reason",
)


_TEMPORAL_REASON_CODES = {
    "other_taxonomy",
    "review_complete",
    "ambiguous_visible_evidence",
    "conflicting_visible_evidence",
    "not_observed_in_covered_scope",
    "sampling_gap",
    "decode_failed",
    "vision_failed",
    "provider_missing",
    "roi_missing",
    "outside_clip",
    "unverified_timing",
    "boundary_review_failed",
}


def _add_estimation_reason_evidence_ids(value: Any) -> None:
    """Adapt T166 SourceFrameReason to temporal schema's common Reason shape."""
    if isinstance(value, dict):
        reason = value.get("estimation_reason")
        if isinstance(reason, dict):
            reason.setdefault("evidence_ids", [])
            if reason.get("code") not in _TEMPORAL_REASON_CODES:
                reason["code"] = "unverified_timing"
        for child in value.values():
            _add_estimation_reason_evidence_ids(child)
    elif isinstance(value, list):
        for child in value:
            _add_estimation_reason_evidence_ids(child)


class BoundaryReview(SessionContractModel):
    """Typed projection of ``temporal-segmentation.schema.json#BoundaryReview``."""

    review_id: ReviewId
    candidate_boundary_id: BoundaryId
    execution_status: ExecutionStatus
    decision: Decision | None
    before_frame: SourceFrameLocator | None
    center_frame: SourceFrameLocator | None
    after_frame: SourceFrameLocator | None
    observation_ids: tuple[ObservationId, ...] = ()
    refined_boundary: Window | None
    uncertainty: BoundaryUncertainty | None
    iterations: int = Field(ge=0)
    stop_reason: Reason

    @model_validator(mode="after")
    def _review_is_honest(self) -> BoundaryReview:
        if len(set(self.observation_ids)) != len(self.observation_ids):
            raise ValueError("BoundaryReview observation_ids must be unique")
        if self.uncertainty is not None and self.uncertainty.review_id not in {None, self.review_id}:
            raise ValueError("uncertainty.review_id must match the boundary review")
        if self.execution_status == "not_performed":
            if self.decision is not None or self.refined_boundary is not None or self.iterations != 0:
                raise ValueError("not_performed review cannot claim a decision, refinement or iterations")
        if self.execution_status == "failed":
            if self.decision not in {None, "undeterminable"} or self.refined_boundary is not None:
                raise ValueError("failed review must roll back its refined boundary")
        if self.decision != "localized":
            if self.refined_boundary is not None:
                raise ValueError("only a localized review may retain a refined boundary")
            return self
        if self.execution_status != "performed":
            raise ValueError("localized requires execution_status=performed")
        frames = (self.before_frame, self.center_frame, self.after_frame)
        if any(frame is None for frame in frames) or len(self.observation_ids) < 3:
            raise ValueError("localized requires before/process/after frames and at least three Observations")
        if self.refined_boundary is None or self.uncertainty is None or self.iterations < 1:
            raise ValueError("localized requires refined boundary, uncertainty and actual iterations")
        before, center, after = frames
        assert before is not None and center is not None and after is not None
        if not before.presentation_index < center.presentation_index < after.presentation_index:
            raise ValueError("localized frames must be in presentation order")
        if any(_frame_issue(frame) is not None for frame in frames):
            raise ValueError("localized cannot use undecoded, estimated/unverified or ineligible frames")
        identities = {_frame_key(frame)[:3] for frame in frames}
        if len(identities) != 1:
            raise ValueError("localized frames must share one source and timebase")
        source_id, timebase_id, timebase_version = next(iter(identities))
        del source_id
        if (
            self.refined_boundary.timebase_id != timebase_id
            or self.refined_boundary.timebase_version != timebase_version
        ):
            raise ValueError("refined boundary and source-frame timebases differ")
        times = (before.normalized_t_s, center.normalized_t_s, after.normalized_t_s)
        if any(value is None for value in times) or not times[0] < times[1] < times[2]:
            raise ValueError("localized normalized frame times must be strictly ordered")
        uncertainty = self.uncertainty
        if uncertainty.review_id != self.review_id or uncertainty.unknown_reason is not None:
            raise ValueError("localized uncertainty must reference this review and have no unknown reason")
        if uncertainty.lower_s is None or uncertainty.upper_s is None or uncertainty.lower_s >= uncertainty.upper_s:
            raise ValueError("localized requires supported non-zero-width uncertainty")
        if (
            uncertainty.lower_frame is None
            or uncertainty.upper_frame is None
            or _frame_key(uncertainty.lower_frame) != _frame_key(before)
            or _frame_key(uncertainty.upper_frame) != _frame_key(after)
        ):
            raise ValueError("localized uncertainty frames must be the reviewed before/after frames")
        if (
            not _same_float(self.refined_boundary.t_start, uncertainty.lower_s)
            or not _same_float(self.refined_boundary.t_end, uncertainty.upper_s)
        ):
            raise ValueError("refined boundary and uncertainty must not become two different truths")
        if self.stop_reason.code != "review_complete":
            raise ValueError("localized stop reason must be review_complete")
        return self

    @property
    def coverage_commit_eligible(self) -> bool:
        """A schema projection alone never authorizes successful coverage."""
        return False

    def schema_payload(self) -> dict[str, Any]:
        payload = {name: getattr(self, name) for name in _REVIEW_FIELDS}
        result = BoundaryReview.model_validate(payload).model_dump(mode="json", exclude_none=False)
        _add_estimation_reason_evidence_ids(result)
        return result


class BoundaryRefinement(BoundaryReview):
    """Full audit record: candidate, actual Observations and successive revisions."""

    candidate_boundary: CandidateBoundary
    candidate_neighborhood: Window
    revisions: tuple[BoundaryRevision, ...] = ()

    @model_validator(mode="after")
    def _actual_evidence_and_candidate_containment(self) -> BoundaryRefinement:
        if self.candidate_neighborhood != self.candidate_boundary.candidate_neighborhood:
            raise ValueError("candidate neighborhood must be the candidate boundary's neighborhood")
        if self.candidate_boundary_id != self.candidate_boundary.boundary_id:
            raise ValueError("review candidate id does not match its CandidateBoundary")
        if self.decision == "localized" and not self.revisions:
            raise ValueError("localized requires actual Observation revisions")
        if self.iterations != len(self.revisions):
            raise ValueError("iterations must equal the number of actual revisions")
        if [item.iteration for item in self.revisions] != list(range(1, len(self.revisions) + 1)):
            raise ValueError("revision iterations must be consecutive from one")
        actual = [
            reviewed
            for revision in self.revisions
            for reviewed in revision.actual_observations
        ]
        actual_ids = tuple(dict.fromkeys(item.observation.observation_id for item in actual))
        if set(actual_ids) != set(self.observation_ids):
            raise ValueError("observation_ids must be exactly the actual Observation revision reads")
        if self.decision != "localized":
            return self
        if not self.revisions:
            raise ValueError("localized requires actual Observation revisions")
        expected_frames = (self.before_frame, self.center_frame, self.after_frame)
        expected_phases = ("before_state", "process", "after_state")
        for frame, phase in zip(expected_frames, expected_phases, strict=True):
            assert frame is not None
            matches = [item for item in actual if _frame_key(item.source_frame) == _frame_key(frame)]
            if not matches:
                raise ValueError("localized frame lacks its actual Observation revisions")
            if not any(
                item.phase == phase
                and item.visibility == "visible"
                and item.candidate_supported is True
                and item.observation.semantic_status == "succeeded"
                and item.observation.validity.state == "valid"
                for item in matches
            ):
                raise ValueError("localized requires valid visible before/process/after Observation evidence")
            if frame.source_id != matches[0].observation.source_id:
                raise ValueError("localized Observation and frame sources differ")
            neighborhood = self.candidate_neighborhood
            reviewed_observation = matches[0].observation
            if (
                reviewed_observation.timebase_id != neighborhood.timebase_id
                or reviewed_observation.window.timebase_id != neighborhood.timebase_id
                or reviewed_observation.window.timebase_version != neighborhood.timebase_version
            ):
                raise ValueError("localized Observation and candidate timebases differ")
            if frame.timebase_id != neighborhood.timebase_id or frame.timebase_version != neighborhood.timebase_version:
                raise ValueError("localized frame is outside the candidate timebase")
            assert frame.normalized_t_s is not None
            if not neighborhood.t_start <= frame.normalized_t_s < neighborhood.t_end:
                raise ValueError("localized frame is outside the candidate neighborhood")
        assert self.refined_boundary is not None
        if (
            self.refined_boundary.t_start < self.candidate_neighborhood.t_start - EPS
            or self.refined_boundary.t_end > self.candidate_neighborhood.t_end + EPS
        ):
            raise ValueError("refined boundary escapes the candidate neighborhood")
        return self

    def _actual_for_frame(self, frame: SourceFrameLocator | None) -> BoundaryObservation | None:
        if frame is None:
            return None
        for revision in reversed(self.revisions):
            for item in revision.actual_observations:
                if _frame_key(item.source_frame) == _frame_key(frame):
                    return item
        return None

    @property
    def before_observation(self) -> BoundaryObservation | None:
        return self._actual_for_frame(self.before_frame)

    @property
    def center_observation(self) -> BoundaryObservation | None:
        return self._actual_for_frame(self.center_frame)

    @property
    def after_observation(self) -> BoundaryObservation | None:
        return self._actual_for_frame(self.after_frame)

    @property
    def coverage_commit_eligible(self) -> bool:
        """Re-check actual evidence; a mutable T166 locator cannot bypass the gate."""
        if self.execution_status != "performed" or self.decision != "localized":
            return False
        expected_phases = ("before_state", "process", "after_state")
        for frame, phase in zip(
            (self.before_frame, self.center_frame, self.after_frame),
            expected_phases,
            strict=True,
        ):
            if frame is None or _frame_issue(frame) is not None:
                return False
            actual = self._actual_for_frame(frame)
            if (
                actual is None
                or actual.phase != phase
                or actual.visibility != "visible"
                or actual.candidate_supported is not True
                or actual.observation.semantic_status != "succeeded"
                or actual.observation.validity.state != "valid"
            ):
                return False
        return True

    def as_review(self) -> BoundaryReview:
        """Drop internal audit details for T168's typed segmentation projection."""
        return BoundaryReview.model_validate({name: getattr(self, name) for name in _REVIEW_FIELDS})


_STOP_TEXT: dict[str, tuple[str, str]] = {
    "review_complete": ("前态、过程与后态实际帧复核完成", "Actual before/process/after frame review completed"),
    "sampling_gap": ("候选邻域缺少可复核的相邻源帧", "The candidate neighborhood lacks reviewable adjacent source frames"),
    "unverified_timing": ("源帧或时基未经验证或不一致", "Source-frame timing is unverified or inconsistent"),
    "boundary_review_failed": ("边界复核的来源或记录不一致", "Boundary review sources or records are inconsistent"),
    "decode_failed": ("边界所需源帧未成功解码", "A source frame required for the boundary was not decoded"),
    "vision_failed": ("边界所需 Observation 未成功完成语义判读", "A required Observation did not complete semantic review"),
    "ambiguous_visible_evidence": ("可见证据被遮挡、切镜或歧义阻断", "Visible evidence is occluded, cut or ambiguous"),
    "conflicting_visible_evidence": ("实际可见证据相互冲突", "Actual visible evidence is conflicting"),
    "outside_clip": ("转换结束超出可用片段，右边界保持不确定", "The transition end is outside the clip; the right bound remains uncertain"),
    "not_observed_in_covered_scope": ("有效反证不支持该候选转换", "Valid counterevidence does not support the candidate transition"),
}


def _reason(code: str, observation_ids: Iterable[str] = ()) -> Reason:
    zh, en = _STOP_TEXT[code]
    return Reason(
        code=code,
        text=LocalizedText(zh=zh, en=en),
        evidence_ids=tuple(observation_ids),
    )


def _unknown_uncertainty(candidate: CandidateBoundary, code: str) -> BoundaryUncertainty:
    return BoundaryUncertainty(
        lower_s=candidate.candidate_neighborhood.t_start,
        upper_s=candidate.candidate_neighborhood.t_end,
        lower_frame=None,
        upper_frame=None,
        review_id=None,
        unknown_reason=_reason(code),
    )


def _window(lower: SourceFrameLocator, upper: SourceFrameLocator, candidate: CandidateBoundary) -> Window | None:
    if lower.normalized_t_s is None or upper.normalized_t_s is None:
        return None
    if lower.normalized_t_s >= upper.normalized_t_s:
        return None
    return Window(
        t_start=lower.normalized_t_s,
        t_end=upper.normalized_t_s,
        timebase_id=candidate.candidate_neighborhood.timebase_id,
        timebase_version=candidate.candidate_neighborhood.timebase_version,
    )


def _measured_uncertainty(
    lower: SourceFrameLocator,
    upper: SourceFrameLocator,
    *,
    review_id: str,
    code: str | None,
) -> BoundaryUncertainty | None:
    if lower.normalized_t_s is None or upper.normalized_t_s is None:
        return None
    if lower.presentation_index > upper.presentation_index or lower.normalized_t_s > upper.normalized_t_s:
        return None
    return BoundaryUncertainty(
        lower_s=lower.normalized_t_s,
        upper_s=upper.normalized_t_s,
        lower_frame=lower,
        upper_frame=upper,
        review_id=review_id,
        unknown_reason=_reason(code) if code is not None else None,
    )


def _actual_ids(revisions: Iterable[BoundaryRevision]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(
        item.observation.observation_id
        for revision in revisions
        for item in revision.actual_observations
    ))


def _finish(
    *,
    review_id: str,
    candidate: CandidateBoundary,
    execution_status: ExecutionStatus,
    decision: Decision | None,
    revisions: list[BoundaryRevision],
    uncertainty: BoundaryUncertainty | None,
    code: str,
    final_frames: tuple[SourceFrameLocator | None, SourceFrameLocator | None, SourceFrameLocator | None] | None = None,
) -> BoundaryRefinement:
    observation_ids = _actual_ids(revisions)
    reason = _reason(code, observation_ids)
    if uncertainty is not None and uncertainty.unknown_reason is not None:
        uncertainty = uncertainty.model_copy(update={"unknown_reason": reason})
    refined = None
    if decision == "localized" and uncertainty is not None and uncertainty.lower_frame and uncertainty.upper_frame:
        refined = _window(uncertainty.lower_frame, uncertainty.upper_frame, candidate)
    if final_frames is None and revisions:
        latest = revisions[-1]
        final_frames = tuple(
            item.source_frame if item is not None else None
            for item in (latest.before, latest.center, latest.after)
        )
    if final_frames is None:
        final_frames = (None, None, None)
    return BoundaryRefinement(
        review_id=review_id,
        candidate_boundary_id=candidate.boundary_id,
        execution_status=execution_status,
        decision=decision,
        before_frame=final_frames[0],
        center_frame=final_frames[1],
        after_frame=final_frames[2],
        observation_ids=observation_ids,
        refined_boundary=refined,
        uncertainty=uncertainty,
        iterations=len(revisions),
        stop_reason=reason,
        candidate_boundary=candidate,
        candidate_neighborhood=candidate.candidate_neighborhood,
        revisions=tuple(revisions),
    )


def _append_revision(
    revisions: list[BoundaryRevision],
    *,
    candidate: CandidateBoundary,
    target_t_s: float,
    triple: tuple[BoundaryObservation | None, BoundaryObservation | None, BoundaryObservation | None],
    uncertainty: BoundaryUncertainty | None,
) -> None:
    neighborhood = candidate.candidate_neighborhood
    if uncertainty is not None and uncertainty.lower_frame is not None and uncertainty.upper_frame is not None:
        neighborhood = _window(uncertainty.lower_frame, uncertainty.upper_frame, candidate) or neighborhood
    revisions.append(BoundaryRevision(
        iteration=len(revisions) + 1,
        target_t_s=target_t_s,
        revised_neighborhood=neighborhood,
        before=triple[0],
        center=triple[1],
        after=triple[2],
        uncertainty=uncertainty,
    ))


def _best_localized_triple(
    history: dict[int, BoundaryObservation],
    frames: list[SourceFrameLocator],
    target_t_s: float,
) -> tuple[BoundaryObservation, BoundaryObservation, BoundaryObservation] | None:
    """Select the tightest actual before/process/after sequence, never a tool window."""
    candidates: list[tuple[float, int, float, int, BoundaryObservation, BoundaryObservation, BoundaryObservation]] = []
    processes = [position for position, item in history.items() if item.phase == "process"]
    before_positions = [position for position, item in history.items() if item.phase == "before_state"]
    after_positions = [position for position, item in history.items() if item.phase == "after_state"]
    for process_position in processes:
        for before_position in (position for position in before_positions if position < process_position):
            for after_position in (position for position in after_positions if position > process_position):
                triple = (history[before_position], history[process_position], history[after_position])
                if len({item.observation.observation_id for item in triple}) != 3:
                    continue
                before_t = frames[before_position].normalized_t_s
                process_t = frames[process_position].normalized_t_s
                after_t = frames[after_position].normalized_t_s
                if before_t is None or process_t is None or after_t is None:
                    continue
                candidates.append((
                    after_t - before_t,
                    after_position - before_position,
                    abs(process_t - target_t_s),
                    process_position,
                    *triple,
                ))
    if not candidates:
        return None
    selected = min(candidates, key=lambda item: item[:4])
    return selected[4], selected[5], selected[6]


class BoundaryRefinementPolicy(SessionContractModel):
    """Bounded deterministic search over actual source-frame review evidence."""

    max_iterations: int = Field(default=8, ge=1, le=64)

    def refine(
        self,
        *,
        review_id: str,
        candidate: CandidateBoundary,
        manifest: SourceFrameLocatorManifest,
        reviews: Iterable[BoundaryObservation],
    ) -> BoundaryRefinement:
        review_list = list(reviews)
        by_presentation: dict[int, list[BoundaryObservation]] = {}
        for item in review_list:
            by_presentation.setdefault(item.source_frame.presentation_index, []).append(item)
        neighborhood = candidate.candidate_neighborhood
        timing = manifest.timing
        revisions: list[BoundaryRevision] = []
        if (
            neighborhood.timebase_id != timing.timebase_id
            or neighborhood.timebase_version != timing.timebase_version
            or timing.validity != "valid"
        ):
            return _finish(
                review_id=review_id,
                candidate=candidate,
                execution_status="failed",
                decision="undeterminable",
                revisions=revisions,
                uncertainty=_unknown_uncertainty(candidate, "unverified_timing"),
                code="unverified_timing",
            )

        frames = list(manifest.frames)
        inside = [
            position for position, frame in enumerate(frames)
            if frame.normalized_t_s is not None
            and neighborhood.t_start <= frame.normalized_t_s < neighborhood.t_end
        ]
        if len(inside) < 2:
            return _finish(
                review_id=review_id,
                candidate=candidate,
                execution_status="failed",
                decision="undeterminable",
                revisions=revisions,
                uncertainty=_unknown_uncertainty(candidate, "sampling_gap"),
                code="sampling_gap",
            )
        first_position, last_position = inside[0], inside[-1]
        lower_position, upper_position = first_position, last_position
        last_good_uncertainty = _unknown_uncertainty(candidate, "sampling_gap")
        target_t_s = candidate.provisional_t_s
        tried_centers: set[int] = set()
        valid_history: dict[int, BoundaryObservation] = {}

        def selected(position: int | None) -> BoundaryObservation | None:
            if position is None:
                return None
            matches = by_presentation.get(frames[position].presentation_index, [])
            if len(matches) > 1:
                raise ValueError("ambiguous_frame_review")
            return matches[0] if matches else None

        def review_issue(position: int, item: BoundaryObservation) -> str | None:
            frame = frames[position]
            reviewed_frame = item.source_frame
            observation = item.observation
            if reviewed_frame.source_id != timing.source_id or observation.source_id != timing.source_id:
                return "boundary_review_failed"
            if (
                reviewed_frame.timebase_id != timing.timebase_id
                or reviewed_frame.timebase_version != timing.timebase_version
                or observation.timebase_id != timing.timebase_id
                or observation.window.timebase_id != timing.timebase_id
                or observation.window.timebase_version != timing.timebase_version
            ):
                return "unverified_timing"
            if reviewed_frame.model_dump(mode="json") != frame.model_dump(mode="json"):
                return "unverified_timing"
            frame_failure = _frame_issue(frame)
            if frame_failure is not None:
                return frame_failure
            if observation.modality != "visual":
                return "boundary_review_failed"
            if observation.semantic_status != "succeeded" or observation.validity.state != "valid":
                return "vision_failed"
            return None

        while len(revisions) < self.max_iterations:
            available = [
                position for position in range(lower_position, upper_position + 1)
                if position not in tried_centers
            ]
            if not available:
                return _finish(
                    review_id=review_id,
                    candidate=candidate,
                    execution_status="performed",
                    decision="undeterminable",
                    revisions=revisions,
                    uncertainty=last_good_uncertainty,
                    code="sampling_gap",
                )
            center_position = min(
                available,
                key=lambda position: (
                    abs(
                        (
                            frames[position].normalized_t_s
                            if frames[position].normalized_t_s is not None
                            else target_t_s
                        ) - target_t_s
                    ),
                    frames[position].presentation_index,
                ),
            )
            tried_centers.add(center_position)
            before_position = center_position - 1 if center_position > first_position else None
            after_position = center_position + 1 if center_position < last_position else None
            try:
                triple = (
                    selected(before_position),
                    selected(center_position),
                    selected(after_position),
                )
            except ValueError:
                triple = (None, None, None)
                _append_revision(
                    revisions,
                    candidate=candidate,
                    target_t_s=target_t_s,
                    triple=triple,
                    uncertainty=last_good_uncertainty,
                )
                return _finish(
                    review_id=review_id,
                    candidate=candidate,
                    execution_status="failed",
                    decision="undeterminable",
                    revisions=revisions,
                    uncertainty=last_good_uncertainty,
                    code="boundary_review_failed",
                )

            # EOF/right truncation is a visibility limitation, not a fabricated failure or exact end.
            if after_position is None and triple[0] is not None and triple[1] is not None:
                issues = [review_issue(position, item) for position, item in (
                    (before_position, triple[0]), (center_position, triple[1])
                ) if position is not None and item is not None]
                if not any(issues):
                    wide = _measured_uncertainty(
                        frames[first_position], frames[last_position],
                        review_id=review_id, code="outside_clip",
                    ) or last_good_uncertainty
                    _append_revision(
                        revisions, candidate=candidate, target_t_s=target_t_s,
                        triple=triple, uncertainty=wide,
                    )
                    return _finish(
                        review_id=review_id,
                        candidate=candidate,
                        execution_status="performed",
                        decision="undeterminable",
                        revisions=revisions,
                        uncertainty=wide,
                        code="outside_clip",
                    )

            if any(item is None for item in triple):
                _append_revision(
                    revisions, candidate=candidate, target_t_s=target_t_s,
                    triple=triple, uncertainty=last_good_uncertainty,
                )
                return _finish(
                    review_id=review_id,
                    candidate=candidate,
                    execution_status="failed",
                    decision="undeterminable",
                    revisions=revisions,
                    uncertainty=last_good_uncertainty,
                    code="sampling_gap",
                )

            positioned = (
                (before_position, triple[0]),
                (center_position, triple[1]),
                (after_position, triple[2]),
            )
            issues = [
                issue
                for position, item in positioned
                if position is not None and item is not None
                for issue in [review_issue(position, item)]
                if issue is not None
            ]
            if issues:
                code = issues[0]
                _append_revision(
                    revisions, candidate=candidate, target_t_s=target_t_s,
                    triple=triple, uncertainty=last_good_uncertainty,
                )
                return _finish(
                    review_id=review_id,
                    candidate=candidate,
                    execution_status="failed",
                    decision="undeterminable",
                    revisions=revisions,
                    uncertainty=last_good_uncertainty,
                    code=code,
                )

            actual_triple = (triple[0], triple[1], triple[2])
            assert all(item is not None for item in actual_triple)
            visibilities = {item.visibility for item in actual_triple}
            if visibilities != {"visible"}:
                code = "outside_clip" if "outside_clip" in visibilities else "ambiguous_visible_evidence"
                wide = _measured_uncertainty(
                    frames[first_position], frames[last_position],
                    review_id=review_id, code=code,
                ) or last_good_uncertainty
                _append_revision(
                    revisions, candidate=candidate, target_t_s=target_t_s,
                    triple=actual_triple, uncertainty=wide,
                )
                return _finish(
                    review_id=review_id,
                    candidate=candidate,
                    execution_status="performed",
                    decision="undeterminable",
                    revisions=revisions,
                    uncertainty=wide,
                    code=code,
                )

            support = {item.candidate_supported for item in actual_triple}
            if False in support or None in support:
                if False in support and True in support:
                    code = "conflicting_visible_evidence"
                    decision: Decision = "undeterminable"
                elif False in support:
                    code = "not_observed_in_covered_scope"
                    decision = "rejected"
                else:
                    code = "ambiguous_visible_evidence"
                    decision = "undeterminable"
                wide = _measured_uncertainty(
                    frames[lower_position], frames[upper_position],
                    review_id=review_id, code=code,
                ) or last_good_uncertainty
                _append_revision(
                    revisions, candidate=candidate, target_t_s=target_t_s,
                    triple=actual_triple, uncertainty=wide,
                )
                return _finish(
                    review_id=review_id,
                    candidate=candidate,
                    execution_status="performed",
                    decision=decision,
                    revisions=revisions,
                    uncertainty=wide,
                    code=code,
                )

            for position, item in positioned:
                if position is not None and item is not None:
                    valid_history[position] = item
            localized = _best_localized_triple(valid_history, frames, target_t_s)
            if localized is not None:
                before, process, after = localized
                final_uncertainty = _measured_uncertainty(
                    before.source_frame, after.source_frame,
                    review_id=review_id, code=None,
                )
                _append_revision(
                    revisions, candidate=candidate, target_t_s=target_t_s,
                    triple=actual_triple, uncertainty=final_uncertainty,
                )
                return _finish(
                    review_id=review_id,
                    candidate=candidate,
                    execution_status="performed",
                    decision="localized",
                    revisions=revisions,
                    uncertainty=final_uncertainty,
                    code="review_complete",
                    final_frames=(before.source_frame, process.source_frame, after.source_frame),
                )

            previous_uncertainty = last_good_uncertainty
            for position, item in positioned:
                if position is None or item is None:
                    continue
                if item.phase == "before_state":
                    lower_position = max(lower_position, position)
                elif item.phase == "after_state":
                    upper_position = min(upper_position, position)

            center_review = triple[1]
            assert center_review is not None
            if center_review.phase == "process":
                has_before = any(
                    position < center_position and item.phase == "before_state"
                    for position, item in valid_history.items()
                )
                has_after = any(
                    position > center_position and item.phase == "after_state"
                    for position, item in valid_history.items()
                )
                if has_before and not has_after:
                    lower_position = max(lower_position, center_position)
                elif has_after and not has_before:
                    upper_position = min(upper_position, center_position)
                elif not has_before and not has_after:
                    if candidate.kind == "start":
                        upper_position = min(upper_position, center_position)
                    elif candidate.kind == "end":
                        lower_position = max(lower_position, center_position)
                    else:
                        left = center_position - lower_position
                        right = upper_position - center_position
                        if right > left:
                            lower_position = max(lower_position, center_position)
                        else:
                            upper_position = min(upper_position, center_position)

            if lower_position >= upper_position:
                _append_revision(
                    revisions, candidate=candidate, target_t_s=target_t_s,
                    triple=actual_triple, uncertainty=previous_uncertainty,
                )
                return _finish(
                    review_id=review_id,
                    candidate=candidate,
                    execution_status="performed",
                    decision="undeterminable",
                    revisions=revisions,
                    uncertainty=previous_uncertainty,
                    code="conflicting_visible_evidence",
                )

            last_good_uncertainty = _measured_uncertainty(
                frames[lower_position], frames[upper_position],
                review_id=review_id, code="sampling_gap",
            ) or previous_uncertainty
            _append_revision(
                revisions, candidate=candidate, target_t_s=target_t_s,
                triple=actual_triple, uncertainty=last_good_uncertainty,
            )
            lower_t = frames[lower_position].normalized_t_s
            upper_t = frames[upper_position].normalized_t_s
            if lower_t is None or upper_t is None:
                return _finish(
                    review_id=review_id,
                    candidate=candidate,
                    execution_status="failed",
                    decision="undeterminable",
                    revisions=revisions,
                    uncertainty=previous_uncertainty,
                    code="unverified_timing",
                )
            target_t_s = (lower_t + upper_t) / 2

        return _finish(
            review_id=review_id,
            candidate=candidate,
            execution_status="performed",
            decision="undeterminable",
            revisions=revisions,
            uncertainty=last_good_uncertainty,
            code="sampling_gap",
        )


def refine_boundary(
    *,
    review_id: str,
    candidate: CandidateBoundary,
    manifest: SourceFrameLocatorManifest,
    reviews: Iterable[BoundaryObservation],
    max_iterations: int = 8,
) -> BoundaryRefinement:
    """Pure convenience API; all inputs remain immutable from the caller's perspective."""
    return BoundaryRefinementPolicy(max_iterations=max_iterations).refine(
        review_id=review_id,
        candidate=candidate,
        manifest=manifest,
        reviews=reviews,
    )


__all__ = [
    "BoundaryObservation",
    "BoundaryRefinement",
    "BoundaryRefinementPolicy",
    "BoundaryReview",
    "BoundaryRevision",
    "BoundaryUncertainty",
    "CandidateBoundary",
    "Decision",
    "ExecutionStatus",
    "Phase",
    "Visibility",
    "refine_boundary",
]
