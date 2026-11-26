"""051 T022/L1.1: measurement payload summarization + full refs (Constitution I).

Regression for the real-gateway subway coverage collapse: the first 051 wave
raised the runtime measurement-array cap 256→4096, but crowded-window payloads
(hundreds of detections ~300B each + cumulative track boxes) still exceeded the
frozen 1MiB ``canonical_bytes`` ceiling — and the frozen 041 JSON Schema still
caps every SafeValue array at 256 items.  Rejected observed/finished events meant
the window's evidence never entered the trace and vision/detect tools failed
mid-run (47% of the morning run left uninspected).

These tests pin the summary boundary contract:
* 614/1500/4096-detection envelopes write successfully through the **full** 041
  writer (runtime guard + frozen JSON Schema), with counts/track_ids preserved;
* the complete original payload is persisted **before** summarization and is
  readable back through the ref with an identical content hash (Constitution I);
* graph rebuild + count propositions still work from the summary envelope;
* secrets/sensitive keys, generic 257-item arrays and the canonical ceiling stay
  fail-closed; small payloads remain byte-for-byte untouched;
* store unavailable / persistence failure ⇒ no summarization (fail-closed).

Honest boundary (documented, not hidden): the entity-graph reducer consumes the
*sampled* rows, so ``entity_graph.count_semantics.detection_count`` reflects the
sample, not the full array.  Full counts remain in the envelope's preserved
``counts``/``count_semantics`` aggregates and in the full payload behind the ref.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events
from panoptes.agent.session import measurement_summary as ms
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.graph_builder import (
    build_turn_evidence_graph,
    observation_from_envelope,
)
from panoptes.agent.session.invocation import (
    ExecutionOutcome,
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)
from panoptes.agent.session.reducer import reduce_observations_to_entity_graph
from panoptes.agent.session.state import CountSemantics, EntityGraph
from panoptes.platform.db import Database
from panoptes.platform.measurement_payloads import MeasurementPayloadStore
from panoptes.platform.storage import LocalStorage

pytestmark = pytest.mark.unit

TENANT = "tenant_demo"
USER = "user_demo"
INV = "inv_demo"
TRACE = "trc_demo_measurement"
RUN = "run_demo_measurement"
TURN = "turn_demo_measurement"
DIMENSIONS = (
    "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
    "decoded_frames", "storage_bytes",
)
OBS_ID = "obs_measurement_001"
COV_ID = "cov_measurement_001"


def _usage() -> dict:
    return {**{dimension: 0 for dimension in DIMENSIONS}, "unknown_dimensions": []}


def _tool(handler) -> ToolDescriptor:
    return ToolDescriptor(
        capability_id="video.detect",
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


def _request(tool: ToolDescriptor, **changes) -> PlanRequest:
    values = {
        "working_set_revision": 1,
        "question_id": "q_demo",
        "capability_id": tool.capability_id,
        "arguments": {"video_id": "v_demo"},
        "why": {"zh": "需要核对拥挤窗口的检测数量。", "en": "The crowded window needs a detection count."},
        "expected_evidence_gain": {
            "zh": "补充该窗口的确定性检测证据。",
            "en": "Add deterministic detection evidence for this window.",
        },
        "gap_kind": "measurement",
        "estimated_usage": _usage(),
        "estimated_budget_left": _usage(),
        "coverage_intent": {
            "question_id": "q_demo",
            "partition": "indexed",
            "window": {
                "t_start": 0.0, "t_end": 60.0,
                "timebase_id": "tb_demo", "timebase_version": "decoded-v1",
            },
            "roi": {
                "kind": "full_frame", "coordinate_space": "not_applicable",
                "bbox": None, "polygon": None, "frame_width": 1280, "frame_height": 720,
                "srid": None, "target_entity_ids": [], "target_tracklet_ids": [],
            },
            "modality": "visual",
            "max_gap_target_s": None,
            "semantic_required": False,
            "measurement_required": False,
        },
        "idempotency_key": "demo.measurement.planned.1",
    }
    values.update(changes)
    return PlanRequest(**values)


def _detection(i: int) -> dict:
    # ~300B per row, mirroring real crowded-platform detect_window rows.
    return {
        "t": round(i * 0.1, 3), "frame_index": i % 48, "label": "person",
        "confidence": 0.83, "bbox": [10.0 + i % 50, 20.0, 40.0 + i % 50, 90.0],
        "track_id": f"trk_{i % 40:03d}",
        "note": "crowded platform window detection row " + "x" * 180,
    }


def _detect_result(n: int, *, track_count: int = 40, box_history: int = 500) -> dict:
    """detect.py-shaped result: full arrays + the aggregate count fields."""
    tracks = [
        {
            "track_id": f"trk_{i:03d}", "class_name": "person",
            "candidate_entity_id": f"ent_candidate_trk_{i:03d}",
            "window_boxes": [
                {"t": round(j * 0.5, 3), "x1": 10.0, "y1": 20.0, "x2": 40.0, "y2": 90.0}
                for j in range(10)
            ],
            # Cumulative cross-window box history: the real 1800s-run size driver.
            "boxes": [
                {"t": round(j * 0.5, 3), "x1": 10.0, "y1": 20.0, "x2": 40.0, "y2": 90.0}
                for j in range(box_history)
            ],
        }
        for i in range(track_count)
    ]
    return {
        "available": True,
        "method": "yolox_s_coco_640",
        "detection_count": n,
        "unique_track_count": track_count,
        "candidate_entity_count": track_count,
        "unique_entity_count": None,
        "entity_count": None,
        "detections_are_not_entities": True,
        "count_semantics": {
            "detection_count": n, "unique_track_count": track_count,
            "candidate_entity_count": track_count, "unique_entity_count": None,
            "entity_count": None, "detections_are_not_entities": True,
        },
        "counts": {"person": n},
        "types": {"person": {
            "detection_count": n, "unique_track_count": track_count,
            "candidate_entity_count": track_count, "unique_entity_count": None,
        }},
        "detections": [_detection(i) for i in range(n)],
        "tracks": tracks,
        "candidate_entities": [
            {"candidate_entity_id": f"ent_candidate_trk_{i:03d}", "track_id": f"trk_{i:03d}",
             "class_name": "person", "identity_claim_prohibited": True}
            for i in range(track_count)
        ],
        "candidate_detections": [],
        "unfiltered_detection_count": n,
        "candidate_labels": ["person"],
        "target": {"request": "", "status": "unfiltered", "open_referring_resolved": False},
        "video_id": "v_demo",
        "window": [0.0, 60.0],
        "frames": 48,
        "bbox_format": "xywh",
        "coordinate_space": "pixel",
        "coverage": {"scope": "window_only", "full_video_observed": False},
    }


def _envelope(result: dict, tool: ToolDescriptor, *, obs_id: str = OBS_ID) -> dict:
    """observation_envelope-shaped envelope over the same typed fields."""
    fields = copy.deepcopy(result)
    fields.update({
        "observation_id": obs_id,
        "window": {"t_start": 0.0, "t_end": 60.0,
                   "timebase_id": "tb_demo", "timebase_version": "decoded-v1"},
        "timestamps": [
            {"t": round(i * 1.25, 3), "frame_no": i, "observation_id": obs_id, "source_frame": None}
            for i in range(48)
        ],
        "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
        "method": tool.method_ref,
        "tool_invocation_id": "call_measurement_001",
    })
    content_hash = "sha256:" + "a" * 64
    return {
        "evidence": {"kind": "observation", "id": obs_id, "content_hash": content_hash},
        "observation_type": "detection",
        "source_id": "v_demo",
        "content_hash": content_hash,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": fields,
        "artifact_refs": [],
    }


def _coverage(tool: ToolDescriptor, *, obs_id: str = OBS_ID) -> dict:
    return {
        "coverage_id": COV_ID,
        "question_id": "q_demo",
        "partition": "indexed",
        "window": {"t_start": 0.0, "t_end": 60.0,
                   "timebase_id": "tb_demo", "timebase_version": "decoded-v1"},
        "timestamps": [
            {"t": round(i * 1.25, 3), "frame_no": i, "observation_id": obs_id}
            for i in range(48)
        ],
        "max_gap_s": 1.25,
        "roi": {"kind": "full_frame", "coordinate_space": "not_applicable",
                "bbox": None, "polygon": None, "frame_width": 1280, "frame_height": 720,
                "srid": None, "target_entity_ids": [], "target_tracklet_ids": []},
        "modality": "visual",
        "method": tool.method_ref,
        "semantic_status": "succeeded",
        "measurement_validity": "not_applicable",
        "evidence_refs": [{"kind": "observation", "id": obs_id}],
        "record_status": "committed",
        "supersedes": [],
        "derivation": "tool_result",
    }


def _outcome(tool: ToolDescriptor, result: dict, envelope: dict) -> ExecutionOutcome:
    return ExecutionOutcome(
        observations=(envelope,),
        coverage_delta=(_coverage(tool),),
        cost_entries=({
            "entry_id": "cost_measurement_001",
            "kind": "tool",
            "capability_id": tool.capability_id,
            "model_profile_id": None,
            "prompt_version": None,
            "usage": _usage(),
        },),
        budget_left=_usage(),
        result=result,
    )


def _setup(tmp_path: Path, handler, *, with_store: bool = True):
    db = Database(tmp_path / "measurement.db")
    storage = LocalStorage(tmp_path / "objects")
    store = MeasurementPayloadStore(
        db, storage, tenant_id=TENANT, user_id=USER, investigation_id=INV,
    ) if with_store else None
    ledger = BudgetLedger(
        INV,
        limits={
            "model_calls": 20, "input_tokens": 10_000, "output_tokens": 2_000,
            "cpu_s": 100, "wall_s": 300, "decoded_frames": 1_000,
            "storage_bytes": 10_000_000,
        },
        as_of="2026-11-20T03:00:00Z",
    )
    tool = _tool(handler)
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id=TENANT, user_id=USER, trace_id=TRACE, run_id=RUN, turn_id=TURN,
        investigation_id=INV, tools=[tool], ledger=ledger, config_hash="cfg_demo_a",
        measurement_store=store,
    )
    return wrapper, db, storage, store, tool


def _events(db: Database) -> list[dict]:
    return run_events.read_trace(db, TENANT, USER, TRACE, limit=1000)


def _typed_envelope(events: list[dict]) -> dict:
    observed = [item for item in events if item["event_type"] == "observed"]
    assert observed, "observed event must exist"
    return observed[-1]["payload"]["observations"][0]


def _finished_result(events: list[dict]) -> dict:
    finished = [
        item for item in events
        if item["event_type"] == "finished" and item["payload"].get("scope") == "invocation"
    ]
    assert finished, "finished event must exist"
    return finished[-1]["payload"]["result"]


class _Question:
    def __init__(self) -> None:
        self.question_id = "q_demo"
        self.requirement = "required"
        self.status = "investigating"

        class _Required:
            claim_types = ("scene_attribute",)
            observation_kinds = ("visual", "tool_output", "detection")
            measurement_requirement = "not_applicable"

        self.required_evidence = _Required()


class _Graph:
    def __init__(self) -> None:
        self.questions = [_Question()]


# ---------------------------------------------------------------------------
# Acceptance: dense windows write successfully, counts kept, full ref readback
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n", [614, 1500, 4096])
def test_dense_window_writes_through_full_writer(tmp_path: Path, n: int) -> None:
    result = _detect_result(n)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, storage, store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    envelope = _envelope(result, tool)
    # Precondition: the unsummarized payload really exceeds the frozen ceiling.
    assert len(run_events.canonical_bytes(envelope)) > 1024 * 1024

    planned = wrapper.plan(_request(tool))
    view = wrapper.execute(planned["invocation_id"])
    assert view["execution_status"] == "succeeded"

    events = _events(db)
    kinds = [item["event_type"] for item in events]
    assert "observed" in kinds and "finished" in kinds
    for event in events:
        assert len(run_events.canonical_bytes(event)) < 1024 * 1024

    summarized = _typed_envelope(events)
    fields = summarized["typed_payload"]
    # Counts / aggregates survive the projection (count propositions stay buildable).
    assert fields["count_semantics"]["detection_count"] == n
    assert fields["counts"] == {"person": n}
    assert fields["detection_count"] == n
    assert fields["unique_track_count"] == 40
    meta = fields["measurement_summary"]
    assert meta["schema_version"] == ms.SUMMARY_SCHEMA_VERSION
    assert meta["arrays"]["detections"]["count"] == n
    assert meta["arrays"]["detections"]["class_counts"] == {"person": n}
    assert meta["arrays"]["detections"]["track_id_count"] == 40
    assert len(meta["arrays"]["detections"]["track_ids"]) == 40
    assert meta["arrays"]["tracks"]["count"] == 40
    assert meta["arrays"]["tracks"]["boxes_total"] == 40 * 500
    assert len(fields["detections"]) <= 32
    assert len(fields["tracks"]) <= 16
    # Window / timestamps / ROI / method survive for graph rebuild.
    assert fields["window"]["t_end"] == 60.0
    assert len(fields["timestamps"]) == 48
    assert fields["method"]["capability_id"] == "video.detect"

    # Constitution I: the full envelope is readable back, hash-identical.
    full = store.read(meta["full_payload"])
    assert full == envelope
    assert meta["full_payload"]["content_hash"] == run_events.canonical_hash(envelope)
    # The finished event's result carrier is summarized with its own full ref.
    finished_result = _finished_result(events)
    result_meta = finished_result["measurement_summary"]
    assert result_meta["arrays"]["detections"]["count"] == n
    assert store.read(result_meta["full_payload"]) == result
    assert finished_result["count_semantics"]["detection_count"] == n


@pytest.mark.parametrize("n", [614, 1500, 4096])
def test_summary_passes_runtime_guard_and_frozen_schema(tmp_path: Path, n: int) -> None:
    result = _detect_result(n)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, _store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    wrapper.execute(planned["invocation_id"])

    envelope = _typed_envelope(_events(db))
    # Both gates the real writer applies: runtime guard AND frozen JSON Schema.
    run_events._assert_safe_trace_value(envelope)
    schema = run_events._trace_schema()
    fact_schema = {"$defs": schema["$defs"], **schema["$defs"]["ObservationFact"]}
    validator = Draft202012Validator(fact_schema, format_checker=FormatChecker())
    assert list(validator.iter_errors(envelope)) == []
    for key in ms.MEASUREMENT_ARRAY_KEYS:
        value = envelope["typed_payload"].get(key)
        if isinstance(value, list):
            assert len(value) <= ms.SCHEMA_ARRAY_LIMIT


def test_small_payload_is_byte_identical(tmp_path: Path) -> None:
    result = _detect_result(8, track_count=2, box_history=4)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, _store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    envelope = _envelope(result, tool)
    planned = wrapper.plan(_request(tool))
    view = wrapper.execute(planned["invocation_id"])
    assert view["execution_status"] == "succeeded"

    stored = _typed_envelope(_events(db))
    assert stored == envelope  # untouched, no summary metadata
    assert "measurement_summary" not in stored["typed_payload"]
    assert _finished_result(_events(db)) == result
    rows = db.query(
        "SELECT * FROM storage_objects WHERE kind = 'measurement_payload'", (),
    )
    assert rows == []  # nothing persisted for payloads that already fit


def test_mid_size_over_schema_cap_is_summarized(tmp_path: Path) -> None:
    # 300 detections ~90KB: bytes fit, but the frozen schema caps arrays at 256.
    result = _detect_result(300, track_count=4, box_history=4)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    envelope = _envelope(result, tool)
    assert len(run_events.canonical_bytes(envelope)) < 1024 * 1024
    planned = wrapper.plan(_request(tool))
    view = wrapper.execute(planned["invocation_id"])
    assert view["execution_status"] == "succeeded"
    fields = _typed_envelope(_events(db))["typed_payload"]
    assert fields["measurement_summary"]["reason"] == "schema_array_limit"
    assert fields["measurement_summary"]["arrays"]["detections"]["count"] == 300
    assert len(fields["detections"]) <= 32
    assert store.read(fields["measurement_summary"]["full_payload"]) == envelope


# ---------------------------------------------------------------------------
# Graph rebuild / count propositions from the summary envelope
# ---------------------------------------------------------------------------


def test_graph_rebuild_count_proposition_from_summary(tmp_path: Path) -> None:
    n = 1500
    result = _detect_result(n)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, _store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    wrapper.execute(planned["invocation_id"])
    envelope = _typed_envelope(_events(db))

    rebuilt = observation_from_envelope(
        envelope, investigation_id=INV, tenant_id=TENANT, user_id=USER)
    assert rebuilt is not None
    assert rebuilt.observation_id == OBS_ID
    assert rebuilt.payload.fields["count_semantics"]["detection_count"] == n
    assert rebuilt.payload.fields["counts"] == {"person": n}

    graph = build_turn_evidence_graph(
        investigation_id=INV, tenant_id=TENANT, user_id=USER,
        policy_version="session.policy@1",
        question_graph=_Graph(),
        envelopes=[envelope],
        answer_text="在 0.0–60.0s 的拥挤窗口内共检测到 1500 个 person 检测目标，候选轨迹 40 条。",
    )
    assert graph.status == "active"
    assert [item.observation_id for item in graph.observations] == [OBS_ID]
    assert graph.claims, "count proposition must still produce a claim from the summary"
    claim = graph.claims[0]
    assert claim.evidence_ids == [OBS_ID]
    assert claim.citation_ids, "claim must carry a legal citation"
    citation = graph.citations[0]
    assert citation.claim_id == claim.claim_id
    assert any(ref.id == OBS_ID for ref in citation.evidence_refs)
    assert citation.locators
    assert graph.head_claim_ids == [claim.claim_id]


def test_l51_graph_persistence_round_trip_from_summary(tmp_path: Path) -> None:
    """051 L5.1 compatibility: the summarized envelope still persists legally.

    save_graph must accept the graph built from summary envelopes (no immutable
    observation conflict: the full payload lives behind its own content-addressed
    ref, not under the observation id), and load_graph must restore claim +
    verification rows for audit.
    """
    from panoptes.evidence.store import EvidenceGraphStore

    n = 614
    result = _detect_result(n)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    wrapper.execute(planned["invocation_id"])
    envelope = _typed_envelope(_events(db))

    now = "2026-11-20T03:00:00+00:00"
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?)",
            (INV, TENANT, USER, now, now),
        )
    graph = build_turn_evidence_graph(
        investigation_id=INV, tenant_id=TENANT, user_id=USER,
        policy_version="session.policy@1",
        question_graph=_Graph(),
        envelopes=[envelope],
        answer_text="拥挤窗口内检测到 614 个 person 目标。",
    )
    assert graph.claims and graph.citations
    graph_store = EvidenceGraphStore(db, tenant_id=TENANT, user_id=USER)
    graph_store.save_graph(graph)
    restored = graph_store.load_graph(INV)
    assert [o.observation_id for o in restored.observations] == [OBS_ID]
    assert restored.head_claim_ids == graph.head_claim_ids
    assert restored.verifications
    # The persisted observation keeps the full counts and the audit ref.
    fields = restored.observations[0].payload.fields
    assert fields["count_semantics"]["detection_count"] == n
    assert fields["measurement_summary"]["full_payload"]["content_hash"] == \
        run_events.canonical_hash(_envelope(result, tool))
    findings = db.query(
        "SELECT finding_id FROM investigation_findings WHERE investigation_id = ?", (INV,))
    assert findings
    # Full payload remains readable through the ref after graph persistence.
    assert store.read(fields["measurement_summary"]["full_payload"]) == _envelope(result, tool)


def test_reducer_entity_graph_from_summary_sample_semantics(tmp_path: Path) -> None:
    """Honest boundary: the reducer registers sampled rows only.

    entity_graph.count_semantics.detection_count reflects the sample, while the
    full counts stay in the envelope aggregates and behind the full-payload ref.
    """
    n = 1500
    result = _detect_result(n)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, _store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    wrapper.execute(planned["invocation_id"])
    envelope = _typed_envelope(_events(db))

    eg = EntityGraph(
        entity_graph_id="eg_measurement", investigation_id=INV, revision=1,
        as_of="2026-11-20T03:00:00Z", status="active",
        count_semantics=CountSemantics(
            detection_count=None, unique_tracklet_count=None,
            candidate_entity_count=None,
            dedupe_policy="tracklets_not_entities.v1",
            fragmentation_policy="breaks_not_merged.v1",
        ),
    )
    working_set = {"entity_graph": eg, "fingerprints": []}
    reduced, delta = reduce_observations_to_entity_graph(working_set, [envelope])
    # Sampled tracklets are registered (ids come from the preserved sample rows).
    assert reduced.tracklets, "sample tracks must still register tracklets"
    assert len(reduced.tracklets) <= 16
    assert delta["added_tracklet_ids"]
    # Sample semantics — explicitly NOT the full 1500; full counts live elsewhere.
    assert reduced.count_semantics.detection_count < n
    assert envelope["typed_payload"]["count_semantics"]["detection_count"] == n


# ---------------------------------------------------------------------------
# Security boundaries stay fail-closed (no relaxation)
# ---------------------------------------------------------------------------


def test_secrets_still_fail_closed_with_store(tmp_path: Path) -> None:
    result = _detect_result(8, track_count=2, box_history=4)
    tool_holder: dict = {}

    def handler(args):
        envelope = _envelope(result, tool_holder["tool"])
        envelope["typed_payload"]["credentials"] = {"api_key": "synthetic-not-a-secret"}
        return _outcome(tool_holder["tool"], result, envelope)

    wrapper, db, _storage, _store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    with pytest.raises(run_events.TraceEventError) as exc:
        wrapper.execute(planned["invocation_id"])
    assert exc.value.code == "unsafe_trace_payload"
    assert any("sensitive_key" in detail for detail in exc.value.details)
    assert "synthetic-not-a-secret" not in str(exc.value)
    assert "observed" not in [item["event_type"] for item in _events(db)]


def test_generic_items_257_still_rejected(tmp_path: Path) -> None:
    result = {"items": list(range(257))}
    tool_holder: dict = {}

    def handler(args):
        envelope = _envelope(_detect_result(4, track_count=1, box_history=2), tool_holder["tool"])
        return _outcome(tool_holder["tool"], result, envelope)

    wrapper, db, _storage, _store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    with pytest.raises(run_events.TraceEventError) as exc:
        wrapper.execute(planned["invocation_id"])
    assert exc.value.code == "unsafe_trace_payload"
    assert any("array_items" in detail for detail in exc.value.details)


def test_canonical_ceiling_semantics_unchanged() -> None:
    big = {"detections": [{"note": "x" * 300} for _ in range(4096)]}
    with pytest.raises(run_events.TraceEventError) as exc:
        run_events._assert_safe_trace_value(big)
    assert exc.value.code == "unsafe_trace_payload"
    assert "canonical_bytes" in exc.value.details


def test_store_unavailable_fail_closed_no_silent_loss(tmp_path: Path) -> None:
    result = _detect_result(1500)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, _store, tool = _setup(tmp_path, handler, with_store=False)
    tool_holder["tool"] = tool
    planned = wrapper.plan(_request(tool))
    with pytest.raises(run_events.TraceEventError) as exc:
        wrapper.execute(planned["invocation_id"])
    assert exc.value.code == "unsafe_trace_payload"
    assert "canonical_bytes" in exc.value.details
    kinds = [item["event_type"] for item in _events(db)]
    assert "observed" not in kinds  # explicit rejection, never a silent drop
    rows = db.query("SELECT * FROM storage_objects WHERE kind = 'measurement_payload'", ())
    assert rows == []


def test_persistence_failure_fail_closed(tmp_path: Path) -> None:
    class _BrokenStore:
        def persist(self, payload, *, kind, owner_id=""):
            return None

    result = _detect_result(1500)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, _store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    wrapper.measurement_store = _BrokenStore()
    planned = wrapper.plan(_request(tool))
    with pytest.raises(run_events.TraceEventError) as exc:
        wrapper.execute(planned["invocation_id"])
    assert exc.value.code == "unsafe_trace_payload"
    assert "observed" not in [item["event_type"] for item in _events(db)]


# ---------------------------------------------------------------------------
# Full-payload readback: cross-process, owner isolation, hash verification
# ---------------------------------------------------------------------------


def test_full_readback_cross_process_and_owner_isolation(tmp_path: Path) -> None:
    result = _detect_result(614)
    tool_holder: dict = {}

    def handler(args):
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    envelope = _envelope(result, tool)
    planned = wrapper.plan(_request(tool))
    wrapper.execute(planned["invocation_id"])
    meta = _typed_envelope(_events(db))["typed_payload"]["measurement_summary"]
    ref = meta["full_payload"]

    # A different process/connection over the same durable files reads it back.
    db2 = Database(tmp_path / "measurement.db")
    storage2 = LocalStorage(tmp_path / "objects")
    reader = MeasurementPayloadStore(
        db2, storage2, tenant_id=TENANT, user_id=USER, investigation_id=INV)
    full = reader.read(ref)
    assert full == envelope
    assert hashlib.sha256(
        json.dumps(full, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":"), allow_nan=False).encode("utf-8"),
    ).hexdigest() == ref["content_hash"].removeprefix("sha256:")

    # Cross-tenant / cross-user / missing share the same None shape.
    intruder = MeasurementPayloadStore(
        db2, storage2, tenant_id="tenant_other", user_id=USER, investigation_id=INV)
    assert intruder.read(ref) is None
    intruder2 = MeasurementPayloadStore(
        db2, storage2, tenant_id=TENANT, user_id="user_other", investigation_id=INV)
    assert intruder2.read(ref) is None
    assert reader.read({**ref, "artifact_id": "so_missing"}) is None
    # Tampered hash fails closed even with a real row id.
    assert reader.read({**ref, "content_hash": "sha256:" + "f" * 64}) is None


def test_late_result_summarized_and_full_kept(tmp_path: Path) -> None:
    result = _detect_result(1500)
    tool_holder: dict = {}
    revision_holder = {"rev": 1}

    def handler(args):
        # The working set advances while the provider runs ⇒ late (audit-only).
        revision_holder["rev"] = 2
        return _outcome(tool_holder["tool"], result, _envelope(result, tool_holder["tool"]))

    wrapper, db, _storage, store, tool = _setup(tmp_path, handler)
    tool_holder["tool"] = tool
    wrapper.revision_provider = lambda: revision_holder["rev"]
    planned = wrapper.plan(_request(tool))
    view = wrapper.execute(planned["invocation_id"])
    assert view["execution_status"] == "late_rejected"
    events = _events(db)
    rejected = [item for item in events if item["event_type"] == "rejected"]
    assert rejected
    late = rejected[-1]["payload"]["late_result"]
    assert late["result"]["measurement_summary"]["arrays"]["detections"]["count"] == 1500
    assert store.read(late["result"]["measurement_summary"]["full_payload"]) == result
    for event in events:
        assert len(run_events.canonical_bytes(event)) < 1024 * 1024


# ---------------------------------------------------------------------------
# Projection mechanics: determinism, byte-fit loop, nested bounds
# ---------------------------------------------------------------------------


def test_projection_is_deterministic_for_idempotent_replay(tmp_path: Path) -> None:
    result = _detect_result(1500)
    tool = _tool(lambda args: None)
    envelope = _envelope(result, tool)
    _wrapper, _db, _storage, store, _desc = _setup(tmp_path, lambda args: None)
    payload = {"executed_event_id": "evt_x", "observations": [envelope], "coverage_delta": []}
    first = ms.project_observed_payload(payload, store=store)
    second = ms.project_observed_payload(payload, store=store)
    assert run_events.canonical_bytes(first) == run_events.canonical_bytes(second)
    assert run_events.canonical_hash(first) == run_events.canonical_hash(second)


def test_two_medium_envelopes_byte_fit_loop(tmp_path: Path) -> None:
    # Each envelope ~600KB with arrays <=256: bytes-fit phase must summarize the
    # largest until the whole payload fits, leaving the other untouched.
    tool = _tool(lambda args: None)
    big_row = {"t": 0.0, "label": "person", "bbox": [1.0, 2.0, 3.0, 4.0],
               "track_id": "trk_000", "note": "y" * 2300}
    envelopes = []
    for index in range(2):
        result = {"detections": [dict(big_row) for _ in range(250)],
                  "counts": {"person": 250}, "video_id": "v_demo"}
        envelope = _envelope(result, tool, obs_id=f"obs_medium_{index:03d}")
        envelope["typed_payload"] = {
            "detections": result["detections"], "counts": result["counts"],
            "window": {"t_start": 0.0, "t_end": 60.0,
                       "timebase_id": "tb_demo", "timebase_version": "decoded-v1"},
        }
        envelopes.append(envelope)
    _wrapper, _db, _storage, store, _desc = _setup(tmp_path, lambda args: None)
    payload = {"executed_event_id": "evt_x", "observations": envelopes, "coverage_delta": []}
    assert len(run_events.canonical_bytes(payload)) > ms.EVENT_PAYLOAD_BUDGET_BYTES
    projected = ms.project_observed_payload(payload, store=store)
    assert len(run_events.canonical_bytes(projected)) <= ms.EVENT_PAYLOAD_BUDGET_BYTES
    flags = [
        "measurement_summary" in item["typed_payload"]
        for item in projected["observations"]
    ]
    assert any(flags) and not all(flags)  # only as many as needed
    for item, flagged in zip(projected["observations"], flags, strict=True):
        if flagged:
            ref = item["typed_payload"]["measurement_summary"]["full_payload"]
            assert store.read(ref) is not None
        else:
            assert item in envelopes  # untouched original


def test_nested_track_boxes_bounded_and_counted(tmp_path: Path) -> None:
    result = _detect_result(614, track_count=8, box_history=5000)
    tool = _tool(lambda args: None)
    envelope = _envelope(result, tool)
    _wrapper, _db, _storage, store, _desc = _setup(tmp_path, lambda args: None)
    projected = ms.summarize_envelope(envelope, store=store)
    assert projected is not None
    fields = projected["typed_payload"]
    for track in fields["tracks"]:
        assert len(track["boxes"]) <= 32
        assert len(track["window_boxes"]) <= 10  # small arrays kept whole
    assert fields["measurement_summary"]["arrays"]["tracks"]["boxes_total"] == 8 * 5000
    assert store.read(fields["measurement_summary"]["full_payload"]) == envelope


def test_summary_keeps_non_measurement_fields_verbatim(tmp_path: Path) -> None:
    result = _detect_result(614)
    tool = _tool(lambda args: None)
    envelope = _envelope(result, tool)
    _wrapper, _db, _storage, store, _desc = _setup(tmp_path, lambda args: None)
    projected = ms.summarize_envelope(envelope, store=store)
    fields = projected["typed_payload"]
    for key in ("counts", "types", "count_semantics", "target", "coverage",
                "window", "roi", "method", "timestamps", "tool_invocation_id",
                "bbox_format", "coordinate_space", "candidate_labels"):
        assert fields[key] == envelope["typed_payload"][key], key
    assert projected["evidence"] == envelope["evidence"]
    assert projected["validity"] == envelope["validity"]
    assert projected["semantic_status"] == envelope["semantic_status"]


# ---------------------------------------------------------------------------
# Production wiring helper (agent_runtime composition root)
# ---------------------------------------------------------------------------


def test_wiring_helper_local_backend_and_fail_closed_branches(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from panoptes.agent.agent_runtime import _build_measurement_payload_store

    db = Database(tmp_path / "wiring.db")
    invocations = SimpleNamespace(tenant_id=TENANT, user_id=USER, investigation_id=INV)
    settings = SimpleNamespace(storage_backend="local", objects_dir=str(tmp_path / "objects"))
    store = _build_measurement_payload_store(db, settings, invocations)
    assert isinstance(store, MeasurementPayloadStore)
    ref = store.persist({"detections": [1, 2, 3]}, kind="tool_result")
    assert ref is not None
    assert store.read(ref) == {"detections": [1, 2, 3]}

    # S3 / missing root / missing identity ⇒ None (writer stays fail-closed).
    s3 = SimpleNamespace(storage_backend="s3", objects_dir=str(tmp_path / "objects"))
    assert _build_measurement_payload_store(db, s3, invocations) is None
    no_root = SimpleNamespace(storage_backend="local", objects_dir="")
    assert _build_measurement_payload_store(db, no_root, invocations) is None
    no_inv = SimpleNamespace(tenant_id=TENANT, user_id=USER, investigation_id="")
    assert _build_measurement_payload_store(db, settings, no_inv) is None
