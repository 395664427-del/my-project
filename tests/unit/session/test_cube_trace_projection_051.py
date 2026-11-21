"""051 follow-up (2026-11-20 SC-006 rerun): coverage-cube trace-bound projection.

Root cause proven on the real 1800s subway rerun (inv_58b97c282be7b5642500c95d):
every tool result embeds the cumulative ``working_set.coverage_cube`` snapshot
(~27–90KB per assessment record).  T022 only sampled typed measurement arrays, so
once the cube passed the 1MiB canonical ceiling (37 records ≈ 1.041MB succeeded;
38+ rejected) EVERY later ``finished`` write failed with ``unsafe_trace_payload:
canonical_bytes`` — 130 executed / 48 finished, the model received
``trace_rejected`` for successful vision calls, evidence never merged, and the
second half of long videos was never inspected.

The fix projects the cube (derived working-set state, NOT observation evidence)
to a bounded pointer + recent-record headers at the same envelope→trace boundary.
The authoritative full cube lives in the working-set store; the full tool result
is persisted behind the summary ref BEFORE projection (Constitution I).  These
tests pin:
* cube-bloated results write through the FULL 041 writer (guard + frozen schema);
* identity/revision/counts survive; bulky derivation never enters the trace;
* small payloads stay byte-for-byte untouched; late path covered;
* no store ⇒ fail-closed rejection; secrets outside the cube still fail closed;
  secrets inside cube records are dropped (never echoed) by the whitelist sample.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.agent.session import measurement_summary as ms
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.invocation import (
    ExecutionOutcome,
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)
from panoptes.platform.db import Database
from panoptes.platform.measurement_payloads import MeasurementPayloadStore
from panoptes.platform.storage import LocalStorage

pytestmark = pytest.mark.unit

TENANT = "tenant_demo"
USER = "user_demo"
INV = "inv_demo"
TRACE = "trc_demo_cube"
RUN = "run_demo_cube"
TURN = "turn_demo_cube"
DIMENSIONS = (
    "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
    "decoded_frames", "storage_bytes",
)


def _usage() -> dict:
    return {**{dimension: 0 for dimension in DIMENSIONS}, "unknown_dimensions": []}


def _cube_record(i: int, *, bulky_boxes: int = 200) -> dict:
    """Real-shaped coverage assessment record (~9KB with bulky derivation)."""
    return {
        "coverage_id": f"cov_{i:04d}",
        "question_id": "q_turn_1",
        "investigation_id": INV,
        "tenant_id": TENANT,
        "user_id": USER,
        "record_status": "committed",
        "semantic_status": "succeeded",
        "semantic_failure_code": None,
        "modality": "visual",
        "partition": "indexed",
        "tool_invocation_id": f"call_{i:04d}",
        "source_id": "v_demo",
        "revision": i + 1,
        "working_set_revision": i + 1,
        "as_of": "2026-11-20T08:00:00Z",
        "created_at": "2026-11-20T08:00:00Z",
        "schema_version": "panoptes.coverage_record@1",
        "supersedes": [],
        "max_gap_s": 1.0,
        "timebase_id": "tb_demo",
        "window": {
            "t_start": float(i * 30), "t_end": float(i * 30 + 30),
            "timebase_id": "tb_demo", "timebase_version": "decoded-v1",
        },
        "timestamps": [{"t": float(j), "frame_no": j} for j in range(20)],
        "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
        "method": {"capability_id": "inspect_video_window", "capability_version": "1.0.0"},
        "measurement_ids": [f"meas_{i:04d}"],
        "observation_ids": [f"obs_{i:04d}"],
        "measurement_validity": "valid",
        "derivation": {
            "kind": "tool_result",
            "source_observations": [{
                "observation_id": f"obs_{i:04d}",
                "boxes": [
                    {"t": float(j), "x1": 1.0, "y1": 2.0, "x2": 3.0, "y2": 4.0}
                    for j in range(bulky_boxes)
                ],
            }],
        },
        "control": {"approved_by": "session", "reason": "coverage assessment"},
    }


def _cube_result(record_count: int, *, bulky_boxes: int = 200) -> dict:
    """inspect_video_window-shaped result carrying the cumulative cube."""
    return {
        "available": True,
        "observation": "拥挤站台窗口观察：多人候车，门态开启。",
        "window": [0.0, 60.0],
        "frames": 16,
        "working_set": {
            "budget": {"calls": 40, "cap": 96, "effort": "max"},
            "coverage": {"ratio": 0.4, "duration_s": 1800.0, "accounted_s": 720.0},
            "coverage_id": f"cov_{record_count:04d}",
            "unseen": [],
            "not_fine": [],
            "coverage_cube": {
                "coverage_cube_id": "cc_demo_cube",
                "investigation_id": INV,
                "revision": record_count + 1,
                "as_of": "2026-11-20T08:30:00Z",
                "records": [_cube_record(i, bulky_boxes=bulky_boxes) for i in range(record_count)],
                "observation_ids": [f"obs_{i:04d}" for i in range(record_count)],
                "negative_assessments": [],
                "failed_history": [],
                "question_texts": {"q_turn_1": "地铁客流统计"},
            },
        },
    }


def _small_envelope() -> dict:
    obs_id = "obs_cube_001"
    content_hash = "sha256:" + "b" * 64
    return {
        "evidence": {"kind": "observation", "id": obs_id, "content_hash": content_hash},
        "observation_type": "visual",
        "source_id": "v_demo",
        "content_hash": content_hash,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": {
            "observation_id": obs_id,
            "window": {"t_start": 0.0, "t_end": 60.0,
                       "timebase_id": "tb_demo", "timebase_version": "decoded-v1"},
            "timestamps": [{"t": float(i), "frame_no": i, "observation_id": obs_id} for i in range(16)],
            "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
            "method": {"capability_id": "inspect_video_window", "capability_version": "1.0.0",
                       "provider_id": "builtin.test", "provider_version": "1.0.0"},
            "summary": {"zh": "多人候车。", "en": "Many passengers waiting."},
        },
        "artifact_refs": [],
    }


def _tool(handler) -> ToolDescriptor:
    return ToolDescriptor(
        capability_id="inspect_video_window",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        permission="read",
        input_schema={
            "type": "object",
            "required": ["video_id"],
            "properties": {"video_id": {"type": "string", "minLength": 1}},
            "additionalProperties": False,
        },
        handler=handler,
    )


def _request(tool: ToolDescriptor) -> PlanRequest:
    return PlanRequest(
        working_set_revision=1,
        question_id="q_demo",
        capability_id=tool.capability_id,
        arguments={"video_id": "v_demo"},
        why={"zh": "需要观察该窗口。", "en": "The window needs inspection."},
        expected_evidence_gain={"zh": "补充窗口证据。", "en": "Add window evidence."},
        gap_kind="time",
        estimated_usage=_usage(),
        estimated_budget_left=_usage(),
        coverage_intent={
            "question_id": "q_demo",
            "partition": "indexed",
            "window": {"t_start": 0.0, "t_end": 60.0,
                       "timebase_id": "tb_demo", "timebase_version": "decoded-v1"},
            "roi": {"kind": "full_frame", "coordinate_space": "not_applicable",
                    "bbox": None, "polygon": None, "frame_width": 1280, "frame_height": 720,
                    "srid": None, "target_entity_ids": [], "target_tracklet_ids": []},
            "modality": "visual",
            "max_gap_target_s": None,
            "semantic_required": False,
            "measurement_required": False,
        },
        idempotency_key="demo.cube.planned.1",
    )


def _setup(tmp_path: Path, handler, *, with_store: bool = True):
    db = Database(tmp_path / "cube.db")
    storage = LocalStorage(tmp_path / "objects")
    store = MeasurementPayloadStore(
        db, storage, tenant_id=TENANT, user_id=USER, investigation_id=INV,
    ) if with_store else None
    ledger = BudgetLedger(
        INV,
        limits={"model_calls": 20, "input_tokens": 10_000, "output_tokens": 2_000,
                "cpu_s": 100, "wall_s": 300, "decoded_frames": 1_000,
                "storage_bytes": 100_000_000},
        as_of="2026-11-20T03:00:00Z",
    )
    tool = _tool(handler)
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id=TENANT, user_id=USER, trace_id=TRACE, run_id=RUN, turn_id=TURN,
        investigation_id=INV, tools=[tool], ledger=ledger, config_hash="cfg_demo_cube",
        measurement_store=store,
    )
    return wrapper, db, store, tool


def _events(db: Database) -> list[dict]:
    return run_events.read_trace(db, TENANT, USER, TRACE, limit=1000)


def _finished_result(events: list[dict]) -> dict:
    finished = [
        item for item in events
        if item["event_type"] == "finished" and item["payload"].get("scope") == "invocation"
    ]
    assert finished, "finished event must exist"
    return finished[-1]["payload"]["result"]


class _FakeStore:
    def __init__(self) -> None:
        self.persisted: list[dict] = []

    def persist(self, payload, *, kind, owner_id=""):
        self.persisted.append(copy.deepcopy(payload))
        # Content-addressed like the real store: same payload ⇒ same ref.
        digest = run_events.canonical_hash(payload)
        return {"artifact_id": f"fake_{digest[:16]}",
                "content_hash": digest, "kind": kind}


# ---------------------------------------------------------------------------
# Acceptance: cube-bloated finished writes through the full 041 writer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("records", [110, 120])
def test_cube_bloat_writes_through_full_writer(tmp_path: Path, records: int) -> None:
    result = _cube_result(records)
    # Precondition: the unprojected result really exceeds the frozen ceiling.
    assert len(run_events.canonical_bytes(result)) > 1024 * 1024
    holder: dict = {}

    def handler(args):
        return ExecutionOutcome(
            observations=(_small_envelope(),),
            coverage_delta=(),
            cost_entries=({"entry_id": "cost_cube_001", "kind": "tool",
                           "capability_id": holder["tool"].capability_id,
                           "model_profile_id": None, "prompt_version": None,
                           "usage": _usage()},),
            budget_left=_usage(),
            result=result,
        )

    wrapper, db, store, tool = _setup(tmp_path, handler)
    holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    view = wrapper.execute(planned["invocation_id"])
    assert view["execution_status"] == "succeeded"

    events = _events(db)
    kinds = [item["event_type"] for item in events]
    assert "observed" in kinds and "finished" in kinds
    for event in events:
        assert len(run_events.canonical_bytes(event)) < 1024 * 1024

    finished_result = _finished_result(events)
    cube = finished_result["working_set"]["coverage_cube"]
    assert cube["projected_state"] == "coverage_cube_pointer"
    assert cube["coverage_cube_id"] == "cc_demo_cube"
    assert cube["revision"] == records + 1
    assert cube["record_count"] == records
    assert cube["observation_id_count"] == records
    assert len(cube["records_sample"]) == min(records, 16)
    # Bulky derivation never enters the trace; headers stay scalar.
    assert "derivation" not in json.dumps(cube, ensure_ascii=False)
    for header in cube["records_sample"]:
        assert set(header) <= set(ms._CUBE_RECORD_SAMPLE_FIELDS) | {"window"}
    # Non-cube working-set facts survive verbatim.
    assert finished_result["working_set"]["coverage"]["ratio"] == 0.4
    assert finished_result["observation"] == result["observation"]
    # Constitution I: the full original result is readable back, hash-identical.
    meta = finished_result["measurement_summary"]
    assert meta["schema_version"] == ms.SUMMARY_SCHEMA_VERSION
    assert meta["arrays"]["working_set.coverage_cube"]["kind"] == "derived_state_pointer"
    assert meta["arrays"]["working_set.coverage_cube"]["record_count"] == records
    full = store.read(meta["full_payload"])
    assert full == result
    assert meta["full_payload"]["content_hash"] == run_events.canonical_hash(result)


def test_pointer_projection_unit_and_deterministic() -> None:
    result = _cube_result(50)
    store = _FakeStore()
    first = ms.summarize_result(result, store=store)
    second = ms.summarize_result(result, store=store)
    assert first is not None and first == second
    cube = first["working_set"]["coverage_cube"]
    assert cube["record_count"] == 50
    assert cube["full_state_ref"] == "working_set_store"
    assert cube["records_sample"][-1]["coverage_id"] == "cov_0049"
    assert cube["records_sample"][-1]["window"] == {"t_start": 1470.0, "t_end": 1500.0}
    assert len(store.persisted) == 2  # full payload persisted before each projection
    assert store.persisted[0] == result
    assert len(run_events.canonical_bytes(first)) < ms.EVENT_PAYLOAD_BUDGET_BYTES


def test_small_cube_payload_byte_identical(tmp_path: Path) -> None:
    result = _cube_result(2, bulky_boxes=2)
    payload = {"scope": "invocation", "attempt": 1, "status": "succeeded", "result": result}
    assert len(run_events.canonical_bytes(payload)) <= ms.EVENT_PAYLOAD_BUDGET_BYTES
    projected = ms.project_finished_payload(payload, store=_FakeStore())
    assert projected == payload
    assert run_events.canonical_bytes(projected) == run_events.canonical_bytes(payload)


def test_late_result_cube_projected() -> None:
    result = _cube_result(120)
    payload = {"rejection_kind": "late_result",
               "late_result": {"attempt": 1, "result": result}}
    projected = ms.project_late_payload(payload, store=_FakeStore())
    cube = projected["late_result"]["result"]["working_set"]["coverage_cube"]
    assert cube["projected_state"] == "coverage_cube_pointer"
    assert cube["record_count"] == 120
    run_events._assert_safe_trace_value(projected)


def test_no_store_fail_closed_no_silent_loss() -> None:
    result = _cube_result(120)
    payload = {"scope": "invocation", "attempt": 1, "status": "succeeded", "result": result}
    projected = ms.project_finished_payload(payload, store=None)
    assert projected == payload  # nothing dropped without durable full persistence
    with pytest.raises(run_events.TraceEventError) as exc:
        run_events._assert_safe_trace_value(projected)
    assert exc.value.code == "unsafe_trace_payload"
    assert "canonical_bytes" in exc.value.details


def test_secret_outside_cube_still_fail_closed(tmp_path: Path) -> None:
    result = _cube_result(120)
    result["credentials"] = {"api_key": "synthetic-not-a-secret"}
    holder: dict = {}

    def handler(args):
        return ExecutionOutcome(
            observations=(_small_envelope(),), coverage_delta=(),
            cost_entries=(), budget_left=_usage(), result=result,
        )

    wrapper, db, _store, tool = _setup(tmp_path, handler)
    holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    with pytest.raises(run_events.TraceEventError) as exc:
        wrapper.execute(planned["invocation_id"])
    assert exc.value.code == "unsafe_trace_payload"
    assert any("sensitive_key" in detail for detail in exc.value.details)
    assert "synthetic-not-a-secret" not in str(exc.value)


def test_secret_inside_cube_record_dropped_not_echoed(tmp_path: Path) -> None:
    result = _cube_result(120)
    result["working_set"]["coverage_cube"]["records"][0]["control"]["api_key"] = "synthetic-not-a-secret"
    holder: dict = {}

    def handler(args):
        return ExecutionOutcome(
            observations=(_small_envelope(),), coverage_delta=(),
            cost_entries=(), budget_left=_usage(), result=result,
        )

    wrapper, db, _store, tool = _setup(tmp_path, handler)
    holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    view = wrapper.execute(planned["invocation_id"])
    assert view["execution_status"] == "succeeded"
    for event in _events(db):
        assert "synthetic-not-a-secret" not in run_events.canonical_bytes(event).decode("utf-8")


def test_count_instances_fragments_over_cap_projected(tmp_path: Path) -> None:
    """051 follow-up: count_instances ``fragments`` (pre-merge detection rows)
    exceeded the generic 256-item array cap on real subway windows
    (array_items:$.payload.result.fragments).  Typed-key + sample projection
    must carry it through the full writer with counts and full ref intact."""
    fragments = [
        {"t": round(i * 0.1, 3), "label": "person", "track_id": f"trk_{i % 30:03d}",
         "bbox": [10.0, 20.0, 40.0, 90.0], "note": "fragment row " + "x" * 120}
        for i in range(600)
    ]
    result = {
        "ok": True, "criterion": "trajectory", "count": 30,
        "instances": [{"instance_id": f"inst_{i:03d}", "track_id": f"trk_{i:03d}"} for i in range(30)],
        "fragments": fragments,
        "statement": {"zh": "窗口内观察到 30 个实例。", "en": "30 instances observed."},
    }
    assert ms._has_over_limit_arrays(result)
    holder: dict = {}

    def handler(args):
        return ExecutionOutcome(
            observations=(_small_envelope(),), coverage_delta=(),
            cost_entries=(), budget_left=_usage(), result=result,
        )

    wrapper, db, store, tool = _setup(tmp_path, handler)
    holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    view = wrapper.execute(planned["invocation_id"])
    assert view["execution_status"] == "succeeded"
    events = _events(db)
    for event in events:
        assert len(run_events.canonical_bytes(event)) < 1024 * 1024
    finished_result = _finished_result(events)
    assert len(finished_result["fragments"]) <= 32
    meta = finished_result["measurement_summary"]
    assert meta["arrays"]["fragments"]["count"] == 600
    assert meta["arrays"]["fragments"]["class_counts"] == {"person": 600}
    assert store.read(meta["full_payload"]) == result
