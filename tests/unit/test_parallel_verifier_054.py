"""054 T020 (US4): TDD tests for bounded-concurrent verifier adjudication,
Top-4 claim-observation binding (preventing 1-frame starvation), honest blur
limitation exemption, and 041/BudgetLedger verifier cost accounting (FR-014..FR-017).
"""
from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from panoptes.agent.loop import runtime as loop_runtime, verifier_judge
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.graph_builder import (
    build_turn_evidence_graph,
    review_turn_evidence_graph,
)
from panoptes.agent.session.invocation import ToolInvocationWrapper, observation_envelope
from panoptes.agent.session.runtime import SessionRuntimeAdapter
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
from panoptes.agent.session.stop import StopPolicy
from panoptes.agent.session.verify import ProducerIdentity, ReviewerIdentity
from panoptes.evidence.coverage import CoverageCube
from panoptes.evidence.graph import (
    ArtifactRef,
    Citation,
    Claim,
    ClaimPolicy,
    CodecTimeBase,
    EvidenceGraph,
    Observation,
    SourceFrameLocator,
    Window,
)
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit

_MEDIA_HASH_HEX = "a" * 64


def _make_frame_b64(seed: int) -> tuple[str, str]:
    img = np.zeros((24, 24, 3), dtype=np.uint8)
    img[:, :] = ((seed * 29) % 250, 90, 180)
    ok, buf = cv2.imencode(".png", img)
    assert ok
    raw = buf.tobytes()
    return base64.b64encode(raw).decode("ascii"), hashlib.sha256(raw).hexdigest()


_FAKE_B64, _FAKE_SHA = _make_frame_b64(1)


def _roi_full() -> dict[str, Any]:
    return {
        "kind": "full_frame",
        "coordinate_space": "not_applicable",
        "bbox": None,
        "polygon": None,
        "frame_width": 640,
        "frame_height": 360,
        "srid": None,
        "target_entity_ids": [],
        "target_tracklet_ids": [],
    }


def _question_graph(
    *,
    claim_types: list[str] | tuple[str, ...] = ("temporal_localization",),
    inv_id: str = "inv_pv_054",
) -> QuestionGraph:
    now = datetime.now(UTC)
    q_node = QuestionNode(
        question_id="q_turn_1",
        parent_id=None,
        text=LocalizedText(zh="核实画面事件", en="Verify video events"),
        requirement="required",
        dependencies=(),
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="crit_1",
                kind="answer",
                description=LocalizedText(zh="核实", en="Verify"),
                evidence_policy_ref="043.claim-policy@1",
                expression_ref=None,
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=list(claim_types),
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
        delivery_ids=("del_1",),
        allowed_terminal_states=("satisfied", "falsified"),
        status="investigating",
        status_reason=None,
        reopened_from_question_id=None,
        evidence_ids=(),
    )
    return QuestionGraph(
        question_graph_id="qg_pv",
        investigation_id=inv_id,
        revision=1,
        as_of=now,
        supersedes_graph_id=None,
        root_question_ids=("q_turn_1",),
        questions=(q_node,),
        status="open",
    )


def _obs_envelope(
    idx: int,
    *,
    t0: float,
    t1: float,
    tool: str = "dense_frames",
    tier: str = "l2_dense",
    text: str = "骑手经过斑马线",
    n_frames: int = 8,
    inv_id: str = "inv_pv_054",
    tenant_id: str = "t1",
    user_id: str = "u1",
) -> dict[str, Any]:
    obs_id = f"obs_pv_{idx:03d}"
    art_id = f"art_pv_{idx:03d}"
    frame_b64, art_sha = _make_frame_b64(idx + 1)
    frame_art = ArtifactRef(artifact_id=art_id, kind="frame_jpeg", sha256=art_sha)
    fps = n_frames / max(0.5, t1 - t0)
    src_frames: list[SourceFrameLocator] = []
    timestamps_flt: list[float] = []
    for k in range(n_frames):
        tk = round(t0 + (k + 0.5) * (t1 - t0) / max(1, n_frames), 3)
        timestamps_flt.append(tk)
        src_frames.append(
            SourceFrameLocator(
                source_id="v1",
                stream_index=0,
                timebase_id="tb_v1",
                timebase_version="1",
                presentation_index=idx * 20 + k,
                decode_index=idx * 20 + k,
                pts_ticks=int(round(tk * 1000)),
                codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
                source_start_pts_ticks=0,
                pts_time_s=tk,
                normalized_t_s=tk,
                frame_artifact_ref=frame_art,
                decode_status="decoded",
                seek_measurement_id=None,
                clock_source="decoded_pts",
                calibration_ref=None,
                estimated=False,
                estimation_reason=None,
                boundary_eligible=True,
            )
        )
    obs = loop_runtime.observation_from_frames(
        investigation_id=inv_id,
        tenant_id=tenant_id,
        user_id=user_id,
        observation_id=obs_id,
        tool_invocation_id=f"call_pv_{idx:03d}",
        source_id="v1",
        timebase_id="tb_v1",
        timebase_version="1",
        window=Window(t_start=t0, t_end=t1, timebase_id="tb_v1", timebase_version="1"),
        roi=loop_runtime.full_frame_roi(),
        modality="visual",
        method=loop_runtime.method_for_tool(tool, {"start_s": t0, "end_s": t1, "fps": fps}),
        timestamps=timestamps_flt,
        decoded_frame_count=n_frames,
        model_input_frame_count=n_frames,
        semantic_success_frame_count=n_frames,
        source_frames=src_frames,
        frame_artifact_refs=[frame_art] * n_frames,
        observation_type="visual",
        semantic_status="succeeded",
        validity="valid",
        payload_fields={
            "tool": tool,
            "density_tier": tier,
            "parameters": {"tool": tool, "start_s": t0, "end_s": t1, "fps": fps},
            "observation": text,
        },
        content_hash="sha256:" + _MEDIA_HASH_HEX,
    )
    env = observation_envelope(obs)
    env["_obs_obj"] = obs
    env["_raw_frames"] = [frame_b64 for _ in range(n_frames)]
    return env


