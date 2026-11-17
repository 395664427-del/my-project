"""043 T090: measured source timing, coverage and cost for every catalog stage."""
from __future__ import annotations

import copy
from datetime import UTC, datetime

import pytest

from panoptes.agent.loop import runtime
from panoptes.agent.session.budget import BudgetLedger
from panoptes.catalog.artifacts import ArtifactStore
from panoptes.catalog.quality import QualityCheck, canonical_source_stage
from panoptes.catalog.stages import SourceStageResult, stage_key
from panoptes.catalog.store import CatalogStore
from panoptes.evidence.coverage import Control, CoverageCube
from panoptes.evidence.graph import Window
from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    FrameAcquisitionCounts,
    LocalizedText,
    Reason,
    SeekMeasurement,
    SourceFrameLocator,
    SourceFrameLocatorManifest,
    TimingMethod,
    build_timing_evidence,
    measure_seek,
)

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
ALL_STAGES = (
    "timebase", "shot", "shots", "detect", "track", "tracks",
    "ocr", "asr", "embedding", "embed", "semantic",
)
_UNSET = object()


def _artifact(name: str, index: int = 1) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=f"art_{name}",
        kind="source_frame" if name.startswith("frame_") else "frame_manifest",
        sha256=f"{index:064x}",
    )


def _manifest(
    *,
    times: tuple[float, ...] | None = None,
    drop_indices: tuple[int, ...] | None = None,
    decoded_count: int | None = None,
    model_input_count: int = 2,
    retry_input_count: int | None = None,
    semantic_success_count: int = 2,
    failed_seek: bool = False,
) -> SourceFrameLocatorManifest:
    default = times is None
    times = times or (0.0, 0.25, 0.55, 0.9, 1.3)
    drop_indices = (4,) if default and drop_indices is None else (drop_indices or ())
    origin_ticks = -500  # raw PTS starts at -0.5 s; normalized media time starts at zero.
    frames: list[SourceFrameLocator] = []
    decode_index = 0
    for presentation_index, normalized in enumerate(times):
        pts = origin_ticks + round(normalized * 1000)
        dropped = presentation_index in drop_indices
        frame = SourceFrameLocator(
            source_id="v_test",
            stream_index=0,
            timebase_id="tb_test",
            timebase_version="decoded-pts@1",
            presentation_index=presentation_index,
            decode_index=None if dropped else decode_index,
            pts_ticks=pts,
            codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
            source_start_pts_ticks=origin_ticks,
            pts_time_s=pts / 1000,
            normalized_t_s=normalized,
            frame_artifact_ref=None if dropped else _artifact(f"frame_{presentation_index}", presentation_index + 2),
            decode_status="dropped" if dropped else "decoded",
            seek_measurement_id=None,
            clock_source="decoded_pts",
            calibration_ref=None,
            estimated=False,
            estimation_reason=None,
            boundary_eligible=not dropped,
        )
        frames.append(frame)
        decode_index += int(not dropped)
    decoded = [frame for frame in frames if frame.decode_status == "decoded"]
    decoded_count = len(decoded) if decoded_count is None else decoded_count
    retry_input_count = (1 if len(decoded) == 4 else 0) if retry_input_count is None else retry_input_count
    acquisition = FrameAcquisitionCounts(
        decoded_frame_count=decoded_count,
        model_input_frame_count=model_input_count,
        retry_model_input_frame_count=retry_input_count,
        semantic_success_frame_count=semantic_success_count,
        actual_input_manifest_ref=_artifact("actual_inputs", 20) if model_input_count + retry_input_count else None,
    )
    timing = build_timing_evidence(
        timing_id="tim_test",
        frames=frames,
        frame_manifest_ref=_artifact("decoded_manifest", 21),
        method=TimingMethod(
            capability_id="media.decode",
            capability_version="1",
            parameters_hash="decode-params@1",
        ),
        origin="current_attempt",
        fps_mode="vfr",
    ).model_copy(update={"validity": "valid"})
    seeks: list[SeekMeasurement] = []
    if failed_seek:
        seeks.append(SeekMeasurement(
            seek_measurement_id="seek_failed",
            requested_t_s=0.2,
            landed_frame=None,
            seek_mode="accurate_seek",
            signed_error_s=None,
            abs_error_s=None,
            tolerance_ref="seek-test@1",
            validity="invalid",
            unknown_reason=Reason(
                code="seek_failed",
                text=LocalizedText(zh="定位失败，误差未知。", en="Seek failed; the error is unknown."),
            ),
        ))
    elif len(decoded) > 1:
        landed = decoded[1]
        assert landed.normalized_t_s is not None
        seeks.append(measure_seek(
            seek_measurement_id="seek_measured",
            requested_t_s=landed.normalized_t_s - 0.05,
            landed_frame=landed,
            seek_mode="accurate_seek",
            tolerance_ref="seek-test@1",
        ))
    return SourceFrameLocatorManifest(
        timing=timing,
        frames=frames,
        seeks=seeks,
        acquisition=acquisition,
    )


