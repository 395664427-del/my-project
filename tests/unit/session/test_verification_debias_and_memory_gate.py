"""046 US4 (T027): Debiased verification, gap_scan.v1 unification, budget precheck, and memory approval gate."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, core
from panoptes.agent.loop import evidence_units
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.graph_builder import build_turn_evidence_graph, review_turn_evidence_graph
from panoptes.agent.session.invocation import PlanRequest, ToolDescriptor, ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import (
    CountSemantics,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.agent.session.verify import ProducerIdentity, ReviewerIdentity
from panoptes.evidence.coverage import CoverageCube
from panoptes.evidence.graph import EvidenceGraph
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit


def test_review_turn_evidence_graph_removes_preset_correct_and_semantic_true() -> None:
    import panoptes.agent.session.graph_builder as gb

    src = inspect.getsource(gb.review_turn_evidence_graph)
    assert 'answer_correctness="correct"' not in src
    assert "semantic_correct=True" not in src


def test_outer_judge_vlm_checks_budget_ledger_before_calling_model(tmp_path: Path) -> None:
    from panoptes.agent.harness import HarnessRuntime

    db = Database(tmp_path / "budget_precheck.db")
    now = datetime.now(UTC)
    inv_id = "inv_budget_gate"
    node = QuestionNode(
        question_id="q_turn_1",
        parent_id=None,
        text={"zh": "画面中有什么？", "en": "What is in the scene?"},
        requirement="required",
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="c_1",
                kind="evidence",
                description={"zh": "需证据", "en": "Need evidence"},
                evidence_policy_ref="043.claim-policy@1",
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=("scene_attribute",),
            observation_kinds=("visual",),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(code="test", text={"zh": "t", "en": "t"}),
            min_independent_sources=1,
        ),
        status="investigating",
    )
    ws = WorkingSet(
        working_set_id="wrk_bg_1",
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(trace_id="trc_bg", run_id="run_bg", last_event_id="evt_0", last_seq=1),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_bg", revision=1),
        question_graph=QuestionGraph(
            question_graph_id="qg_bg",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            root_question_ids=("q_turn_1",),
            questions=(node,),
            status="open",
        ),
        entity_graph=EntityGraph(
            entity_graph_id="eg_bg",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="active",
            count_semantics=CountSemantics(
                detection_count=None, unique_tracklet_count=None, candidate_entity_count=None,
                dedupe_policy="tracklets_not_entities.v1", fragmentation_policy="breaks_not_merged.v1",
            ),
        ),
        hypothesis_set=HypothesisSet(
            hypothesis_set_id="hs_bg", investigation_id=inv_id, revision=1, as_of=now, status="open",
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_bg", revision=1),
        coverage_cube={"coverage_cube_id": "cc_bg", "investigation_id": inv_id, "revision": 1},
        budget_ledger={"revision": 1, "status": "exhausted", "stopped_by_budget": True},
        delivery_state={
            "delivery_state_id": "ds_bg", "investigation_id": inv_id, "revision": 1,
            "as_of": now, "contract_revision": 1, "items": [], "status": "pending",
        },
        source_joint_state={},
        fingerprints=(
            Fingerprint(
                source_id="v1", content_hash="a" * 64, timebase_version="v1", index_version="idx",
                criteria_version="crit", model_profile_id="prof", tool_versions={"scan": "1"}, prompt_version="p1",
            ),
        ),
        status="current",
    )
    ledger = BudgetLedger(
        inv_id,
        budget_ledger_id="bl_bg_1",
        limits={
            "model_calls": 0, "input_tokens": 0, "output_tokens": 0,
            "cpu_s": 100, "wall_s": 100, "decoded_frames": 100, "storage_bytes": 1000,
        },
    )
    wrapper = ToolInvocationWrapper(
        db, tenant_id="t1", user_id="u1", trace_id="trc_bg", run_id="run_bg",
        turn_id="turn_bg", investigation_id=inv_id, tools=(), ledger=ledger, config_hash="cfg_bg",
    )
    judge_calls: list[Any] = []

    def _forbidden_judge(req: Any) -> dict[str, Any]:
        judge_calls.append(req)
        return {"aspects": {"occurrence": {"content": "supported", "reasoning": "supported"}}}

    b64 = base64.b64encode(cv2.imencode(".png", np.zeros((16, 16, 3), dtype=np.uint8))[1]).decode("ascii")
    img_sha = hashlib.sha256(base64.b64decode(b64)).hexdigest()
    adapter = SessionRuntimeAdapter(
        HarnessRuntime(SimpleNamespace(agent_runtime="openjiuwen", agent_concurrency=1, agent_verify_ssl=False)),
        invocations=wrapper,
        working_set=ws,
        review_judge=_forbidden_judge,
        review_payloads={"obs_bg_1": {"frames": [b64], "observation": "person seen"}},
    )
    graph = build_turn_evidence_graph(
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        policy_version="session.policy@1",
        question_graph=ws.question_graph,
        envelopes=[{
            "evidence": {"kind": "observation", "id": "obs_bg_1"},
            "observation_type": "visual",
            "source_id": "v1",
            "content_hash": f"sha256:{img_sha}",
            "validity": "valid",
            "semantic_status": "succeeded",
            "artifact_refs": [{"kind": "artifact", "id": "art_bg_1", "sha256": img_sha}],
            "typed_payload": {"tool": "scan", "window": {"t_start": 0.0, "t_end": 2.0}, "observation": "person seen"},
        }],
        answer_text="画面中出现一名行人。",
    )
    reviewed = adapter._adjudicate_evidence_graph(
        graph,
        model="fast-m",
        resolved=None,
        query="画面中有什么？",
        lang="zh",
        prompt_version="p1",
        conversation_id="conv_bg",
        built_from_turn=True,
    )
    assert judge_calls == []
    assert reviewed is not None
    assert all(not c.body_eligible for c in reviewed.claims)


def test_measure_gap_window_unified_onto_gap_scan_v1(tmp_path: Path, monkeypatch) -> None:
    # Build synthetic video where two dark objects (left x=[20,70], right x=[110,160]) sit on bright background
    # with coarse overlapping boxes [20,105] and [80,160] (bbox_gap == 0.0) while true pixel gap > 20px!
    vid_path = tmp_path / "gap_test.mp4"
    writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (240, 120))
    for _ in range(20):
        img = np.full((120, 240, 3), 230, dtype=np.uint8)
        img[30:90, 20:70] = (20, 20, 20)
        img[30:90, 110:160] = (20, 20, 20)
        writer.write(img)
    writer.release()

    video = {"id": "v_gap", "rel_path": vid_path.name, "duration_s": 2.0}
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *a, **k: dict(video))
    from panoptes.agent import scene_guard

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})

    class _FakeDetector:
        available = True

        def detect(self, frame, *, t_s: float, frame_index: int):
            return [
                {"label": "person", "score": 0.9, "bbox": [20.0, 30.0, 105.0, 90.0]},
                {"label": "bicycle", "score": 0.9, "bbox": [80.0, 30.0, 160.0, 90.0]},
            ]

    from panoptes.smallmodel import detector as det_mod

    fake_weights = tmp_path / "fake.onnx"
    fake_weights.write_bytes(b"fake")
    monkeypatch.setattr(det_mod, "resolve_model_path", lambda *a, **k: fake_weights)
    monkeypatch.setattr(det_mod, "YoloXDetector", lambda *a, **k: _FakeDetector())

    settings = SimpleNamespace(var_dir=str(tmp_path), agent_timeout_s=30, retrieval_enabled=False)
    scope = agent_runtime._Scope(
        db=object(), settings=settings, tenant_id="t1", user_id="u1", lang="zh",
        context={"video_ids": ["v_gap"]}, conversation_id="conv_gap",
    )
    resolved = SimpleNamespace(
        api_key="k", base_url="http://127.0.0.1:9/v1", source="",
        fast_model="m", strong_model="m", vision=True,
    )
    tools = agent_runtime._make_tools(scope, "run_gap", resolved=resolved, model="m")
    det_res = json.loads(asyncio.run(tools["detect_window"].invoke({"start_s": 0.0, "end_s": 1.8})))
    tracks = det_res.get("tracks") or []
    assert len(tracks) >= 2
    tids = [tracks[0]["track_id"], tracks[1]["track_id"]]

    gap_res = json.loads(asyncio.run(tools["measure_gap_window"].invoke({"start_s": 0.0, "end_s": 1.8, "track_pair": tids})))
    assert gap_res["method"] == "gap_scan.v1"
    assert gap_res["method_owner"] == "gap_scan"
    assert "cross_check" in gap_res
    assert gap_res["validity"] == "valid"
    assert float(gap_res["gap_px"]) > 20.0


def test_remember_evidence_unit_requires_verified_head_claims_for_approval(tmp_path: Path) -> None:
    db = Database(tmp_path / "mem_gate.db")
    fp = {
        "source_id": "v_mem",
        "content_hash": "a" * 64,
        "timebase_version": "tb@1",
        "index_version": "none",
        "criteria_version": "crit@1",
        "model_profile_id": "m@1",
        "tool_versions": {"scan": "1.0"},
        "prompt_version": "p@1",
    }
    answer = {
        "text": {"zh": "2.0s 看见红包。", "en": "Saw red bag at 2.0s."},
        "observed_windows": [{"t_start": 0.0, "t_end": 4.0}],
        "citations": [{"citation_id": "cit_1", "observation_id": "obs_1", "locator": {"frame_path": "f1.jpg", "time": 2.0}}],
    }

    # Case 1: unverified graph -> persisted as pending_review, never reusable by lookup().
    unverified_graph = build_turn_evidence_graph(
        investigation_id="inv_mem",
        tenant_id="t1",
        user_id="u1",
        policy_version="p1",
        question_graph=SimpleNamespace(questions=[]),
        envelopes=[{
            "evidence": {"kind": "observation", "id": "obs_1"},
            "observation_type": "visual",
            "source_id": "v_mem",
            "content_hash": "sha256:" + "a" * 64,
            "validity": "valid",
            "semantic_status": "succeeded",
            "artifact_refs": [{"kind": "artifact", "id": "art_1"}],
            "typed_payload": {"tool": "scan", "window": {"t_start": 0.0, "t_end": 4.0}, "observation": "red bag"},
        }],
        answer_text="2.0s 看见红包。",
    )
    uid_unverified = core._remember_evidence_unit(
        db, tenant_id="t1", user_id="u1", video_id="v_mem", question="包在哪里？",
        lang="zh", answer=answer, run_id="run_unv", fingerprint=fp,
        acceptance_policy_ref="043.claim-policy@1", t_start=0.0, t_end=4.0,
        investigation_id="inv_mem", evidence_graph=unverified_graph,
    )
    assert uid_unverified
    hit_unv = evidence_units.lookup(
        db, tenant_id="t1", user_id="u1", video_id="v_mem", question="包在哪里？",
        t_start=0.0, t_end=4.0, method="agent_loop", fingerprint=fp,
        acceptance_policy_ref="043.claim-policy@1",
    )
    assert hit_unv is not None and hit_unv["status"] == "stale"
    assert hit_unv["reason"] == "memory_not_approved"

    # Case 2: verified graph where head claim has body_eligible=True and formal/content/reasoning performed+supported -> approved!
    verified_claim = SimpleNamespace(
        claim_id="clm_ok",
        lifecycle_state="active",
        status="confirmed",
        body_eligible=True,
        verification_ids=("ver_ok",),
        citation_ids=("cit_1",),
    )
    verified_graph = SimpleNamespace(
        claims=(verified_claim,),
        head_claim_ids=("clm_ok",),
        verifications=({
            "verification_id": "ver_ok",
            "formal": {"execution_status": "performed", "verdict": "supported"},
            "content": {"execution_status": "performed", "verdict": "supported"},
            "reasoning": {"execution_status": "performed", "verdict": "supported"},
        },),
    )
    uid_verified = core._remember_evidence_unit(
        db, tenant_id="t1", user_id="u1", video_id="v_mem", question="包在哪里已复核？",
        lang="zh", answer=answer, run_id="run_ver", fingerprint=fp,
        acceptance_policy_ref="043.claim-policy@1", t_start=0.0, t_end=4.0,
        investigation_id="inv_mem", evidence_graph=verified_graph,
    )
    assert uid_verified
    hit_ver = evidence_units.lookup(
        db, tenant_id="t1", user_id="u1", video_id="v_mem", question="包在哪里已复核？",
        t_start=0.0, t_end=4.0, method="agent_loop", fingerprint=fp,
        acceptance_policy_ref="043.claim-policy@1",
    )
    assert hit_ver is not None and hit_ver["status"] == "match"
