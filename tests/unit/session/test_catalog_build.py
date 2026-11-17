"""043 T088/T089/T090: queued catalog and resumable, quality-bound BUILD."""
from __future__ import annotations

import copy
import json
import threading

import pytest

from panoptes.agent.session.build import (
    LateBuildResult,
    SessionBuild,
    StageOutcome,
)
from panoptes.agent.session.catalog import SessionCatalog
from panoptes.catalog.artifacts import ArtifactStore
from panoptes.catalog.quality import QualityCheck, gate
from panoptes.catalog.store import CatalogStore
from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    SourceFrameLocator,
    SourceFrameLocatorManifest,
    TimingMethod,
    build_timing_evidence,
)

FP = {
    "source_id": "v_test",
    "content_hash": "a" * 64,
    "timebase_version": "decoded-pts@1",
    "index_version": "none",
    "criteria_version": "criteria@1",
    "model_profile_id": "local-deterministic@1",
    "tool_versions": {"timebase": "decode@1", "shots": "shots@1", "semantic": "semantic@1"},
    "prompt_version": "none@1",
}


def _quality(name: str = "actual_output") -> dict:
    return gate([
        QualityCheck(
            name=name,
            ok=True,
            value=1.0,
            threshold=1.0,
            unit="ratio",
            note_zh="实际输出与来源引用已核对。",
            note_en="The actual output and source references were checked.",
        ),
    ]).to_dict()


def measured_manifest() -> SourceFrameLocatorManifest:
    artifact = ArtifactRef(artifact_id="art_frames", kind="frame_manifest", sha256="b" * 64)
    frames = []
    for index, pts in enumerate((0, 500)):
        frames.append(SourceFrameLocator(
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
        ))
    timing = build_timing_evidence(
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
    )
    return SourceFrameLocatorManifest(timing=timing, frames=frames)


def _builder(store: CatalogStore, handlers=None) -> SessionBuild:
    return SessionBuild(store, handlers=handlers or {})


def test_missing_catalog_queues_preprocess_and_never_silently_directs(tmp_path) -> None:
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    catalog = SessionCatalog(store=store)
    missing = catalog.status("timeline")
    assert missing["ready"] is False
    assert missing["status"] == "blocked"  # no BUILD worker was configured
    assert missing["mode"] == "preprocessing"
    assert missing["reason_code"] == "catalog_builder_unavailable"
    assert missing["preprocessing"]["status"] == "blocked"

    builder = _builder(store)
    queued = SessionCatalog(store=store, builder=builder).preprocess(
        "timeline",
        investigation_id="inv_test",
        fingerprint=FP,
        auto_start=False,
    )
    assert queued["ready"] is False
    assert queued["status"] == "queued"
    assert queued["mode"] == "preprocessing"
    assert queued["preprocessing"]["status"] == "queued"
    assert queued["preprocessing"]["build_id"]


def test_corrupt_catalog_is_blocked_not_empty_or_direct(tmp_path) -> None:
    root = tmp_path / "catalog"
    root.mkdir()
    (root / "catalog.json").write_text("not json", encoding="utf-8")
    catalog = SessionCatalog(store=CatalogStore(root, video_id="v_test"), builder=_builder(CatalogStore(root, video_id="v_test")))
    # Use one store instance for the corrupt file and the facade; a separate builder
    # must not turn a read error into a fresh generation-zero BUILD.
    store = CatalogStore(root, video_id="v_test")
    catalog = SessionCatalog(store=store, builder=_builder(store))
    result = catalog.preprocess("timeline", investigation_id="inv_test", fingerprint=FP, auto_start=False)
    assert result["status"] == "blocked"
    assert result["reason_code"] == "catalog_corrupt"
    assert result["mode"] == "preprocessing"
    assert result["generation"] is None


def test_staged_build_checkpoints_repeat_hits_and_does_not_rewrite_model_artifacts(tmp_path) -> None:
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    artifacts = ArtifactStore(store.root)
    artifacts.write("semantic", {"answer": "original-model-artifact", "free_text": "keep me"})
    before = (artifacts.dir / "semantic.json").read_bytes()
    calls = []

    def handler(context):
        calls.append((context.stage, context.scope["gaps"][0]["t_start"]))
        return StageOutcome(
            quality=_quality(),
            source_frame_manifest=measured_manifest() if context.stage == "timebase" else None,
            checkpoint={"done": context.stage},
            model_free_text="model draft; not an authoritative artifact" if context.stage == "semantic" else None,
        )

    builder = _builder(store, {"timebase": handler, "shots": handler, "semantic": handler})
    created = builder.enqueue(
        investigation_id="inv_test",
        source_id="v_test",
        fingerprint=FP,
        stages=("timebase", "shots", "semantic"),
        scope={"gaps": [{"t_start": 2.0, "t_end": 3.0}]},
        build_id="build_test",
    )
    assert created["status"] == "queued"
    first = builder.run("build_test")
    assert first["status"] == "ready"
    assert first["completed_stages"] == ["timebase", "shots", "semantic"]
    assert calls == [("timebase", 2.0), ("shots", 2.0), ("semantic", 2.0)]
    assert first["model_free_text"]["present"] is True
    assert "not an authoritative" in first["model_free_text"]["text"]
    assert first["compact_declared"] is True
    assert first["checkpoints"]
    assert (artifacts.dir / "semantic.json").read_bytes() == before

    second = builder.run("build_test")
    assert second["status"] == "ready"
    assert second["reused_stages"] == ["timebase", "shots", "semantic"]
    assert calls == [("timebase", 2.0), ("shots", 2.0), ("semantic", 2.0)]
    assert (artifacts.dir / "semantic.json").read_bytes() == before


