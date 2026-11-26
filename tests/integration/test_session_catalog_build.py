"""043 US4 integration: BUILD -> incremental QUERY -> follow-up reuse."""
from __future__ import annotations

from datetime import UTC, datetime

from panoptes.agent.session.build import SessionBuild, StageOutcome
from panoptes.agent.session.incremental import IncrementalQuery, QueryScope
from panoptes.agent.session.reuse import ReuseResult
from panoptes.agent.session.store import InvestigationSessionStore
from panoptes.catalog.quality import QualityCheck, gate
from panoptes.catalog.store import CatalogStore
from panoptes.evidence.coverage import CoverageCube, CoverageObservation
from panoptes.evidence.graph import MethodRef, ROI, Window
from panoptes.platform.db import Database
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
    "tool_versions": {"timebase": "decode@1", "shots": "shots@1", "semantic": "semantic@1", "asr": "asr@1"},
    "prompt_version": "prompt@1",
}


def _quality() -> dict:
    return gate([
        QualityCheck(
            name="actual_stage_output",
            ok=True,
            value=1.0,
            threshold=1.0,
            unit="ratio",
            note_zh="阶段输出含可核对来源。",
            note_en="The stage output has verifiable source references.",
        ),
    ]).to_dict()


def _manifest() -> SourceFrameLocatorManifest:
    artifact = ArtifactRef(artifact_id="art_frames", kind="frame_manifest", sha256="b" * 64)
    frames = [
        SourceFrameLocator(
            source_id="v_test",
            stream_index=0,
            timebase_id="tb_test",
            timebase_version="decoded-pts@1",
            presentation_index=index,
            decode_index=index,
            pts_ticks=pts,
            codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
            source_start_pts_ticks=0,
            pts_time_s=pts / 1000,
            normalized_t_s=pts / 1000,
            frame_artifact_ref=artifact,
            decode_status="decoded",
            clock_source="decoded_pts",
            calibration_ref=None,
            estimated=False,
            estimation_reason=None,
            boundary_eligible=True,
        )
        for index, pts in enumerate((0, 500))
    ]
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


def _coverage(*, coverage_id: str, start: float, end: float, roi: ROI | None = None, modality: str = "visual") -> CoverageObservation:
    observation_id = "obs_" + coverage_id.removeprefix("cov_")
    frame = SourceFrameLocator(
        source_id="v_test",
        stream_index=0,
        timebase_id="tb_test",
        timebase_version="decoded-pts@1",
        presentation_index=int(start * 2),
        decode_index=int(start * 2),
        pts_ticks=int(start * 1000),
        codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
        source_start_pts_ticks=0,
        pts_time_s=start,
        normalized_t_s=start,
        frame_artifact_ref=ArtifactRef(artifact_id=f"art_frame_{int(start * 2)}", kind="source_frame", sha256="b" * 64),
        decode_status="decoded",
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    )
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
        "window": {
            "t_start": start,
            "t_end": end,
            "timebase_id": "tb_test",
            "timebase_version": "decoded-pts@1",
        },
        "timestamps": [{
            "t": start,
            "frame_no": int(start * 2),
            "observation_id": observation_id,
            "source_frame": frame.model_dump(mode="json"),
        }],
        "max_gap_s": end - start,
        "roi": (roi or ROI(kind="full_frame", coordinate_space="not_applicable")).model_dump(mode="json"),
        "modality": modality,
        "method": {
            "capability_id": "catalog.semantic" if modality == "visual" else "catalog.asr",
            "capability_version": "1",
            "provider_id": "test",
            "provider_version": "1",
            "parameters_hash": "test-params@1",
        },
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


def _scope(*, end: float = 10.0, rois=None, modalities=("visual",), entity_ids=()) -> QueryScope:
    return QueryScope(
        source_id="v_test",
        question_id="q_root",
        question="描述这段窗口",
        method="semantic",
        investigation_id="inv_test",
        window=Window(
            t_start=0.0,
            t_end=end,
            timebase_id="tb_test",
            timebase_version="decoded-pts@1",
        ),
        rois=rois or (ROI(kind="full_frame", coordinate_space="not_applicable"),),
        modalities=modalities,
        entity_ids=entity_ids,
    )


def test_build_then_query_only_fills_missing_window_and_match_skips_followup(tmp_path) -> None:
    cube = CoverageCube(coverage_cube_id="cc_test", investigation_id="inv_test")
    cube.append(_coverage(coverage_id="cov_existing", start=0.0, end=5.0))
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    calls = []

    def handler(context):
        calls.append((context.stage, context.scope["gaps"]))
        return StageOutcome(
            quality=_quality(),
            source_frame_manifest=_manifest() if context.stage == "timebase" else None,
            coverage=(_coverage(
                coverage_id="cov_incremental",
                start=5.0,
                end=10.0,
            ),) if context.stage == "semantic" else (),
        )

    builder = SessionBuild(store, handlers={
        "timebase": handler,
        "shots": handler,
        "semantic": handler,
    }, coverage_cube=cube)
    engine = IncrementalQuery(builder=builder, coverage_cube=cube, fingerprint=FP)
    answers = []
    first = engine.execute(
        _scope(),
        answer=lambda context: answers.append(context) or {
            "answer": "indexed result",
            "model_free_text": "unverified model draft",
        },
    )
    assert first["status"] == "answered"
    assert first["incremental"]["full_build"] is False
    assert first["incremental"]["reused"][0]["window"]["t_end"] == 5.0
    assert first["incremental"]["gaps"] == []
    assert first["build"]["status"] == "ready"
    assert [name for name, _ in calls] == ["timebase", "shots", "semantic"]
    assert all(gap[0]["window"]["t_start"] == 5.0 and gap[0]["window"]["t_end"] == 10.0 for _, gap in calls)
    assert first["compact_declared"] is True
    assert first["model_free_text"]["present"] is True
    assert first["model_free_text"]["authority"] == "unverified_model_text"
    assert first["cost"]["status"] == "unknown"
    assert first["cost"]["usage"]["model_calls"] is None

    # The BUILD-added coverage is visible to the follow-up planner.  An EvidenceUnit
    # match bypasses the planner, media, model and answer synthesis altogether.
    plan = engine.plan(_scope())
    assert plan.gaps == ()
    calls_before = list(calls)
    reused = ReuseResult.match(
        unit={"unit_id": "eu_followup", "answer": {"zh": "复用", "en": "reuse", "kind": "text"}},
        value={"zh": "复用", "en": "reuse", "kind": "text"},
    )
    followup = engine.execute(
        _scope(),
        reuse=lambda _scope: reused,
        answer=lambda _context: (_ for _ in ()).throw(AssertionError("match must skip answer/model")),
    )
    assert followup["status"] == "reused"
    assert followup["build"] is None
    assert followup["media_recomputed"] is False
    assert followup["model_recomputed"] is False
    assert calls == calls_before


