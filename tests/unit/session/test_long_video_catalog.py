"""043 T116-T118 long-video mechanisms with injected, deterministic chunks.

The 1800-second source is a timeline fixture, not a real 30-minute benchmark.  No
wall-clock, recall or real-media performance claim is made by these tests.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from panoptes.agent.session.build import StageOutcome
from panoptes.catalog.incremental import CatalogIncremental, IncrementalRequest, per_second_coverage
from panoptes.catalog.long_video import LongVideoCatalog, LongVideoError
from panoptes.catalog.quality import QualityCheck, gate
from panoptes.catalog.store import CatalogStore
from panoptes.evidence.coverage import CoverageObservation
from panoptes.evidence.graph import MethodRef, ROI, Window
from panoptes.media.long_video import (
    LongVideoSource,
    chunk_source,
    source_fingerprint,
)
from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    SourceFrameLocator,
    SourceFrameLocatorManifest,
    TimingMethod,
    build_timing_evidence,
)

NOW = datetime(2026, 11, 17, 0, 0, tzinfo=UTC)
FULL = ROI(kind="full_frame", coordinate_space="not_applicable")
STAGES = ("timebase", "shots", "semantic")


def long_source() -> LongVideoSource:
    return LongVideoSource(
        source_id="v_long",
        content_hash="a" * 64,
        duration_s=1800.0,
        timebase_id="tb_long",
        timebase_version="decoded-pts@1",
        duration_origin="injected_simulation",
    )


def fingerprint(source: LongVideoSource | None = None) -> dict:
    return source_fingerprint(
        source or long_source(),
        index_version="generation-1",
        criteria_version="criteria@1",
        model_profile_id="offline-deterministic@1",
        tool_versions={
            "timebase": "decode@1",
            "shots": "shots@1",
            "semantic": "semantic@1",
        },
        prompt_version="prompt@1",
    )


def quality() -> dict:
    return gate([
        QualityCheck(
            name="actual_scoped_output",
            ok=True,
            value=1.0,
            threshold=1.0,
            unit="ratio",
            note_zh="分片阶段输出与实际来源引用已核对。",
            note_en="The chunk stage output and actual source references were checked.",
        ),
    ]).to_dict()


def frame_at(t: float) -> SourceFrameLocator:
    ticks = int(round(t * 1000))
    return SourceFrameLocator(
        source_id="v_long",
        stream_index=0,
        timebase_id="tb_long",
        timebase_version="decoded-pts@1",
        presentation_index=ticks,
        decode_index=ticks,
        pts_ticks=ticks,
        codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
        source_start_pts_ticks=0,
        pts_time_s=ticks / 1000,
        normalized_t_s=ticks / 1000,
        frame_artifact_ref=ArtifactRef(
            artifact_id=f"art_frame_{ticks}",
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


def manifest_for(start: float, end: float) -> SourceFrameLocatorManifest:
    points = [start]
    if end - start > 1:
        points.append(start + 1.0)
    frames = [frame_at(value) for value in points]
    return SourceFrameLocatorManifest(
        timing=build_timing_evidence(
            timing_id=f"tim_long_{int(start * 1000)}",
            frames=frames,
            frame_manifest_ref=ArtifactRef(
                artifact_id=f"art_manifest_{int(start * 1000)}",
                kind="frame_manifest",
                sha256="c" * 64,
            ),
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


def coverage_for(gap: dict) -> CoverageObservation:
    window = gap["window"]
    start = float(window["t_start"])
    end = float(window["t_end"])
    suffix = gap["unit_id"].removeprefix("gap_")
    point = frame_at(start)
    return CoverageObservation.model_validate({
        "coverage_id": f"cov_{suffix}",
        "investigation_id": gap.get("investigation_id", "inv_long"),
        "tenant_id": "tenant_test",
        "user_id": "user_test",
        "working_set_revision": 1,
        "question_id": gap["question_id"],
        "observation_ids": [f"obs_{suffix}"],
        "tool_invocation_id": None,
        "source_id": "v_long",
        "timebase_id": "tb_long",
        "window": window,
        "timestamps": [{
            "t": start,
            "frame_no": int(start * 1000),
            "observation_id": f"obs_{suffix}",
            "source_frame": point.model_dump(mode="json"),
        }],
        "max_gap_s": end - start,
        "roi": gap["roi"],
        "modality": gap["modality"],
        "method": MethodRef(
            capability_id="catalog.semantic",
            capability_version="1",
            provider_id="offline.fixture",
            provider_version="1",
            parameters_hash="test-params@1",
        ).model_dump(mode="json"),
        "partition": "indexed" if gap["question_id"] == "q_root" else "inspected",
        "semantic_status": "not_applicable" if gap["question_id"] == "q_root" else "succeeded",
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


class FakeStages:
    def __init__(self) -> None:
        self.calls: list[tuple[str, float, str]] = []
        self.fail_once: set[tuple[str, float]] = set()
        self.cancel_hook = None

    @property
    def handlers(self) -> dict[str, object]:
        return {name: self for name in STAGES}

    def __call__(self, context) -> StageOutcome:
        gap = context.scope["gaps"][0]
        start = float(gap["window"]["t_start"])
        end = float(gap["window"]["t_end"])
        self.calls.append((context.stage, start, gap["question_id"]))
        key = (context.stage, start)
        if key in self.fail_once:
            self.fail_once.remove(key)
            raise RuntimeError("injected chunk-stage failure")
        if self.cancel_hook is not None:
            self.cancel_hook(context)
        outcome = StageOutcome(
            quality=quality(),
            source_frame_manifest=manifest_for(start, end) if context.stage == "timebase" else None,
            checkpoint={"chunk_start": start, "stage": context.stage},
        )
        if context.stage == "semantic":
            outcome = StageOutcome(
                quality=outcome.quality,
                coverage=(coverage_for(gap),),
                checkpoint=outcome.checkpoint,
            )
        return outcome


def make_catalog(root: Path, fake: FakeStages, *, source: LongVideoSource | None = None) -> LongVideoCatalog:
    return LongVideoCatalog(
        CatalogStore(root, video_id="v_long"),
        investigation_id="inv_long",
        source=source,
        handlers=fake.handlers,
        tenant_id="tenant_test",
        user_id="user_test",
    )


def enqueue(catalog: LongVideoCatalog, build_id: str, *, source: LongVideoSource | None = None) -> dict:
    selected = source or long_source()
    return catalog.enqueue(
        source=selected,
        fingerprint=fingerprint(selected),
        stages=STAGES,
        chunk_s=600.0,
        question_id="q_root",
        build_id=build_id,
    )


def request(start: float, end: float, *, question_id: str = "q_detail") -> IncrementalRequest:
    return IncrementalRequest(
        investigation_id="inv_long",
        source_id="v_long",
        question_id=question_id,
        question="offline scoped query",
        window=Window(
            t_start=start,
            t_end=end,
            timebase_id="tb_long",
            timebase_version="decoded-pts@1",
        ),
        rois=(FULL,),
        modalities=("visual",),
        fingerprint=fingerprint(),
    )


def test_chunk_plan_is_contiguous_hash_bound_and_not_a_real_benchmark() -> None:
    source = long_source()
    chunks = chunk_source(source, chunk_s=600.0)
    assert [chunk.index for chunk in chunks] == [0, 1, 2]
    assert [(chunk.window.t_start, chunk.window.t_end) for chunk in chunks] == [
        (0.0, 600.0), (600.0, 1200.0), (1200.0, 1800.0),
    ]
    assert chunks[0].content_hash == "a" * 64
    assert chunks[0].chunk_id != chunk_source(replace(source, content_hash="b" * 64), chunk_s=600.0)[0].chunk_id
    assert source.validation_gate["status"] == "not_run"
    assert source.validation_gate["performance_claim"] == "not_established"
    with pytest.raises(LongVideoError, match="long_video_duration_out_of_scope"):
        replace(source, duration_s=1799.0)
    with pytest.raises(LongVideoError, match="long_video_duration_out_of_scope"):
        replace(source, duration_s=7201.0)


def test_cancel_resume_restart_preserves_checkpoints_and_late_result_isolated(tmp_path) -> None:
    fake = FakeStages()
    holder = {"cancelled_once": False}

    def cancel_second_semantic(context) -> None:
        gap = context.scope["gaps"][0]
        if (
            context.stage == "semantic"
            and float(gap["window"]["t_start"]) == 600.0
            and not holder["cancelled_once"]
        ):
            holder["cancelled_once"] = True
            holder["catalog"].cancel("build_cancel")

    fake.cancel_hook = cancel_second_semantic
    catalog = make_catalog(tmp_path / "catalog", fake)
    holder["catalog"] = catalog
    enqueue(catalog, "build_cancel")
    cancelled = catalog.run("build_cancel")
    assert cancelled["status"] == "cancelled"
    assert cancelled["completed_chunks"] == [cancelled["chunks"][0]["chunk_id"]]
    assert cancelled["chunks"][1]["late_rejections"]
    assert not any(record.window.t_start == 600.0 for record in catalog.coverage_cube.records)
    first_calls = list(fake.calls)

    restarted = make_catalog(tmp_path / "catalog", fake)
    holder["catalog"] = restarted
    resumed = restarted.resume("build_cancel")
    assert resumed["status"] == "ready"
    assert len(resumed["completed_chunks"]) == 3
    resumed_new_calls = fake.calls[len(first_calls):]
    assert resumed_new_calls
    assert all(start >= 600.0 for _stage, start, _question in resumed_new_calls)
    assert not any(start < 600.0 for _stage, start, _question in resumed_new_calls)

    before_replay = list(fake.calls)
    replay = restarted.run("build_cancel")
    assert replay["status"] == "ready"
    assert fake.calls == before_replay
    seconds = per_second_coverage(restarted.coverage_cube, request(0.0, 1800.0, question_id="q_root"))
    assert seconds["summary"]["indexed_seconds"] == 1800
    assert seconds["summary"]["unknown_seconds"] == 0
    assert seconds["real_long_video_gate"]["status"] == "not_run"


def test_stage_failure_is_scoped_and_resume_recomputes_only_failed_stage(tmp_path) -> None:
    fake = FakeStages()
    fake.fail_once.add(("shots", 600.0))
    catalog = make_catalog(tmp_path / "catalog", fake)
    enqueue(catalog, "build_failure")
    partial = catalog.run("build_failure")
    assert partial["status"] == "partial"
    assert partial["chunks"][1]["status"] == "failed"
    assert partial["chunks"][1]["failed_units"][0]["stage"] == "shots"
    assert [chunk["status"] for chunk in partial["chunks"]] == ["ready", "failed", "ready"]
    uncovered = per_second_coverage(catalog.coverage_cube, request(600.0, 1200.0, question_id="q_root"))
    assert uncovered["summary"]["unknown_seconds"] == 600
    before = list(fake.calls)

    resumed = catalog.resume("build_failure")
    assert resumed["status"] == "ready"
    new_calls = fake.calls[len(before):]
    assert {start for _stage, start, _question in new_calls} == {600.0}
    assert [stage for stage, _start, _question in new_calls] == ["shots", "semantic"]
    assert not any(stage == "timebase" for stage, _start, _question in new_calls)


def test_source_hash_change_never_reuses_or_overwrites_checkpoint(tmp_path) -> None:
    fake = FakeStages()
    catalog = make_catalog(tmp_path / "catalog", fake)
    enqueue(catalog, "build_hash")
    assert catalog.run("build_hash")["status"] == "ready"
    before = list(fake.calls)
    changed = replace(long_source(), content_hash="b" * 64)
    with pytest.raises(LongVideoError, match="source_hash_mismatch"):
        enqueue(catalog, "build_hash", source=changed)
    assert catalog.status("build_hash")["source"]["content_hash"] == "a" * 64
    assert catalog.run("build_hash")["status"] == "ready"
    assert fake.calls == before


def test_query_fills_only_missing_window_then_reuses_across_restart(tmp_path) -> None:
    fake = FakeStages()
    catalog = make_catalog(tmp_path / "catalog", fake)
    enqueue(catalog, "build_query")
    assert catalog.run("build_query")["status"] == "ready"

    first = catalog.query(request(0.0, 600.0), build_id="build_query_detail")
    assert first["status"] == "ready"
    assert first["full_build"] is False
    before = list(fake.calls)

    expanded = catalog.query(request(300.0, 900.0), build_id="build_query_expanded")
    assert expanded["status"] == "ready"
    new_calls = fake.calls[len(before):]
    assert new_calls
    assert {start for _stage, start, _question in new_calls} == {600.0}
    assert expanded["initial_incremental"]["reused"][0]["window"]["t_start"] == 300.0
    assert expanded["initial_incremental"]["reused"][0]["window"]["t_end"] == 600.0

    restarted = make_catalog(tmp_path / "catalog", fake)
    before_hit = list(fake.calls)
    hit = restarted.query(request(300.0, 900.0))
    assert hit["status"] == "reused"
    assert hit["build"] is None
    assert hit["media_recomputed"] is False
    assert hit["model_recomputed"] is False
    assert fake.calls == before_hit


def test_failed_chunk_does_not_promote_other_roi_or_modality_coverage(tmp_path) -> None:
    fake = FakeStages()
    fake.fail_once.add(("semantic", 0.0))
    catalog = make_catalog(tmp_path / "catalog", fake)
    enqueue(catalog, "build_boundaries")
    result = catalog.run("build_boundaries")
    assert result["status"] == "partial"
    other_question = per_second_coverage(catalog.coverage_cube, request(0.0, 600.0, question_id="q_other"))
    assert other_question["summary"]["unknown_seconds"] == 600
    engine = CatalogIncremental(
        store=CatalogStore(tmp_path / "detached", video_id="v_long"),
        coverage_cube=catalog.coverage_cube,
        fingerprint=fingerprint(),
    )
    plan = engine.plan(request(0.0, 600.0, question_id="q_root"))
    assert len(plan.gaps) == 1
    assert plan.gaps[0]["reason_code"] in {"coverage_gap", "coverage_failed"}
