"""043 T104–T107 offline content/reasoning verification tests.

Synthetic pixels/audio/raw tool artifacts are injected through scoped resolvers.
These are mechanism tests, never media-quality or model-accuracy evidence.
"""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent.session.actions import (
    ActorAttribution,
    BoundaryUncertainty,
    PhaseEvidence,
    build_action_instance,
)
from panoptes.agent.session.boundaries import (
    BoundaryObservation,
    CandidateBoundary,
    refine_boundary,
)
from panoptes.agent.session.contracts import LocalizedText, Window
from panoptes.agent.session.segmentation import (
    BoundaryReview,
    CandidateBoundary as SegmentCandidate,
    MethodRef as SegmentMethodRef,
    SegmentCategory,
    SourceTimingRef,
    TemporalSegmentationResult,
    build_segment,
)
from panoptes.agent.session.verify import (
    ProducerIdentity,
    ReviewerIdentity,
    apply_verification,
    apply_verification_to_citation,
    verify_claim,
)
from panoptes.evidence.graph import (
    ArtifactRef as GraphArtifactRef,
    Citation,
    Measurement,
    MeasurementTarget,
    MeasurementValue,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservedInstant,
    ROI,
    SourceFrameLocator as GraphSourceFrameLocator,
    Window as GraphWindow,
)
from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    SourceFrameLocator,
    TimingMethod,
    build_timing_evidence,
    legacy_unverified_frame,
)
from panoptes.media.source_frames import SourceFrameLocatorManifest, SourceFrameReason

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
BASE = CodecTimeBase(numerator=1, denominator=90_000)
TICKS = [0, 3_600, 10_800, 25_200]
MEDIA_SHA256 = "01" * 32
ROOT = Path(__file__).resolve().parents[3]
GRAPH_SCHEMA = json.loads(
    (ROOT / "specs/043-unified-investigation-session/contracts/evidence-graph.schema.json")
    .read_text(encoding="utf-8"),
)
VERIFICATION_VALIDATOR = Draft202012Validator(
    {"$defs": GRAPH_SCHEMA["$defs"], "$ref": "#/$defs/VerificationRecord"},
    format_checker=FormatChecker(),
)
QUESTIONS = {
    "occurrence": "q_occurrence",
    "process": "q_process",
    "completion": "q_process",
    "outcome": "q_outcome",
    "boundary": "q_boundary",
    "actor": "q_actor",
    "negative": "q_occurrence",
}


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _artifact(name: str) -> ArtifactRef:
    return ArtifactRef(artifact_id=name, kind="source_frame", sha256=_sha(name))


def _frame(index: int) -> SourceFrameLocator:
    ticks = TICKS[index]
    return SourceFrameLocator(
        source_id="video",
        stream_index=0,
        timebase_id="tb_video",
        timebase_version="pts-v1",
        presentation_index=index,
        decode_index=index,
        pts_ticks=ticks,
        codec_time_base=BASE,
        source_start_pts_ticks=0,
        pts_time_s=BASE.seconds(ticks),
        normalized_t_s=BASE.seconds(ticks),
        frame_artifact_ref=_artifact(f"frame_{index}"),
        decode_status="decoded",
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    )


def _roi() -> dict[str, Any]:
    return {
        "kind": "bounding_box",
        "coordinate_space": "pixel_xyxy",
        "bbox": [10.0, 20.0, 100.0, 120.0],
        "polygon": None,
        "frame_width": 640,
        "frame_height": 360,
        "srid": None,
        "target_entity_ids": ["ent_actor", "ent_target"],
        "target_tracklet_ids": ["trk_actor", "trk_target"],
    }