def test_cancel_resume_preserves_completed_checkpoint_and_late_result_is_quarantined(tmp_path) -> None:
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    calls = []
    holder = {}

    def timebase(_context):
        calls.append("timebase")
        return StageOutcome(quality=_quality(), source_frame_manifest=measured_manifest())

    def shots(context):
        calls.append("shots")
        if not holder.get("cancelled"):
            holder["cancelled"] = True
            holder["builder"].cancel("build_cancel")
        return StageOutcome(quality=_quality(), checkpoint={"late_model_output": "must not merge"})

    builder = _builder(store, {"timebase": timebase, "shots": shots})
    holder["builder"] = builder
    builder.enqueue(
        investigation_id="inv_test",
        source_id="v_test",
        fingerprint=FP,
        stages=("timebase", "shots"),
        build_id="build_cancel",
    )
    cancelled = builder.run("build_cancel")
    assert cancelled["status"] == "cancelled"
    assert cancelled["completed_stages"] == ["timebase"]
    assert cancelled["late_rejections"][0]["stage"] == "shots"
    assert store.stage("timebase").status.value == "ready"
    assert store.stage("shots").status.value != "ready"

    restarted = _builder(store, {"timebase": timebase, "shots": shots})
    resumed = restarted.resume("build_cancel")
    assert resumed["status"] == "ready"
    assert resumed["completed_stages"] == ["timebase", "shots"]
    assert calls == ["timebase", "shots", "shots"]
    assert "timebase" in resumed["reused_stages"]


def test_stage_completion_cas_rejects_late_revision_without_overwriting_checkpoint(tmp_path) -> None:
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    builder = _builder(store, {})
    queued = builder.enqueue(
        investigation_id="inv_test",
        source_id="v_test",
        fingerprint=FP,
        stages=("timebase",),
        build_id="build_cas",
    )
    accepted = builder.complete_stage(
        "build_cas",
        "timebase",
        expected_revision=queued["revision"],
        outcome=StageOutcome(quality=_quality(), source_frame_manifest=measured_manifest(), checkpoint={"v": 1}),
    )
    assert accepted["status"] == "ready"
    with pytest.raises(LateBuildResult):
        builder.complete_stage(
            "build_cas",
            "timebase",
            expected_revision=queued["revision"],
            outcome=StageOutcome(quality=_quality(), source_frame_manifest=measured_manifest(), checkpoint={"v": 2}),
        )
    current = builder.status("build_cas")
    assert current["checkpoints"]["timebase"]["checkpoint"] == {"v": 1}
    assert current["late_rejections"][-1]["reason_code"] == "revision_conflict"


def test_container_fps_duration_cannot_impersonate_measured_pts(tmp_path) -> None:
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    builder = _builder(store, {
        "timebase": lambda _context: StageOutcome(
            quality=_quality(),
            output={"fps": 30.0, "duration_s": 10.0},
        ),
    })
    builder.enqueue(
        investigation_id="inv_test",
        source_id="v_test",
        fingerprint=FP,
        stages=("timebase",),
        build_id="build_unverified",
    )
    result = builder.run("build_unverified")
    assert result["status"] == "failed"
    assert result["reason_code"] == "measured_source_pts_required"
    assert store.stage("timebase").status.value == "failed"
    assert store.stage("timebase").quality["ok"] is False


def test_unknown_stage_cost_stays_null_not_zero(tmp_path) -> None:
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    builder = _builder(store, {
        "shots": lambda _context: StageOutcome(quality=_quality(), output={"text": "no metered usage"}),
    })
    builder.enqueue(
        investigation_id="inv_test",
        source_id="v_test",
        fingerprint=FP,
        stages=("shots",),
        build_id="build_unknown_cost",
    )
    result = builder.run("build_unknown_cost")
    assert result["cost"]["status"] == "unknown"
    assert result["cost"]["usage"]["model_calls"] is None
    assert result["cost"]["usage"]["cpu_s"] is None
    assert result["cost"]["unknown_dimensions"]


def test_auto_start_is_a_real_async_worker_with_visible_building_checkpoint(tmp_path) -> None:
    store = CatalogStore(tmp_path / "catalog", video_id="v_test")
    started = threading.Event()
    release = threading.Event()

    def timebase(_context):
        started.set()
        assert release.wait(2)
        return StageOutcome(quality=_quality(), source_frame_manifest=measured_manifest())

    builder = _builder(store, {"timebase": timebase})
    builder.enqueue(
        investigation_id="inv_test",
        source_id="v_test",
        fingerprint=FP,
        stages=("timebase",),
        build_id="build_async",
        auto_start=True,
    )
    assert started.wait(1)
    assert builder.status("build_async")["status"] == "building"
    release.set()
    result = builder.join("build_async", timeout=2)
    assert result["status"] == "ready"
    assert result["completed_stages"] == ["timebase"]
