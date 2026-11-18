"""046 US5 (T035): Incremental last_seq trace cursor prevents O(N^2) re-scans across 1K/10K events."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from panoptes.agent import run_events
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.invocation import ToolInvocationWrapper
from panoptes.agent.session.runtime import ToolObservationHook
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
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit


def _ws(inv_id: str) -> WorkingSet:
    now = datetime.now(UTC)
    node = QuestionNode(
        question_id="q_turn_1", parent_id=None,
        text={"zh": "长视频事件？", "en": "Long video event?"},
        requirement="required",
        acceptance_criteria=(AcceptanceCriterion(criterion_id="c_1", kind="evidence", description={"zh": "需证据", "en": "Need"}, evidence_policy_ref="043.claim-policy@1"),),
        required_evidence=RequiredEvidence(claim_types=("scene_attribute",), observation_kinds=("visual",), measurement_requirement="not_applicable", measurement_not_applicable_reason=Reason(code="test", text={"zh": "t", "en": "t"}), min_independent_sources=1),
        status="investigating",
    )
    return WorkingSet(
        working_set_id="wrk_inc_1", investigation_id=inv_id, tenant_id="t1", user_id="u1",
        revision=1, parent_revision=0, as_of=now, created_at=now,
        trace_cursor=TraceRef.after_planned(trace_id="trc_inc", run_id="run_inc", last_event_id="evt_0", last_seq=1),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_inc", revision=1),
        question_graph=QuestionGraph(question_graph_id="qg_inc", investigation_id=inv_id, revision=1, as_of=now, root_question_ids=("q_turn_1",), questions=(node,), status="open"),
        entity_graph=EntityGraph(entity_graph_id="eg_inc", investigation_id=inv_id, revision=1, as_of=now, status="active", count_semantics=CountSemantics(detection_count=None, unique_tracklet_count=None, candidate_entity_count=None, dedupe_policy="tracklets_not_entities.v1", fragmentation_policy="breaks_not_merged.v1")),
        hypothesis_set=HypothesisSet(hypothesis_set_id="hs_inc", investigation_id=inv_id, revision=1, as_of=now, status="open"),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_inc", revision=1),
        coverage_cube={"coverage_cube_id": "cc_inc", "investigation_id": inv_id, "revision": 1},
        budget_ledger={"revision": 1, "status": "active", "stopped_by_budget": False},
        delivery_state={"delivery_state_id": "ds_inc", "investigation_id": inv_id, "revision": 1, "as_of": now, "contract_revision": 1, "items": [], "status": "pending"},
        source_joint_state={},
        fingerprints=(Fingerprint(source_id="v1", content_hash="a" * 64, timebase_version="v1", index_version="none", criteria_version="c", model_profile_id="p", tool_versions={"scan": "1"}, prompt_version="p1"),),
        status="current",
    )


def _append_planned_and_finished(db: Database, *, count: int, start_idx: int = 0) -> None:
    import json

    zero_usage = {**{d: 0 for d in DIMENSIONS}, "unknown_dimensions": []}
    producer_json = json.dumps({"role": "session", "actor_id": "test", "version": "1.0"})
    origin_json = json.dumps({"kind": "model", "source": "test", "channel": "session"})
    cov_intent = {"question_id": "q_turn_1", "partition": "sampled", "window": {"t_start": 0.0, "t_end": 1.0, "timebase_id": "tb", "timebase_version": "v1"}, "roi": {"kind": "full_frame", "coordinate_space": "not_applicable", "bbox": None, "polygon": None, "frame_width": None, "frame_height": None, "srid": None, "target_entity_ids": [], "target_tracklet_ids": []}, "modality": "visual", "max_gap_target_s": 1.0, "semantic_required": True, "measurement_required": False}
    now = "2026-11-18T00:00:00Z"
    with db.tx() as cur:
        head = cur.execute("SELECT last_seq FROM agent_trace_heads WHERE trace_id = ?", ("trc_inc",)).fetchone()
        seq = int(head["last_seq"]) if head else 0
        rows = []
        for i in range(start_idx, start_idx + count):
            inv_id = f"call_inc_{i:05d}"
            seq += 1
            plan_payload = {
                "scope": "invocation",
                "plan_status": "approved",
                "capability": {"capability_id": "inspect_video_window", "capability_version": "1.0", "provider_id": "p", "provider_version": "1.0"},
                "question_id": "q_turn_1",
                "gap_kind": "time",
                "why": {"zh": f"w{i}", "en": f"w{i}"},
                "expected_evidence_gain": {"zh": "g", "en": "g"},
                "estimated_usage": zero_usage,
                "coverage_intent": cov_intent,
                "confirmation": {"required": False, "status": "not_required", "confirmed_by": None, "confirmed_at": None, "reason_code": None},
            }
            rows.append((
                f"evt_p_{i:05d}", "run_inc", "t1", "u1", seq, "planned", None,
                json.dumps(plan_payload), now, "panoptes.trace_event@1", "trc_inc", "turn_inc",
                inv_id, None, 1, f"inc.plan.{i}", f"sha256:{i:064x}", now, None, producer_json, origin_json,
            ))
            seq += 1
            fin_payload = {
                "scope": "invocation",
                "status": "succeeded",
                "ended_at": "2026-11-18T00:00:01Z",
                "result": {"ok": True},
                "actual_cost": {
                    "entries": [{"entry_id": f"cost_inc_{i}_1", "kind": "tool", "capability_id": "inspect_video_window", "model_profile_id": None, "prompt_version": None, "usage": zero_usage}],
                    "totals": zero_usage,
                    "budget_left": None,
                    "money": {"amount": None, "currency": None},
                },
            }
            rows.append((
                f"evt_f_{i:05d}", "run_inc", "t1", "u1", seq, "finished", None,
                json.dumps(fin_payload), "2026-11-18T00:00:01Z", "panoptes.trace_event@1", "trc_inc", "turn_inc",
                inv_id, None, 1, f"inc.fin.{i}", f"sha256:{i + 100000:064x}", "2026-11-18T00:00:01Z", None, producer_json, origin_json,
            ))
        cur.executemany(
            "INSERT INTO agent_run_events (event_id, run_id, tenant_id, user_id, seq, type,"
            " round_index, payload_json, created_at, schema_version, trace_id, turn_id,"
            " invocation_id, parent_invocation_id, working_set_revision, idempotency_key,"
            " request_hash, occurred_at, caused_by_event_id, producer_json, origin_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            rows,
        )
        if head:
            cur.execute("UPDATE agent_trace_heads SET last_seq = ?, updated_at = ? WHERE trace_id = ?", (seq, now, "trc_inc"))
        else:
            cur.execute(
                "INSERT INTO agent_trace_heads (trace_id, tenant_id, user_id, last_seq, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                ("trc_inc", "t1", "u1", seq, now, now),
            )


def test_tool_observation_hook_uses_incremental_last_seq_cursor_for_1k_and_10k_events(
    tmp_path: Path, monkeypatch,
) -> None:
    db = Database(tmp_path / "inc_trace.db")
    ledger = BudgetLedger("inv_inc", budget_ledger_id="bl_inc", limits={"model_calls": 100})
    wrapper = ToolInvocationWrapper(
        db, tenant_id="t1", user_id="u1", trace_id="trc_inc", run_id="run_inc",
        turn_id="turn_inc", investigation_id="inv_inc", tools=(), ledger=ledger, config_hash="cfg_inc",
    )
    hook = ToolObservationHook(invocations=wrapper, working_set=_ws("inv_inc"))

    # Seed 500 invocations = 1000 trace events.
    _append_planned_and_finished(db, count=500, start_idx=0)
    proj_1k = hook.projection()
    assert len(proj_1k["invocations"]) == 500

    # Wrap read_trace AFTER 1K projection to ensure next call uses after_seq >= 1000, NEVER after_seq == 0!
    after_seqs: list[int] = []
    real_read_trace = run_events.read_trace

    def _spy_read_trace(*args, **kwargs):
        after_seqs.append(int(kwargs.get("after_seq", 0) or 0))
        return real_read_trace(*args, **kwargs)

    monkeypatch.setattr(run_events, "read_trace", _spy_read_trace)

    # Append 5 invocations = 10 new events, then measure incremental call + parity against full project_trace.
    _append_planned_and_finished(db, count=5, start_idx=500)
    t0 = time.monotonic()
    proj_delta = hook.projection()
    delta_elapsed = time.monotonic() - t0
    assert after_seqs and all(seq >= 1000 for seq in after_seqs), f"Re-scanned from seq=0: {after_seqs}"
    assert len(proj_delta["invocations"]) == 505

    all_events: list[dict[str, Any]] = []
    cursor_seq = 0
    while True:
        page = real_read_trace(db, "t1", "u1", "trc_inc", after_seq=cursor_seq, limit=1000)
        if not page:
            break
        all_events.extend(page)
        cursor_seq = int(page[-1]["seq"])
        if len(page) < 1000:
            break
    expected_full = run_events.project_trace(all_events)
    assert proj_delta == expected_full

    # Append up to 10,000+ total events (4500 more invocations = 9000 more events) and project in batches.
    t_start_10k = time.monotonic()
    for batch in range(18):
        _append_planned_and_finished(db, count=250, start_idx=505 + batch * 250)
        p = hook.projection()
    wall_10k = time.monotonic() - t_start_10k
    assert len(p["invocations"]) == 5005
    assert p["trace_id"] == "trc_inc"
    assert delta_elapsed < 0.2
    # Must stay well below O(N^2) explosion across 10k events.
    assert wall_10k < 15.0
