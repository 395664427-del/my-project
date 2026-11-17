"""043 T071 question/policy-aware strong-negative and honest-unknown gates."""

from __future__ import annotations

import pytest

from panoptes.agent.loop import coverage as legacy_coverage
from panoptes.agent.loop import runtime
from panoptes.agent.session.stop import StopPolicy
from panoptes.evidence.coverage import CoverageCube
from panoptes.evidence.graph import ROI, Window
from tests.unit.session.test_coverage_truth import T0, VALID_CONTROL, make_observation
from tests.unit.session.test_stop_policy import (
    _evidence_graph,
    _inputs,
    _negative_assessment,
)

pytestmark = pytest.mark.unit


def _window(end: float = 10.0) -> Window:
    return Window(
        t_start=0.0,
        t_end=end,
        timebase_id="tb_video",
        timebase_version="1",
    )


def _cube(
    *,
    question_id: str = "q_target",
    end: float = 10.0,
    roi: ROI | None = None,
    partition: str = "inspected",
    observation=None,
) -> CoverageCube:
    observation = observation or make_observation(
        [index * 0.5 for index in range(int(end * 2))],
        end=end,
        roi=roi,
    )
    cube = CoverageCube(coverage_cube_id="cc_negative", investigation_id="inv_case")
    cube.commit(
        observation,
        coverage_id="cov_negative",
        question_id=question_id,
        question_text="目标是否不存在？ / Is the target absent?",
        partition=partition,
        control=VALID_CONTROL,
        measurement_validity="valid" if partition == "measured" else None,
        measurement_ids=["mea_negative"] if partition == "measured" else [],
        semantic_failure_code="vision_failed" if partition == "failed" else None,
    )
    return cube


def _assess(
    cube: CoverageCube,
    *,
    question_id: str = "q_target",
    end: float = 10.0,
    roi: ROI | None = None,
    modality: str = "visual",
    required_entity_ids: list[str] | None = None,
    required_tracklet_ids: list[str] | None = None,
    require_measurement: bool = False,
):
    return cube.assess_negative(
        claim_id="clm_negative",
        window=_window(end),
        question_id=question_id,
        roi=roi or runtime.full_frame_roi(),
        modality=modality,
        source_id="video",
        required_entity_ids=required_entity_ids,
        required_tracklet_ids=required_tracklet_ids,
        require_measurement=require_measurement,
    )


def _stop_inputs(
    cube: CoverageCube,
    *,
    question_measurement: str = "not_applicable",
    claim_measurement: str = "not_applicable",
    observation_kinds: tuple[str, ...] = ("visual",),
    claim_types: tuple[str, ...] = ("negative",),
) -> dict:
    inputs = _inputs()
    graph = _evidence_graph(claim_type="negative")
    claim = graph.claims[0]
    record = cube.records[0]
    claim = claim.model_copy(update={
        "scope": claim.scope.model_copy(update={
            "source_ids": [record.source_id],
            "windows": [record.window],
            "rois": [record.roi],
        }),
    })
    if claim_measurement != "not_applicable":
        claim = claim.model_copy(update={
            "evidence_policy": claim.evidence_policy.model_copy(update={
                "measurement_requirement": claim_measurement,
                "measurement_not_applicable_reason": None,
            }),
        })
    graph.claims[0] = claim
    inputs["evidence_graph"] = graph

    question_graph = inputs["question_graph"]
    node = question_graph.questions[0]
    required = node.required_evidence
    required = required.model_copy(update={
        "claim_types": claim_types,
        "observation_kinds": observation_kinds,
        "measurement_requirement": question_measurement,
        "measurement_not_applicable_reason": (
            None if question_measurement == "required"
            else required.measurement_not_applicable_reason
        ),
    })
    inputs["question_graph"] = question_graph.model_copy(update={
        "questions": (node.model_copy(update={"required_evidence": required}),),
    })
    inputs["coverage_cube"] = cube
    return inputs


def test_dense_scoped_negative_and_restored_typed_snapshot_are_ready() -> None:
    cube = _cube()
    assessment = _assess(cube)
    assert assessment.allowed is True
    assert assessment.negative_ready is True
    assert assessment.unknown_failed_clear is True

    snapshot = runtime.coverage_cube_state(cube)
    restored = CoverageCube.from_snapshot(snapshot)
    restored_assessment = _assess(restored)
    assert restored_assessment.negative_ready is True
    assert restored.source_observations