def _observation(frame: SourceFrameLocator, observation_id: str) -> Observation:
    assert frame.normalized_t_s is not None
    return Observation(
        observation_id=observation_id,
        investigation_id="inv_verify",
        tenant_id="tenant",
        user_id="user",
        observation_type="visual",
        tool_invocation_id="call_verify",
        source_id="video",
        content_hash=MEDIA_SHA256,
        timebase_id="tb_video",
        window=GraphWindow(
            t_start=0.0,
            t_end=0.4,
            timebase_id="tb_video",
            timebase_version="pts-v1",
        ),
        timestamps=[
            ObservedInstant(
                t=frame.normalized_t_s,
                frame_no=frame.presentation_index,
                observation_id=observation_id,
                source_frame=GraphSourceFrameLocator.model_validate(frame.model_dump(mode="python")),
            )
        ],
        roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
        modality="visual",
        method=MethodRef(
            capability_id="video.observe",
            capability_version="1.0.0",
            provider_id="prv_producer",
            provider_version="1",
            parameters_hash="verify-fixture-v1",
        ),
        raw_artifact_refs=[
            GraphArtifactRef.model_validate(frame.frame_artifact_ref.model_dump(mode="python"))
        ],
        payload=ObservationPayload(summary=None, quotes=[], fields={"synthetic": True}),
        validity={"state": "valid", "reason_code": None},
        semantic_status="succeeded",
        created_at=NOW,
        supersedes=[],
    )


def _measurement() -> Measurement:
    return Measurement(
        measurement_id="mea_contact",
        observation_id="obs_process_1",
        question_id="q_process",
        targets=[
            MeasurementTarget(entity_id="ent_actor", tracklet_id="trk_actor", role="subject"),
            MeasurementTarget(entity_id="ent_target", tracklet_id="trk_target", role="object"),
        ],
        quantity="contact",
        values=[
            MeasurementValue(
                name="minimum_gap",
                value=0.0,
                unit="px",
                t_start=0.0,
                t_end=0.12,
            )
        ],
        unit="px",
        method=MethodRef(
            capability_id="video.measure.contact",
            capability_version="1.0.0",
            provider_id="prv_measurement",
            provider_version="1",
            parameters_hash="measurement-fixture-v1",
        ),
        window=GraphWindow(
            t_start=0.0,
            t_end=0.12,
            timebase_id="tb_video",
            timebase_version="pts-v1",
        ),
        validity="valid",
        invalid_reason_code=None,
        limitations=[],
        calibration_ref=None,
        evidence_ids=["obs_process_1"],
        revision=1,
        as_of=NOW,
        supersedes=[],
    )


