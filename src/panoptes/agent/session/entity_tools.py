"""Fail-closed anonymous-entity and holding/handover tools for 043.

These are deterministic, in-memory projections over typed evidence references;
they are not a detector, tracker, ReID provider, or a second persistence store.
Detection count, tracklet count, candidate entities and unique entities remain
separate.  Appearance/ReID output may propose continuity but never proves it.

Holding records bind an explicit object/holder pair.  A confirmed handover must
additionally bind the current from/to holdings at one visible transfer boundary.
Withdrawal creates revisions and propagates to dependent handovers; missing or
withdrawn holder information is unknown, never evidence of no holder.
"""
from __future__ import annotations

import math
from typing import Literal

from pydantic import Field, model_validator

from .contracts import LocalizedText, NonEmptyStr, SessionContractModel


class EntityToolError(ValueError):
    """Base class for fail-closed entity/relation operations."""


class IdSwitchMergeError(EntityToolError):
    """An ID switch was presented as mergeable continuity."""


class CrossTrackMergeError(EntityToolError):
    """Independent tracklets were presented as one continuous track."""


class InvalidHoldingBinding(EntityToolError):
    """A holding interval conflicts with or lacks its explicit binding."""


class InvalidHandoverBinding(EntityToolError):
    """A handover lacks current-holder or visible-boundary bindings."""


def _ids(values: tuple[str, ...], label: str) -> tuple[str, ...]:
    result = tuple(str(item).strip() for item in values)
    if not result or any(not item for item in result):
        raise ValueError(f"{label} requires at least one non-empty evidence id")
    if len(set(result)) != len(result):
        raise ValueError(f"{label} must not contain duplicates")
    return result


class DetectionRecord(SessionContractModel):
    detection_id: NonEmptyStr
    tracklet_id: NonEmptyStr
    evidence_id: NonEmptyStr
    t: float = Field(ge=0)


class TrackletRecord(SessionContractModel):
    tracklet_id: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)
    status: Literal["candidate", "active", "fragmented", "broken", "id_switch", "withdrawn"] = "candidate"

    @model_validator(mode="after")
    def _unique_evidence(self) -> TrackletRecord:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("tracklet evidence_ids must be unique")
        return self


class ContinuityCandidate(SessionContractModel):
    """An unresolved cross-track hypothesis; never a unique-entity assertion."""

    candidate_id: NonEmptyStr
    left_tracklet_id: NonEmptyStr
    right_tracklet_id: NonEmptyStr
    method: Literal["appearance", "reid", "tracking", "human_review", "other"]
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)
    score: float | None = Field(default=None, ge=0, le=1)
    status: Literal["candidate"] = "candidate"
    id_switch: bool = False

    @model_validator(mode="after")
    def _ordered_distinct_tracks(self) -> ContinuityCandidate:
        if self.left_tracklet_id == self.right_tracklet_id:
            raise ValueError("continuity candidates require two distinct tracklets")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("continuity evidence_ids must be unique")
        return self


class UniqueEntityRecord(SessionContractModel):
    """A unique anonymous entity only after explicit single-track dedupe review."""

    entity_id: NonEmptyStr
    tracklet_ids: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=1)
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)
    dedupe_policy: NonEmptyStr
    identity_claim_prohibited: Literal[True] = True

    @model_validator(mode="after")
    def _unique_evidence(self) -> UniqueEntityRecord:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("unique entity evidence_ids must be unique")
        return self


class EntityCounts(SessionContractModel):
    detection_count: int = Field(ge=0)
    unique_tracklet_count: int = Field(ge=0)
    candidate_entity_count: int = Field(ge=0)
    unique_entity_count: int | None = Field(default=None, ge=0)
    dedupe_policy: NonEmptyStr = "explicit_single_track_dedupe.v1"
    fragmentation_policy: NonEmptyStr = "cross_track_candidates_do_not_merge.v1"


