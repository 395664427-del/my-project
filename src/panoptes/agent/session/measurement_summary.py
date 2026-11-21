"""051 T022/L1.1: bounded summary projection of typed measurement payloads.

The first 051 wave raised the runtime measurement-array cap 256→4096, but real
1800s subway runs still lost crowded-window observations: hundreds of detections
(~300B each) plus cumulative track boxes push the whole 041 event past the
``canonical_bytes`` 1MiB ceiling, and the frozen 041 JSON Schema still caps every
``SafeValue`` array at 256 items.  A rejected ``observed``/``finished`` event means
the window's evidence never enters the trace — vision/detect tools fail mid-run
and coverage collapses (47% of the morning run left uninspected).

This module is the envelope→trace boundary projection.  It is deliberately
conservative: **only payloads that the frozen writer would reject are summarized**
(a typed measurement array over the 256-item schema cap, or an event payload over
the byte budget).  Payloads that pass today remain byte-for-byte untouched.

Two carrier families are projected:
* typed measurement arrays (detections/tracks/boxes/…) → bounded samples + counts;
* derived-state carriers (``working_set.coverage_cube``) → a bounded pointer +
  recent-record headers.  The cube is cumulative working-set state, not evidence:
  its authoritative full copy lives in the working-set store, and the full tool
  result is persisted behind the summary ref before projection.  Without this,
  real 1800s runs rejected EVERY ``finished`` write once the cube passed 1MiB
  (130 executed / 48 finished on the 2026-11-20 SC-006 rerun) and the second half
  of long videos was never inspected.

Constitution I (full evidence is never lost):
* the complete original envelope/result is persisted **before** any summarization,
  through the caller-supplied store (content-addressed, tenant-scoped);
* the summary keeps every scalar/aggregate fact (counts, count_semantics, types,
  track ids, window, timestamps, ROI, method, summary, quotes) plus a bounded
  sample of each typed measurement array and a ``measurement_summary`` metadata
  block carrying the full-payload ``content_hash``/ref for audit read-back;
* if the store is unavailable or persistence fails, **no summarization happens**:
  the writer keeps its fail-closed rejection instead of silently dropping the
  full payload.  Security limits (1MiB canonical ceiling, secrets/sensitive keys,
  depth, generic 256-item arrays) are never relaxed here — ``run_events`` is
  untouched.

Graph compatibility: ``graph_builder.observation_from_envelope`` only needs
window/timestamps/ROI/method plus the typed fields, all preserved.  Count
propositions keep working from the preserved ``counts``/``count_semantics``
aggregates.  Honest boundary: the entity-graph reducer consumes the *sampled*
rows, so ``entity_graph.count_semantics.detection_count`` reflects the sample,
not the full array; the full counts remain in the envelope aggregates and the
full payload remains readable through the ref.
"""
from __future__ import annotations

import copy
import logging
from typing import Any, Protocol

from .. import run_events

_LOG = logging.getLogger(__name__)

SUMMARY_SCHEMA_VERSION = "panoptes.measurement_summary@1"

#: Target ceiling for one event payload's canonical bytes.  The 041 writer caps
#: the whole event at 1MiB; the 64KiB margin covers server-owned fields
#: (event_id/seq/recorded_at) and producer/origin overhead added after projection.
EVENT_PAYLOAD_BUDGET_BYTES = 960 * 1024

#: Frozen 041 JSON Schema ``SafeValue`` array cap.  The runtime guard allows 4096
#: for typed measurement arrays (051 L1.1), but schema validation still rejects
#: >256 items, so summaries must bring sampled arrays back under this cap.
SCHEMA_ARRAY_LIMIT = 256