def _temporal() -> tuple[TemporalSegmentationResult, Any, Any]:
    frames = [_frame(index) for index in range(4)]
    manifest = SourceFrameLocatorManifest(
        timing=build_timing_evidence(
            timing_id="tim_verify",
            frames=frames,
            frame_manifest_ref=_artifact("decode_manifest"),
            method=TimingMethod(
                capability_id="media.decode.pts",
                capability_version="1.0.0",
                parameters_hash="verify-decode-v1",
            ),
            origin="independent_decoder",
            fps_mode="vfr",
        ),
        frames=frames,
    )
    ids = ["obs_before", "obs_process_1", "obs_process_2", "obs_after"]
    phases = ["before_state", "process", "process", "after_state"]
    reviews = [
        BoundaryObservation(
            observation=_observation(frame, evidence_id),
            source_frame=frame,
            phase=phase,
            visibility="visible",
            candidate_supported=True,
        )
        for frame, evidence_id, phase in zip(frames, ids, phases, strict=True)
    ]
    candidate = CandidateBoundary(
        boundary_id="bnd_end",
        kind="end",
        provisional_t_s=0.05,
        candidate_neighborhood=Window(
            t_start=0.0,
            t_end=0.4,
            timebase_id="tb_video",
            timebase_version="pts-v1",
        ),
        evidence_ids=("obs_before",),
    )
    refinement = refine_boundary(
        review_id="brev_end",
        candidate=candidate,
        manifest=manifest,
        reviews=reviews,
    )
    assert refinement.decision == "localized"
    direct = (
        PhaseEvidence(evidence_id="obs_before", evidence_mode="before_state", source_frames=(frames[0],)),
        PhaseEvidence(evidence_id="obs_process_1", evidence_mode="process", source_frames=(frames[1],)),
        PhaseEvidence(evidence_id="obs_process_2", evidence_mode="process", source_frames=(frames[2],)),
        PhaseEvidence(evidence_id="obs_after", evidence_mode="after_state", source_frames=(frames[3],)),
    )
    segment = build_segment(
        segment_id="seg_action",
        window=Window(
            t_start=0.0,
            t_end=0.4,
            timebase_id="tb_video",
            timebase_version="pts-v1",
        ),
        category=SegmentCategory(
            id="generic_action",
            label=LocalizedText(zh="通用动作", en="Generic action"),
        ),
        activity_status="completed",
        activity_observed=True,
        outcome_observed=None,
        outcome_status="not_assessed",
        end_visibility="visible",
        direct_evidence=direct,
        resolution_status="resolved",
        reason=None,
        content_verification_status="supported",
        end_uncertainty=BoundaryUncertainty.model_validate(
            refinement.uncertainty.model_dump(mode="python")
        ),
    )
    result = TemporalSegmentationResult(
        result_id="tsr_verify",
        investigation_id="inv_verify",
        tenant_id="tenant",
        user_id="user",
        source_timing=SourceTimingRef.from_evidence(manifest.timing),
        scope=segment.window,
        category_taxonomy_ref="generic-actions-v1",
        criteria_ref="generic-action-evidence-v1",
        review_policy_ref="043-content-review@1",
        candidate_boundaries=(
            SegmentCandidate.model_validate(candidate.model_dump(mode="python")),
        ),
        boundary_reviews=(BoundaryReview.from_refinement(refinement),),
        segments=(segment,),
        observation_ids=tuple(ids),
        coverage_observation_ids=(),
        uncovered_windows=(),
        unknowns=(),
        validity="valid",
        method=SegmentMethodRef(
            capability_id="video.temporal.segment",
            capability_version="1.0.0",
            provider_id="prv_segmenter",
            provider_version="1",
            parameters_hash="segment-fixture-v1",
        ),
        created_at=NOW,
    )
    action = build_action_instance(
        result,
        segment,
        process_tracklet_id="trk_actor",
        process_evidence_tracklets={
            "obs_process_1": "trk_actor",
            "obs_process_2": "trk_actor",
        },
        actor_attribution=ActorAttribution.identified(
            "ent_actor", "trk_actor", ("obs_process_1",),
        ),
        measurement=_measurement(),
    )
    return result, segment, action


def _claim(evidence_ids: list[str]) -> dict[str, Any]:
    return {
        "claim_id": "clm_action",
        "claim_key": "clk_action",
        "revision": 1,
        "supersedes": [],
        "as_of": NOW.isoformat(),
        "recorded_at": NOW.isoformat(),
        "statement": {"zh": "行为者完成了动作", "en": "The actor completed the action"},
        "claim_type": "action_count_attribution",
        "status": "suspected",
        "lifecycle_state": "active",
        "scope": {
            "source_ids": ["video"],
            "windows": [{
                "t_start": 0.0,
                "t_end": 0.4,
                "timebase_id": "tb_video",
                "timebase_version": "pts-v1",
            }],
            "rois": [_roi()],
        },
        "question_ids": list(dict.fromkeys(QUESTIONS.values())),
        "evidence_ids": evidence_ids,
        "citation_ids": ["cit_action"],
        "evidence_policy": {
            "claim_type": "action_count_attribution",
            "policy_ref": "action-evidence-v1",
            "measurement_requirement": "required",
            "measurement_not_applicable_reason": None,
            "negative_assessment_ref": None,
            "triplet_required": False,
        },
        "verification_ids": [],
        "alternative_hypothesis_ids": [],
        "conflicts": [],
        "body_eligible": True,
        "correction": None,
    }


