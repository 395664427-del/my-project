"""051 L1.1: typed measurement arrays survive the trace safety guard.

Regression for the morning-run coverage collapse: crowded platform windows yield
300-600 detections; the generic 256-item array guard raised unsafe_trace_payload,
vision/detect tools failed mid-run, and 47% of a 30-min video was left uninspected.
Measurement arrays now get a higher bounded cap (canonical-bytes ceiling still
bounds total size); generic arrays, secrets, depth and total-byte limits stay
fail-closed, and every rejection is logged for audit.
"""
from __future__ import annotations

import logging

import pytest

from panoptes.agent import run_events

pytestmark = pytest.mark.unit


def _detections(n: int) -> dict:
    return {"detections": [
        {"t": float(i), "frame_index": i, "label": "person",
         "confidence": 0.8, "bbox": [10.0, 20.0, 30.0, 40.0], "track_id": i % 30}
        for i in range(n)
    ]}


def test_dense_measurement_array_passes():
    run_events._assert_safe_trace_value(_detections(614))   # must not raise
    run_events._assert_safe_trace_value(_detections(4096))  # at the bounded cap


def test_generic_array_guard_unchanged():
    with pytest.raises(run_events.TraceEventError) as exc:
        run_events._assert_safe_trace_value({"items": list(range(257))})
    assert exc.value.code == "unsafe_trace_payload"
    assert any("array_items" in d for d in exc.value.details)


def test_measurement_array_over_cap_still_rejected():
    with pytest.raises(run_events.TraceEventError) as exc:
        run_events._assert_safe_trace_value(_detections(4097))
    assert exc.value.code == "unsafe_trace_payload"


def test_secrets_still_fail_closed():
    with pytest.raises(run_events.TraceEventError) as exc:
        run_events._assert_safe_trace_value(
            {"detections": [], "credentials": {"api_key": "synthetic-not-a-secret"}})
    assert exc.value.code == "unsafe_trace_payload"
    assert "synthetic-not-a-secret" not in str(exc.value)


def test_canonical_bytes_ceiling_still_bounds_measurement():
    # 4096 items each ~300 bytes -> >1MiB total: array cap passes, bytes cap rejects.
    big = {"detections": [{"note": "x" * 300} for _ in range(4096)]}
    with pytest.raises(run_events.TraceEventError) as exc:
        run_events._assert_safe_trace_value(big)
    assert exc.value.code == "unsafe_trace_payload"
    assert "canonical_bytes" in exc.value.details


def test_rejection_is_logged(caplog):
    with caplog.at_level(logging.WARNING, logger="panoptes.agent.run_events"):
        with pytest.raises(run_events.TraceEventError):
            run_events._assert_safe_trace_value({"items": list(range(257))})
    assert "trace payload rejected" in caplog.text
    assert "array_items" in caplog.text
