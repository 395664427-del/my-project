"""Append-only, database-backed reasoning events for reconnect and multi-worker recovery."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import math
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..platform.db import Database, now_iso
from ..platform.security import gen_id

EVENT_TYPES = {
    "run_accepted", "waiting_index", "confirmation_required", "run_confirmed",
    "plan_created", "plan_updated", "task_started", "task_completed", "routing_decided",
    "hypothesis_updated", "answer_snapshot_ready", "artifact_ready", "report_ready",
    "user_correction_recorded", "feedback_recorded", "round_started", "locate_completed",
    "observation_recorded", "link_completed", "assess_completed", "model_call_completed",
    "cost_updated", "cancellation_requested", "run_cancelled", "answer_ready",
    "run_completed", "run_degraded", "run_failed",
    "plan_recorded", "plan_revised", "plan_executed", "memory_reuse",
    # 030 Playbook：逐节点执行 / 偏离 / 流终态 / Claim 越级 / 评测
    "node.started", "node.finished", "node.degraded", "node.skipped",
    "deviation", "flow.finished", "claim.ceiling_rejected",
    "eval.started", "eval.sample.finished", "eval.finished",
    # 032 勘查循环：受理 / 逐步 / 预算 / 复核 / 覆盖 / 收口 / 回滚 / 恢复
    "investigation_started", "investigation_step_completed",
    "investigation_budget_warning", "investigation_budget_extended",
    "investigation_verified", "investigation_coverage_updated",
    "investigation_answer_ready", "investigation_terminated",
    "investigation_rolled_back", "investigation_resumed",
    # 055 区域多路联合勘查：范围更新 / 跨源子勘查合入 / 确定性融合 / 区域案卷
    "region_scope_updated", "cross_source_child_merged",
    "region_fusion_completed", "region_dossier_ready",
}
#: 059 深度侦查扩展事件：保留 041 56-item legacy EVENT_TYPES 契约不变，运行时统一放行。
EXTENSION_EVENT_TYPES_059 = {
    "bookmark_marked", "bookmark_resolved",
    "segment_mounted", "segment_unmounted",
    "darkroom_enhanced", "belief_map_updated",
}
ALL_EVENT_TYPES = EVENT_TYPES | EXTENSION_EVENT_TYPES_059
NULL_ROUND_TYPES = {
    "run_accepted", "waiting_index", "confirmation_required", "run_confirmed",
    "plan_created", "plan_updated", "hypothesis_updated", "answer_snapshot_ready",
    "artifact_ready", "report_ready", "user_correction_recorded", "feedback_recorded",
    "cancellation_requested", "run_cancelled", "answer_ready", "run_completed",
    "run_degraded", "run_failed",
    "node.started", "node.finished", "node.degraded", "node.skipped",
    "deviation", "flow.finished", "claim.ceiling_rejected",
    "eval.started", "eval.sample.finished", "eval.finished",
    "region_scope_updated", "cross_source_child_merged",
    "region_fusion_completed", "region_dossier_ready",
}
REQUIRED_ROUND_TYPES = {"round_started", "locate_completed", "link_completed", "assess_completed"}
SAFE_PAYLOAD_KEYS = {
    "status", "execution_status", "evidence_status", "premise_status", "answer_version",
    "plan_version", "task_id", "node_id", "candidate_id", "observation_id", "claim_id",
    "citation_id", "artifact_id", "report_id", "feedback_id", "correction_id", "model_call_id",
    "round_index", "frames_observed", "slot_filled", "slot_total", "new_evidence_groups",
    "marginal_gain", "decision", "reason", "code", "cost", "current_round", "next_cursor",
    "source_answer_version", "target_answer_version", "action", "progress", "message",
    "artifact_version", "report_version", "kind", "template_version", "verification_status",
    "review_status", "corroboration_group", "affected_node_ids", "links",
    "scene", "steps", "planned", "actual", "tool", "summaries", "negative_windows",
    "index_version", "dropped_windows", "kept_windows", "source", "honored",
    # 030 Playbook 逐节点 / 偏离 / 覆盖 / 评测载荷
    "flow_id", "flow_version", "ir_hash", "node_type", "node_status", "claim_ceiling",
    "requested_ceiling", "deviation_kind", "deviations", "coverage", "unwatched_ranges",
    "cost_usd", "frames", "latency_ms", "duration_ms", "error", "error_code",
    "degraded", "degradations", "eval_id", "sample_id", "metrics", "unverified",
    "gt_status", "patch", "ops", "version", "proposed_version", "stage",
    "result", "severity", "issues", "count", "total", "passed",
    # 032 勘查循环的载荷键。**不登记即被 `_safe_payload` 静默丢弃**，
    # 新增字段必须先加到这里，否则轨迹与前端都看不到。
    "investigation_id", "job_id", "op", "step_index", "budget_used", "budget_total",
    "budget_left", "coverage_delta", "role", "prompt_version", "invariant",
    "violated", "retry_index", "snapshot_id", "extension_reason", "ack_estimate",
    "gaps_count", "corrections_count", "findings_count", "degraded_tools",
    "is_projection", "free_signal_passed", "review_verdict", "coverage_partition",
    # 055 区域多路联合勘查载荷键（融合/子勘查/范围/案卷）。不登记即被静默丢弃。
    "group_id", "camera_id", "zone", "region_group", "fused_event_id",
    "subject_key", "subject_key_kind", "event_type", "alignment", "uncertainty_s",
    "wall_start", "wall_end", "reachability_verdict", "independent_corroboration_count",
    "merge_state", "child_investigation_id", "source_ids", "unsubmitted_sources",
    "stale", "region_gap_count",
    # 059 视频深度侦查原语、分层记忆与数字暗房载荷键（未登记将被静默丢弃）
    "bookmark_id", "segment_id", "video_id", "order", "frame_step",
    "enhance", "darkroom_method", "evidence_role", "subpixel_parallax_px",
    "short_circuit_reason", "metric", "metric_valid", "calibration_mode",
    "uncertainty_2sigma", "same_depth_plane", "ann_backend", "audio_state",
    "token_estimate", "mounted_count", "unmounted_segment_ids",
    "reset_cells", "eig_top_window", "target_handle", "priority",
}


def _safe_payload(payload: dict | None) -> dict:
    safe: dict[str, Any] = {}
    for key, value in (payload or {}).items():
        if key not in SAFE_PAYLOAD_KEYS:
            continue
        encoded = json.dumps(value, ensure_ascii=False, default=str)
        if len(encoded) <= 12000:
            safe[key] = value
    return safe


def append(db: Database, *, tenant_id: str, user_id: str, run_id: str,
           event_type: str, payload: dict | None = None,
           round_index: int | None = None) -> dict:
    if event_type not in EVENT_TYPES:
        raise ValueError("unsupported run event type")
    if event_type in REQUIRED_ROUND_TYPES and (round_index is None or round_index < 1):
        raise ValueError("round event requires a positive round_index")
    if event_type in NULL_ROUND_TYPES:
        round_index = None
    created_at = now_iso()
    event_id = gen_id("evt_")
    safe = _safe_payload(payload)
    with db.tx() as cur:
        cur.execute("SELECT COALESCE(MAX(seq), 0) AS seq FROM agent_run_events WHERE run_id = ?",
                    (run_id,))
        row = cur.fetchone()
        seq = int(dict(row)["seq"] if isinstance(row, dict) else row[0]) + 1
        cur.execute(
            "INSERT INTO agent_run_events (event_id, run_id, tenant_id, user_id, seq, type,"
            " round_index, payload_json, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (event_id, run_id, tenant_id, user_id, seq, event_type, round_index,
             json.dumps(safe, ensure_ascii=False), created_at))
    return {"schema_version": "reasoning.run_event@1", "event_id": event_id,
            "run_id": run_id, "seq": seq, "type": event_type, "round_index": round_index,
            "payload": safe, "created_at": created_at}


def _from_row(row: dict) -> dict:
    return {"schema_version": "reasoning.run_event@1", "event_id": row["event_id"],
            "run_id": row["run_id"], "seq": int(row["seq"]), "type": row["type"],
            "round_index": row["round_index"], "payload": json.loads(row["payload_json"] or "{}"),
            "created_at": row["created_at"]}


def list_events(db: Database, tenant_id: str, user_id: str, run_id: str, *,
                after_seq: int = 0, limit: int = 500) -> list[dict]:
    rows = db.query(
        "SELECT * FROM agent_run_events WHERE run_id = ? AND tenant_id = ? AND user_id = ?"
        " AND trace_id IS NULL AND seq > ? ORDER BY seq LIMIT ?",
        (run_id, tenant_id, user_id, max(0, int(after_seq)), max(1, min(int(limit), 1000))))
    return [_from_row(dict(row)) for row in rows]


def last_seq(db: Database, tenant_id: str, user_id: str, run_id: str) -> int:
    row = db.one("SELECT COALESCE(MAX(seq), 0) AS seq FROM agent_run_events"
                 " WHERE run_id = ? AND tenant_id = ? AND user_id = ? AND trace_id IS NULL",
                 (run_id, tenant_id, user_id))
    return int(dict(row)["seq"] if row else 0)


# ---------------------------------------------------------------------------
# 041 · panoptes.trace_event@1
#
# The functions above are the frozen reasoning.run_event@1 compatibility API.
# Everything below is the sole writer/reader for the six-type TraceEvent contract;
# legacy rows remain untouched and are not accepted by the runtime writer.
# ---------------------------------------------------------------------------

TRACE_CONTRACT_VERSION = "panoptes.trace_event@1"
TRACE_EVENT_TYPES = {"planned", "rejected", "executed", "observed", "revised", "finished"}
USAGE_DIMENSIONS = (
    "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
    "decoded_frames", "storage_bytes",
)
_SERVER_OWNED_FIELDS = {"event_id", "seq", "recorded_at"}
_REQUEST_HASH_EXCLUDED = _SERVER_OWNED_FIELDS | {"request_hash"}
_MAX_CANONICAL_BYTES = 1024 * 1024
_LOG = logging.getLogger(__name__)
# 051 L1.1: typed measurement arrays scale with scene density (a crowded platform
# window legitimately yields 300-600 detections). The generic 256-item guard killed
# these legitimate evidence payloads mid-run (unsafe_trace_payload -> vision/detect
# tools failed -> 47% of a 30-min video left uninspected). Measurement arrays get a
# higher bounded cap; the 1MiB canonical-bytes ceiling still bounds total payload
# size, and secrets/sensitive-key/depth checks remain fail-closed. Generic arrays
# (e.g. "items") keep the 256 guard. Full payloads remain in the evidence store
# (051 L5.1); a future refinement may project these to summaries + refs in the trace.
_MEASUREMENT_ARRAY_KEYS = frozenset({
    "detections", "boxes", "window_boxes", "tracks", "tracklets",
    "candidate_entities", "candidate_detections", "instances", "measurements",
    "pair_events", "merge_suggestions",
    # 051 follow-up: count_instances pre-merge detection fragments (same family
    # as detections; real subway windows exceeded the generic 256-item cap).
    "fragments",
})
_MEASUREMENT_ARRAY_LIMIT = 4096
_SENSITIVE_NORMALIZED_KEYS = frozenset({
    "systemprompt", "userprompt", "rawprompt", "rawmodeloutput", "rawtooloutput",
    "modelresponseraw", "tooloutputraw", "rawoutput", "chainofthought", "rawthought",
})
_TRACE_SCHEMA_PATH = (
    Path(__file__).resolve().parents[3]
    / "specs/041-run-trace-single-source/contracts/trace-event.schema.json"
)


class TraceEventError(ValueError):
    """Safe, machine-readable writer/reader failure; never echoes payload values."""

    def __init__(self, code: str, *, details: list[str] | tuple[str, ...] = ()) -> None:
        self.code = code
        self.details = tuple(details)
        self.message = {
            "zh": _ERROR_ZH.get(code, "轨迹事件请求被拒绝。"),
            "en": _ERROR_EN.get(code, "The trace event request was rejected."),
        }
        suffix = ":" + ",".join(self.details) if self.details else ""
        super().__init__(code + suffix)


class TraceNotFound(TraceEventError):
    """Same 404 shape for missing, cross-user and cross-tenant trace reads."""

    status_code = 404
    http_status = 404

    def __init__(self) -> None:
        super().__init__("trace_not_found")


_ERROR_ZH = {
    "trace_not_found": "轨迹不存在或不可访问。",
    "server_owned_field": "event_id、seq 与 recorded_at 只能由 writer 分配。",
    "trace_owner_mismatch": "事件归属与已认证 tenant/user 不一致。",
    "request_hash_mismatch": "request_hash 与 canonical request 不一致。",
    "invalid_canonical_json": "事件不是有限、可规范化的 JSON。",
    "unsafe_trace_payload": "事件包含违禁内容或超过安全限值。",
    "invalid_trace_event": "事件不符合 TraceEvent JSON Schema。",
    "invalid_trace_semantics": "事件未通过确定性语义校验。",
    "invalid_trace_causation": "事件因果引用不存在或不匹配。",
    "invalid_trace_transition": "事件违反调用或运行状态机。",
    "idempotency_conflict": "相同幂等键对应了不同的 canonical request。",
    "legacy_run_read_only": "旧运行事件为只读，不能追加 runtime TraceEvent。",
    "trace_run_binding_conflict": "run 已绑定其他 trace 或属主。",
    "trace_projection_insufficient": "轨迹缺少生成 043 ToolInvocation 所需的事实，保持阻塞而不补造。",
    "legacy_mapping_unsupported": "旧事件类型无法保守映射，已列入迁移错误。",
}
_ERROR_EN = {
    "trace_not_found": "The trace does not exist or is not accessible.",
    "server_owned_field": "event_id, seq and recorded_at are allocated only by the writer.",
    "trace_owner_mismatch": "The event owner differs from the authenticated tenant/user.",
    "request_hash_mismatch": "request_hash does not match the canonical request.",
    "invalid_canonical_json": "The event is not finite, canonicalizable JSON.",
    "unsafe_trace_payload": "The event contains forbidden content or exceeds safety limits.",
    "invalid_trace_event": "The event does not satisfy the TraceEvent JSON Schema.",
    "invalid_trace_semantics": "The event failed deterministic semantic validation.",
    "invalid_trace_causation": "The event causal reference is missing or mismatched.",
    "invalid_trace_transition": "The event violates the invocation or run state machine.",
    "idempotency_conflict": "The idempotency key already belongs to a different canonical request.",
    "legacy_run_read_only": "Legacy run events are read-only and reject runtime TraceEvents.",
    "trace_run_binding_conflict": "The run is already bound to another trace or owner.",
    "trace_projection_insufficient": "The trace lacks facts required by the 043 ToolInvocation projection.",
    "legacy_mapping_unsupported": "The legacy event type cannot be mapped conservatively and is reported as a migration error.",
}


def canonical_bytes(value: Any) -> bytes:
    """041 canonical JSON: UTF-8, sorted keys, no whitespace, finite numbers only."""
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise TraceEventError("invalid_canonical_json") from exc


def canonical_hash(value: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(value)).hexdigest()


def trace_request_hash(event: dict[str, Any]) -> str:
    """Hash the complete request except server-owned ids/time and the hash itself."""
    stable = {
        key: copy.deepcopy(value)
        for key, value in event.items()
        if key not in _REQUEST_HASH_EXCLUDED
    }
    return canonical_hash(stable)


@lru_cache(maxsize=1)
def _trace_schema() -> dict[str, Any]:
    schema = json.loads(_TRACE_SCHEMA_PATH.read_text(encoding="utf-8"))
    from jsonschema import Draft202012Validator

    Draft202012Validator.check_schema(schema)
    return schema


@lru_cache(maxsize=1)
def _trace_validator():
    from jsonschema import Draft202012Validator, FormatChecker

    return Draft202012Validator(_trace_schema(), format_checker=FormatChecker())


def _assert_safe_trace_value(value: Any) -> None:
    """Fail closed on secrets/raw channels and structural limits, without trimming."""
    defs = _trace_schema()["$defs"]
    sensitive_key = re.compile(defs["SensitivePropertyName"]["pattern"])
    unsafe_string = re.compile(defs["SafeString"]["not"]["pattern"], re.IGNORECASE)

    def walk(item: Any, depth: int, array_kind: str = "", path: str = "$") -> None:
        if depth > 12:
            raise TraceEventError("unsafe_trace_payload", details=[f"depth:{path}"])
        if isinstance(item, dict):
            if len(item) > 128:
                raise TraceEventError("unsafe_trace_payload", details=[f"object_keys:{path}"])
            for key, child in item.items():
                normalized = re.sub(r"[^a-z0-9]", "", key.lower()) if isinstance(key, str) else ""
                if not isinstance(key, str) or sensitive_key.match(key) \
                        or normalized in _SENSITIVE_NORMALIZED_KEYS \
                        or normalized.endswith(("rawoutput", "privatekey", "signedurl", "chainofthought")):
                    raise TraceEventError("unsafe_trace_payload", details=[f"sensitive_key:{path}.{key}"])
                walk(child, depth + 1, key, f"{path}.{key}")
            return
        if isinstance(item, list):
            if array_kind == "timestamps":
                limit = 10000
            elif array_kind in _MEASUREMENT_ARRAY_KEYS:
                limit = _MEASUREMENT_ARRAY_LIMIT
            else:
                limit = 256
            if len(item) > limit:
                raise TraceEventError("unsafe_trace_payload", details=[f"array_items:{path}"])
            for index, child in enumerate(item):
                walk(child, depth + 1, array_kind, f"{path}[{index}]")
            return
        if isinstance(item, str):
            if len(item) > 4096 or unsafe_string.search(item):
                raise TraceEventError("unsafe_trace_payload", details=[f"unsafe_string:{path}"])
            return
        if isinstance(item, float) and not math.isfinite(item):
            raise TraceEventError("unsafe_trace_payload", details=[f"non_finite:{path}"])

    try:
        walk(value, 0)
        if len(canonical_bytes(value)) > _MAX_CANONICAL_BYTES:
            raise TraceEventError("unsafe_trace_payload", details=["canonical_bytes"])
    except TraceEventError as exc:
        # 051 L1.1: rejections must be auditable (the morning-run failures left no
        # log trace). Log the machine-readable code + triggering path/limit only;
        # never echo payload values (Constitution VIII).
        _LOG.warning(
            "trace payload rejected: code=%s details=%s",
            exc.code, ",".join(exc.details) or "-",
        )
        raise


def _instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _trace_semantic_errors(event: dict[str, Any]) -> list[str]:
    """Single-event invariants that JSON Schema cannot express."""
    errors: list[str] = []

    def walk(value: Any, path: str = "$") -> None:
        if isinstance(value, dict):
            if set(USAGE_DIMENSIONS).issubset(value) and "unknown_dimensions" in value:
                unknown = set(value.get("unknown_dimensions") or [])
                for dimension in USAGE_DIMENSIONS:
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
                    for dimension in USAGE_DIMENSIONS:
                        if dimension not in set(USAGE_DIMENSIONS).intersection(totals):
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
                                if actual is None or not math.isclose(
                                    float(actual), expected, rel_tol=0.0, abs_tol=1e-9,
                                ):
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
                    gaps.extend(b - a for a, b in zip(points, points[1:], strict=False))
                    gaps.append(window["t_end"] - points[-1])
                    if not math.isclose(
                        float(value["max_gap_s"]), max(gaps), rel_tol=0.0, abs_tol=1e-9,
                    ):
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
        if _instant(late["ended_at"]) < _instant(late["started_at"]):
            errors.append("late_time_order")
    if event.get("event_type") == "finished" and payload.get("started_at") is not None:
        if _instant(payload["ended_at"]) < _instant(payload["started_at"]):
            errors.append("finished_time_order")
    if event.get("event_type") == "planned" and payload.get("requested_args") is not None:
        if payload.get("requested_args_hash") != canonical_hash(payload["requested_args"]):
            errors.append("planned_arguments_hash_mismatch")
    if event.get("event_type") == "executed" and payload.get("actual_args") is not None:
        if payload.get("actual_args_hash") != canonical_hash(payload["actual_args"]):
            errors.append("actual_arguments_hash_mismatch")
    if event.get("event_type") == "rejected" and payload.get("late_result"):
        late = payload["late_result"]
        if late.get("actual_args_hash") != canonical_hash(late["actual_args"]):
            errors.append("late_actual_arguments_hash_mismatch")
    return errors


def _prepare_trace_event(
    event: dict[str, Any], *, tenant_id: str, user_id: str,
) -> tuple[dict[str, Any], str]:
    if not isinstance(event, dict):
        raise TraceEventError("invalid_trace_event")
    if _SERVER_OWNED_FIELDS.intersection(event):
        raise TraceEventError("server_owned_field")
    if event.get("tenant_id") != tenant_id or event.get("user_id") != user_id:
        raise TraceEventError("trace_owner_mismatch")
    command = copy.deepcopy(event)
    expected_hash = trace_request_hash(command)
    if "request_hash" in command and command["request_hash"] != expected_hash:
        raise TraceEventError("request_hash_mismatch")
    command["request_hash"] = expected_hash
    candidate = {
        **command,
        "event_id": gen_id("evt_"),
        "seq": 1,  # placeholder for shape validation; the head assigns the real seq in tx
        "recorded_at": now_iso(),
    }
    _assert_safe_trace_value(candidate)
    schema_errors = sorted(
        _trace_validator().iter_errors(candidate),
        key=lambda error: list(error.absolute_path),
    )
    if schema_errors:
        first = schema_errors[0]
        path = "/".join(str(part) for part in first.absolute_path) or "$"
        raise TraceEventError(
            "invalid_trace_event", details=[f"jsonschema:{path}:{first.validator}"],
        )
    semantic_errors = _trace_semantic_errors(candidate)
    if semantic_errors:
        raise TraceEventError("invalid_trace_semantics", details=semantic_errors)
    # Schema validation never sanitizes; run the same fail-closed gate afterwards too.
    _assert_safe_trace_value(candidate)
    return candidate, expected_hash


def _trace_from_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": row["schema_version"],
        "trace_id": row["trace_id"],
        "event_id": row["event_id"],
        "seq": int(row["seq"]),
        "event_type": row["type"],
        "tenant_id": row["tenant_id"],
        "user_id": row["user_id"],
        "run_id": row["run_id"],
        "turn_id": row["turn_id"],
        "invocation_id": row["invocation_id"],
        "parent_invocation_id": row["parent_invocation_id"],
        "working_set_revision": (
            int(row["working_set_revision"])
            if row["working_set_revision"] is not None else None
        ),
        "idempotency_key": row["idempotency_key"],
        "request_hash": row["request_hash"],
        "occurred_at": row["occurred_at"],
        "recorded_at": row["created_at"],
        "caused_by_event_id": row["caused_by_event_id"],
        "producer": json.loads(row["producer_json"]),
        "origin": json.loads(row["origin_json"]),
        "payload": json.loads(row["payload_json"] or "{}"),
    }


def _trace_events_in_tx(cur, event: dict[str, Any]) -> list[dict[str, Any]]:
    rows = cur.execute(
        "SELECT * FROM agent_run_events WHERE trace_id = ? AND tenant_id = ? AND user_id = ?"
        " ORDER BY seq",
        (event["trace_id"], event["tenant_id"], event["user_id"]),
    ).fetchall()
    return [_trace_from_row(dict(row)) for row in rows]


def _is_late_rejection(event: dict[str, Any]) -> bool:
    return (
        event.get("event_type") == "rejected"
        and (event.get("payload") or {}).get("rejection_kind") == "late_result"
    )


def _validate_trace_transition(event: dict[str, Any], existing: list[dict[str, Any]]) -> None:
    by_id = {item["event_id"]: item for item in existing}
    invocation_id = event.get("invocation_id")
    invocation_events = [
        item for item in existing if invocation_id and item.get("invocation_id") == invocation_id
    ]
    event_type = event["event_type"]
    payload = event["payload"]
    late = _is_late_rejection(event)

    for item in existing:
        if item["event_type"] == "finished" and item["payload"].get("scope") == "run" \
                and item["run_id"] == event["run_id"] and not late:
            raise TraceEventError("invalid_trace_transition")
        if item["event_type"] == "finished" and item["payload"].get("scope") == "turn" \
                and item["turn_id"] == event["turn_id"] and not late \
                and not (event_type == "finished" and payload.get("scope") == "run"):
            raise TraceEventError("invalid_trace_transition")

    cause_id = event.get("caused_by_event_id")
    cause = by_id.get(cause_id) if cause_id else None
    if cause_id and cause is None:
        raise TraceEventError("invalid_trace_causation")
    if event_type != "planned" and event_type in {"rejected", "executed", "observed", "revised", "finished"} \
            and cause is None:
        raise TraceEventError("invalid_trace_causation")

    parent_id = event.get("parent_invocation_id")
    if parent_id:
        parent_by_invocation: dict[str, str | None] = {}
        for item in existing:
            existing_invocation = item.get("invocation_id")
            if not existing_invocation:
                continue
            existing_parent = item.get("parent_invocation_id")
            if existing_invocation in parent_by_invocation \
                    and parent_by_invocation[existing_invocation] != existing_parent:
                raise TraceEventError("invalid_trace_causation")
            parent_by_invocation[existing_invocation] = existing_parent

        # Iterative walk is bounded by repetition, not recursion depth: reject a
        # missing ancestor, self-parenting, and cycles of any length identically.
        visited = {invocation_id} if invocation_id else set()
        ancestor = parent_id
        while ancestor is not None:
            if ancestor in visited or ancestor not in parent_by_invocation:
                raise TraceEventError("invalid_trace_causation")
            visited.add(ancestor)
            ancestor = parent_by_invocation[ancestor]

    accepted_revisions = [
        int(item["working_set_revision"])
        for item in existing
        if item.get("working_set_revision") is not None and not _is_late_rejection(item)
    ]
    current_revision = max(accepted_revisions, default=0)
    if not late and event.get("working_set_revision") is not None \
            and int(event["working_set_revision"]) < current_revision:
        raise TraceEventError("invalid_trace_transition")

    for previous in invocation_events:
        if previous["run_id"] != event["run_id"] or previous["turn_id"] != event["turn_id"] \
                or previous.get("parent_invocation_id") != event.get("parent_invocation_id"):
            raise TraceEventError("invalid_trace_transition")
        if previous.get("working_set_revision") != event.get("working_set_revision"):
            raise TraceEventError("invalid_trace_transition")

    executions = [item for item in invocation_events if item["event_type"] == "executed"]
    pre_rejections = [
        item for item in invocation_events
        if item["event_type"] == "rejected"
        and item["payload"].get("rejection_kind") == "pre_execution"
    ]
    late_rejections = [item for item in invocation_events if _is_late_rejection(item)]
    invocation_finishes = [
        item for item in invocation_events
        if item["event_type"] == "finished" and item["payload"].get("scope") == "invocation"
    ]

    if event_type == "planned":
        if invocation_events or cause_id is not None:
            raise TraceEventError("invalid_trace_transition")
        return

    if event_type == "rejected" and payload.get("rejection_kind") == "pre_execution":
        if cause is None or cause["event_type"] != "planned" \
                or cause.get("invocation_id") != invocation_id \
                or executions or pre_rejections or late_rejections:
            raise TraceEventError("invalid_trace_transition")
        return

    if event_type == "executed":
        plan_superseded = any(
            item["event_type"] == "revised"
            and cause_id in (item["payload"].get("supersedes_event_ids") or [])
            for item in existing
        )
        if cause is None or cause["event_type"] != "planned" \
                or cause.get("invocation_id") != invocation_id \
                or cause["payload"].get("plan_status") != "approved" \
                or pre_rejections or plan_superseded:
            raise TraceEventError("invalid_trace_transition")
        attempt = int(payload["attempt"])
        if not executions:
            if attempt != 1:
                raise TraceEventError("invalid_trace_transition")
            return
        latest = executions[-1]
        latest_attempt = int(latest["payload"]["attempt"])
        if attempt != latest_attempt + 1:
            raise TraceEventError("invalid_trace_transition")
        prior_closed = any(
            int(item["payload"]["attempt"]) == latest_attempt for item in invocation_finishes
        ) or any(
            int(item["payload"]["late_result"]["attempt"]) == latest_attempt
            for item in late_rejections
        )
        if not prior_closed:
            raise TraceEventError("invalid_trace_transition")
        return

    if event_type == "observed":
        if cause is None or cause["event_type"] != "executed" \
                or cause.get("invocation_id") != invocation_id or not executions \
                or cause["event_id"] != executions[-1]["event_id"]:
            raise TraceEventError("invalid_trace_causation")
        known_coverage = {
            coverage["coverage_id"]
            for item in existing
            if item["event_type"] == "observed"
            for coverage in item["payload"].get("coverage_delta", [])
        }
        for coverage in payload.get("coverage_delta", []):
            if any(old_id not in known_coverage for old_id in coverage.get("supersedes", [])):
                raise TraceEventError("invalid_trace_causation")
        attempt = int(cause["payload"]["attempt"])
        if any(int(item["payload"]["attempt"]) == attempt for item in invocation_finishes) \
                or any(int(item["payload"]["late_result"]["attempt"]) == attempt
                       for item in late_rejections):
            raise TraceEventError("invalid_trace_transition")
        return

    if event_type == "finished" and payload.get("scope") == "invocation":
        if not executions:
            raise TraceEventError("invalid_trace_transition")
        latest = executions[-1]
        attempt = int(payload["attempt"])
        if attempt != int(latest["payload"]["attempt"]) \
                or payload.get("started_at") != latest["payload"].get("started_at"):
            raise TraceEventError("invalid_trace_transition")
        if any(int(item["payload"]["attempt"]) == attempt for item in invocation_finishes) \
                or any(int(item["payload"]["late_result"]["attempt"]) == attempt
                       for item in late_rejections):
            raise TraceEventError("invalid_trace_transition")
        if cause is None or cause.get("invocation_id") != invocation_id \
                or cause["event_type"] not in {"executed", "observed"}:
            raise TraceEventError("invalid_trace_causation")
        return

    if late:
        late_result = payload["late_result"]
        if cause is None or cause["event_type"] != "executed" \
                or cause.get("invocation_id") != invocation_id or not executions:
            raise TraceEventError("invalid_trace_causation")
        attempt = int(late_result["attempt"])
        if attempt != int(cause["payload"]["attempt"]) \
                or late_result.get("started_at") != cause["payload"].get("started_at") \
                or late_result.get("actual_args_hash") != cause["payload"].get("actual_args_hash") \
                or event.get("working_set_revision") != cause.get("working_set_revision"):
            raise TraceEventError("invalid_trace_transition")
        if int(late_result["current_working_set_revision"]) < current_revision:
            raise TraceEventError("invalid_trace_transition")
        if any(int(item["payload"]["late_result"]["attempt"]) == attempt
               for item in late_rejections):
            raise TraceEventError("invalid_trace_transition")
        if any(
            int(item["payload"]["attempt"]) == attempt
            and item["payload"].get("status") in {"succeeded", "failed"}
            for item in invocation_finishes
        ):
            raise TraceEventError("invalid_trace_transition")
        return

    if event_type == "revised":
        superseded = payload.get("supersedes_event_ids") or []
        if any(event_id not in by_id for event_id in superseded):
            raise TraceEventError("invalid_trace_causation")
        return

    if event_type == "finished" and payload.get("scope") in {"turn", "run"}:
        scope = payload["scope"]
        if cause is None or (
            scope == "run" and cause["run_id"] != event["run_id"]
        ) or (
            scope == "turn" and cause["turn_id"] != event["turn_id"]
        ):
            raise TraceEventError("invalid_trace_causation")
        for item in existing:
            if item["event_type"] == "finished" and item["payload"].get("scope") == scope:
                if scope == "run" and item["run_id"] == event["run_id"]:
                    raise TraceEventError("invalid_trace_transition")
                if scope == "turn" and item["turn_id"] == event["turn_id"]:
                    raise TraceEventError("invalid_trace_transition")
        return

    raise TraceEventError("invalid_trace_transition")


def append_trace_event(
    db: Database, *, tenant_id: str, user_id: str, event: dict[str, Any],
) -> dict[str, Any]:
    """Validate and append one runtime TraceEvent; event+head commit atomically.

    The caller supplies the complete command except event_id/seq/recorded_at.
    request_hash is optional input, but is always recomputed and verified here.
    This function owns its transaction and does not join an outer WorkingSet CAS.
    Cross-store recovery uses Trace-first commit plus after_seq replay after CAS failure.
    """
    candidate, request_hash = _prepare_trace_event(event, tenant_id=tenant_id, user_id=user_id)
    trace_id = candidate["trace_id"]
    with db.tx() as cur:
        if db.dialect == "postgresql":
            # Also serializes first-writer head creation, where no row exists to lock yet.
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(?))", (trace_id,))
        suffix = " FOR UPDATE" if db.dialect == "postgresql" else ""
        head_row = cur.execute(
            f"SELECT * FROM agent_trace_heads WHERE trace_id = ?{suffix}", (trace_id,),
        ).fetchone()
        head = dict(head_row) if head_row else None
        if head and (head["tenant_id"] != tenant_id or head["user_id"] != user_id):
            raise TraceEventError("trace_owner_mismatch")

        idem_row = cur.execute(
            "SELECT * FROM agent_run_events WHERE tenant_id = ? AND user_id = ?"
            " AND trace_id = ? AND idempotency_key = ?",
            (tenant_id, user_id, trace_id, candidate["idempotency_key"]),
        ).fetchone()
        if idem_row:
            stored = _trace_from_row(dict(idem_row))
            if stored["request_hash"] != request_hash:
                raise TraceEventError("idempotency_conflict")
            return stored

        run_row = cur.execute(
            "SELECT trace_id, tenant_id, user_id FROM agent_run_events WHERE run_id = ?"
            " ORDER BY seq LIMIT 1",
            (candidate["run_id"],),
        ).fetchone()
        if run_row:
            binding = dict(run_row)
            if binding["trace_id"] is None:
                raise TraceEventError("legacy_run_read_only")
            if binding["trace_id"] != trace_id \
                    or binding["tenant_id"] != tenant_id or binding["user_id"] != user_id:
                raise TraceEventError("trace_run_binding_conflict")

        existing = _trace_events_in_tx(cur, candidate)
        if existing and head is None:
            raise TraceEventError("invalid_trace_transition")
        _validate_trace_transition(candidate, existing)

        candidate["seq"] = int(head["last_seq"]) + 1 if head else 1
        cur.execute(
            "INSERT INTO agent_run_events (event_id, run_id, tenant_id, user_id, seq, type,"
            " round_index, payload_json, created_at, schema_version, trace_id, turn_id,"
            " invocation_id, parent_invocation_id, working_set_revision, idempotency_key,"
            " request_hash, occurred_at, caused_by_event_id, producer_json, origin_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                candidate["event_id"], candidate["run_id"], tenant_id, user_id,
                candidate["seq"], candidate["event_type"], None,
                json.dumps(candidate["payload"], ensure_ascii=False, allow_nan=False),
                candidate["recorded_at"], TRACE_CONTRACT_VERSION, trace_id,
                candidate["turn_id"], candidate["invocation_id"],
                candidate["parent_invocation_id"], candidate["working_set_revision"],
                candidate["idempotency_key"], request_hash, candidate["occurred_at"],
                candidate["caused_by_event_id"],
                json.dumps(candidate["producer"], ensure_ascii=False, allow_nan=False),
                json.dumps(candidate["origin"], ensure_ascii=False, allow_nan=False),
            ),
        )
        if head:
            cur.execute(
                "UPDATE agent_trace_heads SET last_seq = ?, updated_at = ? WHERE trace_id = ?",
                (candidate["seq"], candidate["recorded_at"], trace_id),
            )
        else:
            cur.execute(
                "INSERT INTO agent_trace_heads (trace_id, tenant_id, user_id, last_seq,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (trace_id, tenant_id, user_id, candidate["seq"],
                 candidate["recorded_at"], candidate["recorded_at"]),
            )
    return candidate


# Explicit adapter-friendly alias; both names enter the same sole writer.
append_trace = append_trace_event


def _trace_head_for_read(
    db: Database, tenant_id: str, user_id: str, trace_id: str,
) -> dict[str, Any]:
    row = db.one(
        "SELECT * FROM agent_trace_heads WHERE trace_id = ? AND tenant_id = ? AND user_id = ?",
        (trace_id, tenant_id, user_id),
    )
    if not row:
        raise TraceNotFound()
    return dict(row)


def read_trace(
    db: Database,
    tenant_id: str,
    user_id: str,
    trace_id: str,
    *,
    after_seq: int = 0,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Read committed events in trace order; missing and unauthorized share 404 semantics."""
    _trace_head_for_read(db, tenant_id, user_id, trace_id)
    rows = db.query(
        "SELECT * FROM agent_run_events WHERE trace_id = ? AND tenant_id = ? AND user_id = ?"
        " AND seq > ? ORDER BY seq LIMIT ?",
        (trace_id, tenant_id, user_id, max(0, int(after_seq)),
         max(1, min(int(limit), 1000))),
    )
    return [_trace_from_row(dict(row)) for row in rows]