class EntityRegistry:
    """Mutable registry with immutable values and deterministic count semantics."""

    def __init__(self) -> None:
        self._detections: dict[str, DetectionRecord] = {}
        self._tracklets: dict[str, TrackletRecord] = {}
        self._continuity: dict[str, ContinuityCandidate] = {}
        self._entities_by_track: dict[str, UniqueEntityRecord] = {}
        self._revision = 0
        self._candidate_seq = 0

    @property
    def revision(self) -> int:
        return self._revision

    def register_tracklet(
        self,
        tracklet_id: str,
        *,
        evidence_ids: tuple[str, ...],
        status: str = "candidate",
    ) -> TrackletRecord:
        record = TrackletRecord(
            tracklet_id=tracklet_id,
            evidence_ids=_ids(evidence_ids, "tracklet evidence_ids"),
            status=status,
        )
        previous = self._tracklets.get(record.tracklet_id)
        if previous is not None:
            if previous != record:
                raise EntityToolError("conflicting duplicate tracklet")
            return previous
        self._tracklets[record.tracklet_id] = record
        self._revision += 1
        return record

    def register_detection(
        self,
        detection_id: str,
        *,
        tracklet_id: str,
        evidence_id: str,
        t: float,
    ) -> DetectionRecord:
        if tracklet_id not in self._tracklets:
            raise EntityToolError("detection tracklet must be registered first")
        record = DetectionRecord(
            detection_id=detection_id,
            tracklet_id=tracklet_id,
            evidence_id=evidence_id,
            t=t,
        )
        previous = self._detections.get(record.detection_id)
        if previous is not None:
            if previous != record:
                raise EntityToolError("conflicting duplicate detection")
            return previous
        self._detections[record.detection_id] = record
        self._revision += 1
        return record

    def _track(self, tracklet_id: str) -> TrackletRecord:
        try:
            return self._tracklets[tracklet_id]
        except KeyError as exc:
            raise EntityToolError(f"unknown tracklet: {tracklet_id}") from exc

    def propose_continuity(
        self,
        left_tracklet_id: str,
        right_tracklet_id: str,
        *,
        method: str,
        evidence_ids: tuple[str, ...],
        score: float | None = None,
        id_switch: bool = False,
    ) -> ContinuityCandidate:
        self._track(left_tracklet_id)
        self._track(right_tracklet_id)
        candidate = ContinuityCandidate(
            candidate_id=f"cnt_{self._candidate_seq + 1:06d}",
            left_tracklet_id=left_tracklet_id,
            right_tracklet_id=right_tracklet_id,
            method=method,
            evidence_ids=_ids(evidence_ids, "continuity evidence_ids"),
            score=score,
            id_switch=id_switch,
        )
        self._candidate_seq += 1
        self._continuity[candidate.candidate_id] = candidate
        self._revision += 1
        return candidate

    def merge_tracklets(
        self,
        left_tracklet_id: str,
        right_tracklet_id: str,
        *,
        evidence_ids: tuple[str, ...],
        id_switch: bool = False,
    ) -> TrackletRecord:
        """Reject cross-track/ID-switch merges; same-track replay is idempotent."""

        _ids(evidence_ids, "merge evidence_ids")
        left = self._track(left_tracklet_id)
        right = self._track(right_tracklet_id)
        if id_switch or left.status == "id_switch" or right.status == "id_switch":
            raise IdSwitchMergeError("ID switch cannot be merged into one entity or continuous track")
        if left_tracklet_id != right_tracklet_id:
            raise CrossTrackMergeError(
                "cross-track continuity must remain a candidate; use propose_continuity instead",
            )
        return left

    def confirm_unique(
        self,
        tracklet_id: str,
        *,
        entity_id: str,
        evidence_ids: tuple[str, ...],
        dedupe_policy: str = "explicit_single_track_dedupe.v1",
    ) -> UniqueEntityRecord:
        track = self._track(tracklet_id)
        if track.status == "id_switch":
            raise IdSwitchMergeError("ID switch track cannot become a unique entity")
        if track.status in {"broken", "withdrawn"}:
            raise EntityToolError(f"{track.status} track cannot become a unique entity")
        record = UniqueEntityRecord(
            entity_id=entity_id,
            tracklet_ids=(tracklet_id,),
            evidence_ids=_ids(evidence_ids, "unique entity evidence_ids"),
            dedupe_policy=dedupe_policy,
        )
        previous = self._entities_by_track.get(tracklet_id)
        if previous is not None:
            if previous != record:
                raise EntityToolError("one tracklet cannot confirm two different unique entities")
            return previous
        if any(item.entity_id == entity_id for item in self._entities_by_track.values()):
            raise EntityToolError("entity_id is already bound to another tracklet")
        self._entities_by_track[tracklet_id] = record
        self._revision += 1
        return record

    def counts(self) -> EntityCounts:
        active_tracks = [
            tracklet_id for tracklet_id, track in self._tracklets.items() if track.status != "withdrawn"
        ]
        unique_count: int | None = None
        if self._entities_by_track and all(
            tracklet_id in self._entities_by_track for tracklet_id in active_tracks
        ):
            unique_count = len({item.entity_id for item in self._entities_by_track.values()})
        return EntityCounts(
            detection_count=len(self._detections),
            unique_tracklet_count=len(active_tracks),
            candidate_entity_count=len(active_tracks),
            unique_entity_count=unique_count,
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "revision": self.revision,
            "counts": self.counts().model_dump(mode="json"),
            "detections": [item.model_dump(mode="json") for item in self._detections.values()],
            "tracklets": [item.model_dump(mode="json") for item in self._tracklets.values()],
            "continuity_candidates": [item.model_dump(mode="json") for item in self._continuity.values()],
            "unique_entities": [item.model_dump(mode="json") for item in self._entities_by_track.values()],
        }


