"""043 T098: scoped incremental BUILD over CatalogStore and CoverageCube."""
from __future__ import annotations

import copy
import uuid
from datetime import UTC, datetime

import pytest

from panoptes.agent.session.build import SessionBuild, StageOutcome
from panoptes.catalog.incremental import CatalogIncremental, IncrementalRequest
from panoptes.catalog.quality import QualityCheck, gate
from panoptes.catalog.store import CatalogStore
from panoptes.evidence.coverage import CoverageCube, CoverageObservation
from panoptes.evidence.graph import MethodRef, ROI, Window
from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    SourceFrameLocator,
    SourceFrameLocatorManifest,
    TimingMethod,
    build_timing_evidence,
)

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
FP = {
    "source_id": "v_test",
    "content_hash": "a" * 64,
    "timebase_version": "decoded-pts@1",
    "index_version": "generation-1",
    "criteria_version": "criteria@1",
    "model_profile_id": "vision@1",
    "tool_versions": {
        "timebase": "decode@1",
        "shots": "shots@1",
        "detect": "detect@1",
        "tracks": "tracks@1",
        "semantic": "semantic@1",
        "ocr": "ocr@1",
        "asr": "asr@1",
    },
    "prompt_version": "prompt@1",
}
FULL = ROI(kind="full_frame", coordinate_space="not_applicable")
BOX = ROI(
    kind="bounding_box",
    coordinate_space="normalized_xyxy",
    bbox=[0.1, 0.1, 0.4, 0.4],
)


def _quality() -> dict:
    return gate([
        QualityCheck(
            name="actual_scoped_output",
            ok=True,
            value=1.0,
            threshold=1.0,
            unit="ratio",
            note_zh="局部阶段输出与实际源帧已核对。",
            note_en="The scoped stage output and actual source frames were checked.",
        ),
    ]).to_dict()


def _frame(t: float) -> SourceFrameLocator:
    ticks = int(t * 1000)
    index = int(t)
    return SourceFrameLocator(
        source_id="v_test",
        stream_index=0,
        timebase_id="tb_test",
        timebase_version="decoded-pts@1",
        presentation_index=index,
        decode_index=index,
        pts_ticks=ticks,
        codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
        source_start_pts_ticks=0,
        pts_time_s=t,
        normalized_t_s=t,
        frame_artifact_ref=ArtifactRef(
            artifact_id=f"art_frame_{index}",
            kind="source_frame",
            sha256="b" * 64,
        ),
        decode_status="decoded",
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    )


def _manifest() -> SourceFrameLocatorManifest:
    frames = [_frame(float(index)) for index in range(13)]
    artifact = ArtifactRef(artifact_id="art_frames", kind="frame_manifest", sha256="c" * 64)
    return SourceFrameLocatorManifest(
        timing=build_timing_evidence(
            timing_id="tim_test",
            frames=frames,
            frame_manifest_ref=artifact,
            method=TimingMethod(
                capability_id="media.decode",
                capability_version="1",
                parameters_hash="decode-params@1",
            ),
            origin="independent_decoder",
            fps_mode="vfr",
        ),
        frames=frames,
    )


def _window(start: float, end: float) -> Window:
    return Window(
        t_start=start,
        t_end=end,
        timebase_id="tb_test",
        timebase_version="decoded-pts@1",
    )


def _request(
    *,
    start: float = 0.0,
    end: float = 4.0,
    rois: tuple[ROI, ...] = (FULL,),
    modalities: tuple[str, ...] = ("visual",),
    entity_ids: tuple[str, ...] = (),
    fingerprint=None,
) -> IncrementalRequest:
    return IncrementalRequest(
        investigation_id="inv_test",
        source_id="v_test",
        question_id="q_root",
        window=_window(start, end),
        rois=rois,
        modalities=modalities,
        entity_ids=entity_ids,
        fingerprint=copy.deepcopy(fingerprint or FP),
    )


