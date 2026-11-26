"""043 T077 action instances, attribution and loop-ledger compatibility.

Synthetic typed evidence verifies mechanisms only.  It does not establish action
recognition quality on real media.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import get_args

import pytest
from pydantic import ValidationError

from panoptes.agent.loop.ledger import InstanceLedger, InvalidInstance
from panoptes.agent.session.actions import (
    ActivityStatus,
    ActorAttribution,
    ActorCandidate,
    PhaseEvidence,
    Reason,
    build_action_instance,
)
from panoptes.agent.session.contracts import LocalizedText, Window
from panoptes.agent.session.segmentation import (
    AlternativeExplanation,
    MethodRef,
    SegmentCategory,
    SourceTimingRef,
    TemporalSegmentationResult,
    build_segment,
)
from panoptes.evidence.graph import (
    Measurement,
    MeasurementTarget,
    MeasurementValue,
    MethodRef as GraphMethodRef,
    Window as GraphWindow,
)
from panoptes.media.source_frames import ArtifactRef, CodecTimeBase, SourceFrameLocator

NOW = datetime(2026, 11, 16, 5, 0, tzinfo=UTC)
SHA = "03" * 32


def _text(zh: str = "证据", en: str = "Evidence") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "ambiguous_visible_evidence", *evidence_ids: str) -> Reason:
    return Reason(code=code, text=_text("证据仍不足以消歧", "Evidence remains ambiguous"), evidence_ids=evidence_ids)


def _frame(index: int, t: float | None = None) -> SourceFrameLocator:
    moment = float(index if t is None else t)
    ticks = 90_000 + round(moment * 90_000)
    base = CodecTimeBase(numerator=1, denominator=90_000)
    return SourceFrameLocator(
        source_id="video_action",
        stream_index=0,
        timebase_id="tb_action",
        timebase_version="pts-v1",
        presentation_index=index,
        decode_index=index,
        pts_ticks=ticks,
        codec_time_base=base,
        source_start_pts_ticks=90_000,
        pts_time_s=base.seconds(ticks),
        normalized_t_s=moment,
        frame_artifact_ref=ArtifactRef(artifact_id=f"frame_{index}", kind="source_frame", sha256=SHA),
        decode_status="decoded",
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    )


def _phase(evidence_id: str, mode: str, *moments: float) -> PhaseEvidence:
    return PhaseEvidence(
        evidence_id=evidence_id,
        evidence_mode=mode,
        source_frames=tuple(_frame(index, moment) for index, moment in enumerate(moments)),
    )


def _window(start: float = 0.0, end: float = 20.0) -> Window:
    return Window(t_start=start, t_end=end, timebase_id="tb_action", timebase_version="pts-v1")


def _segment(
    segment_id: str = "seg_action",
    start: float = 0.0,
    end: float = 4.0,
    evidence: tuple[PhaseEvidence, ...] | None = None,
    *,
    activity_status: str = "candidate",
    activity_observed: bool | None = True,
    outcome_observed: bool | None = None,
    outcome_status: str = "not_assessed",
    alternatives: tuple[AlternativeExplanation, ...] = (),
):
    if evidence is None:
        evidence = (_phase("obs_process", "process", start + 0.5, start + 1.0),)
    return build_segment(
        segment_id=segment_id,
        window=_window(start, end),
        category=SegmentCategory(id="generic_action", label=_text("通用动作", "Generic action")),
        activity_status=activity_status,
        activity_observed=activity_observed,
        outcome_observed=outcome_observed,
        outcome_status=outcome_status,
        end_visibility="visible" if activity_status in {"completed", "interrupted"} else "unknown",
        direct_evidence=evidence,
        coverage_refs=(),
        alternative_explanations=alternatives,
        resolution_status="resolved",
        reason=None,
        content_verification_status="supported",
        limiting_factors=(),
    )


def _result(segment) -> TemporalSegmentationResult:
    observation_ids = tuple(dict.fromkeys(
        item.evidence_id for item in segment.direct_evidence if item.evidence_id.startswith("obs_")
    ))
    return TemporalSegmentationResult(
        result_id="tsr_action",
        investigation_id="inv_action",
        tenant_id="tenant_action",
        user_id="user_action",
        source_timing=SourceTimingRef(
            timing_id="tim_action",
            source_id="video_action",
            timebase_id="tb_action",
            timebase_version="pts-v1",
            fps_mode="cfr",
            frame_manifest_ref=ArtifactRef(artifact_id="decode_action", kind="frame_manifest", sha256=SHA),
            validity="valid",
            origin="independent_decoder",
        ),
        scope=_window(),
        category_taxonomy_ref="generic-actions-v1",
        criteria_ref="generic-action-criteria-v1",
        review_policy_ref="boundary-review-v1",
        candidate_boundaries=(),
        boundary_reviews=(),
        segments=(segment,),
        observation_ids=observation_ids,
        coverage_observation_ids=(),
        uncovered_windows=(),
        unknowns=(),
        validity="valid",
        method=MethodRef(
            capability_id="video.temporal.segment",
            capability_version="1.0.0",
            provider_id="prv_action",
            provider_version="1.0.0",
            parameters_hash="action-fixture-v1",
        ),
        created_at=NOW,
    )


def _measurement(
    measurement_id: str = "mea_action",
    *,
    start: float = 0.0,
    end: float = 4.0,
    subject_track: str = "trk_A",
    object_track: str = "trk_B",
    subject_entity: str = "ent_actor",
    validity: str = "valid",
    evidence_ids: tuple[str, ...] = ("obs_process",),
) -> Measurement:
    values = []
    if validity == "valid":
        values = [MeasurementValue(
            name="contact_ratio", value=1.0, unit="ratio", t_start=start, t_end=end,
        )]
    return Measurement(
        measurement_id=measurement_id,
        observation_id="obs_process",
        question_id="q_action",
        targets=[
            MeasurementTarget(entity_id=subject_entity, tracklet_id=subject_track, role="subject"),
            MeasurementTarget(entity_id="ent_object", tracklet_id=object_track, role="object"),
        ],
        quantity="contact",
        values=values,
        unit="ratio",
        method=GraphMethodRef(
            capability_id="video.measure.contact",
            capability_version="1.0.0",
            provider_id="prv_measure",
            provider_version="1.0.0",
            parameters_hash="measure-action-v1",
        ),
        window=GraphWindow.model_validate(_window(start, end).model_dump(mode="python")),
        validity=validity,
        invalid_reason_code="target_mismatch" if validity == "invalid" else None,
        limitations=[],
        calibration_ref=None,
        evidence_ids=list(evidence_ids),
        revision=1,
        as_of=NOW,
        supersedes=[],
    )


def _action(
    segment_id: str,
    start: float,
    end: float,
    *,
    track: str = "trk_A",
    actor: ActorAttribution | None = None,
    measurement: Measurement | None = None,
    process_id: str = "obs_process",
):
    process = _phase(process_id, "process", start + 0.25, start + 0.75)
    segment = _segment(segment_id, start, end, (process,))
    return build_action_instance(
        _result(segment),
        segment,
        process_tracklet_id=track,
        process_evidence_tracklets={process_id: track},
        actor_attribution=actor,
        measurement=_measurement(start=start, end=end, evidence_ids=(process_id,)) if measurement is None else measurement,
    )


def test_action_projects_window_criteria_evidence_alternatives_and_actor() -> None:
    alternative = AlternativeExplanation(
        hypothesis_id="hyp_other", status="not_excluded", evidence_ids=("obs_process",),
    )
    process = _phase("obs_process", "process", 1.0, 2.0)
    evidence = (
        _phase("obs_before", "before_state", 0.0),
        process,
        _phase("obs_after", "after_state", 3.0),
    )
    segment = _segment(
        evidence=evidence,
        activity_status="completed",
        alternatives=(alternative,),
    )
    actor = ActorAttribution.identified("ent_actor", "trk_A", ("obs_actor",))
    action = build_action_instance(
        _result(segment), segment,
        process_tracklet_id="trk_A",
        process_evidence_tracklets={"obs_process": "trk_A"},
        actor_attribution=actor,
        measurement=_measurement(),
    )
    entry = action.entry
    assert (entry.t_start, entry.t_end) == (0.0, 4.0)
    assert entry.action_criteria_ref == "generic-action-criteria-v1"
    assert entry.actor_entity_id == "ent_actor"
    assert entry.actor_candidate_ids == ()
    assert entry.alternative_hypothesis_ids == ("hyp_other",)
    assert entry.evidence_ids == ("obs_before", "obs_process", "obs_after", "obs_actor")
    assert entry.activity_status == "completed"
    assert entry.outcome_status == "not_assessed"
    assert action.revision == 1


def test_only_activity_and_process_evidence_can_create_action_candidate() -> None:
    segment = _segment(
        evidence=(_phase("obs_before", "before_state", 0.0),),
        activity_observed=None,
    )
    with pytest.raises(ValueError, match="activity/process"):
        build_action_instance(
            _result(segment), segment,
            process_tracklet_id="trk_A",
            process_evidence_tracklets={},
        )
    positive = _segment(activity_observed=True)
    action = build_action_instance(
        _result(positive), positive,
        process_tracklet_id="trk_A",
        process_evidence_tracklets={"obs_process": "trk_A"},
    )
    assert action.entry.activity_status == "candidate"
    assert action.entry.activity_observed is True


def test_unattributed_action_and_actor_candidates_are_separate_from_action_evidence() -> None:
    unknown = _action("seg_unknown", 0.0, 2.0)
    assert unknown.actor_attribution.status == "unknown"
    assert unknown.entry.actor_entity_id is None
    assert unknown.entry.actor_candidate_ids == ()

    candidates = ActorAttribution.from_candidates((
        ActorCandidate(entity_id="ent_A", tracklet_id="trk_A", evidence_ids=("obs_actor_a",)),
        ActorCandidate(entity_id="ent_B", tracklet_id="trk_A", evidence_ids=("obs_actor_b",)),
    ), unknown_reason=_reason())
    action = _action(
        "seg_candidates", 3.0, 5.0, actor=candidates,
        measurement=_measurement(start=3.0, end=5.0, subject_entity="ent_A"),
    )
    assert action.actor_attribution.status == "candidates"
    assert action.entry.actor_entity_id is None
    assert action.entry.actor_candidate_ids == ("ent_A", "ent_B")
    assert action.entry.activity_observed is True


def test_actor_attribution_needs_direct_evidence_and_the_process_track() -> None:
    with pytest.raises(ValidationError, match="evidence"):
        ActorAttribution.identified("ent_actor", "trk_A", ())
    with pytest.raises(ValidationError, match="evidence"):
        ActorCandidate(entity_id="ent_A", tracklet_id="trk_A", evidence_ids=())
    actor = ActorAttribution.identified("ent_actor", "trk_OTHER", ("obs_actor",))
    with pytest.raises(ValueError, match="actor.*process track"):
        _action("seg_wrong_actor", 0.0, 2.0, actor=actor)
    cross_track_candidate = ActorAttribution.from_candidates((
        ActorCandidate(entity_id="ent_B", tracklet_id="trk_B", evidence_ids=("obs_actor_b",)),
    ), unknown_reason=_reason())
    with pytest.raises(ValueError, match="remain unattributed"):
        _action("seg_cross_track_candidate", 0.0, 2.0, actor=cross_track_candidate)


def test_cross_track_and_id_switch_cannot_be_silently_joined() -> None:
    evidence = (
        _phase("obs_process_a", "process", 0.5),
        _phase("obs_process_b", "process", 1.0),
    )
    segment = _segment(evidence=evidence)
    for tracks in (
        {"obs_process_a": "trk_A", "obs_process_b": "trk_B"},
        {"obs_process_a": "trk_before_id_switch", "obs_process_b": "trk_after_id_switch"},
    ):
        with pytest.raises(ValueError, match="cross-track|ID switch"):
            build_action_instance(
                _result(segment), segment,
                process_tracklet_id="trk_A",
                process_evidence_tracklets=tracks,
            )


def test_wrong_measurement_entity_track_pair_is_rejected() -> None:
    wrong_pair = _measurement(subject_track="trk_B", object_track="trk_C")
    with pytest.raises(ValueError, match="measurement target"):
        _action("seg_wrong_measurement", 0.0, 2.0, measurement=wrong_pair)
    candidates = ActorAttribution.from_candidates((
        ActorCandidate(entity_id="ent_A", tracklet_id="trk_A", evidence_ids=("obs_actor_a",)),
    ), unknown_reason=_reason())
    with pytest.raises(ValueError, match="unresolved actor candidates"):
        _action(
            "seg_wrong_candidate_measurement", 0.0, 2.0,
            actor=candidates,
            measurement=_measurement(start=0.0, end=2.0, subject_entity="ent_other"),
        )


def test_invalid_measurement_preserves_candidate_but_blocks_count() -> None:
    invalid = _measurement(validity="invalid", start=0.0, end=2.0)
    ledger = InstanceLedger(kind="generic_action")
    action = _action("seg_invalid_measurement", 0.0, 2.0, measurement=invalid)
    ledger.add_action(action)
    result = ledger.count()
    assert action.measurement is not None and action.measurement.validity == "invalid"
    assert action.entry.measurement_id == "mea_action"
    assert result["count"] is None
    assert result["candidates"] == 1
    assert result["missing_measurement"] == ["inst_invalid_measurement"]


def test_merge_rejects_cross_track_id_switch_and_actor_changes() -> None:
    ledger = InstanceLedger(kind="generic_action")
    first = _action("seg_first", 0.0, 2.0, track="trk_A")
    second = _action(
        "seg_second", 3.0, 5.0, track="trk_B",
        measurement=_measurement(start=3.0, end=5.0, subject_track="trk_B"),
    )
    ledger.add_action(first)
    ledger.add_action(second)
    before = ledger.ordinal_map()
    revision = ledger.revision
    with pytest.raises(InvalidInstance, match="cross-track|ID switch"):
        ledger.merge(("inst_first", "inst_second"), rule="same visible entity")
    assert ledger.ordinal_map() == before
    assert ledger.revision == revision

    attributed = ActorAttribution.identified("ent_actor", "trk_A", ("obs_actor",))
    third = _action("seg_third", 6.0, 8.0, track="trk_A", actor=attributed)
    ledger.add_action(third)
    with pytest.raises(InvalidInstance, match="actor"):
        ledger.merge(("inst_first", "inst_third"), rule="merge unknown into attributed")

    fourth = _action(
        "seg_fourth", 9.0, 11.0,
        measurement=_measurement(start=9.0, end=11.0, object_track="trk_C"),
    )
    ledger.add_action(fourth)
    with pytest.raises(InvalidInstance, match="measurement target pair"):
        ledger.merge(("inst_first", "inst_fourth"), rule="wrong object pair")


def test_merge_same_track_keeps_earliest_ordinal_and_appends_revision() -> None:
    ledger = InstanceLedger(kind="generic_action")
    first = _action("seg_first", 0.0, 2.0, process_id="obs_first")
    second = _action("seg_second", 3.0, 5.0, process_id="obs_second")
    third = _action("seg_third", 7.0, 9.0, process_id="obs_third")
    for action in (first, second, third):
        ledger.add_action(action)
    merged = ledger.merge(("inst_second", "inst_first"), rule="duplicate observation on one track")
    action = merged.action_instance
    assert action is not None
    assert action.entry.instance_id == "inst_first"
    assert action.revision == 2
    assert action.supersedes == ("inst_first", "inst_second")
    assert action.entry.merged_from == ("inst_first", "inst_second")
    assert ledger.ordinal_map() == [
        {"ordinal": 1, "instance_id": "inst_first", "at": 0.0},
        {"ordinal": 2, "instance_id": "inst_third", "at": 7.0},
    ]
    assert len(ledger.action_revisions("inst_first")) == 2
    assert ledger.audit()[-1]["ordinal_map_before"][0]["instance_id"] == "inst_first"


def test_split_requires_explicit_typed_replacements_and_preserves_ordinal() -> None:
    ledger = InstanceLedger(kind="generic_action")
    original = _action("seg_original", 0.0, 4.0, process_id="obs_original")
    ledger.add_action(original)
    with pytest.raises(InvalidInstance, match="split_action"):
        ledger.split("inst_original", 2.0, reason="blind split is not evidence")

    first = _action(
        "seg_original", 0.0, 2.0, process_id="obs_left",
        measurement=_measurement("mea_left", start=0.0, end=2.0, evidence_ids=("obs_left",)),
    )
    second = _action(
        "seg_right", 2.0, 4.0, process_id="obs_right",
        measurement=_measurement("mea_right", start=2.0, end=4.0, evidence_ids=("obs_right",)),
    )
    left, right = ledger.split_action(
        "inst_original", 2.0,
        first=first, second=second,
        reason=_reason("review_complete", "obs_boundary"),
    )
    assert left.entry.instance_id == "inst_original"
    assert right.entry.instance_id == "inst_right"
    assert left.revision == right.revision == 2
    assert left.supersedes == right.supersedes == ("inst_original",)
    assert left.entry.split_reason == right.entry.split_reason == "review_complete"
    assert ledger.ordinal_map() == [
        {"ordinal": 1, "instance_id": "inst_original", "at": 0.0},
        {"ordinal": 2, "instance_id": "inst_right", "at": 2.0},
    ]
    assert ledger.audit()[-1]["action"] == "split_action"


def test_split_rejects_duplicate_process_evidence_and_reused_measurement() -> None:
    original = _action("seg_original", 0.0, 4.0)
    left = _action("seg_original", 0.0, 2.0, process_id="obs_shared")
    right = _action("seg_right", 2.0, 4.0, process_id="obs_shared")

    duplicate_measurement = InstanceLedger(kind="generic_action")
    duplicate_measurement.add_action(original)
    with pytest.raises(InvalidInstance, match="measurement"):
        duplicate_measurement.split_action(
            "inst_original", 2.0, first=left, second=right,
            reason=_reason("review_complete", "obs_boundary"),
        )

    reused_evidence = InstanceLedger(kind="generic_action")
    reused_evidence.add_action(original)
    distinct_measurements_right = _action(
        "seg_right", 2.0, 4.0, process_id="obs_shared",
        measurement=_measurement("mea_right", start=2.0, end=4.0, evidence_ids=("obs_shared",)),
    )
    with pytest.raises(InvalidInstance, match="process evidence"):
        reused_evidence.split_action(
            "inst_original", 2.0, first=left, second=distinct_measurements_right,
            reason=_reason("review_complete", "obs_boundary"),
        )


def test_rejected_candidate_uses_revision_supersedes_not_a_sixth_state() -> None:
    ledger = InstanceLedger(kind="generic_action")
    ledger.add_action(_action("seg_candidate", 0.0, 2.0))
    counter = _phase("obs_counter", "counter_evidence", 1.5)
    rejected = ledger.reject_action(
        "inst_candidate", counter_evidence=counter,
        reason=_reason("conflicting_visible_evidence", "obs_counter"),
    )
    assert rejected.entry.activity_status == "candidate"
    assert rejected.entry.activity_observed is False
    assert rejected.revision == 2
    assert rejected.supersedes == ("inst_candidate",)
    assert ledger.get_action("inst_candidate") is None
    assert ledger.count()["candidates"] == 0
    assert [item.revision for item in ledger.action_revisions("inst_candidate")] == [1, 2]
    assert "rejected" not in get_args(ActivityStatus)
    assert ledger.audit()[-1]["action"] == "reject_action"


def test_legacy_instance_projection_and_json_serialization_remain_compatible() -> None:
    ledger = InstanceLedger(kind="generic_action")
    ledger.add_action(_action("seg_compatible", 0.0, 2.0))
    legacy = ledger.get("inst_compatible")
    assert legacy is not None
    assert legacy.kind == "generic_action"
    assert legacy.evidence == ("obs_process",)
    assert legacy.is_countable is True
    assert ledger.count()["count"] == 1
    payload = ledger.to_dict()
    assert json.loads(json.dumps(payload))["instances"][0]["action"]["entry"]["instance_id"] == "inst_compatible"

    old = InstanceLedger(kind="legacy")
    old.add(0.0, 1.0, method="legacy.v1", measurement={"value": 1, "unit": "count", "method": "legacy.v1"}, evidence=("f0",))
    assert set(old.to_dict()) == {"ledger_id", "kind", "revision", "instances", "ordinal_map", "audit"}