def _cube_for_envelopes(envs: list[dict[str, Any]], *, inv_id: str = "inv_pv_054") -> CoverageCube:
    cube = CoverageCube(coverage_cube_id=f"cc_{inv_id}", investigation_id=inv_id)
    for idx, env in enumerate(envs):
        obs = env["_obs_obj"]
        cube.commit(obs, coverage_id=f"cov_{obs.observation_id}_{idx}", question_id="q_turn_1", partition="sampled")
    return cube


def test_review_turn_evidence_graph_runs_concurrently_with_deterministic_order() -> None:
    """FR-014 (D7a): review_turn_evidence_graph runs up to 4 workers concurrently, keeps order & isolates errors."""
    envs = [
        _obs_envelope(i + 1, t0=float(i * 10), t1=float((i + 1) * 10), text=f"片段 {i} 出现目标")
        for i in range(6)
    ]
    raw_payloads = {
        e["evidence"]["id"]: {
            "tool": "dense_frames",
            "frames": e["_raw_frames"],
            "observation": e["typed_payload"]["observation"],
        }
        for e in envs
    }
    answer = "\n".join(f"- t={i * 10 + 1.0:.1f}-{(i + 1) * 10 - 1.0:.1f}s 片段 {i} 出现目标。" for i in range(6))
    graph = build_turn_evidence_graph(
        investigation_id="inv_pv_054",
        tenant_id="t1",
        user_id="u1",
        policy_version="043.claim-policy@1",
        question_graph=_question_graph(),
        envelopes=envs,
        answer_text=answer,
    )
    assert len(graph.claims) == 6
    expected_claim_order = [c.claim_id for c in graph.claims]
    cube = _cube_for_envelopes(envs)

    call_lock = threading.Lock()
    call_threads: list[str] = []
    failing_cid = expected_claim_order[2]

    def _mock_judge(context: dict[str, Any]) -> dict[str, Any]:
        time.sleep(0.35)
        with call_lock:
            call_threads.append(threading.current_thread().name)
        claim_obj = context.get("claim") or {}
        if claim_obj.get("claim_id") == failing_cid:
            raise RuntimeError("transient_judge_failure")
        return {
            "aspects": {"occurrence": {"content": "supported", "reasoning": "supported"}},
            "reason": {"zh": "画面与命题一致", "en": "frames match claim"},
        }

    producer = ProducerIdentity(
        provider_id="p", model_id="fast-m", prompt_id="p1", context_hash="ch_p", method_id="m"
    )
    reviewer = ReviewerIdentity(
        kind="model",
        reviewer_id="rev:strong-m",
        provider_id="p",
        model_id="strong-m",
        prompt_id="v1",
        context_hash="ch_r",
        method_id="session.content_review.multimodal",
        basis="different_model",
    )

    t_start = time.monotonic()
    reviewed, results = review_turn_evidence_graph(
        graph,
        tenant_id="t1",
        user_id="u1",
        producer=producer,
        reviewer=reviewer,
        judge=_mock_judge,
        coverage_cube=cube,
        raw_payloads=raw_payloads,
        expected_media_hashes={"v1": _MEDIA_HASH_HEX},
        independent_required=False,
    )
    elapsed = time.monotonic() - t_start

    assert len(call_threads) == 6, f"Expected judge invoked for all 6 claims, got {len(call_threads)}"
    assert elapsed < 1.15, f"Expected concurrent waves (<1.15s) for 6x0.35s judge calls, took {elapsed:.2f}s"
    assert reviewed is not None
    assert [res.candidate.claim.claim_id for res in results] == expected_claim_order
    # Failing 1 claim must not abort the remaining 5 claims; revised claims merge in exact index order
    assert [c.claim_id for c in reviewed.claims if c.body_eligible] == [
        f"{cid}_r2" for cid in expected_claim_order if cid != failing_cid
    ]