def _coverage(gap: dict, coverage_id: str) -> CoverageObservation:
    start = float(gap["window"]["t_start"])
    end = float(gap["window"]["t_end"])
    modality = gap["modality"]
    observation_id = "obs_" + coverage_id.removeprefix("cov_")
    frame = _frame(start)
    return CoverageObservation.model_validate({
        "coverage_id": coverage_id,
        "investigation_id": "inv_test",
        "tenant_id": "tenant_test",
        "user_id": "user_test",
        "working_set_revision": 1,
        "question_id": "q_root",
        "observation_ids": [observation_id],
        "tool_invocation_id": None,
        "source_id": "v_test",
        "timebase_id": "tb_test",
        "window": gap["window"],
        "timestamps": [{
            "t": start,
            "frame_no": int(start),
            "observation_id": observation_id,
            "source_frame": frame.model_dump(mode="json"),
        }],
        "max_gap_s": end - start,
        "roi": gap["roi"],
        "modality": modality,
        "method": MethodRef(
            capability_id="catalog.semantic" if modality == "visual" else f"catalog.{modality}",
            capability_version="1",
            provider_id="test",
            provider_version="1",
            parameters_hash="test-params@1",
        ).model_dump(mode="json"),
        "partition": "inspected" if modality == "visual" else "indexed",
        "semantic_status": "succeeded" if modality == "visual" else "not_applicable",
        "semantic_failure_code": None,
        "measurement_validity": "not_applicable",
        "measurement_ids": [],
        "control": {
            "status": "not_required",
            "control_id": None,
            "evidence_ids": [],
            "reason_code": None,
        },
        "record_status": "committed",
        "revision": 1,
        "supersedes": [],
        "as_of": NOW,
        "created_at": NOW,
        "derivation": "tool_result",
    })


def _engine(tmp_path, handlers=None, *, cube=None):
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    cube = cube or CoverageCube(coverage_cube_id="cc_test", investigation_id="inv_test")
    calls = []
    outcomes = []

    def handler(context):
        gap = context.scope["gaps"][0]
        assert context.scope["current_gap_id"] == gap["unit_id"]
        calls.append((context.stage, gap))
        outcome = StageOutcome(
            quality=_quality(),
            source_frame_manifest=_manifest() if context.stage == "timebase" else None,
        )
        if handlers is not None:
            outcome = handlers(context, outcome)
        outcomes.append(outcome)
        return outcome

    builder = SessionBuild(
        store,
        handlers={name: handler for name in (
            "timebase", "shots", "detect", "tracks", "semantic", "ocr", "asr", "embed",
        )},
        coverage_cube=cube,
    )
    engine = CatalogIncremental(
        store=store,
        coverage_cube=cube,
        builder=builder,
        source_frame_manifest=_manifest(),
    )
    return engine, builder, cube, calls, outcomes


def _covering_handler(context, outcome, *, fail=None, counter=None):
    gap = context.scope["gaps"][0]
    terminal = {"visual": "semantic", "ocr": "ocr", "asr": "asr", "audio": "asr"}.get(gap["modality"])
    if context.stage != terminal:
        return outcome
    if fail is not None and fail(context):
        raise RuntimeError("injected scoped failure")
    if counter is not None:
        counter[0] += 1
        suffix = str(counter[0])
    else:
        suffix = uuid.uuid4().hex
    coverage = _coverage(gap, f"cov_result_{suffix}")
    return StageOutcome(
        quality=outcome.quality,
        source_frame_manifest=outcome.source_frame_manifest,
        coverage=(coverage,),
    )


def test_missing_window_is_the_only_gap_and_uses_measured_source_frames(tmp_path) -> None:
    engine, _builder, _cube, calls, _outcomes = _engine(
        tmp_path,
        handlers=lambda context, outcome: _covering_handler(context, outcome),
    )
    seeded = engine.execute(_request(start=0.0, end=4.0), build_id="build_seed")
    assert seeded["status"] == "ready"
    calls.clear()

    plan = engine.plan(_request(start=0.0, end=10.0))
    assert plan.full_build is False
    assert [(gap["window"]["t_start"], gap["window"]["t_end"]) for gap in plan.gaps] == [(4.0, 10.0)]
    assert [(item["window"]["t_start"], item["window"]["t_end"]) for item in plan.reused] == [(0.0, 4.0)]
    gap = plan.gaps[0]
    assert [frame["normalized_t_s"] for frame in gap["source_frames"]] == [4.0, 5.0, 6.0, 7.0, 8.0, 9.0]
    assert all(frame["clock_source"] == "decoded_pts" for frame in gap["source_frames"])

    result = engine.execute(_request(start=0.0, end=10.0), build_id="build_missing_window")
    assert result["status"] == "ready"
    assert result["full_build"] is False
    assert calls
    assert {gap["window"]["t_start"] for _stage, gap in calls} == {4.0}
    assert {gap["window"]["t_end"] for _stage, gap in calls} == {10.0}