def bootstrap_trace(
    db: Database, *, tenant_id: str, user_id: str, trace_id: str, run_id: str,
) -> dict[str, Any]:
    """Create an owner-scoped empty head for a session before its first invocation.

    Empty session cursors use (null, 0). Once an invocation appends its first planned
    event, the ordinary strict TraceRef requires a real last_event_id and last_seq=1.
    """
    if not tenant_id or not user_id \
            or not re.fullmatch(r"trc_[A-Za-z0-9_-]+", trace_id) \
            or not re.fullmatch(r"run_[A-Za-z0-9_-]+", run_id):
        raise TraceEventError("invalid_trace_event")
    with db.tx() as cur:
        if db.dialect == "postgresql":
            cur.execute("SELECT pg_advisory_xact_lock(hashtext(?))", (trace_id,))
        suffix = " FOR UPDATE" if db.dialect == "postgresql" else ""
        row = cur.execute(
            f"SELECT * FROM agent_trace_heads WHERE trace_id = ?{suffix}", (trace_id,),
        ).fetchone()
        if row:
            head = dict(row)
            if head["tenant_id"] != tenant_id or head["user_id"] != user_id:
                raise TraceEventError("trace_owner_mismatch")
        else:
            created_at = now_iso()
            cur.execute(
                "INSERT INTO agent_trace_heads (trace_id, tenant_id, user_id, last_seq,"
                " created_at, updated_at) VALUES (?,?,?,0,?,?)",
                (trace_id, tenant_id, user_id, created_at, created_at),
            )
    return trace_ref(db, tenant_id, user_id, trace_id, run_id=run_id, allow_empty=True)