def test_claim_binding_caps_top_k_observations_to_prevent_frame_starvation() -> None:
    """FR-015 (D7b): Bind <=4 highest-density overlapping observations; _readable_content avoids 1-frame starvation."""
    envs: list[dict[str, Any]] = []
    for i in range(10):
        envs.append(
            _obs_envelope(
                i + 1,
                t0=float(i * 9),
                t1=float(i * 9 + 8.5),
                tool="scan",
                tier="l1_coarse",
                text=f"远端常规车流 {i * 9}-{i * 9 + 8.5}s 骑手经过",
                n_frames=4,
            )
        )
    # 2 overlapping coarse scans on 90-100s
    envs.append(_obs_envelope(11, t0=90.0, t1=100.0, tool="scan", tier="l1_coarse", text="90-100s 骑手粗扫", n_frames=4))
    envs.append(_obs_envelope(12, t0=88.0, t1=102.0, tool="scan", tier="l1_coarse", text="88-102s 粗扫", n_frames=4))
    # 6 overlapping high-density dense_frames/zoom around 92-97s so Top-4 capping MUST actively prune >=2
    envs.append(_obs_envelope(13, t0=92.0, t1=97.0, tool="dense_frames", tier="l2_dense", text="t=93-96s 黄衣骑手斜穿斑马线", n_frames=8))
    envs.append(_obs_envelope(14, t0=93.0, t1=96.0, tool="zoom", tier="l3_zoom", text="t=93.5-95.5s 放大看清骑手", n_frames=8))
    envs.append(_obs_envelope(15, t0=91.0, t1=96.5, tool="dense_frames", tier="l2_dense", text="t=93-96s 骑手进入非机动车道", n_frames=8))
    envs.append(_obs_envelope(16, t0=92.5, t1=95.5, tool="dense_frames", tier="l2_dense", text="t=93-95s 骑手未戴头盔细节", n_frames=8))
    envs.append(_obs_envelope(17, t0=91.5, t1=96.0, tool="dense_frames", tier="l2_dense", text="t=92-96s 骑手接近斑马线中段", n_frames=8))
    envs.append(_obs_envelope(18, t0=92.8, t1=95.8, tool="dense_frames", tier="l2_dense", text="t=93-95.8s 骑手轨迹继续向前", n_frames=8))

    graph = build_turn_evidence_graph(
        investigation_id="inv_pv_054",
        tenant_id="t1",
        user_id="u1",
        policy_version="043.claim-policy@1",
        question_graph=_question_graph(),
        envelopes=envs,
        answer_text="t=93.0–96.0s 骑手斜穿斑马线细节清晰。",
    )
    assert len(graph.claims) == 1
    bound_ids = list(graph.claims[0].evidence_ids)
    assert len(bound_ids) <= 4, f"Expected Top-4 observations bound, got {len(bound_ids)}: {bound_ids}"
    assert "obs_pv_014" in bound_ids and "obs_pv_013" in bound_ids

    # Even if all 18 frame-bearing reads reach _readable_content directly, dense/zoom reads avoid 1-frame starvation
    dense_frame_b64s = {f for e in envs if e["typed_payload"]["density_tier"] in {"l2_dense", "l3_zoom"} for f in e["_raw_frames"]}
    reads_18 = [
        SimpleNamespace(
            content={
                "tool": e["typed_payload"]["tool"],
                "density_tier": e["typed_payload"]["density_tier"],
                "frames": e["_raw_frames"],
                "parameters": e["typed_payload"]["parameters"],
                "observation": e["typed_payload"]["observation"],
            }
        )
        for e in envs
    ]
    frames, _texts = verifier_judge._readable_content(reads_18)  # noqa: SLF001
    dense_returned = sum(1 for f in frames if f in dense_frame_b64s)
    assert dense_returned >= 14, f"Expected dense/zoom priority quota >=14 frames out of 24, got {dense_returned} (1-frame starvation!)"
    assert len(frames) <= verifier_judge.MAX_REVIEW_FRAMES
    # Top bound 4 reads yield 24 frames (6 frames per observation)
    bound_reads = [
        SimpleNamespace(
            content={
                "tool": e["typed_payload"]["tool"],
                "density_tier": e["typed_payload"]["density_tier"],
                "frames": e["_raw_frames"],
                "parameters": e["typed_payload"]["parameters"],
                "observation": e["typed_payload"]["observation"],
            }
        )
        for e in envs if e["evidence"]["id"] in set(bound_ids)
    ]
    bound_frames, _ = verifier_judge._readable_content(bound_reads)  # noqa: SLF001
    assert len(bound_frames) == 24