def test_roi_entity_and_modality_fail_independently_without_full_film_coverage(tmp_path) -> None:
    def fail_ent_1(context):
        gap = context.scope["gaps"][0]
        return gap["modality"] == "visual" and gap["entity_ids"] == ["ent_1"]

    engine, _builder, cube, calls, _outcomes = _engine(
        tmp_path,
        handlers=lambda context, outcome: _covering_handler(
            context,
            outcome,
            fail=fail_ent_1,
        ),
    )
    request = _request(
        start=2.0,
        end=4.0,
        rois=(BOX,),
        modalities=("visual", "asr"),
        entity_ids=("ent_1", "ent_2"),
    )
    result = engine.execute(request, build_id="build_partial_scopes")
    assert result["status"] == "partial"
    assert result["reason_code"] == "incremental_partial"
    assert result["build"]["failed_units"]

    current = engine.plan(request)
    remaining = {(gap["modality"], tuple(gap["entity_ids"])) for gap in current.gaps}
    assert remaining == {("visual", ("ent_1",))}
    assert {("visual", ("ent_2",)), ("asr", ("ent_1",)), ("asr", ("ent_2",))} == {
        (item["modality"], tuple(item["entity_ids"])) for item in current.reused
    }
    assert all(gap["window"]["t_start"] == 2.0 and gap["window"]["t_end"] == 4.0 for _stage, gap in calls)
    assert all(gap["roi"]["kind"] == "bounding_box" for _stage, gap in calls if gap["modality"] == "visual")
    assert all(gap["roi"]["kind"] == "not_applicable" for _stage, gap in calls if gap["modality"] == "asr")

    # A failed ent_1/ROI is not promoted to ent_3, another ROI, OCR, or whole-film coverage.
    other = engine.plan(_request(
        start=0.0,
        end=10.0,
        rois=(FULL, BOX),
        modalities=("visual", "ocr"),
        entity_ids=("ent_3",),
        fingerprint=FP,
    ))
    assert other.gaps
    assert len(cube.records) == 3  # ent_2 visual + two ASR scopes; ent_1 visual has no success coverage


def test_withdrawal_reopens_only_the_withdrawn_roi_entity(tmp_path) -> None:
    engine, _builder, cube, calls, _outcomes = _engine(
        tmp_path,
        handlers=lambda context, outcome: _covering_handler(context, outcome),
    )
    request = _request(start=0.0, end=2.0, rois=(BOX,), entity_ids=("ent_1", "ent_2"))
    first = engine.execute(request, build_id="build_before_withdrawal")
    assert first["status"] == "ready"
    ent_1 = next(item for item in cube.records if item.roi.target_entity_ids == ["ent_1"])
    cube.compensate_failure(
        ent_1.coverage_id,
        coverage_id="cov_withdraw_ent_1",
        failure_code="evidence_withdrawn",
        as_of=NOW,
        rollback="unknown",
    )
    calls.clear()

    plan = engine.plan(request)
    assert [(gap["entity_ids"], gap["reason_code"]) for gap in plan.gaps] == [
        (["ent_1"], "coverage_withdrawn"),
    ]
    assert [item["entity_ids"] for item in plan.reused] == [["ent_2"]]

    retried = engine.execute(request, build_id="build_after_withdrawal")
    assert retried["status"] == "ready"
    assert calls
    assert {tuple(gap["entity_ids"]) for _stage, gap in calls} == {("ent_1",)}
    assert not any("ent_2" in gap["entity_ids"] for _stage, gap in calls)