#: Bounded samples per typed measurement array key (all far below 256).
_SAMPLE_LIMITS = {
    "detections": 32,
    "candidate_detections": 32,
    "candidate_entities": 32,
    "instances": 32,
    "measurements": 32,
    "pair_events": 32,
    "fragments": 32,
    "tracks": 16,
    "tracklets": 16,
    "boxes": 64,
    "window_boxes": 64,
}
#: Measurement arrays nested inside a sampled item (e.g. a track's cumulative
#: ``boxes`` history) are bounded to this many points.
_NESTED_SAMPLE_LIMIT = 32
#: Distinct track ids kept in one array summary (the total count is always kept).
_TRACK_IDS_LIMIT = 256
#: Mirror of the 041 depth guard; projection never walks deeper.
_MAX_WALK_DEPTH = 12

#: Derived-state carriers (not evidence): the coverage cube is a cumulative
#: working-set snapshot that tools embed under ``result.working_set``.  It grows
#: monotonically (~90KB per assessment record on real subway runs); once it passes
#: the 1MiB ceiling EVERY later ``finished`` write is rejected, the tool reports
#: ``trace_rejected`` to the model and the second half of long videos is never
#: inspected (2026-11-20 SC-006 rerun: 130 executed / 48 finished).  The
#: authoritative full cube lives in the working-set store
#: (``investigation_working_sets.state_json`` + ``revised`` trace pointers), so the
#: trace-bound copy is projected to a bounded pointer + recent-record sample.
#: This is derived state, not observation evidence: Constitution I is satisfied by
#: the working-set store AND the full-payload ref persisted before summarization.
_DERIVED_STATE_CUBE_KEY = "coverage_cube"
#: Recent coverage records kept in the pointer (scalar fields only, newest last).
_CUBE_RECORD_SAMPLE_LIMIT = 16
#: Scalar record fields kept in the sample; bulky nested derivation/control/
#: measurement_validity/timestamps stay in the authoritative stores only.
_CUBE_RECORD_SAMPLE_FIELDS = (
    "coverage_id", "record_status", "semantic_status", "modality",
    "question_id", "tool_invocation_id", "revision",
)

MEASUREMENT_ARRAY_KEYS = run_events._MEASUREMENT_ARRAY_KEYS


class MeasurementPayloadPersist(Protocol):
    """Full-payload persistence port (Constitution I).  Returns None on failure."""

    def persist(self, payload: dict[str, Any], *, kind: str, owner_id: str = "") -> dict[str, Any] | None: ...


def _canonical_len(value: Any) -> int:
    return len(run_events.canonical_bytes(value))


def _has_over_limit_arrays(value: Any, depth: int = 0) -> bool:
    """True when any typed measurement array exceeds the frozen schema cap."""
    if depth > _MAX_WALK_DEPTH:
        return False
    if isinstance(value, dict):
        for key, child in value.items():
            if key in MEASUREMENT_ARRAY_KEYS and isinstance(child, list) \
                    and len(child) > SCHEMA_ARRAY_LIMIT:
                return True
            if _has_over_limit_arrays(child, depth + 1):
                return True
    elif isinstance(value, list):
        for child in value:
            if _has_over_limit_arrays(child, depth + 1):
                return True
    return False


def _numeric_time(item: Any) -> float | None:
    if not isinstance(item, dict):
        return None
    for key in ("t", "t_s"):
        value = item.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def _array_summary(key: str, items: list[Any]) -> dict[str, Any]:
    """Counts/aggregates that keep count & negation propositions buildable."""
    summary: dict[str, Any] = {"count": len(items), "sample_count": 0}
    class_counts: dict[str, int] = {}
    track_ids: list[str] = []
    seen_tracks: set[str] = set()
    times: list[float] = []
    boxes_total = 0
    window_boxes_total = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        label = item.get("label") or item.get("class_name")
        if label:
            label = str(label)
            class_counts[label] = class_counts.get(label, 0) + 1
        tid = item.get("track_id")
        if tid is not None and str(tid) and str(tid) not in seen_tracks:
            seen_tracks.add(str(tid))
            if len(track_ids) < _TRACK_IDS_LIMIT:
                track_ids.append(str(tid))
        moment = _numeric_time(item)
        if moment is not None:
            times.append(moment)
        if key in {"tracks", "tracklets"}:
            boxes = item.get("boxes")
            window_boxes = item.get("window_boxes")
            boxes_total += len(boxes) if isinstance(boxes, list) else 0
            window_boxes_total += len(window_boxes) if isinstance(window_boxes, list) else 0
    if class_counts:
        summary["class_counts"] = dict(sorted(class_counts.items()))
    if seen_tracks:
        summary["track_ids"] = track_ids
        summary["track_id_count"] = len(seen_tracks)
    if times:
        summary["t_range"] = [min(times), max(times)]
    if key in {"tracks", "tracklets"}:
        summary["boxes_total"] = boxes_total
        summary["window_boxes_total"] = window_boxes_total
    return summary