def _citation(*, accessible: bool = True) -> dict[str, Any]:
    return {
        "citation_id": "cit_action",
        "claim_id": "clm_action",
        "accessible": accessible,
        "status": "accessible" if accessible else "rejected",
        "http_status": 200 if accessible else 422,
        "violation_codes": [] if accessible else ["failed_coverage"],
        "resolved_locators": [],
        "media_hashes": {"video": MEDIA_SHA256} if accessible else {},
        "content_support": "not_checked",
        "error_code": None if accessible else "rejected",
    }


def _graph_citation() -> Citation:
    frame = _frame(0)
    assert frame.normalized_t_s is not None
    return Citation.model_validate({
        "citation_id": "cit_action",
        "claim_id": "clm_action",
        "evidence_refs": [{"kind": "observation", "id": "obs_before"}],
        "locators": [{
            "source_id": "video",
            "window": {
                "t_start": 0.0,
                "t_end": 0.4,
                "timebase_id": "tb_video",
                "timebase_version": "pts-v1",
            },
            "frame_refs": [{
                "t": frame.normalized_t_s,
                "frame_no": frame.presentation_index,
                "source_frame": frame.model_dump(mode="json"),
            }],
            "roi": _roi(),
            "artifact_ref": None,
            "access_state": "not_checked",
        }],
        "content_support": "not_checked",
        "verification_ids": [],
    })


class ScopedResolver:
    def __init__(self, records: dict[str, dict[str, Any]]) -> None:
        self.records = records
        self.calls: list[tuple[str, str, str]] = []

    def read_evidence(self, *, tenant_id: str, user_id: str, evidence_id: str):
        self.calls.append((tenant_id, user_id, evidence_id))
        return self.records.get((tenant_id, user_id, evidence_id))


def _read(evidence_id: str, content: Any, timestamps: list[float] | None = None) -> dict[str, Any]:
    artifact = _artifact(f"artifact_{evidence_id}")
    return {
        "evidence_id": evidence_id,
        "tenant_id": "tenant",
        "user_id": "user",
        "artifact_ref": artifact.model_dump(mode="json"),
        "artifact_sha256": artifact.sha256,
        "media_content_sha256": MEDIA_SHA256,
        "source_id": "video",
        "timestamps": timestamps or [0.0, 0.04, 0.12, 0.28],
        "content": content,
    }


def _visual_content(*indices: int) -> dict[str, Any]:
    return {
        "modality": "visual",
        "pixels": {"encoding": "synthetic-rgb", "rows": [["actor", "target"]]},
        "source_frames": [_frame(index).model_dump(mode="json") for index in indices],
        "actor_entity_id": "ent_actor",
        "actor_tracklet_id": "trk_actor",
        "target_entity_ids": ["ent_actor", "ent_target"],
        "target_tracklet_ids": ["trk_actor", "trk_target"],
        "roi": _roi(),
        "raw_tool_artifact": {"tracklets": ["trk_actor", "trk_target"]},
        "model_quotes": [{"text": "synthetic observation", "lang": "en"}],
    }