def test_generation_change_is_mismatch_and_recomputes_only_the_requested_window(tmp_path) -> None:
    engine, _builder, _cube, calls, _outcomes = _engine(
        tmp_path,
        handlers=lambda context, outcome: _covering_handler(context, outcome),
    )
    request = _request(start=4.0, end=6.0)
    assert engine.execute(request, build_id="build_generation_1")["status"] == "ready"
    calls.clear()
    next_fp = {**FP, "index_version": "generation-2", "prompt_version": "prompt@2"}
    changed = _request(start=4.0, end=6.0, fingerprint=next_fp)

    plan = engine.plan(changed)
    assert len(plan.gaps) == 1
    assert plan.gaps[0]["window"]["t_start"] == 4.0
    assert plan.gaps[0]["window"]["t_end"] == 6.0
    assert plan.gaps[0]["stage_states"]["semantic"]["status"] == "mismatch"
    result = engine.execute(changed, build_id="build_generation_2")
    assert result["status"] == "ready"
    assert calls
    assert {gap["window"]["t_start"] for _stage, gap in calls} == {4.0}
    assert {gap["window"]["t_end"] for _stage, gap in calls} == {6.0}


def test_ready_mismatch_stale_and_repeat_hit_are_explicit(tmp_path) -> None:
    engine, builder, _cube, calls, _outcomes = _engine(
        tmp_path,
        handlers=lambda context, outcome: _covering_handler(context, outcome),
    )
    request = _request(start=0.0, end=2.0)
    initial_plan = engine.plan(request)
    gap = initial_plan.gaps[0]
    assert engine.execute(request, build_id="build_repeat")["status"] == "ready"
    before = list(calls)

    repeated = engine.execute(request, build_id="build_repeat_ignored_on_hit")
    assert repeated["status"] == "reused"
    assert repeated["build"] is None
    assert calls == before
    assert engine.stage_state(gap, "semantic", fingerprint=FP).status == "ready"
    changed = engine.stage_state(gap, "semantic", fingerprint={**FP, "prompt_version": "prompt@2"})
    assert changed.status == "mismatch"
    assert changed.reason_code == "stage_fingerprint_mismatch"

    builder.store.invalidate("semantic", "manual_generation_invalidation")
    stale = engine.stage_state(gap, "semantic", fingerprint=FP)
    assert stale.status == "stale"
    assert stale.reason_code == "stage_stale"
    assert engine.stage_state(gap, "semantic", fingerprint=FP).reusable is False


def test_cancel_resume_does_not_recompute_completed_roi_entity(tmp_path) -> None:
    holder = {}
    attempts = []

    def cancel_second(context, outcome):
        gap = context.scope["gaps"][0]
        if context.stage == "semantic":
            attempts.append(tuple(gap["entity_ids"]))
            if gap["entity_ids"] == ["ent_2"] and attempts.count(("ent_2",)) == 1:
                holder["builder"].cancel("build_cancel_incremental")
        return _covering_handler(context, outcome)

    engine, builder, _cube, calls, _outcomes = _engine(tmp_path, handlers=cancel_second)
    holder["builder"] = builder
    request = _request(start=0.0, end=2.0, rois=(BOX,), entity_ids=("ent_1", "ent_2"))
    cancelled = engine.execute(request, build_id="build_cancel_incremental")
    assert cancelled["status"] == "cancelled"
    assert cancelled["build"]["completed_units"]
    assert attempts == [("ent_1",), ("ent_2",)]
    before = list(calls)

    # Simulate a worker restart: only the cancelled ent_2 semantic unit may run again.
    restarted, restarted_builder, _cube, resumed_calls, _outcomes = _engine(
        tmp_path,
        handlers=cancel_second,
        cube=_cube,
    )
    holder["builder"] = restarted_builder
    resumed = restarted.execute(
        request,
        build_id="build_cancel_incremental",
        resume=True,
    )
    assert resumed["status"] == "ready"
    assert [tuple(gap["entity_ids"]) for stage, gap in resumed_calls if stage == "semantic"] == [("ent_2",)]
    assert not any(gap["entity_ids"] == ["ent_1"] for _stage, gap in resumed_calls)
    assert len(before) > len(resumed_calls)
    assert attempts == [("ent_1",), ("ent_2",), ("ent_2",)]

    hit_calls = list(resumed_calls)
    assert restarted.execute(request)["status"] == "reused"
    assert resumed_calls == hit_calls
    assert restarted_builder.status("build_cancel_incremental")["status"] == "ready"