class HoldingEvidence(SessionContractModel):
    evidence_id: NonEmptyStr
    object_entity_id: NonEmptyStr
    object_tracklet_id: NonEmptyStr
    holder_entity_id: NonEmptyStr
    holder_tracklet_id: NonEmptyStr
    t_start: float = Field(ge=0)
    t_end: float = Field(gt=0)
    visibility: Literal["visible", "inferred", "unknown"]

    @model_validator(mode="after")
    def _ordered(self) -> HoldingEvidence:
        if self.t_end <= self.t_start:
            raise ValueError("holding evidence requires t_start < t_end")
        return self


class Holding(SessionContractModel):
    holding_id: NonEmptyStr
    object_entity_id: NonEmptyStr
    object_tracklet_id: NonEmptyStr
    holder_entity_id: NonEmptyStr
    holder_tracklet_id: NonEmptyStr
    t_start: float = Field(ge=0)
    t_end: float = Field(gt=0)
    evidence: tuple[HoldingEvidence, ...] = Field(min_length=1)
    revision: int = Field(default=1, ge=1)
    status: Literal["active", "withdrawn"] = "active"
    supersedes: tuple[NonEmptyStr, ...] = ()
    withdrawal_reason: LocalizedText | None = None
    withdrawal_evidence_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _visible_exact_binding_and_revision(self) -> Holding:
        if self.t_end <= self.t_start:
            raise ValueError("holding requires t_start < t_end")
        for item in self.evidence:
            if item.visibility != "visible":
                raise ValueError("holding requires visible relation evidence")
            if (
                item.object_entity_id != self.object_entity_id
                or item.object_tracklet_id != self.object_tracklet_id
                or item.holder_entity_id != self.holder_entity_id
                or item.holder_tracklet_id != self.holder_tracklet_id
            ):
                raise ValueError("holding evidence does not match holding object/holder/track pair")
            if item.t_start > self.t_start or item.t_end < self.t_end:
                raise ValueError("visible holding evidence must cover the complete claimed interval")
        if self.revision == 1 and self.supersedes:
            raise ValueError("initial holding revision cannot supersede itself")
        if self.revision > 1 and not self.supersedes:
            raise ValueError("holding revision requires supersedes")
        if self.status == "withdrawn":
            if self.revision == 1 or self.withdrawal_reason is None or not self.withdrawal_evidence_ids:
                raise ValueError("withdrawn holding requires a new revision, reason and evidence")
        elif self.withdrawal_reason is not None or self.withdrawal_evidence_ids:
            raise ValueError("active holding cannot carry withdrawal metadata")
        return self


class HandoverEvidence(SessionContractModel):
    evidence_id: NonEmptyStr
    object_entity_id: NonEmptyStr
    object_tracklet_id: NonEmptyStr
    from_holder_id: NonEmptyStr
    from_tracklet_id: NonEmptyStr
    to_holder_id: NonEmptyStr
    to_tracklet_id: NonEmptyStr
    t_start: float = Field(ge=0)
    t_end: float = Field(gt=0)
    visibility: Literal["visible", "inferred", "unknown"]

    @model_validator(mode="after")
    def _ordered_and_distinct(self) -> HandoverEvidence:
        if self.t_end <= self.t_start:
            raise ValueError("handover evidence requires t_start < t_end")
        if self.from_holder_id == self.to_holder_id:
            raise ValueError("handover evidence requires distinct holders")
        return self