def _case() -> dict[str, Any]:
    segmentation, segment, action = _temporal()
    extra = ["obs_audio", "art_track", "art_ocr", "art_asr", "art_quotes"]
    claim = _claim([
        "obs_before",
        "obs_process_1",
        "obs_process_2",
        "obs_after",
        "mea_contact",
        *extra,
    ])
    records = {
        ("tenant", "user", "obs_before"): _read("obs_before", _visual_content(0), [0.0]),
        ("tenant", "user", "obs_process_1"): _read("obs_process_1", _visual_content(1), [0.04]),
        ("tenant", "user", "obs_process_2"): _read("obs_process_2", _visual_content(2), [0.12]),
        ("tenant", "user", "obs_after"): _read("obs_after", _visual_content(3), [0.28]),
        ("tenant", "user", "mea_contact"): _read(
            "mea_contact",
            {
                "modality": "metadata",
                "measurement": _measurement().model_dump(mode="json"),
                "raw_tool_artifact": {"detections": 8, "unique_tracklets": 2},
            },
            [0.0, 0.04, 0.12],
        ),
        ("tenant", "user", "obs_audio"): _read(
            "obs_audio", {"modality": "audio", "samples": [0.0, 0.1, -0.1]}, [0.04],
        ),
        ("tenant", "user", "art_track"): _read(
            "art_track", {"modality": "metadata", "tracks": [{"id": "trk_actor"}]},
        ),
        ("tenant", "user", "art_ocr"): _read("art_ocr", {"modality": "ocr", "text": "fixture"}),
        ("tenant", "user", "art_asr"): _read(
            "art_asr", {"modality": "asr", "segments": [{"t_start": 0.0, "t_end": 0.1, "text": "go"}]},
        ),
        ("tenant", "user", "art_quotes"): _read(
            "art_quotes", {"modality": "metadata", "raw_response": {"verdict": "observed"}},
        ),
    }
    return {
        "claim": claim,
        "segmentation": segmentation,
        "segment": segment,
        "action": action,
        "resolver": ScopedResolver(records),
        "citation_results": [_citation()],
        "producer": ProducerIdentity(
            provider_id="prv_producer",
            model_id="model-a",
            prompt_id="prompt-producer@1",
            context_hash="context-a",
            method_id="vlm.observe@1",
            sensor_id="camera-1",
        ),
        "reviewer": ReviewerIdentity(
            kind="human",
            reviewer_id="human-1",
            provider_id="prv_human",
            model_id=None,
            prompt_id="prompt-human@1",
            context_hash="context-human",
            method_id="human.pixel_artifact_review@1",
            basis="human_review",
        ),
    }


def _supportive_judge(context: dict[str, Any]) -> dict[str, Any]:
    assert context["constraints"]["actual_content_required"] is True
    assert context["constraints"]["history"] is False
    assert context["constraints"]["reasoning_chain"] is False
    return {
        "aspects": {
            item["aspect"]: {"content": "supported", "reasoning": "supported"}
            for item in context["aspects"]
        },
        "resolution": {"content": "supported", "reasoning": "supported"},
        "reason": {"zh": "实际内容支持各分面", "en": "Actual content supports every aspect"},
    }


def _verify(case: dict[str, Any], **overrides: Any):
    kwargs = {
        "tenant_id": "tenant",
        "user_id": "user",
        "evidence_resolver": case["resolver"],
        "producer": case["producer"],
        "reviewer": case["reviewer"],
        "action": case["action"],
        "segment": case["segment"],
        "segmentation": case["segmentation"],
        "citation_results": case["citation_results"],
        "aspect_questions": QUESTIONS,
        "checked_at": NOW,
        "judge": _supportive_judge,
    }
    kwargs.update(overrides)
    return verify_claim(case["claim"], **kwargs)


def _codes(result: Any) -> set[str]:
    return {item.code for item in result.reopens}


def test_actual_pixels_audio_artifacts_and_asymmetric_boundary_support_four_layers() -> None:
    case = _case()
    seen: list[dict[str, Any]] = []

    def judge(context: dict[str, Any]):
        seen.append(context)
        return _supportive_judge(context)

    result = _verify(case, judge=judge)

    assert result.body_eligible is True
    assert result.reopens == ()
    assert result.record["formal"]["verdict"] == "supported"
    assert result.record["content"]["verdict"] == "supported"
    assert result.record["reasoning"]["verdict"] == "supported"
    assert result.record["independent"]["verdict"] == "supported"
    assert {item["aspect"] for item in result.record["aspects"]} == {
        "occurrence", "process", "completion", "boundary", "actor",
    }
    assert not list(VERIFICATION_VALIDATOR.iter_errors(result.record))
    contents = [read.content for read in seen[0]["reads"]]
    assert any(isinstance(item, dict) and "pixels" in item for item in contents)
    assert any(isinstance(item, dict) and "samples" in item for item in contents)
    assert any(isinstance(item, dict) and "measurement" in item for item in contents)
    assert any(isinstance(item, dict) and "raw_response" in item for item in contents)
    uncertainty = seen[0]["segment"]["end_uncertainty"]
    center = seen[0]["segment"]["direct_evidence"][1]["source_frames"][0]["normalized_t_s"]
    assert uncertainty["lower_s"] == 0.0
    assert uncertainty["upper_s"] == pytest.approx(0.28)
    assert uncertainty["upper_s"] - center > center - uncertainty["lower_s"]
    assert case["resolver"].calls
    assert all(call[:2] == ("tenant", "user") for call in case["resolver"].calls)


