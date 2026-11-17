"""043 T136/T161 cost and performance report.

This module is a pure projection over already-recorded attempts.  It does not
decode media, call a model, open a ledger database or infer prices.  Every
aggregate dimension is either a sum of measured values or ``None`` with that
dimension listed in ``unknown_dimensions``; unknown is never rewritten as zero.

The report keeps long video, multi-source and audio costs separate, because a
wall-clock average over a 30-second clip cannot support a 30-minute BUILD claim.
Recovery wall time is also separate from normal execution wall time.
"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from typing import Any, Iterable, Mapping

from .run import COST_USAGE_DIMENSIONS, aggregate_costs
from .schema import EvaluationOutcome

REPORT_VERSION = "043-cost-report@1"
MEDIA_KINDS = ("video", "long_video", "multi_source", "audio", "unknown")
DURATION_BUCKETS = (
    ("0-60s", 0.0, 60.0),
    ("60-300s", 60.0, 300.0),
    ("300-1800s", 300.0, 1800.0),
    ("1800s+", 1800.0, None),
)
DIRECT_MODEL_KINDS = frozenset({"direct", "direct_vlm", "vision", "vlm"})


def _plain(value: Any) -> dict[str, Any]:
    if isinstance(value, EvaluationOutcome):
        return value.model_dump(mode="python")
    if isinstance(value, Mapping):
        return deepcopy(dict(value))
    raise TypeError("cost attempts must be EvaluationOutcome or mappings")


def _kind(value: Any) -> str:
    kind = str(value or "unknown")
    return kind if kind in MEDIA_KINDS else "unknown"


def _duration(row: Mapping[str, Any], metadata: Mapping[str, Any]) -> float | None:
    for source in (row, row.get("media") or {}, metadata):
        if not isinstance(source, Mapping):
            continue
        raw = source.get("duration_s")
        if type(raw) in {int, float} and float(raw) >= 0:
            return float(raw)
    return None


def duration_bucket(duration_s: float | None) -> str:
    if duration_s is None:
        return "unknown"
    for name, lower, upper in DURATION_BUCKETS:
        if duration_s >= lower and (upper is None or duration_s < upper):
            return name
    return "unknown"


def _metadata_map(case_metadata: Any) -> dict[str, Mapping[str, Any]]:
    if case_metadata is None:
        return {}
    if isinstance(case_metadata, Mapping):
        return {
            str(key): value for key, value in case_metadata.items()
            if isinstance(value, Mapping)
        }
    result: dict[str, Mapping[str, Any]] = {}
    for value in case_metadata:
        if isinstance(value, Mapping) and value.get("case_id"):
            result[str(value["case_id"])] = value
    return result


def _recovery_s(row: Mapping[str, Any]) -> float | None:
    for key in ("recovery_wall_s", "recovery_s"):
        value = row.get(key)
        if type(value) in {int, float} and float(value) >= 0:
            return float(value)
    cost = row.get("cost") if isinstance(row.get("cost"), Mapping) else {}
    for key in ("recovery_wall_s", "recovery_s"):
        value = cost.get(key)
        if type(value) in {int, float} and float(value) >= 0:
            return float(value)
    return None


def _known_per_minute(cost: Mapping[str, Any], duration_s: float | None) -> dict[str, Any]:
    if duration_s is None or duration_s <= 0:
        return {name: None for name in COST_USAGE_DIMENSIONS} | {"media_decode_s": None}
    minutes = duration_s / 60.0
    result: dict[str, Any] = {}
    for name in COST_USAGE_DIMENSIONS:
        value = cost["usage"].get(name)
        result[name] = None if value is None else value / minutes
    result["media_decode_s"] = (
        None if cost.get("media_decode_s") is None else cost["media_decode_s"] / minutes
    )
    return result


def _sum_known(values: Iterable[Any]) -> float | int | None:
    rows = list(values)
    if not rows or any(value is None for value in rows):
        return None
    return sum(rows)


def build_cost_report(
    attempts: Iterable[EvaluationOutcome | Mapping[str, Any]],
    *,
    case_metadata: Any = None,
    memory_report: Mapping[str, Any] | None = None,
    reuse_decisions: Iterable[Mapping[str, Any]] = (),
    performance_budget: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one truth-preserving cost report from recorded attempts.

    ``attempts`` may be full ``EvaluationOutcome`` records or mappings with at
    least ``case_id`` and ``cost``.  Media kind/duration are read from the attempt,
    its ``media`` mapping, or the optional case metadata; missing metadata stays
    ``unknown`` rather than being guessed from the case name.
    """

    rows = [_plain(item) for item in attempts]
    metadata = _metadata_map(case_metadata)
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    recovery: dict[str, list[float | None]] = defaultdict(list)
    failed_rows: list[dict[str, Any]] = []
    for row in rows:
        meta = metadata.get(str(row.get("case_id") or ""), {})
        kind = _kind(row.get("media_kind") or meta.get("media_kind"))
        row["_media_kind"] = kind
        row["_duration_s"] = _duration(row, meta)
        groups[(kind, duration_bucket(row["_duration_s"]))].append(row)
        recovery[kind].append(_recovery_s(row))
        failed_status = str(row.get("run_status") or "") in {
            "failed", "timed_out", "cancelled", "invalid_output", "routing_error", "missing_artifact",
        }
        row["_failed"] = failed_status
        if failed_status:
            failed_rows.append(row)

    total = aggregate_costs(row.get("cost") or {} for row in rows)
    failed = aggregate_costs(row.get("cost") or {} for row in failed_rows)
    by_kind = {}
    for kind in MEDIA_KINDS:
        selected = [row for row in rows if row["_media_kind"] == kind]
        if not selected:
            continue
        by_kind[kind] = {
            "attempts": len(selected),
            "failed_attempts": sum(1 for row in selected if row.get("_failed")),
            "cost": aggregate_costs(row.get("cost") or {} for row in selected),
            "recovery_wall_s": _sum_known(recovery[kind]),
        }

    curves = []
    for (kind, bucket), selected in sorted(groups.items()):
        cost = aggregate_costs(row.get("cost") or {} for row in selected)
        durations = [row["_duration_s"] for row in selected]
        mean_duration = _sum_known(durations)
        mean_duration = None if mean_duration is None else mean_duration / len(selected)
        curves.append({
            "media_kind": kind,
            "duration_bucket": bucket,
            "attempts": len(selected),
            "mean_duration_s": mean_duration,
            "cost": cost,
            "per_minute": _known_per_minute(cost, mean_duration),
            "recovery_wall_s": _sum_known(_recovery_s(row) for row in selected),
        })

    report = {
        "schema_version": REPORT_VERSION,
        "attempts": len(rows),
        "failed_attempts": len(failed_rows),
        "total": total,
        "failed": failed,
        "by_media_kind": by_kind,
        "curves": curves,
        "recovery": {
            "status": "measured" if any(
                value is not None for values in recovery.values() for value in values
            ) else "unknown",
            "wall_s_by_media_kind": {
                kind: _sum_known(values) for kind, values in sorted(recovery.items())
                if kind in by_kind
            },
            "note_zh": "恢复墙钟单独统计，不混入正常执行墙钟；未知保持 null。",
            "note_en": "Recovery wall time is kept separate from normal execution wall time; unknown stays null.",
        },
        "reuse": reuse_summary(reuse_decisions),
        "memory": memory_gain_summary(memory_report),
        "direct_vlm": direct_vlm_attribution(rows),
        "performance_budget": evaluate_performance_budget(
            by_media_kind=by_kind,
            curves=curves,
            total=total,
            budget=performance_budget,
        ),
        "note_zh": "仅汇总已记录的真实/合成尝试，不估算价格；未知维度保持 null，不代表零成本。",
        "note_en": "Aggregates recorded attempts only and does not infer prices; unknown dimensions stay null and are not zero cost.",
    }
    return report


