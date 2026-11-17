#!/usr/bin/env python3
"""Offline 041 contract gate: JSON Schema plus deterministic semantic examples.

No product imports, network, credentials, model calls, server, or repository writes.
Run from the repository root:
    python3 specs/041-run-trace-single-source/contracts/validate_examples.py
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

HERE = Path(__file__).resolve().parent
SCHEMA_PATH = HERE / "trace-event.schema.json"
VALID_DIR = HERE / "examples" / "valid"
INVALID_DIR = HERE / "examples" / "invalid"
DIMENSIONS = (
    "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
    "decoded_frames", "storage_bytes",
)
INVALID_EXPECT = {
    "planned-masquerading-as-executed.json": "jsonschema",
    "executed-missing-actual-args.json": "jsonschema",
    "unsafe-nested-secret.json": "jsonschema",
    "late-rejected-merge-policy.json": "jsonschema",
    "late-rejected-revision-regression.json": "revision_regression",
    "unknown-cost-zero.json": "usage_unknown_not_zero",
    "missing-tenant.json": "jsonschema",
}


def load_json(path: Path) -> Any:
    def reject_constant(value: str) -> None:
        raise ValueError(f"non-finite JSON number {value} in {path.name}")

    return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_constant)


def canonical_bytes(value: Any) -> bytes:
    """041 canonical JSON profile (not a claim of full RFC 8785 support)."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(value)).hexdigest()


def request_digest(event: dict[str, Any]) -> str:
    stable = {
        key: copy.deepcopy(value)
        for key, value in event.items()
        if key not in {"event_id", "seq", "recorded_at", "request_hash"}
    }
    return digest(stable)


def semantic_errors(event: dict[str, Any]) -> list[str]:
    errors: list[str] = []

    def walk(value: Any, path: str = "$") -> None:
        if isinstance(value, dict):
            if set(DIMENSIONS).issubset(value) and "unknown_dimensions" in value:
                unknown = set(value.get("unknown_dimensions") or [])
                for dimension in DIMENSIONS:
                    number = value.get(dimension)
                    if dimension in unknown and number is not None:
                        errors.append(f"usage_unknown_not_zero:{path}.{dimension}")
                    if dimension not in unknown and number is None:
                        errors.append(f"usage_missing_without_unknown:{path}.{dimension}")
            if "entries" in value and "totals" in value and isinstance(value["entries"], list):
                totals = value["totals"]
                entries = value["entries"]
                if isinstance(totals, dict) and entries:
                    total_unknown = set(totals.get("unknown_dimensions") or [])
                    for dimension in DIMENSIONS:
                        if dimension not in set(DIMENSIONS).intersection(totals):
                            continue
                        entry_values = []
                        entry_unknown = False
                        for entry in entries:
                            usage = entry.get("usage") or {}
                            if dimension in set(usage.get("unknown_dimensions") or []):
                                entry_unknown = True
                            entry_values.append(usage.get(dimension))
                        if dimension in total_unknown and not entry_unknown:
                            errors.append(f"usage_unknown_source_missing:{path}.totals.{dimension}")
                        if dimension not in total_unknown:
                            if entry_unknown or any(number is None for number in entry_values):
                                errors.append(f"usage_total_should_be_unknown:{path}.totals.{dimension}")
                            else:
                                expected = math.fsum(float(number) for number in entry_values)
                                actual = totals.get(dimension)
                                if actual is None or not math.isclose(float(actual), expected, rel_tol=0.0, abs_tol=1e-9):
                                    errors.append(f"usage_total_mismatch:{path}.totals.{dimension}")
            if "window" in value and isinstance(value["window"], dict):
                window = value["window"]
                if "t_start" in window and "t_end" in window and not window["t_start"] < window["t_end"]:
                    errors.append(f"window_order:{path}.window")
            if "timestamps" in value and "max_gap_s" in value and "window" in value:
                window = value["window"]
                points = sorted(point["t"] for point in value["timestamps"])
                if any(point < window["t_start"] or point >= window["t_end"] for point in points):
                    errors.append(f"coverage_timestamp_outside_window:{path}")
                if points:
                    gaps = [points[0] - window["t_start"]]
                    gaps.extend(b - a for a, b in zip(points, points[1:]))
                    gaps.append(window["t_end"] - points[-1])
                    expected_gap = max(gaps)
                    if not math.isclose(float(value["max_gap_s"]), expected_gap, rel_tol=0.0, abs_tol=1e-9):
                        errors.append(f"coverage_max_gap_mismatch:{path}")
                elif value["timestamps"] == [] and value.get("partition") != "failed":
                    errors.append(f"coverage_success_without_actual_points:{path}")
            if value.get("partition") == "inspected" and value.get("semantic_status") != "succeeded":
                errors.append(f"inspected_requires_semantic_success:{path}")
            if value.get("partition") == "measured" and value.get("measurement_validity") != "valid":
                errors.append(f"measured_requires_valid_measurement:{path}")
            for key, child in value.items():
                walk(child, f"{path}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{path}[{index}]")

    walk(event)

    payload = event.get("payload") or {}
    if event.get("invocation_id") and event.get("invocation_id") == event.get("parent_invocation_id"):
        errors.append("parent_invocation_cycle")
    if event.get("event_type") == "observed" and event.get("origin", {}).get("kind") == "runtime":
        if payload.get("executed_event_id") != event.get("caused_by_event_id"):
            errors.append("observed_causation_mismatch")
    if event.get("event_type") == "revised":
        source = payload.get("from_revision")
        target = payload.get("to_revision")
        if source is not None and target is not None and target != source + 1:
            errors.append("revision_not_incremental")
    if event.get("event_type") == "rejected" and payload.get("rejection_kind") == "late_result":
        late = payload.get("late_result") or {}
        original = event.get("working_set_revision")
        current = late.get("current_working_set_revision")
        if original is not None and current is not None:
            if current < original:
                errors.append("revision_regression")
            if late.get("late_reason") == "rejected_revision" and current <= original:
                errors.append("revision_not_superseded")

    if event.get("event_type") == "planned" and payload.get("requested_args") is not None:
        if payload.get("requested_args_hash") != digest(payload["requested_args"]):
            errors.append("planned_arguments_hash_mismatch")
    if event.get("event_type") == "executed" and payload.get("actual_args") is not None:
        if payload.get("actual_args_hash") != digest(payload["actual_args"]):
            errors.append("actual_arguments_hash_mismatch")
    if event.get("event_type") == "rejected" and payload.get("late_result"):
        late = payload["late_result"]
        if late.get("actual_args_hash") != digest(late["actual_args"]):
            errors.append("late_actual_arguments_hash_mismatch")
    return errors