def test_wrong_entity_is_rejected_even_when_text_judge_says_supported() -> None:
    case = _case()
    key = ("tenant", "user", "obs_process_1")
    case["resolver"].records[key]["content"]["actor_entity_id"] = "ent_someone_else"

    result = _verify(case)

    assert result.body_eligible is False
    assert "actor_mismatch" in _codes(result)
    assert any(item.question_id == "q_actor" for item in result.reopens)
    assert result.record["formal"]["verdict"] == "unsupported"


def test_window_hallucination_cannot_hide_behind_accessible_citation() -> None:
    case = _case()
    case["claim"]["scope"]["windows"][0].update({"t_start": 10.0, "t_end": 14.0})

    result = _verify(case)

    assert result.body_eligible is False
    assert "window_mismatch" in _codes(result)
    assert any(item.question_id == "q_boundary" for item in result.reopens)


def test_wrong_measurement_value_or_pair_is_not_an_action_measurement() -> None:
    case = _case()
    key = ("tenant", "user", "mea_contact")
    raw = case["resolver"].records[key]["content"]["measurement"]
    raw["values"][0]["value"] = 99.0
    raw["targets"][1]["entity_id"] = "ent_wrong_target"

    result = _verify(case)

    assert result.body_eligible is False
    assert "measurement_mismatch" in _codes(result)
    assert any(item.question_id == "q_process" for item in result.reopens)


def test_after_state_cannot_be_promoted_to_ongoing_process() -> None:
    case = _case()
    segment = case["segment"].model_dump(mode="python")
    segment.update({
        "activity_status": "ongoing",
        "end_visibility": "unknown",
        "direct_evidence": [segment["direct_evidence"][-1]],
        "start_uncertainty": None,
        "end_uncertainty": None,
    })

    result = _verify(case, segment=segment, action=segment, segmentation=None)

    assert result.body_eligible is False
    assert result.record["reasoning"]["verdict"] == "unsupported"
    assert any(item.aspect == "process" for item in result.reopens)


def test_attempt_cannot_be_promoted_to_successful_outcome() -> None:
    case = _case()
    segment = case["segment"].model_dump(mode="python")
    segment.update({"outcome_observed": False, "outcome_status": "succeeded"})

    result = _verify(case, segment=segment, action=segment, segmentation=None)

    assert result.body_eligible is False
    assert any(item.aspect == "outcome" for item in result.reopens)
    assert result.record["reasoning"]["verdict"] == "unsupported"


def test_other_cannot_absorb_unknown_and_producer_confidence_cannot_promote_it() -> None:
    case = _case()
    segment = case["segment"].model_dump(mode="python")
    segment.update({
        "category": {"id": "other", "label": {"zh": "其他", "en": "Other"}},
        "resolution_status": "other",
        "activity_status": "undeterminable",
        "activity_observed": None,
        "reason": {
            "code": "other_taxonomy",
            "text": {"zh": "其他", "en": "Other"},
            "evidence_ids": ["obs_before"],
        },
        "confidence": {
            **segment["confidence"],
            "level": "high",
            "producer_score": 0.99,
            "producer_score_semantics": "uncalibrated",
        },
    })

    result = _verify(case, segment=segment, action=segment, segmentation=None)

    assert result.body_eligible is False
    assert "invalid_resolution" in _codes(result) or "invalid_action_state" in _codes(result)
    assert "invalid_confidence" in _codes(result)