def _bound_nested(item: Any, depth: int) -> Any:
    """Bound measurement arrays inside one sampled item; keep everything else."""
    if depth > _MAX_WALK_DEPTH:
        return item
    if isinstance(item, dict):
        bound: dict[str, Any] = {}
        for key, child in item.items():
            if key in MEASUREMENT_ARRAY_KEYS and isinstance(child, list):
                bound[key] = [_bound_nested(sub, depth + 1) for sub in child[:_NESTED_SAMPLE_LIMIT]]
            else:
                bound[key] = _bound_nested(child, depth + 1)
        return bound
    if isinstance(item, list):
        return [_bound_nested(child, depth + 1) for child in item]
    return item


def _cube_records_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return list(value.values())
    return []


def _project_coverage_cube(cube: dict[str, Any]) -> dict[str, Any]:
    """Project the cumulative coverage cube to a bounded derived-state pointer.

    Keeps identity/revision/counts plus a small sample of recent record headers so
    the trace stays auditable; the full cube remains readable from the working-set
    store and from the ``measurement_summary.full_payload`` ref (persisted before
    this projection runs).  Never relaxes any writer limit.
    """
    records = _cube_records_list(cube.get("records"))
    sample: list[dict[str, Any]] = []
    for record in records[-_CUBE_RECORD_SAMPLE_LIMIT:]:
        if not isinstance(record, dict):
            continue
        header = {
            field: record[field] for field in _CUBE_RECORD_SAMPLE_FIELDS
            if field in record and isinstance(record[field], (str, int, float, bool))
        }
        window = record.get("window")
        if isinstance(window, dict):
            header["window"] = {
                key: window[key] for key in ("t_start", "t_end")
                if isinstance(window.get(key), (int, float))
            }
        sample.append(header)

    def _count(key: str) -> int:
        value = cube.get(key)
        return len(value) if isinstance(value, (list, dict)) else 0

    return {
        "coverage_cube_id": cube.get("coverage_cube_id"),
        "revision": cube.get("revision"),
        "as_of": cube.get("as_of"),
        "record_count": len(records),
        "observation_id_count": _count("observation_ids"),
        "negative_assessment_count": _count("negative_assessments"),
        "failed_history_count": _count("failed_history"),
        "question_text_count": _count("question_texts"),
        "records_sample": sample,
        "projected_state": "coverage_cube_pointer",
        "full_state_ref": "working_set_store",
    }


def _is_coverage_cube(key: str, value: Any) -> bool:
    return (
        key == _DERIVED_STATE_CUBE_KEY
        and isinstance(value, dict)
        and ("records" in value or "coverage_cube_id" in value)
    )