def test_source_frames_are_read_back_from_catalog_timebase_checkpoint(tmp_path) -> None:
    engine, builder, cube, _calls, _outcomes = _engine(
        tmp_path,
        handlers=lambda context, outcome: _covering_handler(context, outcome),
    )
    request = _request(start=0.0, end=2.0)
    assert engine.execute(request, build_id="build_frame_checkpoint")["status"] == "ready"
    coverage = cube.records[0]
    cube.compensate_failure(
        coverage.coverage_id,
        coverage_id="cov_withdraw_frame_checkpoint",
        failure_code="evidence_withdrawn",
        as_of=NOW,
        rollback="unknown",
    )

    # No manifest/provider is supplied on this read-only replan.
    detached = CatalogIncremental(store=builder.store, coverage_cube=cube)
    plan = detached.plan(request)
    assert len(plan.gaps) == 1
    assert [frame["normalized_t_s"] for frame in plan.gaps[0]["source_frames"]] == [0.0, 1.0]
    assert plan.gaps[0]["source_frame_refs"][0]["pts_ticks"] == 0


def test_execute_without_builder_is_blocked_not_a_full_build(tmp_path) -> None:
    store = CatalogStore(tmp_path / "empty", video_id="v_test")
    cube = CoverageCube(coverage_cube_id="cc_test", investigation_id="inv_test")
    engine = CatalogIncremental(store=store, coverage_cube=cube)
    result = engine.execute(_request())
    assert result["status"] == "blocked"
    assert result["reason_code"] == "catalog_builder_unavailable"
    assert result["full_build"] is False
    with pytest.raises(ValueError, match="non-empty"):
        _request(start=2.0, end=2.0)


def test_t174_indexed_only_and_measurement_policy_filter_reuse(tmp_path) -> None:
    """T174 反例：仅有 indexed 不得抵消语义缺口；需测量 Claim 不得仅用 inspected 扣减。"""
    engine, builder, cube, _calls, _outcomes = _engine(
        tmp_path,
        handlers=lambda context, outcome: _covering_handler(context, outcome),
    )
    seeded = engine.execute(_request(start=0.0, end=2.0), build_id="build_seed_inspected")
    assert seeded["status"] == "ready"

    # Inject indexed-only coverage on 2.0..4.0 under the same fingerprint and question_id.
    gap_2_4 = _request(start=2.0, end=4.0).to_dict()
    indexed_gap = {"window": gap_2_4["window"], "roi": FULL.model_dump(mode="json"), "modality": "visual"}
    indexed_cov = _coverage(indexed_gap, "cov_indexed_only").model_copy(update={
        "partition": "indexed",
        "semantic_status": "not_applicable",
    })
    cube.append(indexed_cov)

    plan = engine.plan(_request(start=2.0, end=4.0))
    assert len(plan.gaps) == 1
    assert plan.reused == ()
    assert plan.gaps[0]["reason_code"] == "indexed_insufficient_for_semantic_reuse"

    # 0.0..2.0 has inspected/succeeded -> satisfies scene_attribute, fails mechanism (measurement required).
    scene_plan = engine.plan(_request(start=0.0, end=2.0))
    assert scene_plan.gaps == ()
    assert scene_plan.reused[0]["partition"] == "inspected"
    assert scene_plan.reused[0]["evidence_level"] == "visual_inspected"

    meas_req = IncrementalRequest(
        investigation_id="inv_test",
        source_id="v_test",
        question_id="q_root",
        window=_window(0.0, 2.0),
        rois=(FULL,),
        modalities=("visual",),
        fingerprint=copy.deepcopy(FP),
        claim_type="mechanism",
    )
    mech_plan = engine.plan(meas_req)
    assert len(mech_plan.gaps) == 1
    assert mech_plan.gaps[0]["reason_code"] == "measurement_required_for_claim_policy"