def test_self_reported_high_confidence_does_not_override_policy() -> None:
    case = _case()
    segment = case["segment"].model_dump(mode="python")
    segment["confidence"].update({
        "level": "high",
        "producer_score": 0.999,
        "producer_score_semantics": "uncalibrated",
    })

    result = _verify(case, segment=segment, action=segment, segmentation=None)

    assert result.body_eligible is False
    assert "invalid_confidence" in _codes(result)


def test_roi_and_target_mismatch_is_formal_not_a_text_disagreement() -> None:
    case = _case()
    key = ("tenant", "user", "obs_process_1")
    case["resolver"].records[key]["content"]["roi"]["bbox"] = [400.0, 400.0, 500.0, 500.0]
    case["resolver"].records[key]["content"]["target_entity_ids"] = ["ent_wrong_target"]

    result = _verify(case)

    assert result.body_eligible is False
    assert "roi_mismatch" in _codes(result) or "target_mismatch" in _codes(result)


def test_unverified_or_substituted_source_frame_fails_closed() -> None:
    case = _case()
    key = ("tenant", "user", "obs_process_1")
    case["resolver"].records[key]["content"]["source_frames"] = [
        legacy_unverified_frame(
            source_id="video",
            timebase_id="tb_video",
            timebase_version="pts-v1",
            presentation_index=1,
            normalized_t_s=0.04,
            frame_artifact_ref=_artifact("legacy_frame"),
            reason=SourceFrameReason(
                code="frame_no_over_fps",
                text={"zh": "标称帧率估算", "en": "Estimated from nominal FPS"},
            ),
        ).model_dump(mode="json")
    ]

    result = _verify(case)

    assert result.body_eligible is False
    assert "source_frame_mismatch" in _codes(result) or "unverified_source_frame" in _codes(result)


def test_same_model_same_context_is_recorded_but_never_independent() -> None:
    case = _case()
    reviewer = ReviewerIdentity(
        kind="model",
        reviewer_id="reviewer-model-a",
        provider_id="prv_reviewer",
        model_id="model-a",
        prompt_id="prompt-reviewer@2",
        context_hash="context-a",
        method_id="vlm.review@2",
        basis="different_model",
    )

    result = _verify(case, reviewer=reviewer)

    independence = result.record["independent"]["independence"]
    assert independence["status"] == "not_independent"
    assert result.body_eligible is False
    assert "not_independent" in _codes(result)
    provenance = result.provenance_payload()
    assert provenance["reviewer"]["provider_id"] == "prv_reviewer"
    assert provenance["reviewer"]["model_id"] == "model-a"
    assert provenance["reviewer"]["prompt_id"] == "prompt-reviewer@2"
    assert provenance["reviewer"]["context_hash"] == "context-a"


def test_missing_judge_is_not_performed_and_returns_structured_reopen() -> None:
    result = _verify(_case(), judge=None)

    assert result.record["content"]["execution_status"] == "not_performed"
    assert result.record["reasoning"]["execution_status"] == "not_performed"
    assert result.record["independent"]["execution_status"] == "not_performed"
    assert result.body_eligible is False
    assert "reviewer_unavailable" in _codes(result)
    reopen = result.reopens[0]
    assert reopen.question_id.startswith("q_")
    assert reopen.reason.text.zh and reopen.reason.text.en
    assert reopen.to_stop_directive().question_id == reopen.question_id


def test_missing_actual_read_blocks_body_and_names_required_evidence() -> None:
    case = _case()
    del case["resolver"].records[("tenant", "user", "obs_process_2")]

    result = _verify(case)

    assert result.record["content"]["execution_status"] == "not_performed"
    assert result.body_eligible is False
    assert "evidence_read_missing" in _codes(result)
    assert any("obs_process_2" in item.required_evidence_ids for item in result.reopens)


def test_inaccessible_citation_blocks_even_a_supportive_multimodal_judge() -> None:
    case = _case()
    case["citation_results"] = [_citation(accessible=False)]

    result = _verify(case)

    assert result.record["formal"]["verdict"] == "unsupported"
    assert result.body_eligible is False
    assert "citation_inaccessible" in _codes(result)