def _summarize_mapping(mapping: dict[str, Any], depth: int = 0) -> tuple[dict[str, Any], dict[str, Any]]:
    """Project one mapping: bounded samples for measurement arrays, facts kept.

    Returns ``(projected_mapping, arrays_metadata)``.  Non-measurement content is
    copied verbatim; generic arrays are never trimmed (the writer keeps its
    fail-closed 256-item guard for them).
    """
    projected: dict[str, Any] = {}
    arrays: dict[str, Any] = {}
    for key, value in mapping.items():
        if key in MEASUREMENT_ARRAY_KEYS and isinstance(value, list):
            limit = _SAMPLE_LIMITS.get(key, _NESTED_SAMPLE_LIMIT)
            sample = [_bound_nested(item, depth + 1) for item in value[:limit]]
            projected[key] = sample
            meta = _array_summary(key, value)
            meta["sample_count"] = len(sample)
            arrays[key] = meta
        elif _is_coverage_cube(key, value):
            # Derived-state carrier: bounded pointer, full cube stays in the
            # working-set store + the full-payload ref (Constitution I/XII).
            pointer = _project_coverage_cube(value)
            projected[key] = pointer
            arrays[key] = {
                "kind": "derived_state_pointer",
                "record_count": pointer["record_count"],
                "sample_count": len(pointer["records_sample"]),
            }
        elif isinstance(value, dict) and depth < _MAX_WALK_DEPTH:
            child, child_arrays = _summarize_mapping(value, depth + 1)
            projected[key] = child
            for child_key, child_meta in child_arrays.items():
                arrays[f"{key}.{child_key}"] = child_meta
        elif isinstance(value, list) and depth < _MAX_WALK_DEPTH:
            items: list[Any] = []
            for index, item in enumerate(value):
                if isinstance(item, dict):
                    child, child_arrays = _summarize_mapping(item, depth + 1)
                    items.append(child)
                    for child_key, child_meta in child_arrays.items():
                        arrays[f"{key}[{index}].{child_key}"] = child_meta
                else:
                    items.append(item)
            projected[key] = items
        else:
            projected[key] = copy.deepcopy(value)
    return projected, arrays


def _persist_full(
    store: MeasurementPayloadPersist | None,
    payload: dict[str, Any],
    *,
    kind: str,
    owner_id: str,
) -> dict[str, Any] | None:
    if store is None:
        return None
    try:
        return store.persist(payload, kind=kind, owner_id=owner_id)
    except Exception as exc:  # noqa: BLE001 - 持久化失败必须 fail-closed，不得丢全量
        _LOG.warning(
            "051 L1.1 full measurement payload persistence failed (kind=%s): %s: %s",
            kind, type(exc).__name__, exc,
        )
        return None


def _summary_meta(
    full_ref: dict[str, Any], *, original_bytes: int, arrays: dict[str, Any], reason: str,
) -> dict[str, Any]:
    return {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "reason": reason,
        "original_bytes": original_bytes,
        "full_payload": full_ref,
        "arrays": arrays,
    }


def summarize_envelope(
    envelope: dict[str, Any], *, store: MeasurementPayloadPersist | None,
) -> dict[str, Any] | None:
    """Persist the full envelope, then return its bounded summary projection.

    Returns ``None`` when the full payload cannot be persisted (fail-closed: the
    caller must keep the original envelope and let the writer reject it) or when
    the envelope carries no projectable typed payload.
    """
    typed = envelope.get("typed_payload")
    if not isinstance(typed, dict):
        return None
    reason = (
        "schema_array_limit" if _has_over_limit_arrays(envelope) else "canonical_bytes_budget"
    )
    evidence = envelope.get("evidence") or {}
    owner_id = str(evidence.get("id") or "") if isinstance(evidence, dict) else ""
    full_ref = _persist_full(store, envelope, kind="observation_envelope", owner_id=owner_id)
    if full_ref is None:
        return None
    projected, arrays = _summarize_mapping(typed)
    projected["measurement_summary"] = _summary_meta(
        full_ref, original_bytes=_canonical_len(envelope), arrays=arrays, reason=reason,
    )
    summarized = copy.deepcopy(envelope)
    summarized["typed_payload"] = projected
    return summarized


def summarize_result(
    result: dict[str, Any], *, store: MeasurementPayloadPersist | None,
) -> dict[str, Any] | None:
    """Persist the full tool result, then return its bounded summary projection."""
    reason = (
        "schema_array_limit" if _has_over_limit_arrays(result) else "canonical_bytes_budget"
    )
    owner_id = str(result.get("video_id") or result.get("observation_id") or "")
    full_ref = _persist_full(store, result, kind="tool_result", owner_id=owner_id)
    if full_ref is None:
        return None
    projected, arrays = _summarize_mapping(result)
    projected["measurement_summary"] = _summary_meta(
        full_ref, original_bytes=_canonical_len(result), arrays=arrays, reason=reason,
    )
    return projected