def test_honest_blur_limitation_not_penalized_as_strong_negative_reopen() -> None:
    """FR-016 (D7c): Honest blur/distance/occlusion statement avoids not_independent reopen; whole-clip absence stays strict."""
    envs = [
        _obs_envelope(1, t0=48.0, t1=58.0, tool="dense_frames", tier="l2_dense", text="t=50-56s 画面较远模糊，无法辨认车牌"),
        _obs_envelope(2, t0=0.0, t1=20.0, tool="dense_frames", tier="l2_dense", text="0-20s 只有机动车通行"),
    ]
    raw_payloads = {
        e["evidence"]["id"]: {
            "tool": "dense_frames",
            "frames": e["_raw_frames"],
            "observation": e["typed_payload"]["observation"],
        }
        for e in envs
    }
    graph = build_turn_evidence_graph(
        investigation_id="inv_pv_054",
        tenant_id="t1",
        user_id="u1",
        policy_version="043.claim-policy@1",
        question_graph=_question_graph(claim_types=("negative",)),
        envelopes=envs,
        answer_text="**看不清的部分**：t=50–56s 画面模糊无法确认。\n全片未出现任何行人。",
    )
    assert len(graph.claims) == 2
    blur_claim = next(c for c in graph.claims if "画面模糊" in c.statement.zh)
    neg_claim = next(c for c in graph.claims if "全片未出现任何行人" in c.statement.zh)
    assert blur_claim.claim_type != "negative"
    assert neg_claim.claim_type == "negative"

    same_identity_prod = ProducerIdentity(
        provider_id="p", model_id="same-m", prompt_id="p1", context_hash="ch_same", method_id="m"
    )
    same_identity_rev = ReviewerIdentity(
        kind="model",
        reviewer_id="verifier:same-m",
        provider_id="p",
        model_id="same-m",
        prompt_id="v1",
        context_hash="ch_same",
        method_id="session.content_review.multimodal",
        basis="same_model_same_context",
    )
    reviewed, results = review_turn_evidence_graph(
        graph,
        tenant_id="t1",
        user_id="u1",
        producer=same_identity_prod,
        reviewer=same_identity_rev,
        judge=lambda _ctx: {
            "aspects": {"occurrence": {"content": "supported", "reasoning": "supported"}},
            "reason": {"zh": "如实说明", "en": "honest limitation"},
        },
        coverage_cube=_cube_for_envelopes(envs),
        raw_payloads=raw_payloads,
        expected_media_hashes={"v1": _MEDIA_HASH_HEX},
    )
    assert reviewed is not None
    by_id = {res.candidate.claim.claim_id: res for res in results}
    blur_res = by_id[blur_claim.claim_id]
    neg_res = by_id[neg_claim.claim_id]
    assert not any(
        getattr(getattr(r, "reason", None), "code", "") == "not_independent"
        for r in (blur_res.reopens or ())
    )
    assert any(
        getattr(getattr(r, "reason", None), "code", "") == "not_independent"
        for r in (neg_res.reopens or ())
    )