def test_unsupporting_pixel_review_reopens_and_preserves_correction() -> None:
    case = _case()

    def judge(context: dict[str, Any]):
        response = _supportive_judge(context)
        response["aspects"]["process"] = {"content": "unsupported", "reasoning": "unsupported"}
        response["reason"] = {"zh": "像素与窗口描述不符", "en": "Pixels contradict the window description"}
        return response

    result = _verify(case, judge=judge)

    assert result.record["content"]["verdict"] == "unsupported"
    assert result.body_eligible is False
    assert result.evaluation.after_status == "unreviewed"
    assert result.evaluation.correction is not None
    assert result.evaluation.correction.from_status == "suspected"
    assert result.evaluation.correction.revision == 2
    assert any(item.question_id == "q_process" for item in result.reopens)


def test_apply_supported_review_appends_revision_without_auto_confirming() -> None:
    case = _case()
    original = deepcopy(case["claim"])
    result = _verify(case)

    revised = apply_verification(case["claim"], result)
    citation = apply_verification_to_citation(_graph_citation(), result)

    assert case["claim"] == original
    assert revised.claim_id == "clm_action_r2"
    assert revised.revision == 2
    assert revised.supersedes == ["clm_action"]
    assert revised.status == "suspected"
    assert revised.body_eligible is True
    assert revised.correction.from_claim_ids == ["clm_action"]
    assert revised.correction.to_claim_id == "clm_action_r2"
    assert result.verification_id in revised.verification_ids
    assert citation.content_support == "supported"
    assert citation.locators[0].access_state == "accessible"
    assert result.verification_id in citation.verification_ids


def test_apply_rejected_review_blocks_new_head_and_preserves_original() -> None:
    case = _case()
    original = deepcopy(case["claim"])

    def judge(context: dict[str, Any]):
        response = _supportive_judge(context)
        response["aspects"]["process"]["content"] = "unsupported"
        return response

    result = _verify(case, judge=judge)
    revised = apply_verification(case["claim"], result)
    citation = apply_verification_to_citation(_graph_citation(), result)

    assert case["claim"] == original
    assert revised.status == "unreviewed"
    assert revised.body_eligible is False
    assert revised.revision == 2
    assert revised.correction is not None
    assert revised.correction.reviewer.reviewer_id == "human-1"
    assert citation.content_support == "unsupported"


def test_unperformed_review_does_not_mark_citation_content_as_checked() -> None:
    result = _verify(_case(), judge=None)

    citation = apply_verification_to_citation(_graph_citation(), result)

    assert citation.content_support == "not_checked"
    assert result.verification_id in citation.verification_ids


def test_unresolved_alternative_must_be_preserved_in_claim_reasoning() -> None:
    case = _case()
    segment = case["segment"].model_dump(mode="python")
    segment["alternative_explanations"] = [{
        "hypothesis_id": "hyp_alternative",
        "status": "not_excluded",
        "evidence_ids": ["obs_after"],
    }]
    case["claim"]["alternative_hypothesis_ids"] = []

    result = _verify(case, segment=segment, action=segment, segmentation=None)

    assert result.body_eligible is False
    assert "alternative_explanation_missing" in _codes(result)
    assert result.record["reasoning"]["verdict"] == "undecidable"


def test_parse_judge_response_accepts_fenced_json_and_rejects_prose() -> None:
    from panoptes.agent.session.verify import _parse_judge_response

    fenced = '```json\n{"aspects":{"occurrence":{"content":"supported","reasoning":"supported"}},"reason":{"zh":"ok","en":"ok"}}\n```'
    parsed = _parse_judge_response(fenced)
    assert parsed is not None
    assert parsed["aspects"]["occurrence"] == {"content": "supported", "reasoning": "supported"}
    assert _parse_judge_response("plain narrative without json") is None
    assert _parse_judge_response("{not valid json}") is None