def trace_ref(
    db: Database,
    tenant_id: str,
    user_id: str,
    trace_id: str,
    *,
    run_id: str | None = None,
    allow_empty: bool = False,
) -> dict[str, Any]:
    """Return the replay cursor, never a second mutable WorkingSet or event record."""
    head = _trace_head_for_read(db, tenant_id, user_id, trace_id)
    if int(head["last_seq"]) == 0:
        if not allow_empty or run_id is None:
            raise TraceNotFound()
        return {
            "trace_id": trace_id,
            "run_id": run_id,
            "contract_version": TRACE_CONTRACT_VERSION,
            "last_event_id": None,
            "last_seq": 0,
        }
    if run_id is not None:
        owned_run = db.one(
            "SELECT 1 AS present FROM agent_run_events WHERE trace_id = ?"
            " AND tenant_id = ? AND user_id = ? AND run_id = ? LIMIT 1",
            (trace_id, tenant_id, user_id, run_id),
        )
        if not owned_run:
            raise TraceNotFound()
    row = db.one(
        "SELECT * FROM agent_run_events WHERE trace_id = ? AND tenant_id = ? AND user_id = ?"
        " AND seq = ?",
        (trace_id, tenant_id, user_id, int(head["last_seq"])),
    )
    if not row:
        raise TraceNotFound()
    event = _trace_from_row(dict(row))
    return {
        "trace_id": trace_id,
        "run_id": run_id or event["run_id"],
        "contract_version": TRACE_CONTRACT_VERSION,
        "last_event_id": event["event_id"],
        "last_seq": int(head["last_seq"]),
    }