def test_verifier_costs_committed_to_budget_ledger_and_proof(tmp_path: Path) -> None:
    """FR-017 (D7d): _adjudicate_evidence_graph commits verifier_judge costs into 041/BudgetLedger & non-empty proof."""
    now = datetime.now(UTC)
    db = Database(tmp_path / "ver_cost_054.db")
    inv_id = "inv_vc_054"
    ledger = BudgetLedger(
        inv_id,
        budget_ledger_id="bl_vc_054",
        limits={"model_calls": 40, "wall_s": 300.0, "input_tokens": None, "output_tokens": None},
    )
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="t1",
        user_id="u1",
        trace_id="trc_vc_054",
        run_id="run_vc_054",
        turn_id="turn_vc_054",
        investigation_id=inv_id,
        tools=(),
        config_hash="cfg_vc",
        ledger=ledger,
    )
    qg = _question_graph(inv_id=inv_id)
    envs = [_obs_envelope(1, t0=1.0, t1=5.0, text="1-5s 目标清晰可见", inv_id=inv_id)]
    graph = build_turn_evidence_graph(
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        policy_version="043.claim-policy@1",
        question_graph=qg,
        envelopes=envs,
        answer_text="t=1.0–5.0s 目标清晰可见。",
    )
    cube = _cube_for_envelopes(envs, inv_id=inv_id)
    ws = WorkingSet(
        working_set_id="wrk_vc_1",
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(trace_id="trc_vc_054", run_id="run_vc_054", last_event_id="evt_b", last_seq=1),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_vc", revision=1),
        question_graph=qg,
        entity_graph=EntityGraph(
            entity_graph_id="eg_vc",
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
            hypothesis_set_id="hs_vc",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="open",
            hypotheses=(),
            supersedes_set_id=None,
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_vc", revision=1, head_claim_ids=()),
        coverage_cube={
            "coverage_cube_id": cube.coverage_cube_id,
            "investigation_id": inv_id,
            "revision": 1,
            "records": [rec.model_dump(mode="json") for rec in cube.records],
        },
        budget_ledger=ledger.snapshot(),
        delivery_state=DeliveryState(
            delivery_state_id="ds_vc",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            contract_revision=1,
            items=(
                DeliveryItem(
                    delivery_id="del_1",
                    kind="report",
                    requirement="optional",
                    title=LocalizedText(zh="报告", en="Report"),
                    status="pending",
                    requested_claim_ids=(),
                    artifact_refs=(),
                    validation=DeliveryValidation(
                        exists=False, schema_valid=False, content_valid=False, references_valid=False, bilingual_valid=False, checked_at=None, error_codes=("not_checked",)
                    ),
                    missing_reason=None,
                    alternatives=(),
                    created_at=now,
                    updated_at=now,
                ),
            ),
            status="pending",
        ),
        source_joint_state={},
        evidence_unit_refs=(),
        fingerprints=(
            Fingerprint(
                source_id="v1",
                content_hash=_MEDIA_HASH_HEX,
                timebase_version="1",
                index_version="none",
                criteria_version="1",
                model_profile_id="p_vc",
                tool_versions={"dense_frames": "1"},
                prompt_version="1",
            ),
        ),
        compression=Compression(),
        status="current",
    )

    from panoptes.agent.harness.runtime import HarnessRuntime

    adapter = SessionRuntimeAdapter(
        HarnessRuntime(SimpleNamespace(agent_runtime="off")),
        invocations=wrapper,
        working_set=ws,
        stop_policy=StopPolicy(),
    )
    adapter._review_payloads["obs_pv_001"] = {
        "tool": "dense_frames",
        "frames": envs[0]["_raw_frames"],
        "observation": "1-5s 目标清晰可见",
    }

    def _judge(ctx: dict[str, Any]) -> dict[str, Any]:
        _judge.usage.append(SimpleNamespace(ok=True, input_tokens=300, output_tokens=80, latency_s=0.45))
        _judge.image_counts.append(len(verifier_judge._readable_content(ctx.get("reads") or ())[0]))
        return {
            "aspects": {"occurrence": {"content": "supported", "reasoning": "supported"}},
            "reason": {"zh": "确认", "en": "ok"},
        }

    _judge.usage = []
    _judge.image_counts = []
    _judge.model = "strong-judge"
    _judge.prompt_version = "verifier@1"
    adapter._review_judge = _judge

    resolved = SimpleNamespace(
        configured=True,
        profile_id="p_vc",
        source="test",
        fast_model="fast-m",
        strong_model="strong-judge",
    )
    adapter._adjudicate_evidence_graph(
        graph,
        model="fast-m",
        resolved=resolved,
        query="核实目标",
        lang="zh",
        prompt_version="p1",
        conversation_id="conv_vc",
        built_from_turn=True,
    )

    assert len(_judge.usage) == 1, "Expected judge to be invoked once in test_verifier_costs..."
    snap = ledger.snapshot()
    verifier_entries = [e for e in snap["entries"] if e["capability_id"] == "session.verifier_judge"]
    assert verifier_entries, f"Expected session.verifier_judge in ledger entries, got {snap['entries']}"
    assert snap["limits"]["model_calls"]["used"] >= 1
    assert snap["limits"]["input_tokens"]["used"] >= 300
    assert snap["limits"]["output_tokens"]["used"] >= 80
    proof = adapter.review_cost_proof()
    assert proof["attributions"], "review_cost_proof() must include real ReviewCostAttribution rows"
    assert proof["review_entry_ids"], "review_cost_proof() must link non-empty review_entry_ids"