def reuse_summary(decisions: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Count reuse outcomes without converting a hit into a fabricated cost saving."""

    counts = {"match": 0, "mismatch": 0, "stale": 0, "unknown": 0}
    media_recomputed = 0
    model_recomputed = 0
    for decision in decisions:
        status = str(decision.get("status") or "unknown")
        if status not in counts:
            status = "unknown"
        counts[status] += 1
        if decision.get("media_recomputed") is True:
            media_recomputed += 1
        if decision.get("model_recomputed") is True:
            model_recomputed += 1
    total = sum(counts.values())
    return {
        "decisions": total,
        "status_counts": counts,
        "match_rate": None if not total else counts["match"] / total,
        "media_recomputed": media_recomputed,
        "model_recomputed": model_recomputed,
        "known_zero_media_model_on_match": counts["match"],
        "cost_saving": None,
        "note_zh": "match 只表示本次未重算媒体/模型；没有价格与基线时不推算节省金额。",
        "note_en": "A match only means no media/model recomputation happened now; no monetary saving is inferred without prices and a baseline.",
    }


def memory_gain_summary(memory_report: Mapping[str, Any] | None) -> dict[str, Any]:
    """Project the existing three-round report; never invent a missing comparison."""

    if not isinstance(memory_report, Mapping):
        return {
            "status": "not_available",
            "rounds": None,
            "comparison_totals": None,
            "reduction": None,
        }
    repeat = memory_report.get("repeat_compute") if isinstance(memory_report.get("repeat_compute"), Mapping) else {}
    totals = repeat.get("comparison_totals")
    reduction = repeat.get("reduction")
    return {
        "status": "available" if totals else "not_available",
        "rounds": len(memory_report.get("rounds") or []) or None,
        "comparison_totals": deepcopy(totals) if totals else None,
        "reduction": deepcopy(reduction) if reduction else None,
        "source_schema": memory_report.get("schema_version"),
        "note_zh": "沿用 T102 三轮记忆报告；缺对照时保持 null，不把单臂当收益。",
        "note_en": "Projects the T102 three-round memory report; without a comparison it stays null, never a single-arm gain.",
    }


def direct_vlm_attribution(attempts: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Separate direct VLM calls from indirect/plugin calls in recorded attempts."""

    direct: list[Mapping[str, Any]] = []
    indirect: list[Mapping[str, Any]] = []
    for row in attempts:
        calls = row.get("calls") or row.get("model_calls") or []
        if not isinstance(calls, list):
            continue
        for call in calls:
            if not isinstance(call, Mapping):
                continue
            kind = str(call.get("kind") or call.get("call_kind") or "").lower()
            (direct if kind in DIRECT_MODEL_KINDS else indirect).append(call)

    def aggregate(calls: list[Mapping[str, Any]]) -> dict[str, Any]:
        input_tokens = _sum_known(
            call.get("input_tokens") for call in calls
        ) if calls else 0
        output_tokens = _sum_known(
            call.get("output_tokens") for call in calls
        ) if calls else 0
        wall_ms = _sum_known(call.get("wall_ms") for call in calls) if calls else 0
        return {
            "calls": len(calls),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "wall_ms": wall_ms,
            "unknown_calls": sum(
                1 for call in calls
                if call.get("input_tokens") is None or call.get("output_tokens") is None
            ),
        }

    return {
        "direct": aggregate(direct),
        "indirect": aggregate(indirect),
        "status": "measured" if direct or indirect else "unknown",
        "note_zh": "直接视觉调用与插件/间接调用分开；单次调用缺 usage 时该维度为 null。",
        "note_en": "Direct vision calls are separated from plugin/indirect calls; a missing usage field stays null.",
    }


def evaluate_performance_budget(
    *,
    by_media_kind: Mapping[str, Any],
    curves: Iterable[Mapping[str, Any]],
    total: Mapping[str, Any],
    budget: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Check only explicitly requested ceilings; unknown values are UNMEASURED."""

    if not isinstance(budget, Mapping) or not budget:
        return {"status": "not_configured", "checks": [], "met": None}
    checks = []
    for name, limit in sorted(budget.items()):
        if type(limit) not in {int, float} or float(limit) < 0:
            raise ValueError(f"performance budget {name} must be a non-negative number")
        actual = None
        media_kind, _, metric = str(name).partition(".")
        if metric:
            candidate = by_media_kind.get(media_kind) or {}
            cost = candidate.get("cost") or {}
            if metric in COST_USAGE_DIMENSIONS:
                actual = (cost.get("usage") or {}).get(metric)
            elif metric == "media_decode_s":
                actual = cost.get("media_decode_s")
            elif metric == "recovery_wall_s":
                actual = candidate.get("recovery_wall_s")
        else:
            metric = name
            if metric in COST_USAGE_DIMENSIONS:
                actual = (total.get("usage") or {}).get(metric)
            elif metric == "media_decode_s":
                actual = total.get("media_decode_s")
        if actual is None:
            checks.append({"name": name, "limit": limit, "actual": None, "status": "UNMEASURED"})
        else:
            checks.append({
                "name": name,
                "limit": limit,
                "actual": actual,
                "status": "PASS" if actual <= limit else "FAIL",
            })
    statuses = {item["status"] for item in checks}
    met = None if "UNMEASURED" in statuses else "FAIL" not in statuses
    return {
        "status": "UNMEASURED" if met is None else ("PASS" if met else "FAIL"),
        "checks": checks,
        "met": met,
        "note_zh": "未配置或未测量的预算不判通过。",
        "note_en": "Unconfigured or unmeasured budgets are not a pass.",
    }


__all__ = [
    "MEDIA_KINDS",
    "REPORT_VERSION",
    "build_cost_report",
    "direct_vlm_attribution",
    "duration_bucket",
    "evaluate_performance_budget",
    "memory_gain_summary",
    "reuse_summary",
]