def test_roi_entity_and_modality_have_independent_gap_keys(tmp_path) -> None:
    cube = CoverageCube(coverage_cube_id="cc_test", investigation_id="inv_test")
    cube.append(_coverage(coverage_id="cov_full_visual", start=0.0, end=10.0))
    engine = IncrementalQuery(builder=SessionBuild(CatalogStore(tmp_path / "catalog", video_id="v_test")), coverage_cube=cube, fingerprint=FP)
    roi = ROI(
        kind="bounding_box",
        coordinate_space="normalized_xyxy",
        bbox=[0.1, 0.1, 0.4, 0.4],
        target_entity_ids=["ent_1"],
    )
    plan = engine.plan(_scope(
        rois=(ROI(kind="full_frame", coordinate_space="not_applicable"), roi),
        modalities=("visual", "asr"),
    ))
    assert len(plan.gaps) == 2
    assert {(gap["modality"], gap["roi"]["kind"]) for gap in plan.gaps} == {
        ("visual", "bounding_box"),
        ("asr", "not_applicable"),
    }
    assert plan.full_build is False
    assert plan.reused, "covered full-frame visual scope must not be rebuilt"
    visual_gap = next(gap for gap in plan.gaps if gap["modality"] == "visual")
    assert visual_gap["entity_ids"] == ["ent_1"]
    assert "detect" in visual_gap["stages"]
    assert "tracks" in visual_gap["stages"]


def test_failed_and_indexed_only_coverage_remain_semantic_gaps(tmp_path) -> None:
    cube = CoverageCube(coverage_cube_id="cc_test", investigation_id="inv_test")
    failed = _coverage(coverage_id="cov_failed", start=0.0, end=5.0).model_copy(update={
        "partition": "failed",
        "semantic_status": "failed",
        "semantic_failure_code": "vision_failed",
        "measurement_validity": "unknown",
    })
    indexed = _coverage(coverage_id="cov_indexed", start=5.0, end=10.0).model_copy(update={
        "partition": "indexed",
        "semantic_status": "not_applicable",
    })
    cube.append(failed)
    cube.append(indexed)
    engine = IncrementalQuery(builder=SessionBuild(CatalogStore(tmp_path / "catalog", video_id="v_test")), coverage_cube=cube, fingerprint=FP)
    plan = engine.plan(_scope(end=10.0))
    assert [(gap["window"]["t_start"], gap["window"]["t_end"]) for gap in plan.gaps] == [
        (0.0, 10.0),
    ]
    assert plan.gaps[0]["reason_code"] == "indexed_insufficient_for_semantic_reuse"
    assert plan.reused == ()


def test_session_head_cas_fences_late_stage_and_same_session_resumes(tmp_path) -> None:
    db = Database(tmp_path / "session.db")
    sessions = InvestigationSessionStore(db, tenant_id="tenant_test", user_id="user_test")
    sessions.create_session(
        investigation_id="inv_build",
        trace_id="trc_build",
        run_id="run_build",
        video_id="v_test",
    )
    calls = []

    def timebase(_context):
        calls.append("timebase")
        if len(calls) == 1:
            head = sessions.get_session("inv_build")
            sessions.update_session_head(
                "inv_build",
                expected_revision=head["revision"],
                question_zh="更新后的追问",
            )
        return StageOutcome(quality=_quality(), source_frame_manifest=_manifest())

    builder = SessionBuild(
        CatalogStore(tmp_path / "catalog", video_id="v_test"),
        handlers={"timebase": timebase},
        session_store=sessions,
    )
    builder.enqueue(
        investigation_id="inv_build",
        source_id="v_test",
        fingerprint=FP,
        stages=("timebase",),
        build_id="build_session_cas",
    )
    late = builder.run("build_session_cas")
    assert late["status"] == "building"
    assert late["late_rejections"][-1]["reason_code"] == "session_revision_conflict"
    assert builder.store.stage("timebase").status.value != "ready"
    assert sessions.get_session("inv_build")["question_zh"] == "更新后的追问"

    resumed = builder.run("build_session_cas")
    assert resumed["status"] == "ready"
    assert calls == ["timebase", "timebase"]
    head = sessions.get_session("inv_build")
    assert head["question_zh"] == "更新后的追问"
    assert head["job_id"] == "build_session_cas"
    assert head["status"] == "queued"