def _indices(count: int, decoded: int) -> list[int]:
    if count == decoded:
        return list(range(decoded))
    if count == 2 and decoded >= 4:
        return [1, 3]
    return list(range(count))


def _coverage(
    manifest: SourceFrameLocatorManifest,
    *,
    stage: str = "semantic",
    source_mode: str = "measured",
    decoded_count: int | None = None,
    model_input_count: int | None = None,
    semantic_success_count: int | None = None,
    window_end: float | None = None,
) -> tuple[CoverageCube, str]:
    decoded = [frame for frame in manifest.frames if frame.decode_status == "decoded"]
    times = [float(frame.normalized_t_s) for frame in decoded]
    acquisition = manifest.acquisition
    assert acquisition is not None
    decoded_count = len(decoded) if decoded_count is None else decoded_count
    model_input_count = acquisition.model_input_frame_count if model_input_count is None else model_input_count
    semantic_success_count = (
        acquisition.semantic_success_frame_count if semantic_success_count is None else semantic_success_count
    )
    model_indices = _indices(model_input_count, len(times))
    success_indices = _indices(semantic_success_count, len(times))
    end = window_end if window_end is not None else (1.0 if max(times) < 1.0 else max(times) + 0.1)
    observation = runtime.observation_from_frames(
        investigation_id="inv_test",
        tenant_id="tenant_test",
        user_id="user_test",
        observation_id=f"obs_{stage}",
        tool_invocation_id=f"call_{stage}",
        source_id="v_test",
        timebase_id="tb_test",
        timebase_version="decoded-pts@1",
        window=Window(
            t_start=0.0,
            t_end=end,
            timebase_id="tb_test",
            timebase_version="decoded-pts@1",
        ),
        roi=runtime.full_frame_roi(),
        modality="visual",
        method=runtime.method_for_tool("dense_frames", {"end": end}),
        timestamps=times,
        decoded_frame_count=decoded_count,
        model_input_frame_count=model_input_count,
        semantic_success_frame_count=semantic_success_count,
        source_frames=decoded if source_mode == "measured" else None,
        frame_artifact_refs=(
            [frame.frame_artifact_ref for frame in decoded] if source_mode == "synthetic" else None
        ),
        model_input_indices=model_indices,
        semantic_success_indices=success_indices,
        actual_input_manifest_ref=(
            acquisition.actual_input_manifest_ref.model_dump(mode="json")
            if acquisition.actual_input_manifest_ref is not None else None
        ),
        question_text="是否发生了目标事件？ / Did the target event occur?",
        created_at=NOW,
    )
    cube = CoverageCube(coverage_cube_id="cc_test", investigation_id="inv_test")
    coverage_id = f"cov_{stage}"
    cube.commit(
        observation,
        coverage_id=coverage_id,
        question_id="q_root",
        question_text="是否发生了目标事件？ / Did the target event occur?",
        partition="inspected",
        control=Control(
            status="valid",
            control_id="ctrl_dense",
            evidence_ids=[f"obs_{stage}"],
            reason_code=None,
        ),
    )
    return cube, coverage_id


def _usage(*, unknown: tuple[str, ...] = ()) -> dict:
    usage: dict[str, float | int | None] = {
        "model_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cpu_s": 0.5,
        "wall_s": 0.6,
        "decoded_frames": 4,
        "storage_bytes": 128,
    }
    for dimension in unknown:
        usage[dimension] = None
    return {**usage, "unknown_dimensions": list(unknown)}