def project_observed_payload(
    payload: dict[str, Any], *, store: MeasurementPayloadPersist | None,
) -> dict[str, Any]:
    """Fit one ``observed`` event payload to the frozen writer contract.

    Phase 1 summarizes envelopes whose measurement arrays exceed the schema cap;
    phase 2 iteratively summarizes the largest remaining envelope while the whole
    payload exceeds the byte budget.  Without a store nothing is projected.
    """
    if store is None:
        return payload
    observations = list(payload.get("observations") or [])
    if not observations:
        return payload
    summarized: set[int] = set()
    for index, envelope in enumerate(observations):
        if isinstance(envelope, dict) and _has_over_limit_arrays(envelope):
            projection = summarize_envelope(envelope, store=store)
            if projection is not None:
                observations[index] = projection
                summarized.add(index)
    payload = {**payload, "observations": observations}
    while _canonical_len(payload) > EVENT_PAYLOAD_BUDGET_BYTES:
        candidates = [
            index for index, envelope in enumerate(observations)
            if index not in summarized and isinstance(envelope, dict)
        ]
        if not candidates:
            break
        largest = max(candidates, key=lambda index: _canonical_len(observations[index]))
        projection = summarize_envelope(observations[largest], store=store)
        if projection is None:
            break
        observations[largest] = projection
        summarized.add(largest)
        payload = {**payload, "observations": observations}
    return payload


def _project_result_payload(
    payload: dict[str, Any], *, store: MeasurementPayloadPersist | None, result_path: str,
) -> dict[str, Any]:
    if store is None:
        return payload
    if result_path == "result":
        result = payload.get("result")
    else:
        late = payload.get("late_result")
        result = late.get("result") if isinstance(late, dict) else None
    if not isinstance(result, dict):
        return payload
    over_arrays = _has_over_limit_arrays(result)
    if not over_arrays and _canonical_len(payload) <= EVENT_PAYLOAD_BUDGET_BYTES:
        return payload
    projection = summarize_result(result, store=store)
    if projection is None:
        return payload
    if result_path == "result":
        projected = {**payload, "result": projection}
    else:
        projected = {**payload, "late_result": {**payload["late_result"], "result": projection}}
    remaining = _canonical_len(projected)
    if remaining > EVENT_PAYLOAD_BUDGET_BYTES:
        # Honest fail-closed: the writer keeps rejecting; make the residual
        # auditable (size only, never payload values — Constitution VIII).
        _LOG.warning(
            "051 L1.1 measurement projection still over byte budget: path=%s bytes=%d budget=%d",
            result_path, remaining, EVENT_PAYLOAD_BUDGET_BYTES,
        )
    return projected


def project_finished_payload(
    payload: dict[str, Any], *, store: MeasurementPayloadPersist | None,
) -> dict[str, Any]:
    """Fit one invocation ``finished`` event payload (its ``result`` carrier)."""
    return _project_result_payload(payload, store=store, result_path="result")


def project_late_payload(
    payload: dict[str, Any], *, store: MeasurementPayloadPersist | None,
) -> dict[str, Any]:
    """Fit one ``rejected/late_result`` event payload (audit-only result carrier)."""
    return _project_result_payload(payload, store=store, result_path="late_result.result")


__all__ = [
    "EVENT_PAYLOAD_BUDGET_BYTES",
    "MEASUREMENT_ARRAY_KEYS",
    "SCHEMA_ARRAY_LIMIT",
    "SUMMARY_SCHEMA_VERSION",
    "MeasurementPayloadPersist",
    "project_finished_payload",
    "project_late_payload",
    "project_observed_payload",
    "summarize_envelope",
    "summarize_result",
]