def new_trace_projection() -> dict[str, Any]:
    """Return a blank 041 trace projection container."""
    return {
        "schema_version": "panoptes.trace_projection@1",
        "trace_id": None,
        "invocations": {},
        "observations": [],
        "coverage_delta": [],
        "cost_entries": [],
        "audit_only_cost_entries": [],
        "unmerged_coverage": [],
        "quarantined_evidence_refs": [],
        "revisions": [],
        "run_status": {},
        "turn_status": {},
    }


def apply_projection_events(
    projection: dict[str, Any],
    events: list[dict[str, Any]],
    *,
    planned_invocations: dict[str, str] | None = None,
    superseded_coverage: set[str] | None = None,
) -> dict[str, Any]:
    """Incrementally fold ordered 041 trace events into ``projection``."""
    ordered = sorted(events, key=lambda item: int(item["seq"]))
    if projection.get("trace_id") is None and ordered:
        projection["trace_id"] = ordered[0]["trace_id"]
    planned_map = planned_invocations if planned_invocations is not None else {}
    superseded_cov = superseded_coverage if superseded_coverage is not None else set()

    def invocation(invocation_id: str, event: dict[str, Any]) -> dict[str, Any]:
        invocations = projection["invocations"]
        if invocation_id not in invocations:
            invocations[invocation_id] = {
                "invocation_id": invocation_id,
                "trace_id": event["trace_id"],
                "run_id": event["run_id"],
                "turn_id": event["turn_id"],
                "parent_invocation_id": event.get("parent_invocation_id"),
                "child_invocation_ids": [],
                "working_set_revision": event.get("working_set_revision"),
                "plan_status": "proposed",
                "plan_rejection": None,
                "execution_status": "not_executed",
                "planned_event_id": None,
                "started_event_id": None,
                "finished_event_id": None,
                "planned": None,
                "executed": None,
                "observed_event_ids": [],
                "observations": [],
                "coverage_delta": [],
                "actual_cost": None,
                "finished": None,
                "late_rejected": None,
            }
            parent_id = event.get("parent_invocation_id")
            if parent_id and parent_id in invocations:
                children = invocations[parent_id]["child_invocation_ids"]
                if invocation_id not in children:
                    children.append(invocation_id)
        return invocations[invocation_id]

    newly_superseded: set[str] = set()
    for event in ordered:
        event_type = event["event_type"]
        payload = event["payload"]
        invocation_id = event.get("invocation_id")
        current = invocation(invocation_id, event) if invocation_id else None
        if event_type == "planned" and current is not None:
            current["planned_event_id"] = event["event_id"]
            current["planned"] = copy.deepcopy(event)
            current["plan_status"] = payload["plan_status"]
            planned_map[event["event_id"]] = invocation_id
        elif event_type == "rejected" and current is not None:
            if payload["rejection_kind"] == "pre_execution":
                current["plan_status"] = "rejected"
                current["plan_rejection"] = copy.deepcopy(payload["reason"])
                current["execution_status"] = "not_executed"
            else:
                current["execution_status"] = "late_rejected"
                current["late_rejected"] = copy.deepcopy(event)
                late = payload["late_result"]
                projection["audit_only_cost_entries"].extend(
                    copy.deepcopy(late["actual_cost"]["entries"])
                )
                projection["unmerged_coverage"].extend(copy.deepcopy(late["unmerged_coverage"]))
                projection["quarantined_evidence_refs"].extend(
                    copy.deepcopy(late["quarantined_evidence_refs"])
                )
        elif event_type == "executed" and current is not None:
            current["execution_status"] = "executing"
            current["started_event_id"] = event["event_id"]
            current["executed"] = copy.deepcopy(event)
        elif event_type == "observed" and current is not None:
            current["observed_event_ids"].append(event["event_id"])
            observations = copy.deepcopy(payload["observations"])
            coverage = copy.deepcopy(payload["coverage_delta"])
            for cov_item in coverage:
                for old_id in cov_item.get("supersedes", []) or ():
                    newly_superseded.add(old_id)
                    superseded_cov.add(old_id)
            if superseded_cov:
                coverage = [c for c in coverage if c.get("coverage_id") not in superseded_cov]
            current["observations"].extend(observations)
            current["coverage_delta"].extend(coverage)
            projection["observations"].extend(observations)
            projection["coverage_delta"].extend(coverage)
        elif event_type == "finished" and payload["scope"] == "invocation" and current is not None:
            current["execution_status"] = payload["status"]
            current["finished_event_id"] = event["event_id"]
            current["finished"] = copy.deepcopy(event)
            current["actual_cost"] = copy.deepcopy(payload["actual_cost"])
            if payload["actual_cost"] is not None:
                projection["cost_entries"].extend(copy.deepcopy(payload["actual_cost"]["entries"]))
        elif event_type == "finished":
            status = {
                "status": payload["status"],
                "event_id": event["event_id"],
                "ended_at": payload["ended_at"],
            }
            if payload["scope"] == "run":
                projection["run_status"][event["run_id"]] = status
            else:
                projection["turn_status"][event["turn_id"]] = status
        elif event_type == "revised":
            projection["revisions"].append(copy.deepcopy(event))
            for superseded_id in payload["supersedes_event_ids"]:
                superseded_invocation = planned_map.get(superseded_id)
                if superseded_invocation:
                    planned_view = projection["invocations"][superseded_invocation]
                    if planned_view["execution_status"] in {"not_executed", "executing", "late_rejected"}:
                        planned_view["plan_status"] = "superseded"

    if newly_superseded:
        projection["coverage_delta"] = [
            item for item in projection["coverage_delta"]
            if item["coverage_id"] not in superseded_cov
        ]
        for invocation_view in projection["invocations"].values():
            if invocation_view["coverage_delta"]:
                invocation_view["coverage_delta"] = [
                    item for item in invocation_view["coverage_delta"]
                    if item["coverage_id"] not in superseded_cov
                ]
    return projection