def _cost_event(stage: str = "semantic", *, unknown: tuple[str, ...] = ()) -> dict:
    direct_model = bool(unknown)
    return {
        "schema_version": "panoptes.trace_event@1",
        "event_id": f"evt_{stage}",
        "event_type": "finished",
        "seq": 1,
        "invocation_id": f"call_{stage}",
        "parent_invocation_id": None,
        "occurred_at": "2026-11-16T04:00:00Z",
        "recorded_at": "2026-11-16T04:00:00Z",
        "payload": {
            "scope": "invocation",
            "status": "succeeded",
            "actual_cost": {
                "entries": [{
                    "entry_id": f"cost_{stage}",
                    "kind": "direct_model" if direct_model else "tool",
                    "capability_id": f"catalog.{stage}",
                    "model_profile_id": "vision@1" if direct_model else None,
                    "prompt_version": "prompt@1" if direct_model else None,
                    "usage": _usage(unknown=unknown),
                }],
            },
        },
    }


def _ledger() -> BudgetLedger:
    return BudgetLedger("inv_test", limits={
        "model_calls": 20,
        "input_tokens": 10_000,
        "output_tokens": 2_000,
        "cpu_s": 100,
        "wall_s": 300,
        "decoded_frames": 1_000,
        "storage_bytes": 1_000_000,
    })


def _run(
    tmp_path,
    *,
    stage: str = "semantic",
    manifest: SourceFrameLocatorManifest | None | object = _UNSET,
    cube: CoverageCube | None = None,
    coverage_ids: tuple[str, ...] | None = None,
    ledger: BudgetLedger | None = None,
    cost_events: tuple[dict, ...] | None = None,
    model_free_text: str | None = None,
):
    manifest = _manifest() if manifest is _UNSET else manifest
    if cube is None:
        cube, coverage_id = _coverage(manifest, stage=stage)
        coverage_ids = (coverage_id,)
    ledger = _ledger() if ledger is None else ledger
    cost_events = (_cost_event(stage),) if cost_events is None else cost_events
    store = CatalogStore(tmp_path / stage, video_id="v_test")
    key = stage_key("a" * 64, stage, "source-quality@1", params_hash="test-params@1")
    calls: list[int] = []

    def provider() -> SourceStageResult:
        calls.append(1)
        return SourceStageResult(
            output={"stage": stage, "producer": "provider-owned"},
            source_frame_manifest=manifest,
            coverage_cube=cube,
            coverage_ids=coverage_ids or (),
            budget_ledger=ledger,
            cost_events=cost_events,
            checks=(QualityCheck(
                name="provider_output_valid",
                ok=True,
                value=1.0,
                threshold=1.0,
                unit="ratio",
                note_zh="Provider 已核对实际输出。",
                note_en="The provider checked its actual output.",
            ),),
            container_hints={"fps": 30.0, "duration_s": 999.0},
            model_free_text=model_free_text,
            checkpoint={"completed": True},
        )

    run = store.run_stage(stage, key, provider, version="source-quality@1")
    return run, store, key, ledger, calls, cube


@pytest.mark.parametrize(
    ("stage", "canonical"),
    [
        ("timebase", "timebase"), ("shot", "shot"), ("shots", "shot"),
        ("detect", "detect"), ("track", "track"), ("tracks", "track"),
        ("ocr", "ocr"), ("asr", "asr"), ("embedding", "embedding"),
        ("embed", "embedding"), ("semantic", "semantic"),
    ],
)
def test_all_stage_names_have_one_source_quality_contract(stage: str, canonical: str) -> None:
    assert canonical_source_stage(stage) == canonical


@pytest.mark.parametrize("stage", ALL_STAGES)
def test_every_stage_persists_compact_quality_and_reuses_existing_stage_key(tmp_path, stage: str) -> None:
    run, store, key, ledger, calls, _cube = _run(tmp_path, stage=stage)

    assert run.ok is True
    assert run.record.status.value == "ready"
    quality = run.record.quality
    assert quality["ok"] is True
    assert quality["stage"] == canonical_source_stage(stage)
    assert quality["source_timing"]["origin"] == "current_attempt"
    assert quality["coverage"]["ids"] == [f"cov_{stage}"]
    assert quality["cost"]["status"] == "known"
    assert quality["compact_declared"] is True
    assert run.record.meta["artifact_write"] == "not_performed_by_source_stage"
    assert ledger.snapshot()["entries"], "actual T016 cost entries must remain in the ledger"

    again = store.run_stage(stage, key, lambda: pytest.fail("ready/key hit must not rerun"))
    assert again.skipped is True
    assert calls == [1]