def validate() -> int:
    schema = load_json(SCHEMA_PATH)
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    print("PASS meta-validation: Draft 2020-12 schema")

    valid_paths = sorted(VALID_DIR.glob("*.json"))
    valid_passed = 0
    for path in valid_paths:
        event = load_json(path)
        schema_errors = list(validator.iter_errors(event))
        semantics = semantic_errors(event)
        expected_hash = request_digest(event)
        if event.get("request_hash") != expected_hash:
            semantics.append(f"request_hash_mismatch:expected={expected_hash}")
        if schema_errors or semantics:
            print(f"FAIL valid/{path.name}")
            for error in schema_errors[:4]:
                print("  jsonschema:", list(error.absolute_path), error.message)
            for error in semantics:
                print(" ", error)
        else:
            valid_passed += 1
            print(f"PASS valid/{path.name}")

    invalid_passed = 0
    invalid_paths = sorted(INVALID_DIR.glob("*.json"))
    if {path.name for path in invalid_paths} != set(INVALID_EXPECT):
        print("FAIL invalid example manifest does not match files")
        return 2
    for path in invalid_paths:
        event = load_json(path)
        # Normalize the idempotency hash so every negative case fails for its stated
        # reason rather than accidentally failing only request_hash validation.
        event["request_hash"] = request_digest(event)
        schema_errors = list(validator.iter_errors(event))
        semantics = semantic_errors(event)
        expected = INVALID_EXPECT[path.name]
        matched = bool(schema_errors) if expected == "jsonschema" else any(
            item.startswith(expected + ":") or item == expected for item in semantics
        )
        if matched:
            invalid_passed += 1
            detail = "jsonschema rejection" if expected == "jsonschema" else expected
            print(f"PASS invalid/{path.name}: rejected as expected ({detail})")
        else:
            print(f"FAIL invalid/{path.name}: expected rejection {expected}")
            for error in schema_errors[:4]:
                print("  jsonschema:", list(error.absolute_path), error.message)
            for error in semantics:
                print(" ", error)

    print(
        f"SUMMARY meta=PASS valid={valid_passed}/{len(valid_paths)} "
        f"invalid={invalid_passed}/{len(invalid_paths)}"
    )
    return 0 if valid_passed == len(valid_paths) and invalid_passed == len(invalid_paths) else 1


def show_hashes() -> int:
    for path in sorted(VALID_DIR.glob("*.json")):
        event = load_json(path)
        print(path.name, request_digest(event))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show-canonical-hashes", action="store_true")
    args = parser.parse_args()
    return show_hashes() if args.show_canonical_hashes else validate()


if __name__ == "__main__":
    sys.exit(main())
