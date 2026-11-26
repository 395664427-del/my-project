"""041 T018：递归安全、恶意引用与 fail-closed 尺寸限制。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.platform.db import Database

VALID = Path(__file__).resolve().parents[2] / "specs/041-run-trace-single-source/contracts/examples/valid"


def _command(filename: str) -> dict:
    event = json.loads((VALID / filename).read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    return event


def _append(db: Database, event: dict) -> dict:
    return run_events.append_trace_event(db, tenant_id="tenant_demo", user_id="user_demo", event=event)


def _planned_with_args(args: dict) -> dict:
    event = _command("001-planned.json")
    event["payload"]["requested_args"] = args
    event["payload"]["requested_args_hash"] = run_events.canonical_hash(args)
    return event


def _started(db: Database) -> dict:
    planned = _append(db, _command("001-planned.json"))
    executed = _command("002-executed.json")
    executed["caused_by_event_id"] = planned["event_id"]
    return _append(db, executed)


def _assert_rejected_without_write(db: Database, command: dict, code: str) -> None:
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, command)
    assert denied.value.code == code
    assert db.query("SELECT * FROM agent_run_events WHERE trace_id='trc_demo_001'") == []
    assert db.one("SELECT * FROM agent_trace_heads WHERE trace_id='trc_demo_001'") is None


@pytest.mark.parametrize("key", [
    "api_key", "client_secret", "Authorization", "Cookie", "accessToken",
    "system_prompt", "raw_prompt", "rawPrompt", "chain_of_thought", "raw_output",
    "model_response_raw", "signed_url",
])
def test_any_sensitive_key_at_any_depth_is_rejected_without_persistence(tmp_path: Path, key: str) -> None:
    db = Database(tmp_path / "keys.db")
    args = {"outer": {"safe_child": {key: "synthetic-not-a-secret"}}}
    _assert_rejected_without_write(db, _planned_with_args(args), "unsafe_trace_payload")


@pytest.mark.parametrize("value", [
    "-----BEGIN PRIVATE KEY-----\nsynthetic",  # fake test value
    "Bearer synthetic.token.value",
    "bEaReR synthetic.token.value",
    "https://user:pass@example.invalid/path",
    "https://example.invalid/path?X-Amz-Signature=synthetic",
    "https://example.invalid/path?access_token=synthetic",
    "https://example.invalid/path?sig=synthetic",
])
def test_secret_bearing_values_are_rejected_and_never_echoed(tmp_path: Path, value: str) -> None:
    db = Database(tmp_path / "values.db")
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, _planned_with_args({"nested": {"display": value}}))
    assert denied.value.code == "unsafe_trace_payload"
    assert value not in str(denied.value)
    assert set(denied.value.message) == {"zh", "en"}
    assert db.query("SELECT * FROM agent_run_events") == []


@pytest.mark.parametrize("args", [
    {"text": "x" * 4097},
    {"items": list(range(257))},
    {f"key_{index}": index for index in range(129)},
    {"blobs": [["x" * 4000 for _ in range(150)], ["y" * 4000 for _ in range(150)]]},
], ids=["string", "array", "object", "total_bytes"])
def test_scalar_collection_and_total_byte_limits_fail_closed(tmp_path: Path, args: dict) -> None:
    db = Database(tmp_path / "limits.db")
    _assert_rejected_without_write(db, _planned_with_args(args), "unsafe_trace_payload")


def test_depth_limit_and_non_finite_numbers_fail_closed(tmp_path: Path) -> None:
    db = Database(tmp_path / "depth.db")
    nested: dict = {"value": "safe"}
    for _ in range(14):
        nested = {"child": nested}
    _assert_rejected_without_write(db, _planned_with_args({"nested": nested}), "unsafe_trace_payload")
    for number in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(run_events.TraceEventError) as denied:
            _append(db, _planned_with_args({"number": number}))
        assert denied.value.code == "invalid_canonical_json"
    assert db.query("SELECT * FROM agent_run_events") == []


@pytest.mark.parametrize("mutation", [
    {"kind": "media"},
    {"id": "https://example.invalid/evidence"},
    {"revision": 0},
    {"content_hash": "sha256:bad"},
    {"url": "https://example.invalid/?signature=synthetic"},
], ids=["kind", "url_id", "revision", "hash", "extra_url"])
def test_malformed_or_hostile_evidence_reference_is_rejected_without_seq_hole(
    tmp_path: Path, mutation: dict,
) -> None:
    db = Database(tmp_path / "refs.db")
    _started(db)
    observed = _command("003-observed.json")
    observed["payload"]["observations"][0]["evidence"].update(mutation)
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, observed)
    assert denied.value.code in {"invalid_trace_event", "unsafe_trace_payload"}
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 2


def test_raw_output_in_observation_is_not_silently_cleaned(tmp_path: Path) -> None:
    db = Database(tmp_path / "observed.db")
    _started(db)
    observed = _command("003-observed.json")
    observed["caused_by_event_id"] = db.one("SELECT event_id FROM agent_run_events WHERE type='executed'")["event_id"]
    observed["payload"]["executed_event_id"] = observed["caused_by_event_id"]
    observed["payload"]["observations"][0]["typed_payload"]["nested"] = {
        "raw_model_output": "synthetic-untrusted-output",
    }
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, observed)
    assert denied.value.code == "unsafe_trace_payload"
    assert "synthetic-untrusted-output" not in str(denied.value)
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 2


def test_safe_prompt_version_and_usage_dimensions_are_not_false_positives() -> None:
    safe = {
        "prompt_version": "video.observe@1",
        "input_tokens": 0,
        "unknown_dimensions": ["output_tokens"],
        "output_tokens": None,
    }
    assert run_events._assert_safe_trace_value(safe) is None