def test_vfr_negative_pts_dropped_frames_and_signed_seek_error_are_not_container_estimates(tmp_path) -> None:
    run, _store, _key, _ledger, _calls, _cube = _run(tmp_path)
    quality = run.record.quality

    assert quality["source_timing"]["fps_mode"] == "vfr"
    assert quality["source_timing"]["first_pts_ticks"] == -500
    assert quality["source_timing"]["source_start_time_s"] == pytest.approx(-0.5)
    assert quality["source_timing"]["measured_duration_s"] != 999.0
    assert quality["source_frames"]["decoded_count"] == 4
    assert quality["source_frames"]["dropped_count"] == 1
    assert quality["seek"]["measurements"][0]["signed_error_s"] == pytest.approx(0.05)
    assert quality["seek"]["measurements"][0]["abs_error_s"] == pytest.approx(0.05)
    assert quality["container_hints"] == {
        "fps": 30.0,
        "duration_s": 999.0,
        "role": "hint_only_not_measured_localization",
    }
    assert quality["eligibility"]["precise_boundary"] is True


def test_missing_pts_is_legacy_unverified_and_cannot_pass_precise_or_negative_gates(tmp_path) -> None:
    template = _manifest()
    cube, coverage_id = _coverage(template, source_mode="null")
    run, _store, _key, _ledger, _calls, _cube = _run(
        tmp_path,
        manifest=None,
        cube=cube,
        coverage_ids=(coverage_id,),
    )

    assert run.ok is False
    quality = run.record.quality
    assert "source_frame_manifest" in quality["failed"]
    assert "source_timing" in quality["failed"]
    assert quality["validity"] == "legacy_unverified"
    assert quality["eligibility"] == {"precise_boundary": False, "strong_negative": False}
    assessment = quality["coverage"]["negative_assessments"][0]
    assert assessment["allowed"] is False
    assert "source_frame_unverified" in assessment["blockers"]


def test_failed_seek_has_null_unknown_errors_and_fails_source_quality(tmp_path) -> None:
    run, _store, _key, _ledger, _calls, _cube = _run(
        tmp_path,
        manifest=_manifest(failed_seek=True),
    )

    assert run.ok is False
    quality = run.record.quality
    assert "source_seek" in quality["failed"]
    measurement = quality["seek"]["measurements"][0]
    assert measurement["validity"] == "invalid"
    assert measurement["signed_error_s"] is None
    assert measurement["abs_error_s"] is None


def test_unknown_usage_is_null_not_zero_while_known_zero_stays_zero(tmp_path) -> None:
    run, _store, _key, _ledger, _calls, _cube = _run(
        tmp_path,
        cost_events=(_cost_event(unknown=("input_tokens",)),),
    )

    assert run.ok is True
    cost = run.record.quality["cost"]
    assert cost["status"] == "unknown"
    assert cost["usage"]["input_tokens"] is None
    assert cost["usage"]["input_tokens"] != 0
    assert cost["usage"]["output_tokens"] == 0
    assert cost["unknown_dimensions"] == ["input_tokens"]
    check = next(item for item in run.record.quality["checks"] if item["name"] == "source_cost")
    assert check["ok"] is True
    assert check["value"] is None


def test_decoded_model_input_retry_and_semantic_success_stay_distinct(tmp_path) -> None:
    run, _store, _key, _ledger, _calls, cube = _run(tmp_path)

    acquisition = run.record.quality["acquisition"]
    assert acquisition["decoded_frame_count"] == 4
    assert acquisition["model_input_frame_count"] == 2
    assert acquisition["retry_model_input_frame_count"] == 1
    assert acquisition["semantic_success_frame_count"] == 2
    record = cube.records[0]
    assert len(record.timestamps) == 2  # semantic successes, not all four decoded frames
    assert cube.acquisition_for(record.coverage_id).model_input_frame_count == 2
    assert run.record.quality["eligibility"]["strong_negative"] is True


