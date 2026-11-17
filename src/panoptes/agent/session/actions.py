"""043 T168 action/evidence primitives shared by segmentation and T077.

The models here are immutable typed values, not a persistence or execution path.
In particular, activity lifecycle, outcome observation/achievement and end
visibility are orthogonal: none is inferred from another or from a producer's
self-reported confidence.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import Field, StrictBool, model_validator

from panoptes.evidence.graph import Measurement, Relation
from panoptes.media.source_frames import SourceFrameLocator

from .contracts import LocalizedText, NonEmptyStr, SessionContractModel

ActivityStatus = Literal["candidate", "ongoing", "completed", "interrupted", "undeterminable"]
OutcomeStatus = Literal["not_assessed", "succeeded", "failed", "undeterminable"]
EndVisibility = Literal["visible", "occluded", "outside_clip", "cut", "unknown"]
EvidenceMode = Literal["before_state", "process", "after_state", "counter_evidence", "context"]
ContentVerificationStatus = Literal["supported", "unsupported", "undecidable", "not_performed"]
ConfidenceLevel = Literal["high", "medium", "low", "not_applicable"]
LimitingFactor = Literal[
    "boundary_uncertain",
    "partial_occlusion",
    "attribution_uncertain",
    "sparse_evidence",
    "indirect_evidence",
    "conflicting_evidence",
    "content_not_reviewed",
]
ReasonCode = Literal[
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
]


class Reason(SessionContractModel):
    """Closed, bilingual temporal-segmentation reason with typed evidence ids."""

    code: ReasonCode
    text: LocalizedText
    evidence_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _unique_evidence(self) -> Reason:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("reason evidence_ids must be unique")
        return self


class PhaseEvidence(SessionContractModel):
    """Direct evidence in one semantic phase, anchored to actual source frames."""

    evidence_id: NonEmptyStr
    evidence_mode: EvidenceMode
    source_frames: tuple[SourceFrameLocator, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _readable_frames_on_one_clock(self) -> PhaseEvidence:
        identities = {
            (frame.source_id, frame.timebase_id, frame.timebase_version)
            for frame in self.source_frames
        }
        if len(identities) != 1:
            raise ValueError("phase evidence frames must share source and timebase")
        presentation = [frame.presentation_index for frame in self.source_frames]
        if presentation != sorted(presentation) or len(set(presentation)) != len(presentation):
            raise ValueError("phase evidence frames must be unique and presentation ordered")
        for frame in self.source_frames:
            if frame.decode_status != "decoded" or frame.frame_artifact_ref is None:
                raise ValueError("direct evidence requires readable decoded source frames")
            if frame.normalized_t_s is None:
                raise ValueError("direct evidence requires normalized source-frame time")
        return self


def _modes(evidence: tuple[PhaseEvidence, ...]) -> set[str]:
    return {item.evidence_mode for item in evidence}


class ActionState(SessionContractModel):
    """The five orthogonal action/result fields plus their direct evidence matrix."""

    activity_status: ActivityStatus
    activity_observed: StrictBool | None
    outcome_observed: StrictBool | None
    outcome_status: OutcomeStatus
    end_visibility: EndVisibility
    direct_evidence: tuple[PhaseEvidence, ...] = ()

    @model_validator(mode="after")
    def _evidence_supports_each_independent_facet(self) -> ActionState:
        pairs = [(item.evidence_id, item.evidence_mode) for item in self.direct_evidence]
        if len(set(pairs)) != len(pairs):
            raise ValueError("duplicate evidence_id/evidence_mode phase entries are not allowed")
        modes = _modes(self.direct_evidence)
        status = self.activity_status

        if status == "candidate" and not self.direct_evidence:
            raise ValueError("candidate requires candidate evidence")
        if status == "ongoing":
            if self.activity_observed is not True or "process" not in modes:
                raise ValueError("ongoing requires process evidence and activity_observed=true")
            if self.end_visibility == "visible":
                raise ValueError("ongoing cannot claim a directly visible end")
            if "after_state" in modes:
                raise ValueError("ongoing cannot be inferred from an after_state")
        if status == "completed":
            required = {"before_state", "process", "after_state"}
            if self.activity_observed is not True or not required.issubset(modes):
                raise ValueError("completed requires before_state, process and after_state evidence")
            if self.end_visibility != "visible":
                raise ValueError("completed requires end_visibility=visible")
        if status == "interrupted":
            if self.activity_observed is not True or "process" not in modes:
                raise ValueError("interrupted requires process evidence and activity_observed=true")
            if not modes.intersection({"after_state", "counter_evidence"}):
                raise ValueError("interrupted requires direct interruption or after/counter evidence")
            if self.end_visibility != "visible":
                raise ValueError("interrupted requires end_visibility=visible; occlusion alone is not interruption")

        if self.activity_observed is True and "process" not in modes:
            raise ValueError("activity_observed=true requires direct process evidence")
        if self.activity_observed is False:
            if "counter_evidence" not in modes:
                raise ValueError("activity_observed=false requires counter_evidence")
            if status in {"ongoing", "completed", "interrupted"}:
                raise ValueError("an unobserved activity cannot have a positive lifecycle")

        if self.outcome_observed is True:
            if not modes.intersection({"after_state", "counter_evidence"}):
                raise ValueError("outcome_observed=true requires after_state or counter_evidence")
            if self.outcome_status == "not_assessed":
                raise ValueError("outcome_observed=true cannot be paired with not_assessed")
        if self.outcome_observed is False:
            if "counter_evidence" not in modes:
                raise ValueError("outcome_observed=false requires counter_evidence")
            if self.outcome_status not in {"not_assessed", "undeterminable"}:
                raise ValueError("a negative outcome observation is not outcome achievement/failure")
        if self.outcome_observed is None and self.outcome_status not in {"not_assessed", "undeterminable"}:
            raise ValueError("outcome_status=succeeded/failed requires outcome_observed=true")
        if self.outcome_status in {"succeeded", "failed"} and self.outcome_observed is not True:
            raise ValueError("outcome_status=succeeded/failed requires outcome_observed=true")
        return self


class EvidenceConfidence(SessionContractModel):
    """Policy output; producer_score is metadata and never selects ``level``."""

    level: ConfidenceLevel
    policy_ref: NonEmptyStr
    basis: tuple[LocalizedText, ...] = Field(min_length=1)
    direct_continuous_evidence: StrictBool
    content_verification_status: ContentVerificationStatus
    limiting_factors: tuple[LimitingFactor, ...] = ()
    calibration_ref: NonEmptyStr | None = None
    producer_score: float | None = Field(default=None, ge=0, le=1)
    producer_score_semantics: Literal["uncalibrated", "calibrated", "not_provided"]

    @model_validator(mode="after")
    def _high_and_producer_metadata_are_honest(self) -> EvidenceConfidence:
        if len(set(self.limiting_factors)) != len(self.limiting_factors):
            raise ValueError("confidence limiting_factors must be unique")
        if self.level == "high" and (
            not self.direct_continuous_evidence
            or self.content_verification_status != "supported"
            or self.limiting_factors
        ):
            raise ValueError("high confidence requires continuous direct supported evidence without limits")
        if self.producer_score_semantics == "not_provided":
            if self.producer_score is not None or self.calibration_ref is not None:
                raise ValueError("not_provided producer score and calibration must be null")
        elif self.producer_score is None:
            raise ValueError("uncalibrated/calibrated producer semantics require a numeric score")
        if self.producer_score_semantics == "calibrated" and not self.calibration_ref:
            raise ValueError("calibrated producer score requires calibration_ref")
        if self.producer_score_semantics == "uncalibrated" and self.calibration_ref is not None:
            raise ValueError("uncalibrated producer score cannot claim calibration_ref")
        return self


class BoundaryUncertainty(SessionContractModel):
    """Inclusive possible boundary interval; null review means explicitly unknown."""

    lower_s: float | None = Field(default=None, ge=0)
    upper_s: float | None = Field(default=None, ge=0)
    lower_frame: SourceFrameLocator | None = None
    upper_frame: SourceFrameLocator | None = None
    review_id: str | None = Field(default=None, pattern=r"^brev_[A-Za-z0-9_-]+$")
    unknown_reason: Reason | None = None

    @model_validator(mode="after")
    def _reviewed_interval_is_real(self) -> BoundaryUncertainty:
        if self.review_id is None:
            if self.unknown_reason is None:
                raise ValueError("unreviewed boundary uncertainty requires unknown_reason")
            if (self.lower_s is None) != (self.upper_s is None):
                raise ValueError("uncertainty lower/upper seconds must both be known or both be null")
            if self.lower_s is not None and self.upper_s is not None and self.lower_s > self.upper_s:
                raise ValueError("boundary uncertainty lower_s must not exceed upper_s")
            return self
        if (
            self.lower_s is None
            or self.upper_s is None
            or self.lower_frame is None
            or self.upper_frame is None
        ):
            raise ValueError("reviewed boundary uncertainty requires seconds and lower/upper frames")
        if self.lower_s > self.upper_s:
            raise ValueError("boundary uncertainty lower_s must not exceed upper_s")
        left, right = self.lower_frame, self.upper_frame
        if left.presentation_index >= right.presentation_index:
            raise ValueError("boundary uncertainty frames must be presentation ordered")
        if not left.boundary_eligible or not right.boundary_eligible:
            raise ValueError("reviewed boundary uncertainty requires boundary-eligible frames")
        if (left.source_id, left.timebase_id, left.timebase_version) != (
            right.source_id, right.timebase_id, right.timebase_version,
        ):
            raise ValueError("boundary uncertainty frames must share source and timebase")
        if left.normalized_t_s is None or right.normalized_t_s is None:
            raise ValueError("reviewed boundary frames require measured normalized time")
        tolerance = 1e-6
        if abs(left.normalized_t_s - self.lower_s) > tolerance or abs(
            right.normalized_t_s - self.upper_s
        ) > tolerance:
            raise ValueError("boundary uncertainty seconds must match source-frame time")
        return self


class LedgerPhase(SessionContractModel):
    """InstanceLedger projection of one phase; no independent evidence store."""

    evidence_ids: tuple[NonEmptyStr, ...] = ()
    source_frames: tuple[SourceFrameLocator, ...] = ()
    observation_status: Literal["observed", "unknown", "unavailable"]
    unknown_reason: Reason | None = None

    @model_validator(mode="after")
    def _status_matches_references(self) -> LedgerPhase:
        if self.observation_status == "observed" and not (self.evidence_ids and self.source_frames):
            raise ValueError("observed ledger phase requires evidence and source frames")
        return self


class LedgerPhaseEvidence(SessionContractModel):
    before_state: LedgerPhase
    process: LedgerPhase
    after_state: LedgerPhase
    counter_evidence: LedgerPhase


class InstanceBoundary(SessionContractModel):
    start: BoundaryUncertainty | None = None
    end: BoundaryUncertainty | None = None


class InstanceLedgerEntry(ActionState):
    """T168's typed InstanceLedger value consumed and attributed further by T077.

    Actor attribution is deliberately optional and separate from action evidence.
    ``merged_from``/``ordinal_map`` are projection metadata, not another ledger.
    """

    instance_id: NonEmptyStr
    kind: NonEmptyStr
    t_start: float = Field(ge=0)
    t_end: float = Field(gt=0)
    actor_entity_id: NonEmptyStr | None = None
    actor_candidate_ids: tuple[NonEmptyStr, ...] = ()
    action_criteria_ref: NonEmptyStr
    measurement_id: str | None = Field(default=None, pattern=r"^mea_[A-Za-z0-9_-]+$")
    evidence_ids: tuple[NonEmptyStr, ...] = ()
    alternative_hypothesis_ids: tuple[str, ...] = ()
    merged_from: tuple[NonEmptyStr, ...] = ()
    split_reason: NonEmptyStr | None = None
    boundary: InstanceBoundary
    ordinal_map: dict[str, Any] = Field(default_factory=dict)
    phase_evidence: LedgerPhaseEvidence
    state_confidence: EvidenceConfidence
    boundary_refinement_ids: tuple[str, ...] = ()
    unknowns: tuple[Reason, ...] = ()

    @model_validator(mode="after")
    def _ordered_unique_and_unknown_aware(self) -> InstanceLedgerEntry:
        if self.t_end <= self.t_start:
            raise ValueError("instance t_end must be greater than t_start")
        for values, label in (
            (self.actor_candidate_ids, "actor_candidate_ids"),
            (self.evidence_ids, "evidence_ids"),
            (self.alternative_hypothesis_ids, "alternative_hypothesis_ids"),
            (self.merged_from, "merged_from"),
            (self.boundary_refinement_ids, "boundary_refinement_ids"),
        ):
            if len(set(values)) != len(values):
                raise ValueError(f"{label} must be unique")
        if self.activity_status == "undeterminable" and not self.unknowns:
            raise ValueError("undeterminable InstanceLedgerEntry requires unknowns")
        if self.outcome_status == "undeterminable" and not self.unknowns:
            raise ValueError("undeterminable outcome requires unknowns")
        if self.actor_entity_id is not None and self.actor_candidate_ids:
            raise ValueError("actor_entity_id and unresolved actor_candidate_ids are mutually exclusive")
        for hypothesis_id in self.alternative_hypothesis_ids:
            if not hypothesis_id.startswith("hyp_"):
                raise ValueError("alternative_hypothesis_ids must use hyp_ prefix")
        for review_id in self.boundary_refinement_ids:
            if not review_id.startswith("brev_"):
                raise ValueError("boundary_refinement_ids must use brev_ prefix")
        for mode in ("before_state", "process", "after_state", "counter_evidence"):
            items = tuple(item for item in self.direct_evidence if item.evidence_mode == mode)
            group = getattr(self.phase_evidence, mode)
            if group.evidence_ids != tuple(item.evidence_id for item in items):
                raise ValueError(f"phase_evidence.{mode} must project direct_evidence without drift")
            if group.source_frames != tuple(frame for item in items for frame in item.source_frames):
                raise ValueError(f"phase_evidence.{mode} source frames must project direct_evidence")
            if items and group.observation_status != "observed":
                raise ValueError(f"phase_evidence.{mode} with direct evidence must be observed")
            if not items and group.observation_status == "observed":
                raise ValueError(f"phase_evidence.{mode} cannot invent observed evidence")
        return self


AttributionStatus = Literal["attributed", "candidates", "unknown"]


class ActorCandidate(SessionContractModel):
    """One evidence-backed anonymous actor candidate, never an identification."""

    entity_id: NonEmptyStr
    tracklet_id: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_evidence(self) -> ActorCandidate:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("actor candidate evidence_ids must be unique")
        return self


def _default_unknown_actor_reason() -> Reason:
    return Reason(
        code="ambiguous_visible_evidence",
        text=LocalizedText(
            zh="没有可把动作归因到具体匿名行为者的直接证据",
            en="No direct evidence attributes this action to a specific anonymous actor",
        ),
        evidence_ids=(),
    )


class ActorAttribution(SessionContractModel):
    """Actor attribution is independent from whether the action itself is observed.

    An attributed actor needs direct evidence on the process track.  Candidates
    retain their own evidence and leave ``actor_entity_id`` null.  With neither,
    the status is explicitly unknown; visual salience is not an attribution input.
    """

    actor_entity_id: NonEmptyStr | None = None
    actor_tracklet_id: NonEmptyStr | None = None
    evidence_ids: tuple[NonEmptyStr, ...] = ()
    candidates: tuple[ActorCandidate, ...] = ()
    unknown_reason: Reason | None = None

    @model_validator(mode="after")
    def _evidence_backed_exclusive_projection(self) -> ActorAttribution:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("actor attribution evidence_ids must be unique")
        candidate_ids = tuple(item.entity_id for item in self.candidates)
        if len(set(candidate_ids)) != len(candidate_ids):
            raise ValueError("actor candidate entity_ids must be unique")
        if self.actor_entity_id is not None:
            if self.actor_tracklet_id is None or not self.evidence_ids:
                raise ValueError("attributed actor requires a tracklet and direct evidence")
            if self.candidates or self.unknown_reason is not None:
                raise ValueError("attributed actor cannot also carry unresolved candidates/unknown")
        else:
            if self.actor_tracklet_id is not None or self.evidence_ids:
                raise ValueError("unattributed actor cannot invent an actor track or attribution evidence")
            if self.candidates:
                if self.unknown_reason is None:
                    raise ValueError("actor candidates require an unresolved-attribution reason")
            elif self.unknown_reason is None:
                raise ValueError("unknown actor attribution requires a bilingual unknown_reason")
        return self

    @classmethod
    def identified(
        cls,
        entity_id: str,
        tracklet_id: str,
        evidence_ids: tuple[str, ...],
    ) -> ActorAttribution:
        return cls(
            actor_entity_id=entity_id,
            actor_tracklet_id=tracklet_id,
            evidence_ids=evidence_ids,
        )

    @classmethod
    def from_candidates(
        cls,
        candidates: tuple[ActorCandidate, ...],
        *,
        unknown_reason: Reason,
    ) -> ActorAttribution:
        return cls(candidates=candidates, unknown_reason=unknown_reason)

    @classmethod
    def unknown(cls, reason: Reason | None = None) -> ActorAttribution:
        return cls(unknown_reason=reason or _default_unknown_actor_reason())

    @property
    def status(self) -> AttributionStatus:
        if self.actor_entity_id is not None:
            return "attributed"
        if self.candidates:
            return "candidates"
        return "unknown"

    @property
    def actor_candidate_ids(self) -> tuple[str, ...]:
        return tuple(item.entity_id for item in self.candidates)

    @property
    def all_evidence_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((
            *self.evidence_ids,
            *(evidence_id for item in self.candidates for evidence_id in item.evidence_ids),
        )))


class ProcessEvidenceTrack(SessionContractModel):
    """The single-track provenance of one direct process-evidence item."""

    evidence_id: NonEmptyStr
    tracklet_id: NonEmptyStr


def validate_action_measurement(
    measurement: Measurement,
    *,
    measurement_id: str | None,
    process_tracklet_id: str,
    actor_entity_id: str | None,
    actor_candidate_ids: tuple[str, ...],
    t_start: float,
    t_end: float,
    action_evidence_ids: tuple[str, ...],
) -> None:
    """Require a validly typed, explicitly bound measurement for this action.

    Invalid/unknown measurements may remain attached to a candidate, but the loop
    ledger will not count them.  A measurement on another entity/track pair is
    rejected even when its numeric value looks plausible.
    """

    if not isinstance(measurement, Measurement):
        raise TypeError("action measurement must be the existing typed EvidenceGraph Measurement")
    if measurement.measurement_id != measurement_id:
        raise ValueError("action measurement_id does not match the attached measurement")
    subjects = [item for item in measurement.targets if item.role == "subject"]
    if len(subjects) != 1 or subjects[0].tracklet_id != process_tracklet_id:
        raise ValueError("measurement target must bind the action process track as subject")
    if actor_entity_id is not None and subjects[0].entity_id != actor_entity_id:
        raise ValueError("measurement target entity does not match the attributed actor")
    if actor_candidate_ids and subjects[0].entity_id not in actor_candidate_ids:
        raise ValueError("measurement target entity is not one of the unresolved actor candidates")
    if (
        measurement.window.t_start < t_start - 1e-6
        or measurement.window.t_end > t_end + 1e-6
    ):
        raise ValueError("measurement window must be inside the action instance boundaries")
    if not set(measurement.evidence_ids).intersection(action_evidence_ids):
        raise ValueError("measurement must cite direct evidence for the same action")


class ActionInstance(SessionContractModel):
    """T077 action plus lineage metadata consumed by the existing loop ledger.

    ``revision/supersedes`` live outside ``InstanceLedgerEntry`` so the T168
    entry projection remains unchanged.  Rejection therefore needs no sixth
    ``ActivityStatus`` value.
    """

    entry: InstanceLedgerEntry
    process_tracklet_id: NonEmptyStr
    process_evidence_tracks: tuple[ProcessEvidenceTrack, ...] = Field(min_length=1)
    actor_attribution: ActorAttribution
    measurement: Measurement | None = None
    revision: int = Field(default=1, ge=1)
    supersedes: tuple[NonEmptyStr, ...] = ()
    change_reason: Reason | None = None

    @model_validator(mode="after")
    def _single_track_attribution_measurement_and_lineage(self) -> ActionInstance:
        entry = self.entry
        if entry.activity_status == "undeterminable":
            raise ValueError("undeterminable content is not an action candidate")
        rejected_revision = entry.activity_observed is False
        if rejected_revision:
            if (
                entry.activity_status != "candidate"
                or self.revision == 1
                or not self.supersedes
                or not any(item.evidence_mode == "counter_evidence" for item in entry.direct_evidence)
            ):
                raise ValueError("only a superseding candidate revision may carry a negative observation")
        elif entry.activity_observed is not True:
            raise ValueError("action candidate requires positive activity/process evidence")

        process = tuple(item for item in entry.direct_evidence if item.evidence_mode == "process")
        if not process:
            raise ValueError("action candidate requires direct activity/process evidence")
        expected_ids = tuple(item.evidence_id for item in process)
        actual_ids = tuple(item.evidence_id for item in self.process_evidence_tracks)
        if len(set(actual_ids)) != len(actual_ids) or set(actual_ids) != set(expected_ids):
            raise ValueError("process evidence track references must exactly cover direct process evidence")
        if any(item.tracklet_id != self.process_tracklet_id for item in self.process_evidence_tracks):
            raise ValueError("cross-track or unresolved ID switch evidence cannot form one action")

        if (
            entry.actor_entity_id != self.actor_attribution.actor_entity_id
            or entry.actor_candidate_ids != self.actor_attribution.actor_candidate_ids
        ):
            raise ValueError("actor attribution and InstanceLedgerEntry projection differ")
        if (
            self.actor_attribution.actor_tracklet_id is not None
            and self.actor_attribution.actor_tracklet_id != self.process_tracklet_id
        ):
            raise ValueError("actor track must match the action process track")
        if any(
            item.tracklet_id != self.process_tracklet_id
            for item in self.actor_attribution.candidates
        ):
            raise ValueError("actor candidates across tracks/ID switches must remain unattributed")

        for item in entry.direct_evidence:
            for frame in item.source_frames:
                if frame.normalized_t_s is None or not entry.t_start <= frame.normalized_t_s < entry.t_end:
                    raise ValueError("direct action evidence must fall inside the instance window")

        if self.measurement is None:
            if entry.measurement_id is not None:
                raise ValueError("measurement_id cannot exist without its typed measurement")
        else:
            validate_action_measurement(
                self.measurement,
                measurement_id=entry.measurement_id,
                process_tracklet_id=self.process_tracklet_id,
                actor_entity_id=entry.actor_entity_id,
                actor_candidate_ids=entry.actor_candidate_ids,
                t_start=entry.t_start,
                t_end=entry.t_end,
                action_evidence_ids=entry.evidence_ids,
            )
        if len(set(self.supersedes)) != len(self.supersedes):
            raise ValueError("action supersedes must be unique")
        if self.revision > 1 and not self.supersedes:
            raise ValueError("action revision greater than one requires supersedes")
        if self.change_reason is not None and not self.supersedes:
            raise ValueError("a change reason requires a superseded action revision")
        return self

    @property
    def is_countable(self) -> bool:
        """Action/process evidence admits a candidate; only valid measurement counts it."""

        return (
            self.entry.activity_observed is not False
            and self.measurement is not None
            and self.measurement.validity == "valid"
        )


ActorCauseStatus = Literal["supported", "candidates", "unknown"]


def _validate_actor_mechanism(action: ActionInstance, mechanism: Relation) -> None:
    """Bind a mechanism to the one T077 actor/process track and action window."""

    attribution = action.actor_attribution
    if mechanism.relation_type != "mechanism" or mechanism.validity != "valid":
        raise ValueError("actor cause requires a valid mechanism relation")
    subject = mechanism.subject
    if subject is None:
        raise ValueError("mechanism subject is required")
    expected_entity = attribution.actor_entity_id
    if expected_entity is None:
        candidates = attribution.actor_candidate_ids
        if subject.entity_id not in candidates:
            raise ValueError("mechanism subject must be one of the T077 actor candidates")
    elif subject.entity_id != expected_entity:
        raise ValueError("mechanism subject entity must match the T077 attributed actor")
    if subject.tracklet_id != action.process_tracklet_id:
        raise ValueError("mechanism subject tracklet must match the T077 action process track")
    subject_window = mechanism.time_order.subject_window
    if subject_window is None or (
        abs(subject_window.t_start - action.entry.t_start) > 1e-6
        or abs(subject_window.t_end - action.entry.t_end) > 1e-6
    ):
        raise ValueError("mechanism subject window must match the action instance window")


class ActorCause(SessionContractModel):
    """Actor-cause projection with exactly one attribution source: T077.

    ``actor_attribution`` is a read-only property of ``action`` rather than a
    second stored attribution.  Candidate actors remain candidates even when a
    mechanism exists.  Only an attributed actor plus a bound mechanism Relation
    can produce ``status=supported``; appearance/ReID/temporal candidates cannot.
    """

    action: ActionInstance
    mechanism: Relation | None = None
    status: ActorCauseStatus
    reason: LocalizedText

    @model_validator(mode="after")
    def _status_actor_and_mechanism_agree(self) -> ActorCause:
        attribution = self.action.actor_attribution
        if self.status == "supported":
            if attribution.actor_entity_id is None or self.mechanism is None:
                raise ValueError("supported actor cause requires an attributed actor and mechanism")
            _validate_actor_mechanism(self.action, self.mechanism)
        elif self.status == "candidates":
            if attribution.status != "candidates":
                raise ValueError("candidate actor cause requires T077 actor candidates")
            if self.mechanism is not None:
                _validate_actor_mechanism(self.action, self.mechanism)
        else:
            if self.mechanism is not None:
                raise ValueError("unknown actor cause cannot expose a mechanism as causal evidence")
        return self

    @property
    def actor_attribution(self) -> ActorAttribution:
        return self.action.actor_attribution

    @property
    def actor_entity_id(self) -> str | None:
        return self.actor_attribution.actor_entity_id

    @property
    def actor_candidate_ids(self) -> tuple[str, ...]:
        return self.actor_attribution.actor_candidate_ids

    @property
    def is_causal(self) -> bool:
        return self.status == "supported"


def actor_cause(action: ActionInstance, mechanism: Relation | None = None) -> ActorCause:
    """Project T077 attribution and an optional Relation into an honest cause state.

    Invalid actor/track/window bindings fail loudly.  A non-mechanism Relation
    (including appearance/ReID and temporal candidates) is retained by the caller
    as a candidate relation but deliberately yields no causal mechanism here.
    """

    attribution = action.actor_attribution
    if attribution.status == "candidates":
        candidate_mechanism = mechanism
        if candidate_mechanism is not None and (
            candidate_mechanism.relation_type != "mechanism"
            or candidate_mechanism.validity != "valid"
        ):
            candidate_mechanism = None
        return ActorCause(
            action=action,
            mechanism=candidate_mechanism,
            status="candidates",
            reason=LocalizedText(
                zh="行为者仍是候选集合；机制存在也不能选定行为者或形成确定因果",
                en="The actor remains a candidate set; a mechanism cannot select an actor or confirm causation",
            ),
        )
    if attribution.status == "unknown":
        return ActorCause(
            action=action,
            mechanism=None,
            status="unknown",
            reason=LocalizedText(
                zh="T077 行为者归因未知；不得从机制主体反推一个行为者",
                en="T077 actor attribution is unknown; do not infer an actor from the mechanism subject",
            ),
        )
    if mechanism is None:
        return ActorCause(
            action=action,
            mechanism=None,
            status="unknown",
            reason=LocalizedText(
                zh="已有行为者归因，但缺少绑定该动作与结果的机制证据",
                en="An actor is attributed, but mechanism evidence bound to this action and outcome is missing",
            ),
        )
    if mechanism.relation_type != "mechanism" or mechanism.validity != "valid":
        return ActorCause(
            action=action,
            mechanism=None,
            status="unknown",
            reason=LocalizedText(
                zh="外观、ReID 或时间相邻只是候选关系，不是机制证据",
                en="Appearance, ReID, or temporal adjacency is a candidate relation, not mechanism evidence",
            ),
        )
    _validate_actor_mechanism(action, mechanism)
    return ActorCause(
        action=action,
        mechanism=mechanism,
        status="supported",
        reason=LocalizedText(
            zh="行为者来自 T077 直接归因，机制边绑定同一行为者、轨迹、动作窗口与结果",
            en="The actor comes from T077 direct attribution; the mechanism binds the same actor, track, action window and outcome",
        ),
    )


build_actor_cause = actor_cause


def build_action_instance(
    result: Any,
    segment: Any,
    *,
    process_tracklet_id: str,
    process_evidence_tracklets: Mapping[str, str],
    actor_attribution: ActorAttribution | None = None,
    measurement: Measurement | None = None,
    merged_from: tuple[str, ...] = (),
    split_reason: str | None = None,
    ordinal_map: dict[str, Any] | None = None,
) -> ActionInstance:
    """Project T168 evidence through ``segment_to_instance`` and bind T077 facts.

    The local import avoids a module cycle: T168 segmentation imports these typed
    action values, while this builder reuses its public projection implementation.
    """

    from .segmentation import segment_to_instance

    process = tuple(item for item in segment.direct_evidence if item.evidence_mode == "process")
    if segment.activity_status == "undeterminable" or segment.activity_observed is not True or not process:
        raise ValueError("action candidate requires positive activity/process evidence")
    attribution = actor_attribution or ActorAttribution.unknown()
    entry = segment_to_instance(
        result,
        segment,
        actor_entity_id=attribution.actor_entity_id,
        actor_candidate_ids=attribution.actor_candidate_ids,
        measurement_id=None if measurement is None else measurement.measurement_id,
        merged_from=merged_from,
        split_reason=split_reason,
        ordinal_map=ordinal_map,
    )
    supporting_ids = tuple(dict.fromkeys((
        *entry.evidence_ids,
        *attribution.all_evidence_ids,
        *(() if measurement is None else tuple(measurement.evidence_ids)),
    )))
    entry = entry.model_copy(update={"evidence_ids": supporting_ids})
    return ActionInstance(
        entry=entry,
        process_tracklet_id=process_tracklet_id,
        process_evidence_tracks=tuple(
            ProcessEvidenceTrack(evidence_id=evidence_id, tracklet_id=tracklet_id)
            for evidence_id, tracklet_id in process_evidence_tracklets.items()
        ),
        actor_attribution=attribution,
        measurement=measurement,
    )


__all__ = [
    "ActionState",
    "ActionInstance",
    "ActivityStatus",
    "ActorAttribution",
    "ActorCandidate",
    "ActorCause",
    "ActorCauseStatus",
    "AttributionStatus",
    "BoundaryUncertainty",
    "ConfidenceLevel",
    "ContentVerificationStatus",
    "EndVisibility",
    "EvidenceConfidence",
    "EvidenceMode",
    "InstanceBoundary",
    "InstanceLedgerEntry",
    "LedgerPhase",
    "LedgerPhaseEvidence",
    "LimitingFactor",
    "LocalizedText",
    "OutcomeStatus",
    "PhaseEvidence",
    "ProcessEvidenceTrack",
    "Reason",
    "ReasonCode",
    "actor_cause",
    "build_action_instance",
    "build_actor_cause",
    "validate_action_measurement",
]