class Handover(SessionContractModel):
    handover_id: NonEmptyStr
    object_entity_id: NonEmptyStr
    object_tracklet_id: NonEmptyStr
    from_holding_id: NonEmptyStr
    to_holding_id: NonEmptyStr
    from_holder_id: NonEmptyStr
    to_holder_id: NonEmptyStr
    t: float = Field(ge=0)
    evidence: tuple[HandoverEvidence, ...] = Field(min_length=1)
    revision: int = Field(default=1, ge=1)
    status: Literal["active", "withdrawn"] = "active"
    supersedes: tuple[NonEmptyStr, ...] = ()
    withdrawal_reason: LocalizedText | None = None
    withdrawal_evidence_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _visible_exact_binding_and_revision(self) -> Handover:
        if self.from_holder_id == self.to_holder_id:
            raise ValueError("handover requires distinct current holders")
        for item in self.evidence:
            if item.visibility != "visible":
                raise ValueError("handover requires visible transfer evidence")
            if (
                item.object_entity_id != self.object_entity_id
                or item.object_tracklet_id != self.object_tracklet_id
                or item.from_holder_id != self.from_holder_id
                or item.to_holder_id != self.to_holder_id
            ):
                raise ValueError("handover evidence does not match handover endpoints")
            if item.t_start > self.t or item.t_end < self.t:
                raise ValueError("visible handover evidence must include the transfer boundary")
        if self.revision == 1 and self.supersedes:
            raise ValueError("initial handover revision cannot supersede itself")
        if self.revision > 1 and not self.supersedes:
            raise ValueError("handover revision requires supersedes")
        if self.status == "withdrawn":
            if self.revision == 1 or self.withdrawal_reason is None or not self.withdrawal_evidence_ids:
                raise ValueError("withdrawn handover requires a new revision, reason and evidence")
        elif self.withdrawal_reason is not None or self.withdrawal_evidence_ids:
            raise ValueError("active handover cannot carry withdrawal metadata")
        return self


class HolderLookup(SessionContractModel):
    status: Literal["held", "unknown"]
    holding: Holding | None = None
    reason: LocalizedText
    strong_negative: Literal[False] = False

    @model_validator(mode="after")
    def _status_matches_record(self) -> HolderLookup:
        if self.status == "held" and self.holding is None:
            raise ValueError("held lookup requires an active holding")
        if self.status == "unknown" and self.holding is not None:
            raise ValueError("unknown lookup cannot assert a holder")
        return self


def _unknown_holder_reason() -> LocalizedText:
    return LocalizedText(
        zh="当前没有有效的持有关系记录，持有情况未知",
        en="No active holding record is available; the holder is unknown",
    )


