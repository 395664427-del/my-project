"""Spec 061 unit tests: multi-video tool scoping, cross-source ReID crops, per-source coverage
completion gating, non-geometric shard leases, VWM source fairness, and KV-Cache prefix split.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime
from panoptes.agent.harness.visual_working_memory import VisualWorkingMemoryProcessor
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.runtime import (
    SessionRuntimeAdapter,
    _long_clip_completion_gap,
    _short_clip_uninspected_gaps,
)
from panoptes.agent.session.state import (
    Compression,
    CountSemantics,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    Hypothesis,
    HypothesisAction,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.platform import repo
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit


def _seed_db(tmp_path: Path, name: str = "s061") -> Database:
    db = Database(tmp_path / f"{name}.db")
    with db.tx() as cur:
        for tid in ("t1", "t2"):
            cur.execute(
                "INSERT INTO tenants (id, name, created_at, default_lang, call_quota,"
                " calls_used, enabled) VALUES (?,?,?,?,0,0,1)",
                (tid, f"tenant_{tid}", "2026-11-25T00:00:00Z", "zh"),
            )
        for uid, tid in (("u1", "t1"), ("u2", "t2")):
            cur.execute(
                "INSERT INTO users (id, tenant_id, username, display_name, password_hash,"
                " role, lang, enabled, created_at, token_epoch) VALUES (?,?,?,?,?,?,?,?,?,0)",
                (uid, tid, f"user_{uid}", f"user_{uid}", "x", "member", "zh", 1,
                 "2026-11-25T00:00:00Z"),
            )
    return db


def _write_solid_mp4(path: Path, *, bgr: tuple[int, int, int], frames: int = 12, fps: float = 10.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (64, 64))
    assert writer.isOpened(), f"VideoWriter failed for {path}"
    try:
        frame = np.full((64, 64, 3), bgr, dtype=np.uint8)
        for _ in range(frames):
            writer.write(frame)
    finally:
        writer.release()


def _reg_video(
    db: Database,
    tmp_path: Path,
    video_id: str,
    *,
    bgr: tuple[int, int, int],
    duration_s: float = 10.0,
    tenant_id: str = "t1",
    user_id: str = "u1",
) -> dict[str, Any]:
    rel = f"uploads/{video_id}.mp4"
    _write_solid_mp4(tmp_path / rel, bgr=bgr, frames=max(10, int(duration_s * 10)))
    return repo.create_video(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        name=f"{video_id}.mp4",
        rel_path=rel,
        size_bytes=1024,
        probe={"duration_s": duration_s, "width": 64, "height": 64, "fps": 10.0},
        video_id=video_id,
    )


def _invoke(tools: dict[str, Any], name: str, **args: Any) -> dict[str, Any]:
    return json.loads(asyncio.run(tools[name].invoke(args)))


def _make_ws(source_durations: dict[str, float], records: list[dict[str, Any]]) -> WorkingSet:
    now = datetime.now(UTC)
    inv_id = "inv_061"
    fps = tuple(
        Fingerprint(
            source_id=sid,
            content_hash=f"{idx:064x}",
            timebase_version="v1",
            index_version="none",
            criteria_version="1",
            model_profile_id="p_061",
            tool_versions={"dense_frames": "1"},
            prompt_version="1",
        )
        for idx, sid in enumerate(source_durations.keys(), start=1)
    )
    q_node = QuestionNode(
        question_id="q_1",
        parent_id=None,
        text=LocalizedText(zh="分析多路视频", en="Analyze multiple sources"),
        requirement="required",
        dependencies=(),
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="crit_1",
                kind="answer",
                description=LocalizedText(zh="覆盖核查", en="Coverage checked"),
                evidence_policy_ref="043.claim-policy@1",
                expression_ref=None,
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=["temporal_localization"],
            observation_kinds=["visual"],
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(
                code="measurement_not_needed",
                text=LocalizedText(zh="免测", en="n/a"),
                evidence_ids=(),
            ),
            control_policy_ref=None,
            min_independent_sources=1,
        ),
        delivery_ids=("del_061",),
        allowed_terminal_states=("satisfied", "falsified"),
        status="investigating",
        status_reason=None,
        reopened_from_question_id=None,
        evidence_ids=(),
    )
    hyp = Hypothesis(
        hypothesis_id="hyp_061",
        question_id="q_1",
        statement=LocalizedText(zh="多路分析假设", en="Multisource hypothesis"),
        status="active",
        next_actions=(
            HypothesisAction(
                action_id="act_061",
                capability_id="inspect_video_window",
                arguments={"tool": "dense_frames", "start_s": 0.0, "end_s": 5.0},
                expected_evidence_gain=LocalizedText(zh="核查未看路", en="Inspect unseen source"),
                why=LocalizedText(zh="补齐覆盖", en="Close coverage"),
            ),
        ),
        created_at=now,
        updated_at=now,
    )
    return WorkingSet(
        working_set_id="wrk_061_1",
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(
            trace_id="tr_061", run_id="run_061", last_event_id="evt_boot", last_seq=1,
        ),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_061", revision=1),
        question_graph=QuestionGraph(
            question_graph_id="qg_061",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            supersedes_graph_id=None,
            root_question_ids=("q_1",),
            questions=(q_node,),
            status="open",
        ),
        entity_graph=EntityGraph(
            entity_graph_id="eg_061",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="building",
            entities=(),
            tracklets=(),
            regions=(),
            timelines=(),
            instances=(),
            relation_ids=(),
            count_semantics=CountSemantics(
                detection_count=None,
                unique_tracklet_count=None,
                candidate_entity_count=None,
                dedupe_policy="not_applied",
                fragmentation_policy="not_applied",
            ),
        ),
        hypothesis_set=HypothesisSet(
            hypothesis_set_id="hs_061",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="open",
            hypotheses=(hyp,),
            supersedes_set_id=None,
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_061", revision=1, head_claim_ids=()),
        coverage_cube={
            "coverage_cube_id": "cc_061",
            "investigation_id": inv_id,
            "revision": 1,
            "as_of": now.isoformat(),
            "observation_ids": [],
            "duration_s": max(source_durations.values(), default=0.0),
            "partitions": {"inspected": [], "measured": [], "sampled": [], "indexed": [], "failed": [], "unknown": []},
            "records": records,
            "failed_history": [],
            "negative_assessments": [],
        },
        budget_ledger={"revision": 1, "status": "active", "balance_state": "within_limit", "stopped_by_budget": False,
                       "limits": {"model_calls": {"limit": 12, "used": 1, "remaining": 11}}},
        delivery_state=DeliveryState(
            delivery_state_id="ds_061",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            contract_revision=1,
            items=(
                DeliveryItem(
                    delivery_id="del_061",
                    kind="report",
                    requirement="optional",
                    title=LocalizedText(zh="报告", en="Report"),
                    status="pending",
                    requested_claim_ids=(),
                    artifact_refs=(),
                    validation=DeliveryValidation(
                        exists=False, schema_valid=False, content_valid=False,
                        references_valid=False, bilingual_valid=False,
                        checked_at=None, error_codes=("not_checked",),
                    ),
                    missing_reason=None,
                    alternatives=(),
                    created_at=now,
                    updated_at=now,
                ),
            ),
            status="pending",
        ),
        source_joint_state={
            "sources": tuple(
                {"source_id": sid, "child_investigation_id": None, "status": "pending",
                 "clock_offset_s": None, "clock_uncertainty_s": None, "topology_ref": None,
                 "evidence_ids": [], "failed_ranges": []}
                for sid in source_durations.keys()
            ),
            "selection_reason": None,
            "conflict_ids": [],
        },
        evidence_unit_refs=(),
        fingerprints=fps,
        compression=Compression(),
        status="current",
    )


def test_p0_five_tools_resolve_target_video_and_isolate_foreign(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """US1 (P0): refer_window, reid_compare, interact_attribute, segment_mask, read_frame_text
    honor explicit video_id instead of hardcoding eyes_video, avoid OCR temp races, and deny foreign videos.
    """
    from panoptes.agent import scene_guard
    from panoptes.agent.tools import interaction as interaction_tool
    from panoptes.agent.tools import mask as mask_tool
    from panoptes.agent.tools import refer as refer_tool
    from panoptes.agent.tools import reid as reid_tool
    from panoptes.llm.client import LLMClient

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})

    db = _seed_db(tmp_path, "tools_scope")
    _reg_video(db, tmp_path, "v1", bgr=(0, 0, 220), duration_s=12.0, tenant_id="t1", user_id="u1")  # Red
    _reg_video(db, tmp_path, "v2", bgr=(220, 0, 0), duration_s=18.0, tenant_id="t1", user_id="u1")  # Blue
    _reg_video(db, tmp_path, "v_foreign", bgr=(0, 220, 0), duration_s=15.0, tenant_id="t2", user_id="u2")

    settings = SimpleNamespace(
        var_dir=str(tmp_path),
        repo_root=str(tmp_path),
        agent_timeout_s=30,
        agent_evidence_frames=12,
        agent_evidence_frames_max=48,
    )
    resolved = SimpleNamespace(
        configured=True,
        profile_id="p_vis",
        source="user",
        base_url="https://gw.invalid/v1",
        api_key="sk-test",
        fast_model="vision-m",
        strong_model="vision-m",
        vision=True,
    )
    scope = agent_runtime._Scope(  # noqa: SLF001
        db=db,
        settings=settings,
        tenant_id="t1",
        user_id="u1",
        lang="zh",
        context={"video_id": "v1", "video_ids": ["v1", "v2"], "tool_scoping": "full"},
        conversation_id="conv_061_tools",
        user_text="对比两段视频里的行人和手提包",
    )
    scope.visual_track_results = {
        "v1": {"tracks": [{"track_id": "trk_a1", "boxes": [{"t": 0.2, "x1": 4, "y1": 4, "x2": 32, "y2": 32}]}]},
        "v2": {
            "tracks": [
                {"track_id": "trk_b1", "boxes": [{"t": 0.3, "x1": 4, "y1": 4, "x2": 30, "y2": 30}]},
                {"track_id": "trk_b2", "boxes": [{"t": 0.3, "x1": 28, "y1": 28, "x2": 58, "y2": 58}]},
            ]
        },
    }

    tools = agent_runtime._make_tools(scope, "run_061_p0", resolved=resolved, model="vision-m", session_state=True)  # noqa: SLF001

    assert scope.context.get("video_durations") == {"v1": 12.0, "v2": 18.0}

    # 1. refer_window targets v2 (blue frames, channel 0 high > channel 2)
    refer_calls: list[dict[str, Any]] = []

    def _fake_refer(frames: Any, *, query: str, source_id: str, start_s: float, end_s: float) -> dict[str, Any]:
        b_mean = float(np.mean(frames[0][1][:, :, 0]))
        r_mean = float(np.mean(frames[0][1][:, :, 2]))
        refer_calls.append({"source_id": source_id, "b": b_mean, "r": r_mean})
        return {"available": True, "detection_count": 1, "detections": [], "start_s": start_s, "end_s": end_s}

    monkeypatch.setattr(refer_tool, "refer_window", _fake_refer)
    out_refer = _invoke(tools, "refer_window", query="person", start_s=0.1, end_s=0.8, video_id="v2")
    assert refer_calls[-1]["source_id"] == "v2"
    assert refer_calls[-1]["b"] > 150 and refer_calls[-1]["r"] < 50
    assert out_refer["video_id"] == "v2"
    assert out_refer["session_observations"][0]["source_id"] == "v2"
    assert scope.coverage_cube.records[-1].source_id == "v2"
    out_refer_foreign = _invoke(tools, "refer_window", query="person", start_s=0.1, end_s=0.8, video_id="v_foreign")
    assert out_refer_foreign["error"] == "video_missing"

    # 2. interact_attribute targets v2 tracks and records source_id=v2
    seen_interact: list[list[str]] = []
    orig_interact = interaction_tool.interact_attribute

    def _wrapped_interact(tracks: Any, **kw: Any) -> dict[str, Any]:
        seen_interact.append([str(t.get("track_id")) for t in tracks])
        return orig_interact(tracks, **kw)

    monkeypatch.setattr(interaction_tool, "interact_attribute", _wrapped_interact)
    out_int = _invoke(
        tools, "interact_attribute",
        subject_track_id="trk_b1", object_track_id="trk_b2",
        predicate="contact", start_s=0.1, end_s=0.5, video_id="v2",
    )
    assert seen_interact[-1] == ["trk_b1", "trk_b2"]
    assert out_int["video_id"] == "v2"
    assert scope.coverage_cube.records[-1].source_id == "v2"
    assert _invoke(tools, "interact_attribute", subject_track_id="1", object_track_id="2", video_id="v_foreign")["error"] == "video_missing"

    # 3. segment_mask decodes v2 frame (blue) and records source_id=v2
    seen_mask: list[tuple[float, float]] = []

    def _fake_mask(frame: Any, **kw: Any) -> dict[str, Any]:
        seen_mask.append((float(np.mean(frame[:, :, 0])), float(np.mean(frame[:, :, 2]))))
        return {"available": True, "validity": "valid", "min_contour_gap_px": 3.0, "masks": []}

    monkeypatch.setattr(mask_tool, "segment_mask", _fake_mask)
    out_mask = _invoke(
        tools, "segment_mask",
        t_s=0.2,
        prompts=[{"track_id": "trk_b1", "kind": "bbox_xywh", "value": [4, 4, 20, 20]}],
        video_id="v2",
    )
    assert seen_mask[-1][0] > 150 and seen_mask[-1][1] < 50
    assert out_mask["video_id"] == "v2"
    assert scope.coverage_cube.records[-1].source_id == "v2"
    assert _invoke(tools, "segment_mask", t_s=0.2, video_id="v_foreign")["error"] == "video_missing"

    # 4. read_frame_text isolates temp OCR paths per video_id, attributes v2, and denies v_foreign
    monkeypatch.setattr(
        LLMClient,
        "call_vision",
        lambda self, imgs, q, **kw: SimpleNamespace(ok=True, text="BUS-02", usage={"input_tokens": 10, "output_tokens": 2}),
    )
    out_ocr_v1 = _invoke(tools, "read_frame_text", t_s=0.5, video_id="v1")
    assert out_ocr_v1["video_id"] == "v1"
    assert scope.coverage["v1"]["inspected"]
    out_ocr_v2 = _invoke(tools, "read_frame_text", t_s=0.5, video_id="v2")
    assert out_ocr_v2["video_id"] == "v2"
    assert scope.coverage["v2"]["inspected"]
    ocr_files = sorted(p.name for p in (tmp_path / "agent_runs" / "run_061_p0").glob("ocr_*.jpg"))
    assert len(ocr_files) == 2
    assert any(name.startswith("ocr_v1_") for name in ocr_files)
    assert any(name.startswith("ocr_v2_") for name in ocr_files)
    assert _invoke(tools, "read_frame_text", t_s=0.5, video_id="v_foreign")["error"] == "video_missing"

    # 5. reid_compare single-video override AND cross-source crop mode (v1 vs v2)
    extract_sources: list[str] = []

    def _fake_extract(crops: Any, *, track_id: str, source_id: str, **kw: Any) -> dict[str, Any]:
        extract_sources.append(source_id)
        emb = [1.0, 0.0] if source_id == "v1" else [0.95, 0.05]
        return {"available": True, "embedding": emb, "feature_space": "test_vec"}

    monkeypatch.setattr(reid_tool, "reid_extract", _fake_extract)
    out_reid_cross = _invoke(
        tools, "reid_compare",
        subject_video_id="v1", subject_track_id="trk_a1",
        object_video_id="v2", object_track_id="trk_b1",
        start_s=0.0, end_s=1.0,
    )
    assert out_reid_cross["available"] is True
    assert out_reid_cross["mode"] == "cross_source_crop"
    assert out_reid_cross["subject_source_id"] == "v1"
    assert out_reid_cross["object_source_id"] == "v2"
    assert out_reid_cross["candidate_only"] is True and out_reid_cross["identity_claim"] is False
    assert out_reid_cross["calibrated"] is False and out_reid_cross["requires_human_review"] is True
    assert extract_sources[-2:] == ["v1", "v2"]

    out_reid_single_v2 = _invoke(
        tools, "reid_compare",
        video_id="v2", subject_track_id="trk_b1", object_track_id="trk_b2",
        start_s=0.0, end_s=1.0,
    )
    assert out_reid_single_v2["available"] is True
    assert out_reid_single_v2["subject_source_id"] == "v2"
    assert scope.coverage_cube.records[-1].source_id == "v2"
    assert _invoke(
        tools, "reid_compare",
        subject_video_id="v1", object_video_id="v_foreign",
        subject_track_id="trk_a1", object_track_id="x",
    )["error"] == "video_missing"


def test_p0_per_source_coverage_evaluator_catches_untouched_v2() -> None:
    """US2 (P0): Inspecting 100% of v1 must NOT satisfy coverage for untouched v2."""
    rec_v1 = {
        "coverage_id": "cov_v1_full",
        "source_id": "v1",
        "record_status": "committed",
        "semantic_status": "succeeded",
        "partition": "inspected",
        "window": {"t_start": 0.0, "t_end": 20.0},
        "timestamps": [{"t": float(k * 0.5)} for k in range(41)],
        "supersedes": [],
    }
    ws_short = _make_ws({"v1": 20.0, "v2": 25.0}, [rec_v1])

    # Single-source legacy behavior on v1 alone has no gaps:
    assert _short_clip_uninspected_gaps(ws_short, 20.0, min_coverage_ratio=0.85) == []
    # Multi-source explicit duration map flags untouched v2:
    gaps_multi = _short_clip_uninspected_gaps(
        ws_short,
        20.0,
        min_coverage_ratio=0.85,
        source_durations={"v1": 20.0, "v2": 25.0},
    )
    assert gaps_multi == [(0.0, 25.0)]

    # Direct SessionRuntimeAdapter._live_completion_evaluator also emits partial naming v2:
    fake_adapter = SimpleNamespace(
        observations=SimpleNamespace(accepted_invocations=[object()]),
        working_set=ws_short,
        _stop_decision=None,
        stop_policy=object(),
        _obs_count_at_falsification=None,
        _obs_count_at_reopen=0,
        _reopen_feedback=(),
        _effort_profile=SimpleNamespace(short_clip_min_coverage_ratio=0.85, l0_top_k=8, long_clip_min_peak_ratio=0.65, require_zoom_on_ambiguity=False),
        _video_duration_s=20.0,
        _source_durations={"v1": 20.0, "v2": 25.0},
        _l0_candidate_windows=[],
        _ambiguity_hints=[],
        _zoom_call_count=0,
        invocations=SimpleNamespace(ledger=ws_short.budget_ledger),
    )
    verdict = SessionRuntimeAdapter._live_completion_evaluator(fake_adapter, {"inspect_video_window"})  # noqa: SLF001
    assert verdict.status == "partial"
    assert verdict.reasons and "v2" in verdict.reasons[0]["text_zh"] and "v2" in verdict.reasons[0]["text_en"]

    # Long-video completion gap also catches untouched long v2 even when v1 is well-inspected:
    rec_v1_long = {
        "coverage_id": "cov_v1_long",
        "source_id": "v1",
        "record_status": "committed",
        "semantic_status": "succeeded",
        "partition": "inspected",
        "window": {"t_start": 0.0, "t_end": 120.0},
        "timestamps": [{"t": float(k * 0.5)} for k in range(241)],
        "supersedes": [],
    }
    ws_long = _make_ws({"v1": 120.0, "v2": 150.0}, [rec_v1_long])
    eff = SimpleNamespace(effort="high", l0_top_k=8, long_clip_min_peak_ratio=0.65, require_zoom_on_ambiguity=False)
    long_gap = _long_clip_completion_gap(
        ws_long,
        120.0,
        effort_profile=eff,
        source_durations={"v1": 120.0, "v2": 150.0},
    )
    assert long_gap is not None
    assert "v2" in long_gap["text_en"] and "v2" in long_gap["text_zh"]


def test_p1_investigate_source_passes_shard_count_linear_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """US3 (P1): investigate_source uses non-geometric shard_count so child N=3 is not starved."""
    from panoptes.agent import scene_guard
    from panoptes.agent.harness.rails.subagent_rail import SubagentRail

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})

    db = _seed_db(tmp_path, "leases")
    for vid in ("v1", "v2", "v3"):
        _reg_video(db, tmp_path, vid, bgr=(10, 10, 10), duration_s=15.0)

    settings = SimpleNamespace(var_dir=str(tmp_path), repo_root=str(tmp_path), agent_timeout_s=30)
    scope = agent_runtime._Scope(  # noqa: SLF001
        db=db,
        settings=settings,
        tenant_id="t1",
        user_id="u1",
        lang="zh",
        context={"video_id": "v1", "video_ids": ["v1", "v2", "v3"]},
        conversation_id="conv_061_lease",
        user_text="排查三个摄像头",
    )
    rail = SubagentRail(
        parent_investigation_id="inv_061",
        parent_run_id="run_061",
        tenant_id="t1",
        user_id="u1",
        authorized_source_ids=("v1", "v2", "v3"),
    )
    ws = _make_ws({"v1": 15.0, "v2": 15.0, "v3": 15.0}, [])
    captured_leases: list[dict[str, Any]] = []
    orig_create_lease = rail.create_lease

    def _spy_lease(*args: Any, **kwargs: Any) -> dict[str, Any]:
        lease = orig_create_lease(*args, **kwargs)
        captured_leases.append({"kwargs": dict(kwargs), "lease": lease})
        return lease

    monkeypatch.setattr(rail, "create_lease", _spy_lease)

    def _fake_session_ctx() -> dict[str, Any]:
        return {
            "working_set": ws,
            "evidence_graph": None,
            "subagent_rail": rail,
            "child_provider": lambda **_k: SimpleNamespace(
                ok=True, status="succeeded", text="checked", evidence_graph=None,
                coverage_delta=[], child_run_id="cr_1", usage={"input_tokens": 5, "output_tokens": 2},
            ),
            "merge_child_graph": lambda _g: 0,
            "record_child_result": lambda _r: None,
        }

    scope.session_context = _fake_session_ctx
    tools = agent_runtime._make_tools(scope, "run_061_lease", resolved=None, model="", session_state=True)  # noqa: SLF001

    _invoke(tools, "investigate_source", source_id="v1", question_zh="查v1", question_en="check v1")
    _invoke(tools, "investigate_source", source_id="v2", question_zh="查v2", question_en="check v2")
    _invoke(tools, "investigate_source", source_id="v3", question_zh="查v3", question_en="check v3")

    assert len(captured_leases) == 3
    for entry in captured_leases:
        assert entry["kwargs"].get("shard_count") == 3
        assert entry["lease"]["allocated_budget"]["max_model_calls"] == 4


def test_p1_vwm_per_source_fair_packing_and_assistant_folding() -> None:
    """US3 (P1): VWM reserves fair per-source quota in _pack_priority_memory and folds verbose old assistant turns."""
    from openjiuwen.core.context_engine import ContextWindow
    from openjiuwen.core.foundation.llm import AssistantMessage, SystemMessage, ToolMessage, UserMessage

    proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_061_vwm",
        token_budget_target=400,
        keep_recent_tool_messages=1,
    )
    # Seed 1 pin on v1 followed by 5 verbose pins on v2
    proc.record_observation(
        observation_id="obs_v1_1",
        source_id="v1",
        window={"t_start": 1.0, "t_end": 5.0},
        artifact_ref={"artifact_id": "a1"},
        source_frame={"presentation_index": 1},
        summary_zh="v1关键证据：红衣行人出现",
        summary_en="v1 critical evidence: pedestrian in red",
        detail_text="v1 critical evidence " * 5,
    )
    for k in range(5):
        proc.record_observation(
            observation_id=f"obs_v2_{k}",
            source_id="v2",
            window={"t_start": float(k * 5), "t_end": float((k + 1) * 5)},
            artifact_ref={"artifact_id": f"b{k}"},
            source_frame={"presentation_index": k + 2},
            summary_zh=f"v2一般记录{k}：" + ("路面车流正常行驶 " * 4),
            summary_en=f"v2 routine note {k}: " + ("traffic flowing smoothly " * 4),
            detail_text=f"v2 routine detail {k} " * 4,
        )

    full = proc.on_get_context_window(lang="zh", emit_trace=False)["rendered_context"]
    assert "src=v1" in full and "src=v2" in full
    packed = proc._pack_priority_memory(full, max_chars=260)  # noqa: SLF001
    assert len(packed) <= 260
    assert "v1" in packed and "v2" in packed

    # Stale verbose assistant messages beyond recent turns fold cleanly under tight token budget
    huge_prose = "这是一段非常长的上一轮思考与推理过程。" * 60
    ctx_win = ContextWindow(
        system_messages=[SystemMessage(content="STATIC_PREFIX")],
        context_messages=[
            UserMessage(content="第一问"),
            AssistantMessage(content=huge_prose, tool_calls=[]),
            ToolMessage(tool_call_id="tc1", content='{"observation": "short"}'),
            UserMessage(content="第二问"),
            AssistantMessage(content="最近一条助手回答保留原文。", tool_calls=[]),
            ToolMessage(tool_call_id="tc2", content='{"observation": "latest tool output"}'),
        ],
    )
    res = proc.apply_to_context_window(ctx_win, lang="zh")
    assert res["tokens_after"] < res["tokens_before"]
    old_asst = ctx_win.context_messages[1]
    assert "[FOLDED_ASSISTANT" in str(old_asst.content)
    # Latest assistant message remains untouched
    assert "最近一条助手回答保留原文" in str(ctx_win.context_messages[4].content)


def test_p2_cross_turn_kv_cache_prefix_immutable_and_scoping_ceiling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """US5 (P2): _prepare splits dynamic cross-turn blocks into [RuntimeDynamicContext] keeping messages[0] hash identical,
    while single-video active tool ceiling remains <= 15 and multi-video exposes coordination tools.
    """
    from panoptes.agent import scene_guard

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})

    db = _seed_db(tmp_path, "kv_061")
    _reg_video(db, tmp_path, "v1", bgr=(20, 20, 20), duration_s=30.0)
    _reg_video(db, tmp_path, "v2", bgr=(40, 40, 40), duration_s=40.0)

    settings = SimpleNamespace(
        var_dir=str(tmp_path),
        repo_root=str(tmp_path),
        agent_runtime="auto",
        agent_timeout_s=30,
        agent_evidence_frames=12,
        agent_evidence_frames_max=48,
        catalog_auto_build=False,
    )
    resolved = SimpleNamespace(
        configured=True,
        profile_id="p_kv",
        source="user",
        base_url="https://gw.example/v1",
        api_key="sk-test",
        fast_model="vision-m",
        strong_model="vision-m",
        vision=True,
    )
    monkeypatch.setattr(agent_runtime.modelconfig, "resolve", lambda *a, **k: resolved)
    monkeypatch.setattr(agent_runtime.modelconfig, "validate_endpoint", lambda *a, **k: "")

    rt = agent_runtime.PanoptesAgentRuntime(settings)
    monkeypatch.setattr(rt, "_ensure_sdk", lambda: True)

    p_turn1 = rt._prepare(  # noqa: SLF001
        db, settings, SimpleNamespace(),
        tenant_id="t1", user_id="u1", profile_id="", lang="zh",
        text="第一路视频里行人什么时候经过？",
        history=[],
        context={"video_id": "v1", "video_ids": ["v1", "v2"]},
    )
    p_turn2 = rt._prepare(  # noqa: SLF001
        db, settings, SimpleNamespace(),
        tenant_id="t1", user_id="u1", profile_id="", lang="zh",
        text="第二路视频里红衣人去哪里了？",
        history=[{"role": "user", "content": "先看第一路"}, {"role": "assistant", "content": "v1已覆盖0-15s"}],
        context={
            "video_id": "v1",
            "video_ids": ["v1", "v2"],
            "task_id": "tsk_99",
            "prior_coverage": {"duration_s": 30.0, "scanned_ranges": [[0.0, 15.0]], "unscanned_ranges": [[15.0, 30.0]]},
        },
    )
    h1 = hashlib.sha256(p_turn1.system_prompt.encode("utf-8")).hexdigest()
    h2 = hashlib.sha256(p_turn2.system_prompt.encode("utf-8")).hexdigest()
    assert h1 == h2, "System prefix SHA-256 changed across turns!"
    assert p_turn2.dynamic_context.startswith("[RuntimeDynamicContext]")
    assert "v1已覆盖0-15s" in p_turn2.dynamic_context and "tsk_99" in p_turn2.dynamic_context

    # Single-video base active tool cap <= 15; multi-video exposes coordination tools
    full_catalog = [
        "get_conversation_context", "get_current_time", "calculate", "inspect_video_window",
        "probe_scene", "detect_window", "count_instances", "measure_gap_window",
        "measure_geometry_window", "mark_moment", "read_frame_text", "update_question_graph",
        "update_hypotheses", "propose_claim", "recall_observation", "scan_video_segments",
        "segment_context", "investigate_source", "reid_compare", "memory_recall",
        "segment_mask", "interact_attribute", "refer_window",
    ]
    single_active = agent_runtime._select_active_tool_names(  # noqa: SLF001
        SimpleNamespace(user_text="画面第几秒有车？", tool_execution_policy={}, context={"video_id": "v1", "video_ids": ["v1"], "video_duration_s": 30.0}),
        full_catalog,
    )
    assert len(single_active) <= 15
    multi_active = agent_runtime._select_active_tool_names(  # noqa: SLF001
        SimpleNamespace(user_text="对比两段视频里的车辆", tool_execution_policy={}, context={"video_id": "v1", "video_ids": ["v1", "v2"], "video_duration_s": 70.0}),
        full_catalog,
    )
    assert {"investigate_source", "reid_compare", "memory_recall"} <= set(multi_active)
    assert "investigate_source" in p_turn1.system_prompt and "subject_video_id" in p_turn1.system_prompt
    contact_active = agent_runtime._select_active_tool_names(  # noqa: SLF001
        SimpleNamespace(user_text="这两个人有没有接触并递给对方袋子？", tool_execution_policy={}, context={"video_id": "v1", "video_ids": ["v1"], "video_duration_s": 30.0}),
        full_catalog,
    )
    assert {"segment_mask", "interact_attribute"} <= set(contact_active)
