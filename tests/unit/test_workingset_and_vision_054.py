"""054 T009 (US2): TDD tests for compact CoverageCube/WorkingSet persistence,
HD detail="high" preservation on >12 frames, zoom normalized ROI inference, and
precise roi_* error passthrough (FR-005..FR-007).
"""
from __future__ import annotations

import copy
import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, eyes, eyes_tools
from panoptes.agent.harness.registry import REGISTRY
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.invocation import ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.stop import StopPolicy
from panoptes.agent.session.state import (
    Compression,
    CountSemantics,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.evidence.coverage import CoverageCube, CoverageObservation
from panoptes.evidence.graph import (
    Acquisition,
    CodecTimeBase,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ObservedInstant,
    ROI,
    SourceFrameLocator,
    SourceFrameReason,
    Window,
)
from panoptes.llm.client import Gateway, LLMClient, LLMResult, RunConfig
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit


def _make_video(tmp_path: Path, name: str, *, width: int = 704, height: int = 576, fps: float = 10.0, duration_s: float = 6.0) -> Path:
    path = tmp_path / name
    total = int(round(fps * duration_s))
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    try:
        for i in range(total):
            frame = np.full((height, width, 3), 40, dtype=np.uint8)
            cv2.rectangle(frame, (int(width * 0.3), int(height * 0.05)), (int(width * 0.85), int(height * 0.40)), (20, 210, 230), -1)
            cv2.putText(frame, f"f={i}", (16, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            writer.write(frame)
    finally:
        writer.release()
    return path


def _make_runtime_adapter_for_cube(tmp_path: Path, *, extra_tools: list[Any] | tuple[Any, ...] = ()) -> SessionRuntimeAdapter:
    now = datetime.now(UTC)
    db = Database(tmp_path / "cube_compact.db")
    inv_id = "inv_cube_054"
    ledger = BudgetLedger(inv_id, budget_ledger_id="bl_cube_054", limits={"model_calls": 100, "wall_s": 300.0})
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="t1",
        user_id="u1",
        trace_id="trc_cube_054",
        run_id="run_cube_054",
        turn_id="turn_cube_054",
        investigation_id=inv_id,
        tools=list(extra_tools),
        config_hash="cfg_cube",
        ledger=ledger,
    )
    q_node = QuestionNode(
        question_id="q_turn_1",
        parent_id=None,
        text=LocalizedText(zh="检查视频", en="Check video"),
        requirement="required",
        dependencies=(),
        acceptance_criteria=(AcceptanceCriterion(criterion_id="crit_1", kind="answer", description=LocalizedText(zh="答案", en="Answer"), evidence_policy_ref="043.claim-policy@1", expression_ref=None),),
        required_evidence=RequiredEvidence(
            claim_types=["other"],
            observation_kinds=["visual"],
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(code="measurement_not_needed", text=LocalizedText(zh="免测", en="n/a"), evidence_ids=()),
            control_policy_ref=None,
            min_independent_sources=1,
        ),
        delivery_ids=("del_1",),
        allowed_terminal_states=("satisfied", "falsified"),
        status="investigating",
        status_reason=None,
        reopened_from_question_id=None,
        evidence_ids=(),
    )
    ws = WorkingSet(
        working_set_id="wrk_cube_r1",
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(trace_id="trc_cube_054", run_id="run_cube_054", last_event_id="evt_boot", last_seq=1),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_cube", revision=1),
        question_graph=QuestionGraph(question_graph_id="qg_cube", investigation_id=inv_id, revision=1, as_of=now, supersedes_graph_id=None, root_question_ids=("q_turn_1",), questions=(q_node,), status="open"),
        entity_graph=EntityGraph(entity_graph_id="eg_cube", investigation_id=inv_id, revision=1, as_of=now, status="building", entities=(), tracklets=(), regions=(), timelines=(), instances=(), relation_ids=(), count_semantics=CountSemantics(detection_count=None, unique_tracklet_count=None, candidate_entity_count=None, dedupe_policy="not_applied", fragmentation_policy="not_applied")),
        hypothesis_set=HypothesisSet(hypothesis_set_id="hs_cube", investigation_id=inv_id, revision=1, as_of=now, status="open", hypotheses=(), supersedes_set_id=None),
        evidence_graph_ref=EvidenceGraphRef(graph_id="eg_ref_cube", revision=1, head_claim_ids=()),
        coverage_cube={"coverage_cube_id": "cc_cube", "investigation_id": inv_id, "revision": 1, "as_of": now.isoformat(), "observation_ids": [], "partitions": {"inspected": [], "measured": [], "sampled": [], "indexed": [], "failed": [], "unknown": []}, "failed_history": [], "negative_assessments": []},
        budget_ledger=ledger.snapshot(),
        delivery_state=DeliveryState(
            delivery_state_id="ds_cube",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            contract_revision=1,
            items=(DeliveryItem(delivery_id="del_1", kind="report", requirement="optional", title=LocalizedText(zh="报告", en="Report"), status="pending", requested_claim_ids=(), artifact_refs=(), validation=DeliveryValidation(exists=False, schema_valid=False, content_valid=False, references_valid=False, bilingual_valid=False, checked_at=None, error_codes=("not_checked",)), missing_reason=None, alternatives=(), created_at=now, updated_at=now),),
            status="pending",
        ),
        source_joint_state={"sources": ({"source_id": "v_cube", "child_investigation_id": None, "status": "pending", "clock_offset_s": None, "clock_uncertainty_s": None, "topology_ref": None, "evidence_ids": [], "failed_ranges": []},), "selection_reason": None, "conflict_ids": []},
        evidence_unit_refs=(),
        fingerprints=(Fingerprint(source_id="v_cube", content_hash="aaaaaaaa", timebase_version="legacy", index_version="none", criteria_version="1", model_profile_id="p_cube", tool_versions={"dense_frames": "1"}, prompt_version="1"),),
        compression=Compression(),
        status="current",
    )
    from panoptes.agent.harness.runtime import HarnessRuntime

    harness = HarnessRuntime(SimpleNamespace(agent_runtime="off"))
    adapter = SessionRuntimeAdapter(harness, invocations=wrapper, working_set=ws, stop_policy=StopPolicy())
    return adapter


def _build_32f_obs_and_cov(idx: int) -> tuple[dict[str, Any], dict[str, Any]]:
    t0 = float(idx * 30)
    t1 = t0 + 25.6
    obs_id = f"obs_cube_{idx:03d}"
    cov_id = f"cov_cube_{idx:03d}"
    stamps = [round(t0 + k * 0.8, 3) for k in range(32)]
    reason = {
        "code": "legacy_unverified",
        "text": {"zh": "旧工具只有估计时刻，没有可验证的源帧 PTS", "en": "Legacy tool timestamp without verifiable source-frame PTS"},
    }
    ts_points = [
        {
            "t": ts,
            "frame_no": None,
            "observation_id": obs_id,
            "source_frame": {
                "source_id": "v_cube",
                "stream_index": 0,
                "timebase_id": "tb_legacy_video",
                "timebase_version": "legacy",
                "presentation_index": k,
                "decode_index": None,
                "pts_ticks": None,
                "codec_time_base": {"numerator": 1, "denominator": 1000},
                "source_start_pts_ticks": None,
                "pts_time_s": None,
                "normalized_t_s": ts,
                "frame_artifact_ref": {
                    "artifact_id": f"art_f_{idx}_{k}",
                    "kind": "frame_jpeg",
                    "sha256": f"{idx:02x}{k:02x}" * 16,
                },
                "decode_status": "decoded",
                "seek_measurement_id": None,
                "clock_source": "synthesized_unverified",
                "calibration_ref": None,
                "estimated": True,
                "estimation_reason": copy.deepcopy(reason),
                "boundary_eligible": False,
            },
        }
        for k, ts in enumerate(stamps)
    ]
    envelope = {
        "evidence": {"kind": "observation", "id": obs_id},
        "observation_type": "visual",
        "source_id": "v_cube",
        "content_hash": "b" * 16,
        "validity": "valid",
        "semantic_status": "succeeded",
        "artifact_refs": [{"artifact_id": f"art_f_{idx}_{k}", "kind": "frame_jpeg", "sha256": f"{idx:02x}{k:02x}" * 16} for k in range(32)],
        "typed_payload": {
            "tool": "dense_frames",
            "tool_invocation_id": f"call_cube_{idx:03d}",
            "modality": "visual",
            "window": {"t_start": t0, "t_end": t1, "timebase_id": "tb_legacy_video", "timebase_version": "legacy"},
            "roi": {"kind": "full_frame", "coordinate_space": "not_applicable", "bbox": None, "polygon": None, "frame_width": 1280, "frame_height": 720, "srid": None, "target_entity_ids": [], "target_tracklet_ids": []},
            "method": {"capability_id": "video.dense_frames", "capability_version": "1.0.0", "provider_id": "builtin.eyes", "provider_version": "1.0.0", "parameters_hash": "c" * 16},
            "timestamps": copy.deepcopy(ts_points),
            "observation": f"Window {idx}: observed normal street flow between {t0}s and {t1}s.",
            "summary": None,
            "quotes": [],
            "acquisition": {
                "decoded_frame_count": 32,
                "model_input_frame_count": 32,
                "semantic_success_frame_count": 32,
                "actual_input_manifest_ref": None,
            },
        },
    }
    cov_item = {
        "coverage_id": cov_id,
        "question_id": "q_turn_1",
        "partition": "inspected",
        "window": {"t_start": t0, "t_end": t1, "timebase_id": "tb_legacy_video", "timebase_version": "legacy"},
        "timestamps": copy.deepcopy(ts_points),
        "max_gap_s": 0.8,
        "roi": envelope["typed_payload"]["roi"],
        "modality": "visual",
        "method": envelope["typed_payload"]["method"],
        "semantic_status": "succeeded",
        "measurement_validity": "not_applicable",
        "evidence_refs": [{"kind": "observation", "id": obs_id}],
        "record_status": "committed",
        "supersedes": [],
        "derivation": "tool_result",
    }
    return envelope, cov_item


def test_coverage_cube_compact_serialization_and_legacy_compat(tmp_path: Path) -> None:
    """FR-005 (D4): 50 x 32-frame updates stay < 300 KB and < 3.0s, with zero 3x timestamp duplication and 100% legacy compat."""
    adapter = _make_runtime_adapter_for_cube(tmp_path)
    legacy_envelope, legacy_cov = _build_32f_obs_and_cov(0)

    t_start = time.perf_counter()
    for idx in range(50):
        env, cov = _build_32f_obs_and_cov(idx)
        updated_cube = adapter.observations._coverage_update(  # noqa: SLF001
            [cov],
            as_of=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            observations=[env],
        )
        assert updated_cube is not None
        next_ws = adapter.observations.working_set.model_copy(
            update={
                "revision": adapter.observations.working_set.revision + 1,
                "parent_revision": adapter.observations.working_set.revision,
                "coverage_cube": updated_cube,
            },
        )
        adapter.observations.working_set = next_ws
    elapsed_s = time.perf_counter() - t_start
    serialized = adapter.observations.working_set.model_dump_json()

    assert len(serialized.encode("utf-8")) < 300_000, f"WorkingSet state_json too huge: {len(serialized)} bytes"
    assert elapsed_s < 3.0, f"50 coverage commits took too long: {elapsed_s:.2f}s"

    cube_dict = adapter.observations.working_set.coverage_cube
    first_source = next(iter(cube_dict["source_observations"].values()))
    assert "timestamps" not in (first_source.get("payload", {}).get("fields") or {})
    assert len(first_source.get("timestamps") or []) <= 1

    # Round-trip restoration of compact cube must preserve all 50 x 32 frames cleanly
    restored = CoverageCube.from_snapshot(cube_dict)
    assert len(restored.records) == 50
    assert len(restored.records[0].timestamps) == 32
    assert len(restored.source_observations) == 50
    assert len(restored.source_observations["cov_cube_000"].timestamps) == 32

    # Legacy bloated snapshot (containing full estimation_reason dict on every point & full 3x timestamps) must restore 100% cleanly
    legacy_src = adapter.observations._source_observation(legacy_cov, [legacy_envelope])  # noqa: SLF001
    assert legacy_src is not None
    legacy_snapshot = {
        "coverage_cube_id": "cc_legacy_054",
        "investigation_id": "inv_cube_054",
        "revision": 2,
        "as_of": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "observation_ids": [legacy_cov["coverage_id"]],
        "partitions": {"inspected": [], "measured": [], "sampled": [], "indexed": [], "failed": [], "unknown": []},
        "failed_history": [],
        "negative_assessments": [],
        "records": [
            CoverageObservation.model_validate({
                "coverage_id": legacy_cov["coverage_id"],
                "investigation_id": "inv_cube_054",
                "tenant_id": "t1",
                "user_id": "u1",
                "working_set_revision": 1,
                "question_id": "q_turn_1",
                "observation_ids": ["obs_cube_000"],
                "tool_invocation_id": None,
                "source_id": "v_cube",
                "timebase_id": "tb_legacy_video",
                "window": legacy_cov["window"],
                "timestamps": legacy_cov["timestamps"],
                "max_gap_s": 0.8,
                "roi": legacy_cov["roi"],
                "modality": "visual",
                "method": legacy_cov["method"],
                "partition": "inspected",
                "semantic_status": "succeeded",
                "semantic_failure_code": None,
                "measurement_validity": "not_applicable",
                "measurement_ids": [],
                "control": {"status": "not_required", "control_id": None, "evidence_ids": [], "reason_code": None},
                "record_status": "committed",
                "revision": 1,
                "supersedes": [],
                "as_of": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "derivation": "tool_result",
            }).model_dump(mode="json")
        ],
        "source_observations": {legacy_cov["coverage_id"]: legacy_src},
    }
    legacy_restored = CoverageCube.from_snapshot(legacy_snapshot)
    assert len(legacy_restored.records) == 1
    assert len(legacy_restored.records[0].timestamps) == 32
    assert legacy_restored.source_observations["cov_cube_000"].timestamps[0].source_frame.estimation_reason.code == "legacy_unverified"


def test_coverage_cube_compact_large_legacy_presentation_index(tmp_path: Path) -> None:
    """Regression: 64-bit / synthetic legacy presentation_index values (> 2^31-1, up to ~10^15 and >2^63) round-trip cleanly."""
    from panoptes.evidence.coverage import _pack_frames_meta, _unpack_frames_meta

    adapter = _make_runtime_adapter_for_cube(tmp_path)
    env, cov = _build_32f_obs_and_cov(0)
    big_indices = [
        9456000,
        129009456001,  # actual legacy_presentation value at t=1.29s on real mp4
        360000009456000,  # ~100h video synthetic index
        (1 << 64) + 123,  # beyond signed 64-bit
    ]
    for k, pt in enumerate(env["typed_payload"]["timestamps"]):
        pt["source_frame"]["presentation_index"] = big_indices[k % len(big_indices)]
    for k, pt in enumerate(cov["timestamps"]):
        pt["source_frame"]["presentation_index"] = big_indices[k % len(big_indices)]

    updated_cube = adapter.observations._coverage_update(  # noqa: SLF001
        [cov],
        as_of=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        observations=[env],
    )
    assert updated_cube is not None
    restored = CoverageCube.from_snapshot(updated_cube)
    for k, pt in enumerate(restored.records[0].timestamps):
        assert pt.source_frame is not None
        assert pt.source_frame.presentation_index == big_indices[k % len(big_indices)]

    # Verify legacy 4-byte fmz payload without 64-bit flag still unpacks cleanly
    import base64 as _b64
    import zlib as _zlib
    legacy_blob = _b64.b64encode(_zlib.compress(
        b"\x00" + (42).to_bytes(4, "big", signed=True) + b"\x00\x04art1\x00\x00"
    )).decode("ascii")
    assert _unpack_frames_meta(legacy_blob) == [[42, "art1", None]]
    assert _pack_frames_meta([[big_indices[1], "art1", "a" * 64]])



def test_dense_frames_gt12_preserves_high_detail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-006 (D5a): dense_frames >12 frames on >45s clip must preserve detail='high' and <=7MB per call."""
    # Direct LLMClient.build_content / call_vision detail="high" contract for >12 frames
    b64_24 = ["QUJD" for _ in range(24)]
    client = LLMClient(Gateway(base_url="https://gw.invalid/v1", api_key="k", source="test"), RunConfig(max_frames_per_call=32))
    posted_bodies: list[dict[str, Any]] = []

    def _fake_call(body: dict[str, Any], *_args: Any, **_kwargs: Any) -> LLMResult:
        posted_bodies.append(body)
        return LLMResult(text="t=10.0s observed rider", input_tokens=100, output_tokens=20, model="vision-m", latency_s=0.1)

    monkeypatch.setattr(client, "_call", _fake_call)
    res = client.call_vision(b64_24, "check detail", model="vision-m", detail="high")
    assert res.ok
    imgs_direct = [item for item in posted_bodies[0]["messages"][0]["content"] if item.get("type") == "image_url"]
    assert len(imgs_direct) == 24
    assert all(item["image_url"].get("detail") == "high" for item in imgs_direct)

    # End-to-end inspect_video_window dense_frames(max_frames=24) over 60s video (sharded high-detail concurrency)
    video_path = _make_video(tmp_path, "clip_60s.mp4", width=640, height=360, fps=2.0, duration_s=60.0)
    captured_requests: list[tuple[int, int, str | None]] = []

    def _fake_client_call(self_client: LLMClient, body: dict[str, Any], *_a: Any, **_k: Any) -> LLMResult:
        raw_bytes = len(json.dumps(body).encode("utf-8"))
        imgs = [c for c in body["messages"][0]["content"] if c.get("type") == "image_url"]
        details = {c["image_url"].get("detail") for c in imgs}
        assert details == {"high"}, f"Expected detail='high' for all batches, got {details}"
        assert raw_bytes <= 7 * 1024 * 1024, f"Gateway payload exceeded 7MB: {raw_bytes}"
        captured_requests.append((len(imgs), raw_bytes, "high"))
        return LLMResult(text="Observed target clearly.", input_tokens=50, output_tokens=15, model="vision-m", latency_s=0.1)

    monkeypatch.setattr("panoptes.llm.client.LLMClient._call", _fake_client_call)

    from panoptes.agent import scene_guard

    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *_a, **_k: {"id": "v_60", "rel_path": video_path.name, "duration_s": 60.0})
    monkeypatch.setattr(scene_guard, "cached", lambda *_a, **_k: {"domain": "road_traffic"})

    scope = agent_runtime._Scope(  # noqa: SLF001
        db=SimpleNamespace(),
        settings=SimpleNamespace(var_dir=str(tmp_path), agent_evidence_frames=12, agent_evidence_frames_max=48),
        tenant_id="t1",
        user_id="u1",
        lang="zh",
        context={"video_id": "v_60", "video_ids": ["v_60"], "video_duration_s": 60.0},
        conversation_id="conv_hd_054",
        user_text="看清外卖骑手细节",
    )
    resolved = SimpleNamespace(configured=True, profile_id="p_hd", source="test", base_url="https://gw.invalid/v1", api_key="k", fast_model="vision-m", strong_model="vision-m", vision=True)
    tools = agent_runtime._make_tools(scope, "run_hd_054", resolved=resolved, model="vision-m")  # noqa: SLF001
    raw_out = tools["inspect_video_window"]._func(tool="dense_frames", start_s=0.0, end_s=28.0, question="看清目标", max_frames=24)  # noqa: SLF001
    parsed = json.loads(raw_out)
    assert "error" not in parsed or not parsed.get("error"), parsed
    assert len(captured_requests) >= 2
    assert sum(n for n, _, _ in captured_requests) >= 18


def test_zoom_infers_normalized_roi_when_space_omitted(tmp_path: Path) -> None:
    """FR-007 (D5b): Omitting coordinate_space with [0..1] {x,y,w,h} succeeds with normalized inference flagged."""
    video = _make_video(tmp_path, "roi_704x576.mp4", width=704, height=576, fps=6.0, duration_s=4.0)
    policy = eyes_tools.scene_policy("road_traffic")

    # Direct eyes_tools.inspect_window omitting coordinate_space
    payload, evidence = eyes_tools.inspect_window(
        video,
        tool="zoom",
        start_s=0.0,
        end_s=2.0,
        duration_s=4.0,
        policy=policy,
        lang="zh",
        roi={"x": 0.3, "y": 0.05, "w": 0.55, "h": 0.35},
    )
    assert evidence.ok, f"zoom failed unexpectedly: {payload}"
    assert payload["region"] == [211, 29, 387, 201]
    assert evidence.meta.get("coordinate_space") == "normalized_xywh"
    assert evidence.meta.get("coordinate_space_inferred") is True
    assert payload.get("coordinate_space_inferred") is True


def test_zoom_strict_rejection_and_error_passthrough(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-007 (D5b): Explicit pixel with [0..1] or >=92% full frame rejects with roi_* exposed at error.code."""
    video = _make_video(tmp_path, "roi_strict.mp4", width=320, height=180, fps=6.0, duration_s=4.0)
    policy = eyes_tools.scene_policy("road_traffic")

    # Explicit pixel_xywh with 0..1 floats MUST still fail with roi_coordinate_space_mismatch
    p_mis, ev_mis = eyes_tools.inspect_window(
        video,
        tool="zoom",
        start_s=0.0,
        end_s=2.0,
        duration_s=4.0,
        policy=policy,
        lang="zh",
        roi={"x": 0.3, "y": 0.05, "w": 0.55, "h": 0.35},
        coordinate_space="pixel_xywh",
    )
    assert not ev_mis.ok and p_mis["reason_code"] == "roi_coordinate_space_mismatch"

    # Normalized >= 92% full frame MUST fail with roi_too_large even when coordinate_space omitted
    p_big, ev_big = eyes_tools.inspect_window(
        video,
        tool="zoom",
        start_s=0.0,
        end_s=2.0,
        duration_s=4.0,
        policy=policy,
        lang="en",
        roi={"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0},
    )
    assert not ev_big.ok and p_big["reason_code"] == "roi_too_large"

    # End-to-end through SessionRuntimeAdapter._tool_response: error.code must be roi_coordinate_space_mismatch (NOT tool_unavailable)
    from panoptes.agent import scene_guard

    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *_a, **_k: {"id": "v_roi", "rel_path": video.name, "duration_s": 4.0})
    monkeypatch.setattr(scene_guard, "cached", lambda *_a, **_k: {"domain": "road_traffic"})

    scope = agent_runtime._Scope(  # noqa: SLF001
        db=SimpleNamespace(),
        settings=SimpleNamespace(var_dir=str(tmp_path), agent_evidence_frames=8, agent_evidence_frames_max=24),
        tenant_id="t1",
        user_id="u1",
        lang="zh",
        context={"video_id": "v_roi", "video_ids": ["v_roi"], "video_duration_s": 4.0},
        conversation_id="conv_roi_054",
        user_text="放大查看",
    )
    resolved = SimpleNamespace(configured=True, profile_id="p_roi", source="test", base_url="https://gw.invalid/v1", api_key="k", fast_model="vision-m", strong_model="vision-m", vision=True)
    desc_list = agent_runtime.session_tool_descriptors(scope, "run_roi_054", resolved=resolved, model="vision-m")
    by_name = {d.capability_id: d for d in desc_list}
    adapter = _make_runtime_adapter_for_cube(tmp_path, extra_tools=[by_name["inspect_video_window"]])
    tool_fn = adapter._make_harness_tool(by_name["inspect_video_window"])  # noqa: SLF001

    out_str = tool_fn._func(  # noqa: SLF001
        arguments={
            "tool": "zoom",
            "start_s": 0.0,
            "end_s": 1.5,
            "roi": {"x": 0.3, "y": 0.05, "w": 0.55, "h": 0.35},
            "coordinate_space": "pixel_xywh",
        },
        question_id="q_turn_1",
        why={"zh": "放大", "en": "zoom"},
        expected_evidence_gain={"zh": "细节", "en": "detail"},
        gap_kind="space",
    )
    resp = json.loads(out_str)
    assert resp["execution_status"] == "failed"
    assert resp["error"]["code"] == "roi_coordinate_space_mismatch"


def test_build_evidence_graph_hydrates_compacted_source_observations(tmp_path: Path) -> None:
    """Regression: compacted coverage_cube.source_observations must never starve verifier artifact/frame reads."""
    from panoptes.agent.session.graph_builder import _TurnScopedEvidenceResolver
    from panoptes.eval.investigation.citations import resolve_citation

    adapter = _make_runtime_adapter_for_cube(tmp_path)
    env, cov = _build_32f_obs_and_cov(0)
    # _build_32f_obs_and_cov uses content_hash="b"*16; verifier media hash check requires valid 64-hex SHA-256
    valid_media_hash = "sha256:" + ("ab" * 32)
    env["content_hash"] = valid_media_hash
    updated_cube = adapter.observations._coverage_update(  # noqa: SLF001
        [cov],
        as_of=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        observations=[env],
    )
    assert updated_cube is not None
    # Verify cube source_observations really IS compacted on disk (raw_artifact_refs=[], source_frame=None)
    compacted_src = next(iter(updated_cube["source_observations"].values()))
    assert compacted_src["raw_artifact_refs"] == []
    assert compacted_src["timestamps"][0]["source_frame"] is None

    adapter.observations.working_set = adapter.observations.working_set.model_copy(
        update={"coverage_cube": updated_cube},
    )
    # Build EvidenceGraph from the compacted cube (simulating persisted WorkingSet without live 041 projection)
    graph = adapter._build_evidence_graph(SimpleNamespace(text="t=0.0–25.6s 观察到白车驶过。"))  # noqa: SLF001
    assert graph is not None and graph.observations and graph.citations
    resolver = _TurnScopedEvidenceResolver(
        tenant_id="t1",
        user_id="u1",
        graph=graph,
        coverage_cube=updated_cube,
    )
    ev_read = resolver.read_evidence(tenant_id="t1", user_id="u1", evidence_id="obs_cube_000")
    assert ev_read is not None, "read_evidence returned None on compacted coverage_cube (causes evidence_not_found)"
    cit_res = resolve_citation(
        graph.citations[0].model_dump(mode="json"),
        tenant_id="t1",
        user_id="u1",
        resolver=resolver,
        expected_media_hashes={"v_cube": "ab" * 32},
    )
    assert cit_res.accessible, f"citation resolution failed: {cit_res.violation_codes}"