def project_trace(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure read-only projection; late facts stay quarantined from accepted state."""
    return apply_projection_events(new_trace_projection(), events)


def tool_invocation_projection(
    events: list[dict[str, Any]],
    *,
    invocation_id: str,
    investigation_id: str,
    question_id: str,
    gap_kind: str,
    hypothesis_id: str | None = None,
    spend_policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Project one runtime invocation to the 043 contract without inventing facts.

    This is a conformance boundary, not a WorkingSet adapter. The 043 schema requires
    an estimated budget and at least one actual cost entry for terminal execution;
    executing may have no entries. Spend policy and approval are explicit 043 inputs.
    """
    try:
        view = project_trace(events)["invocations"][invocation_id]
    except KeyError:
        raise TraceEventError("trace_projection_insufficient") from None
    planned_event = view.get("planned")
    if not planned_event or planned_event.get("origin", {}).get("kind") != "runtime":
        raise TraceEventError("trace_projection_insufficient")
    planned = planned_event["payload"]
    planned_cost = planned.get("planned_cost") or {}
    estimated_usage = planned_cost.get("estimated_usage")
    estimated_budget = planned_cost.get("estimated_budget_left")
    coverage_intent = planned.get("coverage_intent") or []
    capability = planned.get("capability")
    expected_gain = planned.get("expected_evidence_gain")
    if not all((estimated_usage, estimated_budget, capability, expected_gain)) \
            or len(coverage_intent) != 1 or coverage_intent[0].get("question_id") != question_id:
        raise TraceEventError("trace_projection_insufficient")

    if planned["permission"] == "spend":
        required_policy_keys = {
            "policy_ref", "threshold_amount", "estimated_amount", "currency",
            "balance_state", "approval_ref", "approval_kind",
        }
        if not isinstance(spend_policy, dict) or not required_policy_keys <= set(spend_policy):
            raise TraceEventError("trace_projection_insufficient")
        money = planned_cost.get("money") or {}
        if spend_policy.get("estimated_amount") != money.get("amount") \
                or spend_policy.get("currency") != money.get("currency") \
                or spend_policy.get("balance_state") not in {"known", "unknown"}:
            raise TraceEventError("trace_projection_insufficient")
        unknown_spend = (
            spend_policy.get("threshold_amount") is None
            or spend_policy.get("estimated_amount") is None
            or spend_policy.get("currency") is None
            or spend_policy.get("balance_state") == "unknown"
        )
        threshold = spend_policy.get("threshold_amount")
        estimated = spend_policy.get("estimated_amount")
        if isinstance(threshold, bool) or isinstance(estimated, bool) \
                or not isinstance(threshold, (int, float)) or not isinstance(estimated, (int, float)):
            # 043 requires a derived boolean; unknown numeric inputs cannot supply it.
            raise TraceEventError("trace_projection_insufficient")
        spend_policy = {
            **spend_policy,
            "threshold_exceeded": estimated >= threshold,
        }
        confirmation = planned["confirmation"]
        if (unknown_spend or spend_policy["threshold_exceeded"]) and not confirmation.get("required"):
            raise TraceEventError("trace_projection_insufficient")
        if confirmation.get("required") and view.get("started_event_id") \
                and confirmation.get("status") != "approved":
            raise TraceEventError("trace_projection_insufficient")
        if confirmation.get("status") == "approved" and (
            not spend_policy.get("approval_ref")
            or spend_policy.get("approval_kind") not in {"user", "tenant_policy"}
        ):
            raise TraceEventError("trace_projection_insufficient")
        if not spend_policy.get("policy_ref"):
            raise TraceEventError("trace_projection_insufficient")
    elif spend_policy is not None:
        raise TraceEventError("trace_projection_insufficient")

    executed_event = view.get("executed")
    finished_event = view.get("finished")
    late_event = view.get("late_rejected")
    execution_status = view["execution_status"]
    if execution_status == "executing" and view["plan_status"] not in {
        "approved", "rejected", "superseded",
    }:
        raise TraceEventError("trace_projection_insufficient")
    execution = None
    actual_budget = None
    if executed_event:
        executed = executed_event["payload"]
        terminal = late_event or finished_event
        actual_cost = None
        ended_at = None
        error = None
        late_status = "not_late"
        if late_event:
            late_payload = late_event["payload"]["late_result"]
            actual_cost = late_payload["actual_cost"]
            ended_at = late_payload["ended_at"]
            late_status = late_payload["late_reason"]
            error = late_event["payload"]["reason"]
        elif finished_event:
            finished = finished_event["payload"]
            actual_cost = finished["actual_cost"]
            ended_at = finished["ended_at"]
            error = finished["terminal_reason"]
            if finished["status"] == "succeeded":
                late_status = "accepted_before_cutoff"
        if terminal is not None and (actual_cost is None or not actual_cost.get("entries")):
            # Terminal execution needs a real entry; executing may legitimately have none.
            raise TraceEventError("trace_projection_insufficient")
        actual_budget = actual_cost.get("budget_left") if actual_cost else None
        cost_entry_ids = [entry["entry_id"] for entry in (actual_cost or {}).get("entries", [])]

        def reason(value: dict[str, Any] | None) -> dict[str, Any] | None:
            if value is None:
                return None
            return {
                "code": value["code"],
                "text": copy.deepcopy(value["text"]),
                "evidence_ids": [ref["id"] for ref in value.get("evidence_refs", [])],
            }

        execution = {
            "started_at": executed["started_at"],
            "ended_at": ended_at,
            "engine": executed["engine"],
            "actual_arguments": copy.deepcopy(executed["actual_args"]),
            "actual_arguments_hash": executed["actual_args_hash"],
            "observation_ids": [
                item["evidence"]["id"] for item in view["observations"]
            ],
            "coverage_observation_ids": [
                item["coverage_id"] for item in view["coverage_delta"]
            ],
            "cost_entry_ids": cost_entry_ids,
            "error": reason(error),
            "attempt": executed["attempt"],
            "late_result_status": late_status,
        }
        if terminal is None:
            execution_status = "executing"
        actual_budget = copy.deepcopy(actual_budget)

    def usage(value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return None
        return {dimension: value.get(dimension) for dimension in USAGE_DIMENSIONS}

    related = [
        event for event in events
        if event.get("invocation_id") == invocation_id
    ]
    children = list(dict.fromkeys(
        event["invocation_id"] for event in events
        if event.get("parent_invocation_id") == invocation_id
    ))
    latest = related[-1]
    return {
        "schema_version": "1.0.0",
        "invocation_id": invocation_id,
        "tenant_id": planned_event["tenant_id"],
        "user_id": planned_event["user_id"],
        "investigation_id": investigation_id,
        "working_set_revision": planned_event["working_set_revision"],
        "run_id": planned_event["run_id"],
        "parent_invocation_id": planned_event["parent_invocation_id"],
        "child_invocation_ids": children,
        "question_id": question_id,
        "hypothesis_id": hypothesis_id,
        "capability_id": capability["capability_id"],
        "capability_version": capability["capability_version"],
        "provider_id": capability["provider_id"],
        "provider_version": capability["provider_version"],
        "arguments": copy.deepcopy(planned["requested_args"]),
        "arguments_hash": planned["requested_args_hash"],
        "why": copy.deepcopy(planned["why"]),
        "expected_evidence_gain": {
            "description": copy.deepcopy(expected_gain),
            "target_question_ids": [question_id],
            "gap_kind": gap_kind,
        },
        "estimated_cost": usage(estimated_usage),
        "estimated_budget_left": usage(estimated_budget),
        "actual_budget_left": usage(actual_budget),
        "permission": planned["permission"],
        "confirmation": copy.deepcopy(planned["confirmation"]),
        "coverage_intent": copy.deepcopy(coverage_intent[0]),
        "plan_status": view["plan_status"],
        "plan_rejection": (
            {
                "code": view["plan_rejection"]["code"],
                "text": copy.deepcopy(view["plan_rejection"]["text"]),
                "evidence_ids": [
                    ref["id"] for ref in view["plan_rejection"].get("evidence_refs", [])
                ],
            }
            if view.get("plan_rejection") else None
        ),
        "execution_status": execution_status,
        "execution": execution,
        "trace_ref": {
            "trace_id": planned_event["trace_id"],
            "run_id": planned_event["run_id"],
            "contract_version": TRACE_CONTRACT_VERSION,
            "last_event_id": latest["event_id"],
            "last_seq": latest["seq"],
        },
        "invocation_event_refs": {
            "planned_event_id": planned_event["event_id"],
            "started_event_id": view["started_event_id"],
            "finished_event_id": view["finished_event_id"] or (
                late_event["event_id"] if late_event else None
            ),
        },
        "spend_policy": copy.deepcopy(spend_policy),
        "idempotency_key": planned_event["idempotency_key"],
        "created_at": planned_event["occurred_at"],
        "planned_at": planned_event["occurred_at"],
        "as_of": latest["occurred_at"],
    }


def trace_projection(
    db: Database, tenant_id: str, user_id: str, trace_id: str,
) -> dict[str, Any]:
    """Replay every committed page and derive invocation/run/turn views without writes."""
    events: list[dict[str, Any]] = []
    after_seq = 0
    while True:
        page = read_trace(
            db, tenant_id, user_id, trace_id, after_seq=after_seq, limit=1000,
        )
        if not page:
            break
        events.extend(page)
        after_seq = int(page[-1]["seq"])
        if len(page) < 1000:
            break
    projected = project_trace(events)
    projected["trace_ref"] = trace_ref(db, tenant_id, user_id, trace_id)
    projected["events"] = events
    return projected


read_trace_events = read_trace
get_trace_ref = trace_ref


# ---------------------------------------------------------------------------
# 041 T014 · loss-preserving reasoning.run_event@1 read projection
# ---------------------------------------------------------------------------

_LEGACY_PLANNED_TYPES = {
    "run_accepted", "waiting_index", "confirmation_required", "run_confirmed",
    "plan_created", "plan_recorded",
}
_LEGACY_REVISED_TYPES = {
    "plan_updated", "plan_revised", "routing_decided", "hypothesis_updated",
    "user_correction_recorded", "feedback_recorded", "memory_reuse", "deviation",
    "cost_updated", "investigation_budget_warning", "investigation_budget_extended",
    "cancellation_requested", "investigation_rolled_back", "plan_executed",
    "answer_snapshot_ready", "artifact_ready", "report_ready", "answer_ready",
    "investigation_answer_ready",
    # 055 区域勘查：范围更新 / 区域案卷就绪（交付类）
    "region_scope_updated", "region_dossier_ready",
}
_LEGACY_EXECUTED_TYPES = {
    "task_started", "node.started", "investigation_started", "investigation_resumed",
    "eval.started", "round_started",
}
_LEGACY_OBSERVED_TYPES = {
    "observation_recorded", "investigation_coverage_updated", "investigation_verified",
    # 055 跨源子勘查结论合入（观测类）
    "cross_source_child_merged",
}
_LEGACY_INVOCATION_FINISHED_TYPES = {
    "model_call_completed", "task_completed", "node.finished", "node.degraded",
    "investigation_step_completed", "eval.sample.finished", "locate_completed",
    "link_completed", "assess_completed",
    # 055 确定性区域融合完成（调用完成类）
    "region_fusion_completed",
}
_LEGACY_PRE_REJECTED_TYPES = {"node.skipped", "claim.ceiling_rejected"}
_LEGACY_RUN_FINISHED_TYPES = {
    "run_completed", "run_degraded", "run_failed", "run_cancelled", "flow.finished",
    "investigation_terminated", "eval.finished",
}
_LEGACY_DELIVERY_TYPES = {
    "answer_snapshot_ready", "artifact_ready", "report_ready", "answer_ready",
    "investigation_answer_ready",
    "region_dossier_ready",
}
_LEGACY_PLAN_REVISION_TYPES = {"plan_updated", "plan_revised", "plan_executed", "deviation"}
_LEGACY_BUDGET_TYPES = {
    "cost_updated", "investigation_budget_warning", "investigation_budget_extended",
    "cancellation_requested", "investigation_rolled_back", "memory_reuse",
}


def _legacy_loss(code: str, path: str, policy: str) -> dict[str, str]:
    return {"code": code, "source_path": path, "policy": policy}


def _legacy_reason(code: str, zh: str, en: str) -> dict[str, Any]:
    return {
        "code": code,
        "text": {"zh": zh, "en": en},
        "evidence_refs": [],
    }


def _legacy_safe_summary(payload: dict | None) -> dict:
    safe = _safe_payload(payload)
    try:
        _assert_safe_trace_value(safe)
    except TraceEventError:
        # A legacy row is evidence, not a reason to re-emit an unsafe value. Drop
        # the projected summary as a whole; origin.losses retains the loss fact.
        return {}
    return safe


def _legacy_event_type(event_type: str) -> str:
    if event_type in _LEGACY_PLANNED_TYPES:
        return "planned"
    if event_type in _LEGACY_REVISED_TYPES:
        return "revised"
    if event_type in _LEGACY_EXECUTED_TYPES:
        return "executed"
    if event_type in _LEGACY_OBSERVED_TYPES:
        return "observed"
    if event_type in _LEGACY_PRE_REJECTED_TYPES:
        return "rejected"
    if event_type in _LEGACY_INVOCATION_FINISHED_TYPES or event_type in _LEGACY_RUN_FINISHED_TYPES:
        return "finished"
    raise TraceEventError("legacy_mapping_unsupported")


def _legacy_invocation_id(source_run_id: str, source_id: str) -> str:
    token = hashlib.sha256(f"{source_run_id}\0{source_id}".encode()).hexdigest()[:24]
    return f"call_legacy_{token}"


def _legacy_observation_id(source_run_id: str, source_id: str, payload: dict) -> str:
    existing = payload.get("observation_id")
    if isinstance(existing, str) and re.fullmatch(r"obs_[A-Za-z0-9_-]+", existing):
        return existing
    token = hashlib.sha256(f"{source_run_id}\0{source_id}".encode()).hexdigest()[:24]
    return f"obs_legacy_{token}"


def project_legacy_run_events(
    records: list[dict[str, Any]], *, tenant_id: str, user_id: str,
) -> list[dict[str, Any]]:
    """Project persisted legacy rows without writes or inferred execution links.

    Each source run is an independent deterministic trace, so its original seq is
    stable and no sequence_scope_changed loss is invented. Surrogate invocation and
    observation ids are compatibility pointers only, never recovered history.
    """
    ordered = sorted(
        records,
        key=lambda item: (str(item.get("run_id") or ""), int(item.get("seq") or 0), str(item.get("event_id") or "")),
    )
    projected: list[dict[str, Any]] = []
    for source in ordered:
        source_type = str(source.get("type") or "")
        event_type = _legacy_event_type(source_type)  # unknown types fail the whole projection
        source_id = str(source.get("event_id") or "")
        source_run_id = str(source.get("run_id") or "")
        created_at = str(source.get("created_at") or "")
        source_seq = int(source.get("seq") or 0)
        if not source_id or not source_run_id or not created_at or source_seq < 1:
            raise TraceEventError("legacy_mapping_unsupported")
        safe_payload = _legacy_safe_summary(source.get("payload") or {})
        source_hash = hashlib.sha256(f"{source_run_id}\0{source_id}".encode()).hexdigest()
        trace_id = "trc_legacy_" + hashlib.sha256(source_run_id.encode()).hexdigest()[:24]
        invocation_scoped = event_type in {"planned", "rejected", "executed", "observed"} or (
            event_type == "finished" and source_type in _LEGACY_INVOCATION_FINISHED_TYPES
        )
        invocation_id = _legacy_invocation_id(source_run_id, source_id) if invocation_scoped else None
        losses: dict[str, dict[str, str]] = {}

        def lose(code: str, path: str, policy: str, *, _losses=losses) -> None:
            _losses.setdefault(code, _legacy_loss(code, path, policy))

        lose("turn_id_unavailable", "$.turn_id", "null_not_fabricated")
        lose("working_set_revision_unavailable", "$.working_set_revision", "null_not_fabricated")
        lose("parent_invocation_id_unavailable", "$.parent_invocation_id", "null_not_fabricated")
        lose("idempotency_key_synthesized", "$.idempotency_key", "original_preserved")
        lose("occurred_at_approximated", "$.occurred_at", "original_preserved")
        lose("prompt_or_raw_payload_already_dropped", "$.payload", "summary_only")
        if invocation_scoped:
            lose("invocation_id_unavailable", "$.invocation_id", "null_not_fabricated")

        if event_type == "planned":
            raw_plan_revision = safe_payload.get("plan_version")
            plan_revision = (
                raw_plan_revision
                if isinstance(raw_plan_revision, int) and not isinstance(raw_plan_revision, bool)
                and raw_plan_revision >= 1 else 1
            )
            confirmation = {
                "required": False, "status": "not_required", "confirmed_by": None,
                "confirmed_at": None, "reason_code": None,
            }
            if source_type == "confirmation_required":
                confirmation = {
                    "required": True, "status": "pending", "confirmed_by": None,
                    "confirmed_at": None, "reason_code": "confirmation_required",
                }
            elif source_type == "run_confirmed":
                confirmation = {
                    "required": True, "status": "approved", "confirmed_by": "legacy_unknown",
                    "confirmed_at": created_at, "reason_code": None,
                }
            payload = {
                "capability": None, "requested_args": None, "requested_args_hash": None,
                "why": None, "expected_evidence_gain": None, "planned_cost": None,
                "coverage_intent": [], "permission": "read", "confirmation": confirmation,
                "plan_status": "approved" if source_type == "run_confirmed" else "proposed",
                "plan_revision": plan_revision,
            }
            lose("planned_arguments_unavailable", "$.payload.requested_args", "null_not_fabricated")
        elif event_type == "executed":
            payload = {
                "capability": None, "attempt": 1, "engine": "legacy_run_events",
                "started_at": created_at, "actual_args": None, "actual_args_hash": None,
                "status": "started",
            }
            lose("actual_arguments_unavailable", "$.payload.actual_args", "null_not_fabricated")
        elif event_type == "observed":
            payload = {
                "executed_event_id": None,
                "observations": [{
                    "evidence": {
                        "kind": "observation",
                        "id": _legacy_observation_id(source_run_id, source_id, safe_payload),
                    },
                    "observation_type": "tool_output", "source_id": source_run_id,
                    "content_hash": None, "validity": "unknown", "semantic_status": "unknown",
                    "typed_payload": safe_payload, "artifact_refs": [],
                }],
                "coverage_delta": [],
            }
            lose("coverage_unavailable", "$.payload.coverage_delta", "null_not_fabricated")
            lose("evidence_links_unavailable", "$.payload.observations.artifact_refs", "null_not_fabricated")
        elif event_type == "rejected":
            payload = {
                "rejection_kind": "pre_execution",
                "reason": _legacy_reason(
                    "legacy_rejected", "旧记录仅保留执行前拒绝/跳过事实。",
                    "The legacy record preserves only a pre-execution rejection or skip.",
                ),
                "state_effect": "not_executed", "late_result": None,
            }
        elif event_type == "revised":
            if source_type in _LEGACY_DELIVERY_TYPES:
                subject_kind = "delivery"
            elif source_type in _LEGACY_PLAN_REVISION_TYPES:
                subject_kind = "plan"
            elif source_type in _LEGACY_BUDGET_TYPES:
                subject_kind = "working_set"
            else:
                subject_kind = "hypothesis"
            subject_id = str(
                safe_payload.get("artifact_id") or safe_payload.get("report_id")
                or safe_payload.get("snapshot_id") or safe_payload.get("investigation_id")
                or safe_payload.get("plan_id") or f"{subject_kind}_legacy_{source_hash[:16]}"
            )
            payload = {
                "subject": {"kind": subject_kind, "id": subject_id},
                "from_revision": None, "to_revision": None, "supersedes_event_ids": [],
                "reason": None, "evidence_refs": [], "changes": safe_payload,
                "as_of": created_at, "state_effect": "new_revision_only",
            }
            lose("evidence_links_unavailable", "$.payload.evidence_refs", "null_not_fabricated")
            if source_type == "plan_executed":
                lose("plan_execution_ambiguous", "$.type", "summary_only")
                lose("actual_arguments_unavailable", "$.payload.actual", "null_not_fabricated")
            if source_type in {"cost_updated", "investigation_budget_warning", "investigation_budget_extended"}:
                lose("cost_attribution_unavailable", "$.payload.cost", "unknown_not_zero")
        else:
            invocation_finished = source_type in _LEGACY_INVOCATION_FINISHED_TYPES
            if source_type in {"run_completed"}:
                status = "succeeded"
            elif source_type in {"run_degraded", "flow.finished", "eval.finished"}:
                status = "partial"
            elif source_type in {"run_failed"}:
                status = "failed"
            elif source_type in {"run_cancelled", "investigation_terminated"}:
                status = "cancelled"
            elif source_type in {"node.degraded", "eval.sample.finished"}:
                status = "failed"
            else:
                status = "succeeded" if str(safe_payload.get("status") or "succeeded") in {
                    "succeeded", "completed", "ok",
                } else "failed"
            payload = {
                "scope": "invocation" if invocation_finished else "run",
                "attempt": 1 if invocation_finished else None,
                "status": status, "started_at": None, "ended_at": created_at,
                "actual_cost": None, "coverage_refs": [], "evidence_refs": [],
                "terminal_reason": None if status == "succeeded" else _legacy_reason(
                    "legacy_terminal_status", "旧终态不是完整成功；成本与覆盖不可知。",
                    "The legacy terminal state is not full success; cost and coverage are unknown.",
                ),
                "degradations": [
                    _legacy_reason(
                        "legacy_degraded", "旧记录包含降级终态。",
                        "The legacy record contains a degraded terminal state.",
                    )
                ] if status == "partial" else [],
                "result": safe_payload,
            }
            lose("actual_cost_unavailable", "$.payload.actual_cost", "unknown_not_zero")
            lose("coverage_unavailable", "$.payload.coverage_refs", "null_not_fabricated")

        event = {
            "schema_version": TRACE_CONTRACT_VERSION,
            "trace_id": trace_id,
            "event_id": f"evt_legacy_{source_hash[:24]}",
            "seq": source_seq,
            "event_type": event_type,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "run_id": source_run_id,
            "turn_id": None,
            "invocation_id": invocation_id,
            "parent_invocation_id": None,
            "working_set_revision": None,
            "idempotency_key": f"legacy.agent_run_events.{source_hash[:32]}.{source_type}",
            "request_hash": "",
            "occurred_at": created_at,
            "recorded_at": created_at,
            "caused_by_event_id": None,
            "producer": {"component": "legacy-run-events-adapter", "version": "1.0.0"},
            "origin": {
                "kind": "legacy_migration", "source": "agent_run_events",
                "source_id": source_id, "source_run_id": source_run_id,
                "source_seq": source_seq, "migration_id": "legacy-read-v1",
                "losses": list(losses.values()),
            },
            "payload": payload,
        }
        event["request_hash"] = trace_request_hash(event)
        _assert_safe_trace_value(event)
        errors = list(_trace_validator().iter_errors(event))
        if errors:
            raise TraceEventError("invalid_trace_event", details=["legacy_projection_schema_mismatch"])
        projected.append(event)
    return projected


def read_legacy_trace(
    db: Database,
    tenant_id: str,
    user_id: str,
    run_id: str,
    *,
    after_seq: int = 0,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """Read legacy rows by authenticated owner and project them without mutation."""
    exists = db.one(
        "SELECT 1 AS present FROM agent_run_events WHERE run_id = ? AND tenant_id = ?"
        " AND user_id = ? AND trace_id IS NULL LIMIT 1",
        (run_id, tenant_id, user_id),
    )
    if not exists:
        raise TraceNotFound()
    rows = db.query(
        "SELECT * FROM agent_run_events WHERE run_id = ? AND tenant_id = ? AND user_id = ?"
        " AND trace_id IS NULL AND seq > ? ORDER BY seq LIMIT ?",
        (run_id, tenant_id, user_id, max(0, int(after_seq)), max(1, min(int(limit), 1000))),
    )
    return project_legacy_run_events(
        [_from_row(dict(row)) for row in rows], tenant_id=tenant_id, user_id=user_id,
    )