def test_101_seconds_12_frames_is_sampling_not_a_strong_negative() -> None:
    times = [index * 101.0 / 12 for index in range(12)]
    cube = _cube(end=101.0, observation=make_observation(times, end=101.0))
    assessment = _assess(cube, end=101.0)
    assert assessment.negative_ready is False
    assert assessment.density_ok is False
    assert "sampling_gap_too_large" in assessment.blockers


def test_local_roi_can_answer_only_its_own_scope_not_full_frame() -> None:
    half = runtime.full_frame_roi(
        kind="bounding_box",
        coordinate_space="normalized_xyxy",
        bbox=[0.0, 0.0, 0.5, 1.0],
    )
    cube = _cube(roi=half)
    assert _assess(cube, roi=half).negative_ready is True

    full = _assess(cube)
    assert full.negative_ready is False
    assert full.space_ok is False
    assert "roi_coverage_insufficient" in full.blockers


def test_wrong_entity_tracklet_or_modality_cannot_borrow_coverage() -> None:
    targeted = runtime.full_frame_roi(
        target_entity_ids=["ent_a"],
        target_tracklet_ids=["trk_a"],
    )
    cube = _cube(roi=targeted)
    wrong_target = _assess(
        cube,
        roi=targeted,
        required_entity_ids=["ent_b"],
        required_tracklet_ids=["trk_b"],
    )
    assert wrong_target.negative_ready is False
    assert wrong_target.entity_ok is False
    assert "entity_coverage_insufficient" in wrong_target.blockers

    wrong_modality = _assess(cube, roi=targeted, modality="ocr")
    assert wrong_modality.negative_ready is False
    assert wrong_modality.modality_ok is False
    assert "modality_coverage_insufficient" in wrong_modality.blockers


def test_required_measurement_survives_inspected_priority_and_uses_window_union() -> None:
    observation = make_observation([index * 0.5 for index in range(20)])
    cube = CoverageCube(coverage_cube_id="cc_overlap", investigation_id="inv_case")
    for coverage_id, partition in (("cov_inspected", "inspected"), ("cov_measured", "measured")):
        cube.commit(
            observation,
            coverage_id=coverage_id,
            question_id="q_target",
            partition=partition,
            control=VALID_CONTROL,
            measurement_validity="valid" if partition == "measured" else None,
            measurement_ids=["mea_negative"] if partition == "measured" else [],
        )
    # The inspected lane hides the measured lane in the six-partition display.
    # It must not hide the independent required-measurement assessment.
    assessment = _assess(cube, require_measurement=True)
    assert assessment.negative_ready is True


def test_invalid_required_measurement_compensation_is_not_ready() -> None:
    cube = _cube(partition="measured")
    assert _assess(cube, require_measurement=True).negative_ready is True
    cube.compensate_failure(
        "cov_negative",
        coverage_id="cov_invalid_measurement",
        failure_code="measurement_postprocess_failed",
        semantic_status="not_applicable",
        measurement_validity="invalid",
        as_of=T0,
    )
    assessment = _assess(cube, require_measurement=True)
    assert assessment.negative_ready is False
    assert assessment.time_ok is False
    assert "measurement_required" in assessment.blockers
    assert "unknown_or_failed_present" in assessment.blockers


def test_failed_withdrawn_and_unknown_ranges_stay_honest_unknown() -> None:
    failed_observation = make_observation(
        [index * 0.5 for index in range(20)],
        semantic_status="failed",
        model_input_count=20,
        semantic_success_count=0,
        model_input_indices=list(range(20)),
    )
    failed = _assess(_cube(observation=failed_observation, partition="failed"))
    assert failed.negative_ready is False
    assert failed.unknown_failed_clear is False

    success = _cube()
    withdrawn_cube = CoverageCube(coverage_cube_id="cc_withdrawn", investigation_id="inv_case")
    withdrawn_cube.append(success.records[0].model_copy(update={"record_status": "withdrawn"}))
    withdrawn = _assess(withdrawn_cube)
    assert withdrawn.negative_ready is False
    assert withdrawn.unknown_failed_clear is False
    assert "unknown_or_failed_present" in withdrawn.blockers

    empty = _assess(CoverageCube(coverage_cube_id="cc_empty", investigation_id="inv_case"))
    assert empty.negative_ready is False
    assert empty.time_ok is False
    assert empty.unknown_failed_clear is False
    assert "unknown_or_failed_present" in empty.blockers


