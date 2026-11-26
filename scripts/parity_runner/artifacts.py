"""Artifact completeness, flow A/B and nine-dimension parity validation."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .common import (
    RunnerError,
    canonical_sha256,
    load_json,
    require,
    sha256_file,
    valid_hex,
)

DIMENSIONS = (
    "user_result_structured_fields",
    "actual_executed_tool_events",
    "evidence_references_and_content_support",
    "actual_frame_points_max_gap_roi_modality_semantic_status_measurement_validity",
    "source_frame_pts_timebase_seek_error_and_decoded_model_input_semantic_counts",
    "boundary_refinement_action_lifecycle_outcome_and_resolution_confidence",
    "delivery_existence_type_sha256_and_validation",
    "specialized_structured_artifacts",
    "model_calls_input_output_tokens_cpu_decode_storage_with_unknown_null",
)

COMMON = {".runner/ownership.json": "json"}
RULES: dict[str, dict[str, str]] = {
    "traffic": {
        "artifacts/events.json": "json", "artifacts/report.md": "text",
        "artifacts/report.html": "text", "artifacts/run_log.json": "json",
        "artifacts/player_package.json": "json", "artifacts/video_annotated.mp4": "mp4",
        "artifacts/contact_sheet.jpg": "jpg", "llm_calls.jsonl": "jsonl",
        "progress.jsonl": "jsonl", "artifacts/perception/perception.json": "json",
        "artifacts/coverage.json": "json", "artifacts/pts_manifest.json": "json",
        "artifacts/cost.json": "json",
    },
    "flow_stats": {
        "artifacts/ledger.json": "json", "artifacts/report.md": "text",
        "artifacts/video_annotated.mp4": "mp4", "artifacts/screenshots/contact_sheet.jpg": "jpg",
        "progress.jsonl": "jsonl",
    },
    "zone": {
        "artifacts/events.json": "json", "artifacts/timeline.json": "json",
        "artifacts/report.zh.md": "text", "artifacts/report.en.md": "text",
        "artifacts/video_annotated.mp4": "mp4", "artifacts/screenshots/event_01_full.jpg": "jpg",
        "artifacts/screenshots/event_01_crop.jpg": "jpg", "artifacts/adjudication.json": "json",
        "artifacts/coverage.json": "json", "artifacts/pts_manifest.json": "json",
        "artifacts/cost.json": "json", "progress.jsonl": "jsonl",
    },
    "superpod_video": {
        "artifacts/plan.json": "json", "artifacts/l0.json": "json",
        "artifacts/l1.json": "json", "artifacts/l2.json": "json",
        "artifacts/claims.json": "json", "artifacts/coverage.json": "json",
        "artifacts/costs.json": "json", "artifacts/summary.json": "json",
        "artifacts/worker_attestation.json": "json",
    },
    "superpod_image": {
        "artifacts/tiles.json": "json", "artifacts/detections.json": "json",
        "artifacts/union.json": "json", "artifacts/coverage.json": "json",
        "artifacts/costs.json": "json", "artifacts/summary.json": "json",
        "artifacts/degradation.json": "json",
    },
    "film_build": {
        "film.db": "sqlite", "var/assemble_report.json": "json",
        "structural_acceptance.json": "json", "var/keyframes/scene_01.jpg": "jpg",
        "var/relations/evidence_01.jpg": "jpg", "var/coverage.json": "json",
        "var/cost.json": "json",
    },
    "unified_dialogue": {
        "final_answer.json": "json", "trace.json": "json",
        "observations.json": "json", "measurements.json": "json",
        "coverage.json": "json", "cost.json": "json",
        "deliveries/clip_20_22.mp4": "mp4", "deliveries/clip_20_22.ffprobe.json": "json",
        "deliveries/failures.json": "json",
    },
}
RULES["rail"] = dict(RULES["zone"])
VOLATILE_LEDGER_KEYS = {
    "attempt_id", "run_id", "created_at", "updated_at", "started_at", "finished_at",
    "wall_seconds", "cpu_seconds", "decode_seconds", "storage_bytes", "output_dir",
    "attempt_dir", "progress_file", "hostname", "pid",
}


def required_artifacts(unit_id: str) -> dict[str, str]:
    require(unit_id in RULES, "ARTIFACT_UNIT_UNKNOWN", "未知 artifact 单元。", "Unknown artifact unit.")
    return {**COMMON, **RULES[unit_id]}


def _validate_type(path: Path, kind: str) -> None:
    data = path.read_bytes()
    require(bool(data), "ARTIFACT_EMPTY", "产物为空。", "An artifact is empty.")
    if kind == "json":
        json.loads(data.decode("utf-8"))
    elif kind == "jsonl":
        for line in data.decode("utf-8").splitlines():
            if line.strip():
                json.loads(line)
    elif kind == "jpg":
        require(data.startswith(b"\xff\xd8\xff"), "ARTIFACT_TYPE_MISMATCH",
                "JPEG 产物签名不符。", "The JPEG artifact signature differs.")
    elif kind == "mp4":
        require(len(data) >= 12 and data[4:8] == b"ftyp", "ARTIFACT_TYPE_MISMATCH",
                "MP4 容器签名不符。", "The MP4 container signature differs.")
    elif kind == "sqlite":
        require(data.startswith(b"SQLite format 3\x00"), "ARTIFACT_TYPE_MISMATCH",
                "SQLite 产物签名不符。", "The SQLite artifact signature differs.")
    elif kind != "text":
        raise RunnerError("ARTIFACT_KIND_UNKNOWN", "未知产物类型。", "Unknown artifact kind.")


def build_artifact_manifest(unit_id: str, attempt_dir: Path, *,
                            run_id: str, attempt_id: str,
                            tenant_id: str, user_id: str) -> dict[str, Any]:
    rules = required_artifacts(unit_id)
    entries: list[dict[str, Any]] = []
    for relative, kind in sorted(rules.items()):
        path = attempt_dir / relative
        require(path.is_file() and not path.is_symlink(), "ARTIFACT_MISSING_OR_SYMLINK",
                "必需产物缺失或为符号链接。", "A required artifact is missing or is a symlink.")
        _validate_type(path, kind)
        entries.append({
            "path": relative,
            "kind": kind,
            "sha256": sha256_file(path),
            "size_bytes": path.stat().st_size,
        })
    ownership = load_json(attempt_dir / ".runner/ownership.json")
    expected_owner = {
        "run_id": run_id, "unit_id": unit_id, "attempt_id": attempt_id,
        "tenant_id": tenant_id, "user_id": user_id,
    }
    require(ownership == expected_owner, "ARTIFACT_OWNER_MISMATCH",
            "产物属主不匹配。", "Artifact ownership does not match.")
    payload = {
        "schema_version": "043-parity-artifact-manifest@1",
        "unit_id": unit_id,
        "owner": expected_owner,
        "artifacts": entries,
        "container_validation_only": True,
    }
    return {**payload, "manifest_sha256": canonical_sha256(payload)}


def validate_artifact_manifest(manifest: dict[str, Any], attempt_dir: Path,
                               expected_owner: dict[str, Any] | None = None) -> list[str]:
    errors: list[str] = []
    try:
        payload = {key: value for key, value in manifest.items() if key != "manifest_sha256"}
        require(valid_hex(manifest.get("manifest_sha256"))
                and manifest["manifest_sha256"] == canonical_sha256(payload),
                "ARTIFACT_MANIFEST_TAMPERED", "artifact manifest 被篡改。",
                "The artifact manifest was tampered with.")
        unit_id = manifest["unit_id"]
        if expected_owner is not None and manifest.get("owner") != expected_owner:
            errors.append("ARTIFACT_OWNER_ATTESTATION_MISMATCH")
        expected = required_artifacts(unit_id)
        entries = {entry["path"]: entry for entry in manifest["artifacts"]}
        if set(entries) != set(expected):
            errors.append("ARTIFACT_SET_MISMATCH")
        ownership = load_json(attempt_dir / ".runner/ownership.json")
        if ownership != manifest["owner"]:
            errors.append("ARTIFACT_OWNER_MISMATCH")
        for relative, kind in expected.items():
            entry = entries.get(relative)
            if entry is None:
                continue
            path = attempt_dir / relative
            if not path.is_file() or path.is_symlink():
                errors.append(f"ARTIFACT_MISSING:{relative}")
                continue
            try:
                _validate_type(path, kind)
            except Exception:
                errors.append(f"ARTIFACT_TYPE:{relative}")
            if entry.get("kind") != kind or entry.get("sha256") != sha256_file(path):
                errors.append(f"ARTIFACT_SHA:{relative}")
            if entry.get("size_bytes") != path.stat().st_size:
                errors.append(f"ARTIFACT_SIZE:{relative}")
    except (KeyError, TypeError, ValueError, OSError, RunnerError) as exc:
        errors.append(exc.code if isinstance(exc, RunnerError) else "ARTIFACT_MANIFEST_INVALID")
    return list(dict.fromkeys(errors))


def _normalize_ledger(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _normalize_ledger(item) for key, item in value.items()
                if key not in VOLATILE_LEDGER_KEYS}
    if isinstance(value, list):
        return [_normalize_ledger(item) for item in value]
    return value


def _diff(left: Any, right: Any, prefix: str = "") -> list[str]:
    if type(left) is not type(right):
        return [prefix or "$"]
    if isinstance(left, dict):
        paths: list[str] = []
        for key in sorted(set(left) | set(right)):
            child = f"{prefix}.{key}" if prefix else key
            if key not in left or key not in right:
                paths.append(child)
            else:
                paths.extend(_diff(left[key], right[key], child))
        return paths
    if isinstance(left, list):
        if len(left) != len(right):
            return [prefix or "$"]
        return [path for index, (a, b) in enumerate(zip(left, right, strict=True))
                for path in _diff(a, b, f"{prefix}[{index}]")]
    return [] if left == right else [prefix or "$"]


def compare_flow_ledgers(a_path: Path, b_path: Path) -> dict[str, Any]:
    left = _normalize_ledger(load_json(a_path))
    right = _normalize_ledger(load_json(b_path))
    differences = _diff(left, right)
    return {
        "equal": not differences,
        "differences": differences,
        "a_sha256": canonical_sha256(left),
        "b_sha256": canonical_sha256(right),
    }


def _validate_unknown_cost(value: Any, path: str = "cost") -> list[str]:
    errors: list[str] = []
    if isinstance(value, dict):
        if value.get("usage_available") is False:
            for key in ("input_tokens", "output_tokens", "amount"):
                if key in value and value[key] is not None:
                    errors.append(f"{path}.{key}_UNKNOWN_MASQUERADING_AS_NUMBER")
        if value.get("usage_available") is True:
            for key in ("input_tokens", "output_tokens"):
                if key in value and (not isinstance(value[key], int) or isinstance(value[key], bool)
                                     or value[key] < 0):
                    errors.append(f"{path}.{key}_AVAILABLE_USAGE_INVALID")
        for key, item in value.items():
            errors.extend(_validate_unknown_cost(item, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            errors.extend(_validate_unknown_cost(item, f"{path}[{index}]"))
    return errors


def compare_nine_dimensions(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    if set(baseline) != set(DIMENSIONS) or set(current) != set(DIMENSIONS):
        errors.append("NINE_DIMENSION_SET_MISMATCH")
    for record in (baseline, current):
        events = record.get("actual_executed_tool_events") or []
        for event in events:
            status = str((event or {}).get("status") or "").lower()
            if status in {"planned", "rejected", "cancelled", "canceled"}:
                errors.append("PLANNED_EVENT_COUNTED_AS_EXECUTED")
        errors.extend(_validate_unknown_cost(
            record.get("model_calls_input_output_tokens_cpu_decode_storage_with_unknown_null")))
    dimensions: dict[str, Any] = {}
    for name in DIMENSIONS:
        if name not in baseline or name not in current:
            dimensions[name] = {"equal": False, "differences": ["$missing"]}
            continue
        differences = _diff(baseline[name], current[name])
        dimensions[name] = {"equal": not differences, "differences": differences}
    return {
        "valid": not errors and all(item["equal"] for item in dimensions.values()),
        "dimensions": dimensions,
        "errors": list(dict.fromkeys(errors)),
    }


def collect_nine_dimension_record(attempt_dir: Path) -> dict[str, Any]:
    root = attempt_dir / ".parity"
    record: dict[str, Any] = {}
    for name in DIMENSIONS:
        path = root / f"{name}.json"
        require(path.is_file() and not path.is_symlink(), "NINE_DIMENSION_ARTIFACT_MISSING",
                "九维 parity 产物缺失。", "A nine-dimension parity artifact is missing.")
        record[name] = load_json(path)
    return record