def test_coverage_acquisition_mismatch_cannot_be_hidden_by_a_valid_manifest(tmp_path) -> None:
    manifest = _manifest()
    cube, coverage_id = _coverage(
        manifest,
        model_input_count=4,
        semantic_success_count=4,
    )
    run, _store, _key, _ledger, _calls, _cube = _run(
        tmp_path,
        manifest=manifest,
        cube=cube,
        coverage_ids=(coverage_id,),
    )

    assert run.ok is False
    assert "source_coverage" in run.record.quality["failed"]
    assert "acquisition_mismatch" in run.record.quality["coverage"]["issues"]


def test_missing_cost_event_fails_without_fabricating_a_zero_cost_entry(tmp_path) -> None:
    run, _store, _key, ledger, _calls, _cube = _run(tmp_path, cost_events=())

    assert run.ok is False
    assert "source_cost" in run.record.quality["failed"]
    assert run.record.quality["cost"]["status"] == "unknown"
    assert run.record.quality["cost"]["usage"]["model_calls"] is None
    assert ledger.snapshot()["entries"] == []


def test_sparse_actual_points_never_gain_strong_negative_eligibility(tmp_path) -> None:
    manifest = _manifest(times=(0.0, 101.0))
    cube, coverage_id = _coverage(manifest, window_end=101.1)
    run, _store, _key, _ledger, _calls, _cube = _run(
        tmp_path,
        manifest=manifest,
        cube=cube,
        coverage_ids=(coverage_id,),
    )

    assert run.ok is True, "sparse but truthful coverage can be a valid stage output"
    quality = run.record.quality
    assert quality["coverage"]["records"][0]["max_gap_s"] == pytest.approx(101.0)
    assert quality["eligibility"]["strong_negative"] is False
    assert "sampling_gap_too_large" in quality["coverage"]["negative_assessments"][0]["blockers"]


def test_model_free_text_is_disclosed_without_rewriting_model_artifact(tmp_path) -> None:
    root = tmp_path / "semantic"
    store = CatalogStore(root, video_id="v_test")
    artifacts = ArtifactStore(root)
    artifacts.write("semantic", {"answer": "original-model-artifact"})
    artifact_path = artifacts.dir / "semantic.json"
    before = artifact_path.read_bytes()
    manifest = _manifest()
    cube, coverage_id = _coverage(manifest)
    ledger = _ledger()
    event = copy.deepcopy(_cost_event())
    key = stage_key("a" * 64, "semantic", "source-quality@1")

    run = store.run_stage(
        "semantic",
        key,
        lambda: SourceStageResult(
            output={"producer": "provider-owned"},
            source_frame_manifest=manifest,
            coverage_cube=cube,
            coverage_ids=(coverage_id,),
            budget_ledger=ledger,
            cost_events=(event,),
            model_free_text="unverified model prose",
            checkpoint={"small": True},
        ),
        version="source-quality@1",
    )

    assert run.ok is True
    assert artifact_path.read_bytes() == before
    assert run.record.meta["compact_declared"] is True
    disclosure = run.record.meta["model_free_text"]
    assert disclosure["text"] == "unverified model prose"
    assert disclosure["authority"] == "unverified_model_text"
    assert disclosure["disclosure_zh"] and disclosure["disclosure_en"]
    assert run.record.quality["compact_declared"] is True


def test_quality_evaluation_is_read_only_and_coverage_summary_is_auditable(tmp_path) -> None:
    manifest = _manifest()
    cube, coverage_id = _coverage(manifest)
    partitions = cube.partitions
    assessments = list(cube.negative_assessments)

    run, _store, _key, _ledger, _calls, _cube = _run(
        tmp_path,
        manifest=manifest,
        cube=cube,
        coverage_ids=(coverage_id,),
    )

    assert run.ok is True
    assert cube.partitions == partitions
    assert cube.negative_assessments == assessments
    record = run.record.quality["coverage"]["records"][0]
    assert record["question_id"] == "q_root"
    assert record["window"]["timebase_version"] == "decoded-pts@1"
    assert record["roi"]["kind"] == "full_frame"
    assert record["method"]["capability_id"] == "vision.dense_frames"
    assert record["control"]["status"] == "valid"