def test_visual_record_without_typed_source_observation_is_unverified() -> None:
    success = _cube()
    records_only = CoverageCube(coverage_cube_id="cc_records_only", investigation_id="inv_case")
    records_only.append(success.records[0])
    assessment = _assess(records_only)
    assert assessment.negative_ready is False
    assert assessment.density_ok is False
    assert "model_input_unverified" in assessment.blockers


def test_stop_policy_maps_valid_claim_question_scope_to_authoritative_cube() -> None:
    cube = _cube(question_id="q_root")
    inputs = _stop_inputs(cube)
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "answered"
    assert cube.negative_assessments[-1].negative_ready is True


def test_missing_evidence_graph_uses_the_reasonable_unknown_stop_branch() -> None:
    inputs = _stop_inputs(_cube(question_id="q_root"))
    inputs["evidence_graph"] = None
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "unknown"
    assert decision.answered is False
    assert "evidence_graph_empty" in decision.reason_codes


def test_legacy_seconds_and_forged_allowed_assessment_cannot_override_sparse_cube(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    times = [index * 101.0 / 12 for index in range(12)]
    cube = _cube(
        question_id="q_root",
        end=101.0,
        observation=make_observation(times, end=101.0),
    )
    inputs = _stop_inputs(cube)
    inputs["negative_assessments"] = (_negative_assessment(allowed=True),)
    monkeypatch.setattr(legacy_coverage, "is_negative_ready", lambda _cov: True)

    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "negative_coverage_insufficient" in decision.reason_codes
    negative_reason = next(
        item for item in decision.reasons if item.code == "negative_coverage_insufficient"
    )
    assert "sampling_gap_too_large" in negative_reason.evidence_ids
    assert cube.negative_assessments[-1].negative_ready is False


@pytest.mark.parametrize("policy_origin", ["claim", "question"])
def test_claim_and_question_measurement_policies_both_fail_closed(policy_origin: str) -> None:
    cube = _cube(question_id="q_root")
    inputs = _stop_inputs(
        cube,
        claim_measurement="required" if policy_origin == "claim" else "not_applicable",
        question_measurement="required" if policy_origin == "question" else "not_applicable",
    )
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "negative_coverage_insufficient" in decision.reason_codes
    negative_reason = next(
        item for item in decision.reasons if item.code == "negative_coverage_insufficient"
    )
    assert "measurement_required" in negative_reason.evidence_ids


def test_every_required_modality_and_question_claim_type_is_enforced() -> None:
    cube = _cube(question_id="q_root")
    inputs = _stop_inputs(cube, observation_kinds=("visual", "ocr"))
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "negative_coverage_insufficient" in decision.reason_codes
    assert any(not item.negative_ready for item in cube.negative_assessments)

    mismatched = _stop_inputs(_cube(question_id="q_root"), claim_types=("scene_attribute",))
    mismatch_decision = StopPolicy().evaluate(**mismatched)
    assert mismatch_decision.status == "partial"
    reason = next(
        item for item in mismatch_decision.reasons
        if item.code == "negative_coverage_insufficient"
    )
    assert "question_claim_policy_mismatch" in reason.evidence_ids


def test_partition_only_snapshot_cannot_promote_legacy_assessment_to_authority() -> None:
    cube = _cube(question_id="q_root")
    inputs = _stop_inputs(cube)
    record = cube.records[0]
    inputs["coverage_cube"] = {
        "coverage_cube_id": "cc_legacy",
        "investigation_id": "inv_case",
        "revision": 1,
        "as_of": T0.isoformat(),
        "observation_ids": ["obs_actual"],
        "partitions": {
            "inspected": [{
                "t_start": record.window.t_start,
                "t_end": record.window.t_end,
                "question_id": "q_root",
                "coverage_ids": ["cov_legacy"],
                "timestamps": [],
                "max_gap_s": None,
                "roi": record.roi.model_dump(mode="json"),
                "modality": "visual",
                "semantic_status": "succeeded",
                "measurement_validity": "not_applicable",
                "source_id": "video",
                "timebase_id": "tb_video",
                "timebase_version": "1",
            }],
            "measured": [],
            "sampled": [],
            "indexed": [],
            "failed": [],
            "unknown": [],
        },
        "failed_history": [],
        "negative_assessments": [_negative_assessment(allowed=True).model_dump(mode="json")],
    }
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "negative_coverage_insufficient" in decision.reason_codes