class HoldingHandoverLedger:
    """Revisioned holder projection with visible-handover and withdrawal gates."""

    def __init__(self) -> None:
        self._holding_history: dict[str, list[Holding]] = {}
        self._handover_history: dict[str, list[Handover]] = {}
        self._revision = 0

    @property
    def revision(self) -> int:
        return self._revision

    def _current_holding(self, holding_id: str) -> Holding | None:
        history = self._holding_history.get(holding_id)
        return history[-1] if history else None

    def add_holding(self, holding: Holding) -> Holding:
        if holding.revision != 1 or holding.status != "active":
            raise InvalidHoldingBinding("a new holding must be active revision 1")
        if holding.holding_id in self._holding_history:
            raise InvalidHoldingBinding("holding_id already exists")
        for history in self._holding_history.values():
            other = history[-1]
            if (
                other.status == "active"
                and other.object_entity_id == holding.object_entity_id
                and other.t_start < holding.t_end
                and holding.t_start < other.t_end
            ):
                raise InvalidHoldingBinding("overlapping current holders require review, not a new holding")
        self._holding_history[holding.holding_id] = [holding]
        self._revision += 1
        return holding

    def add_handover(self, handover: Handover) -> Handover:
        if handover.revision != 1 or handover.status != "active":
            raise InvalidHandoverBinding("a new handover must be active revision 1")
        if handover.handover_id in self._handover_history:
            raise InvalidHandoverBinding("handover_id already exists")
        before = self._current_holding(handover.from_holding_id)
        after = self._current_holding(handover.to_holding_id)
        if before is None or after is None or before.status != "active" or after.status != "active":
            raise InvalidHandoverBinding("handover requires active current from/to holdings")
        if before.t_end != handover.t or after.t_start != handover.t:
            raise InvalidHandoverBinding("handover must bind the exact visible handover boundary")
        if (
            before.object_entity_id != handover.object_entity_id
            or after.object_entity_id != handover.object_entity_id
            or before.object_tracklet_id != handover.object_tracklet_id
            or after.object_tracklet_id != handover.object_tracklet_id
            or before.holder_entity_id != handover.from_holder_id
            or after.holder_entity_id != handover.to_holder_id
        ):
            raise InvalidHandoverBinding("handover does not match the current from-holder and to-holder")
        for item in handover.evidence:
            if (
                item.from_tracklet_id != before.holder_tracklet_id
                or item.to_tracklet_id != after.holder_tracklet_id
            ):
                raise InvalidHandoverBinding("handover evidence must bind the current holder tracklets")
        self._handover_history[handover.handover_id] = [handover]
        self._revision += 1
        return handover

    def holder_at(self, object_entity_id: str, t: float) -> HolderLookup:
        if isinstance(t, bool):
            raise InvalidHoldingBinding("holder lookup time must be a finite non-negative number")
        try:
            moment = float(t)
        except (TypeError, ValueError) as exc:
            raise InvalidHoldingBinding("holder lookup time must be a finite non-negative number") from exc
        if not math.isfinite(moment) or moment < 0:
            raise InvalidHoldingBinding("holder lookup time must be a finite non-negative number")
        matches = [
            history[-1]
            for history in self._holding_history.values()
            if history[-1].status == "active"
            and history[-1].object_entity_id == object_entity_id
            and history[-1].t_start <= moment < history[-1].t_end
        ]
        if len(matches) > 1:
            raise InvalidHoldingBinding("multiple current holders violate the single-holder invariant")
        if not matches:
            return HolderLookup(status="unknown", reason=_unknown_holder_reason())
        return HolderLookup(
            status="held",
            holding=matches[0],
            reason=LocalizedText(
                zh="该时刻有一条有效且可见证据绑定的持有关系",
                en="An active holding relation backed by visible evidence covers this instant",
            ),
        )

    def handovers(self) -> tuple[Handover, ...]:
        return tuple(
            history[-1]
            for history in self._handover_history.values()
            if history[-1].status == "active"
        )

    def holding_history(self, holding_id: str) -> tuple[Holding, ...]:
        return tuple(self._holding_history.get(holding_id, ()))

    def handover_history(self, handover_id: str) -> tuple[Handover, ...]:
        return tuple(self._handover_history.get(handover_id, ()))

    def withdraw_holding(
        self,
        holding_id: str,
        *,
        reason: LocalizedText,
        evidence_ids: tuple[str, ...],
    ) -> Holding:
        current = self._current_holding(holding_id)
        if current is None or current.status != "active":
            raise InvalidHoldingBinding("only an active current holding can be withdrawn")
        withdrawal_ids = _ids(evidence_ids, "withdrawal evidence_ids")
        withdrawn = current.model_copy(update={
            "revision": current.revision + 1,
            "status": "withdrawn",
            "supersedes": (current.holding_id,),
            "withdrawal_reason": reason,
            "withdrawal_evidence_ids": withdrawal_ids,
        })
        # Validate before mutating any history; model_copy(update=...) itself does not validate.
        withdrawn = Holding.model_validate(withdrawn.model_dump(mode="python"))
        dependent: list[Handover] = []
        for history in self._handover_history.values():
            handover = history[-1]
            if handover.status != "active" or holding_id not in {
                handover.from_holding_id, handover.to_holding_id,
            }:
                continue
            changed = Handover.model_validate({
                **handover.model_dump(mode="python"),
                "revision": handover.revision + 1,
                "status": "withdrawn",
                "supersedes": (handover.handover_id,),
                "withdrawal_reason": reason,
                "withdrawal_evidence_ids": withdrawal_ids,
            })
            dependent.append(changed)
        self._holding_history[holding_id].append(withdrawn)
        for changed in dependent:
            self._handover_history[changed.handover_id].append(changed)
        self._revision += 1
        return withdrawn

    def to_dict(self) -> dict[str, object]:
        return {
            "revision": self.revision,
            "holding_history": {
                key: [item.model_dump(mode="json") for item in history]
                for key, history in self._holding_history.items()
            },
            "handover_history": {
                key: [item.model_dump(mode="json") for item in history]
                for key, history in self._handover_history.items()
            },
        }


__all__ = [
    "ContinuityCandidate",
    "CrossTrackMergeError",
    "DetectionRecord",
    "EntityCounts",
    "EntityRegistry",
    "EntityToolError",
    "Handover",
    "HandoverEvidence",
    "HolderLookup",
    "Holding",
    "HoldingEvidence",
    "HoldingHandoverLedger",
    "IdSwitchMergeError",
    "InvalidHandoverBinding",
    "InvalidHoldingBinding",
    "TrackletRecord",
    "UniqueEntityRecord",
]
