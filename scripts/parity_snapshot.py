#!/usr/bin/env python3
"""改造前/后的"用户可见产物"快照与对比（033 T122 / FR-109 / SC-013；043 T005 / SC-021）。

**它拍两张照片**：

1. `conversations`：10 条真实对话。记录"这一轮走哪条路"（level / reason_code）、
   要不要确认、计划步骤名，以及 A0/A1/A2 直接产出时的结论状态与覆盖摘要；
2. `qa`：21 道调查题（`eval/investigation/questions.jsonl`）。跑一次离线勘查，
   记录结论状态、覆盖声明、缺口数量与引用数量。

**`--check` 保留旧 `parity/1` 输入/输出，同时支持 043 的 `parity/2` 九维硬比较**：
用户结构字段、实际执行工具事件、证据引用与内容支持、真实覆盖、源帧时基、边界/
动作/结果、交付校验、专用结构产物及模型/本地成本。planned 不算 executed，未知用量
保持 null（不等于 0），历史快照不能认证当前工作树。墙钟与自由措辞仍只作观察项。

真实模型模式的副作用隔离：`--db-copy` 会把平台库复制到 `var/parity/` 再跑，
不写你的生产库；媒体仍从原 `var/` 读取。纯离线比较两个已有快照时使用
`--check --baseline OLD.json --current NEW.json`，不会初始化平台、密钥、模型或媒体。

用法：
    python scripts/parity_snapshot.py --snapshot --out specs/033-.../parity/baseline-2026-11-11.json
    python scripts/parity_snapshot.py --check
    python scripts/parity_snapshot.py --check --baseline old.json --current new.json
    python scripts/parity_snapshot.py --snapshot --offline --only qa --limit 2
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TRACES = [
    ROOT / "docs/upgrade-v2/evidence/acceptance/traces-extra-2026-11-10.json",
    ROOT / "docs/upgrade-v2/evidence/acceptance/traces-2026-11-10.json",
]
QA_BANK = ROOT / "eval/investigation/questions.jsonl"
CORPUS = ROOT / "var/demo_corpus"
DEFAULT_BASELINE = (ROOT / "specs/033-agent-capability-system/parity/"
                    "baseline-2026-11-11.json")

#: 覆盖分区（六分区，规范名见 `specs/_registry`）。
COVERAGE_LANES = ("inspected", "measured", "sampled", "indexed", "unknown", "failed")

#: 043 T005 / SC-021。顺序与 contracts/parity-baseline.json 保持一致；值可以是
#: 任意 JSON 结构，但维度本身不得缺失或改名。比较器只消费已采集事实，不运行媒体/模型。
HARD_COMPARISON_DIMENSIONS = (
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

#: 新快照可以直接使用九维全名，也可以使用这些采集侧别名。别名只负责定位，
#: 输出的 diff 始终报告规范全名，避免不同采集器把同一维度拆成多份账本。
DIMENSION_ALIASES = {
    HARD_COMPARISON_DIMENSIONS[0]: ("user_result", "structured_user_result", "user_result_fields"),
    HARD_COMPARISON_DIMENSIONS[1]: ("actual_tool_events", "executed_tool_events", "tool_events"),
    HARD_COMPARISON_DIMENSIONS[2]: ("evidence", "evidence_support"),
    HARD_COMPARISON_DIMENSIONS[3]: ("coverage", "coverage_observations", "actual_coverage"),
    HARD_COMPARISON_DIMENSIONS[4]: ("source_frames", "source_timing", "frame_timing"),
    HARD_COMPARISON_DIMENSIONS[5]: ("temporal_segmentation", "segmentation", "boundaries"),
    HARD_COMPARISON_DIMENSIONS[6]: ("delivery", "deliveries", "delivery_state"),
    HARD_COMPARISON_DIMENSIONS[7]: ("specialized_artifacts",),
    HARD_COMPARISON_DIMENSIONS[8]: ("cost", "costs", "usage", "budget_ledger"),
}


# ---------------------------------------------------------------------------
# 会话
# ---------------------------------------------------------------------------


def load_conversations(limit: int = 10, skip: set[str] | None = None) -> list[dict[str, Any]]:
    """按 trace 记录取真实对话；`skip` 用于排除超长/超慢用例（如 92 分钟电影）。"""
    skip = skip or set()
    cases: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in TRACES:
        if not path.is_file():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for trace in data.get("traces") or []:
            tag = str(trace.get("tag") or "")
            level = str(((trace.get("payload") or {}).get("routing") or {}).get("level") or "")
            if not tag or not level or tag in seen or tag in skip:
                continue
            seen.add(tag)
            cases.append({
                "tag": tag,
                "question": str(trace.get("question") or ""),
                "video_ids": [str(v) for v in (trace.get("video_ids") or []) if v],
                "expected_level": level,
            })
            if len(cases) >= limit:
                return cases
    return cases


def _admin(db: Any) -> tuple[str, str]:
    row = db.one("SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    if not row:
        raise SystemExit("parity: 找不到管理员用户（需先在本机库登录过一次）")
    return str(dict(row)["tenant_id"]), str(dict(row)["id"])


def _resolve_model(settings: Any, db: Any, box: Any):
    from panoptes.config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL
    from panoptes.platform import modelconfig

    try:
        resolved = modelconfig.resolve(
            db, settings, box, user_id="", fast_default=DEFAULT_FAST_MODEL,
            strong_default=DEFAULT_STRONG_MODEL, lang="zh")
        return resolved if getattr(resolved, "configured", False) else None
    except Exception:  # noqa: BLE001 - 解析失败按"无模型"跑，并如实标注
        return None


def _summarize_answer(answer: dict[str, Any] | None) -> dict[str, Any]:
    answer = answer or {}
    claims = []
    for claim in answer.get("claims") or []:
        measurement = claim.get("measurement") or {}
        claims.append({
            "kind": str(claim.get("kind") or ""),
            "status": str(claim.get("status") or ""),
            "promotable": claim.get("promotable"),
            "evidence": len(claim.get("evidence") or []),
            "measurement_validity": str((measurement or {}).get("validity") or ""),
            "review_verdict": str(((claim.get("review") or {}).get("verdict")) or ""),
        })
    coverage = answer.get("coverage") or {}
    lanes = {}
    for lane in COVERAGE_LANES:
        total = 0.0
        for item in coverage.get(lane) or []:
            total += max(0.0, float(item.get("t_end") or 0.0) - float(item.get("t_start") or 0.0))
        lanes[lane] = round(total, 1)
    return {
        "claims": claims,
        "coverage": lanes,
        "gaps": len(answer.get("gaps") or []),
        "gap_seconds": round(float(answer.get("gaps_total_s") or 0.0), 1),
        "limitations": len(answer.get("limitations_zh") or []),
    }


def _with_timeout(seconds: int, fn, *args, **kwargs):
    """给单例加硬超时（macOS/Linux 的 SIGALRM）；超时抛 TimeoutError。"""
    if seconds <= 0:
        return fn(*args, **kwargs)
    import signal

    def _raise(signum, frame):  # noqa: ARG001
        raise TimeoutError(f"case_timeout>{seconds}s")

    previous = signal.signal(signal.SIGALRM, _raise)
    signal.alarm(seconds)
    try:
        return fn(*args, **kwargs)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def snapshot_conversation(case: dict[str, Any], *, db: Any, settings: Any, box: Any,
                          case_timeout: int = 0) -> dict[str, Any]:
    from panoptes.agent import core

    tenant_id, user_id = _admin(db)
    started = time.time()
    record: dict[str, Any] = {"tag": case["tag"], "question": case["question"],
                              "video_ids": case["video_ids"],
                              "expected_level": case["expected_level"]}
    try:
        out = _with_timeout(
            case_timeout, core.handle_turn,
            db, settings, box, tenant_id=tenant_id, user_id=user_id,
            conversation_id=f"parity_{case['tag']}", text=case["question"],
            lang="zh", video_ids=case["video_ids"])
    except Exception as exc:  # noqa: BLE001 - 快照要如实记录失败，不崩整批
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["traceback"] = traceback.format_exc(limit=3)
        record["elapsed_s"] = round(time.time() - started, 1)
        return record
    routing = out.get("routing") or {}
    plan = out.get("plan") or {}
    steps = [str((step or {}).get("use") or "") for step in (plan.get("steps") or [])]
    record.update({
        "status": str(out.get("status") or ""),
        "level": str(routing.get("level") or ""),
        "reason_code": str(routing.get("reason_code") or ""),
        "intent": str(routing.get("intent") or ""),
        "requires_confirmation": bool(out.get("requires_confirmation")),
        "plan_steps": steps,
        "task_id_prefix": str(out.get("task_id") or "")[:4],
        "answer": _summarize_answer(out.get("answer")),
        "elapsed_s": round(time.time() - started, 1),
    })
    return record


# ---------------------------------------------------------------------------
# QA
# ---------------------------------------------------------------------------


def load_qa(limit: int = 21) -> list[dict[str, Any]]:
    items = []
    for line in QA_BANK.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(json.loads(line))
        if len(items) >= limit:
            break
    return items


def _find_clip(keyword: str) -> Path | None:
    cands = sorted(p for p in CORPUS.rglob("*.mp4"))
    for p in cands:
        if p.stem == keyword:
            return p
    for p in cands:
        if p.stem.startswith(keyword):
            return p
    for p in cands:
        if keyword in p.stem:
            return p
    return None


def snapshot_qa(case: dict[str, Any], *, settings: Any, resolved: Any,
                case_timeout: int = 0) -> dict[str, Any]:
    import cv2
    from panoptes.agent.loop import service

    clip = _find_clip(str(case.get("clip") or ""))
    record: dict[str, Any] = {
        "id": str(case.get("id") or ""), "category": str(case.get("category") or ""),
        "clip": str(case.get("clip") or ""),
        "question": str(case.get("question_zh") or ""),
        "expect": str(case.get("expect") or ""),
    }
    if clip is None:
        record["error"] = "clip_not_found"
        return record
    cap = cv2.VideoCapture(str(clip))
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    finally:
        cap.release()
    duration = frames / fps if fps else 0.0
    if duration <= 0:
        record["error"] = "undecodable"
        return record
    var_dir = Path(settings.var_dir).resolve()
    try:
        rel = clip.resolve().relative_to(var_dir).as_posix()
    except ValueError:
        record["error"] = "clip_outside_var"
        return record
    video = {"id": f"local:{clip.stem}", "rel_path": rel,
             "duration_s": duration, "fps": fps}
    started = time.time()
    try:
        result = _with_timeout(
            case_timeout, service.run_once, db=None, settings=settings,
            tenant_id="eval", user_id="eval", video=video,
            question=record["question"], preset="standard", lang="zh",
            resolved=resolved)
    except Exception as exc:  # noqa: BLE001 - 如实记录，不中断整批
        record["error"] = f"{type(exc).__name__}: {exc}"
        record["elapsed_s"] = round(time.time() - started, 1)
        return record
    record.update({"answer": _summarize_answer(result.answer),
                   "elapsed_s": round(time.time() - started, 1),
                   "model_calls": len(result.state.cost_entries)})
    return record


# ---------------------------------------------------------------------------
# 对比
# ---------------------------------------------------------------------------

# 运行标识、采集时间与墙钟不是用户结果。其它用量（包括 model_calls）不再忽略。
IGNORED = (
    "elapsed_s", "traceback", "task_id_prefix", "created_at", "occurred_at",
    "recorded_at", "started_at", "finished_at",
)
OBSERVATIONAL_KEYS = frozenset({
    "wall_s", "wall_clock", "wall_clock_s", "latency_s", "notes_zh", "notes_en",
    "free_form", "free_form_text", "free_form_model_wording", "model_wording",
    "answer_text", "answer_text_zh", "answer_text_en", "narrative", "narrative_zh",
    "narrative_en", "statement", "statement_zh", "statement_en",
    "non_deterministic_cost_variation",
})
COST_PATH_PARTS = (
    "model_calls", "input_tokens", "output_tokens", "cpu_s", "decode_s",
    "decoded_frames", "storage_bytes", "storage", "cost", "usage",
)
_MISSING = object()


def _diff(expected: Any, actual: Any, path: str = "") -> list[str]:
    """递归比较两个 JSON 值；缺键与显式 null 不同，null 与 0 也不同。

    旧实现只遍历 baseline 键，current 新增的证据/成本事实会被静默丢弃。这里双向
    检查键集合；旧调用方仍得到同样的文本差异格式。
    """
    if isinstance(expected, dict) and isinstance(actual, dict):
        out: list[str] = []
        for key in expected:
            if key in IGNORED:
                continue
            if key not in actual:
                out.append(f"{path}.{key}: missing in current")
                continue
            out.extend(_diff(expected[key], actual[key], f"{path}.{key}"))
        for key in actual:
            if key not in expected and key not in IGNORED:
                out.append(f"{path}.{key}: missing in baseline")
        return out
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length {len(expected)} -> {len(actual)}"]
        out = []
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            out.extend(_diff(left, right, f"{path}[{index}]"))
        return out
    # bool 是 int 的子类；True == 1 不应让结构化状态或计数蒙混通过。
    same_numeric_type = (
        isinstance(expected, (int, float)) and not isinstance(expected, bool)
        and isinstance(actual, (int, float)) and not isinstance(actual, bool)
    )
    if expected != actual or (type(expected) is not type(actual) and not same_numeric_type):
        return [f"{path}: {expected!r} -> {actual!r}"]
    return []


def _leaf(path: str) -> str:
    return path.rsplit(".", 1)[-1].split("[", 1)[0]


def _is_observational_path(path: str) -> bool:
    # diff 文本在路径后附 ": old -> new"；分类时只能取路径部分。
    lowered = path.split(": ", 1)[0].lower()
    return (
        _leaf(lowered) in OBSERVATIONAL_KEYS
        or ".observational." in lowered
        or ".observational_dimensions." in lowered
    )


def _is_structural(row_diffs: list[str]) -> list[str]:
    """兼容旧私有辅助函数：QA 的确定性证据/覆盖差异现在全部是硬差异。"""
    return [line for line in row_diffs if not _is_observational_path(line)]


def _legacy_dimension(path: str) -> str:
    lowered = path.lower()
    if any(part in lowered for part in COST_PATH_PARTS):
        return HARD_COMPARISON_DIMENSIONS[8]
    if ".coverage" in lowered or ".gaps" in lowered or ".gap_seconds" in lowered:
        return HARD_COMPARISON_DIMENSIONS[3]
    if ".claims" in lowered or ".evidence" in lowered:
        return HARD_COMPARISON_DIMENSIONS[2]
    return HARD_COMPARISON_DIMENSIONS[0]


def _dimension_container(case: dict[str, Any]) -> dict[str, Any]:
    for key in ("hard", "dimensions", "hard_comparison"):
        value = case.get(key)
        if isinstance(value, dict):
            return value
    return case


def _dimension_value(case: dict[str, Any], dimension: str) -> Any:
    container = _dimension_container(case)
    for key in (dimension, *DIMENSION_ALIASES[dimension]):
        if key in container:
            return container[key]
    return _MISSING


def _looks_like_hard_snapshot(snapshot: dict[str, Any]) -> bool:
    if snapshot.get("schema_version") == "parity/2" or isinstance(snapshot.get("cases"), list):
        return True
    if any(key in snapshot for key in ("hard", "dimensions", "hard_comparison")):
        return True
    container = _dimension_container(snapshot)
    return any(
        key in container
        for dimension in HARD_COMPARISON_DIMENSIONS
        for key in (dimension, *DIMENSION_ALIASES[dimension])
    )


def _executed_events_only(events: list[Any]) -> list[Any]:
    actual: list[Any] = []
    for event in events:
        if not isinstance(event, dict):
            actual.append(event)
            continue
        event_type = str(event.get("event_type") or event.get("type") or "").lower()
        status = str(event.get("status") or "").lower()
        phase = str(event.get("phase") or "").lower()
        if event_type in {"planned", "rejected", "observed", "revised"}:
            continue
        if status in {"planned", "proposed", "rejected"} or phase == "planned":
            continue
        if event.get("executed") is False:
            continue
        # 无 event_type 的旧 actual_tool_events 项本来就是实际事件，保留兼容。
        actual.append(event)
    return actual


def _actual_tool_events(value: Any) -> Any:
    """投影实际执行事实；planned/rejected/observed 不冒充 executed。"""
    if isinstance(value, list):
        return _executed_events_only(value)
    if not isinstance(value, dict):
        return value
    projected = {
        key: item for key, item in value.items()
        if key not in {"planned", "plans", "planned_events", "plan_steps"}
    }
    for key in ("events", "executed", "actual_events", "finished"):
        if isinstance(projected.get(key), list):
            projected[key] = _executed_events_only(projected[key])
    return projected


def _case_rows(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rows = snapshot.get("cases")
    if not isinstance(rows, list):
        return {str(snapshot.get("case_id") or "snapshot"): snapshot}
    result: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            row = {"value": row}
        key = str(row.get("case_id") or row.get("tag") or row.get("id") or f"case_{index}")
        result[key] = row
    return result


def _compare_hard_snapshots(
    baseline: dict[str, Any], current: dict[str, Any],
) -> tuple[list[str], list[str], dict[str, list[str]]]:
    hard: list[str] = []
    observational: list[str] = []
    by_dimension = {dimension: [] for dimension in HARD_COMPARISON_DIMENSIONS}
    expected_rows = _case_rows(baseline)
    actual_rows = _case_rows(current)
    require_complete = (
        baseline.get("schema_version") == "parity/2"
        or current.get("schema_version") == "parity/2"
    )
    for case_id, expected_case in expected_rows.items():
        if case_id not in actual_rows:
            line = f"cases.{case_id}: missing in current"
            hard.append(line)
            by_dimension[HARD_COMPARISON_DIMENSIONS[0]].append(line)
            continue
        actual_case = actual_rows[case_id]
        for dimension in HARD_COMPARISON_DIMENSIONS:
            expected = _dimension_value(expected_case, dimension)
            actual = _dimension_value(actual_case, dimension)
            path = f"cases.{case_id}.{dimension}"
            if expected is _MISSING and actual is _MISSING:
                if require_complete:
                    line = f"{path}: missing in both snapshots"
                    hard.append(line)
                    by_dimension[dimension].append(line)
                continue
            if expected is _MISSING:
                lines = [f"{path}: missing in baseline"]
            elif actual is _MISSING:
                lines = [f"{path}: missing in current"]
            else:
                if dimension == HARD_COMPARISON_DIMENSIONS[1]:
                    expected = _actual_tool_events(expected)
                    actual = _actual_tool_events(actual)
                lines = _diff(expected, actual, path)
            for line in lines:
                if _is_observational_path(line):
                    observational.append(line)
                else:
                    hard.append(line)
                    by_dimension[dimension].append(line)
    for case_id in actual_rows:
        if case_id not in expected_rows:
            observational.append(f"cases.{case_id}: new case (not in baseline)")
    return hard, observational, by_dimension


def _compare_legacy_snapshots(
    baseline: dict[str, Any], current: dict[str, Any],
) -> tuple[list[str], list[str], dict[str, list[str]]]:
    hard: list[str] = []
    observational: list[str] = []
    by_dimension = {dimension: [] for dimension in HARD_COMPARISON_DIMENSIONS}

    def project_actual_tools(row: dict[str, Any]) -> dict[str, Any]:
        projected = dict(row)
        for key in (HARD_COMPARISON_DIMENSIONS[1], *DIMENSION_ALIASES[HARD_COMPARISON_DIMENSIONS[1]]):
            if key in projected:
                projected[key] = _actual_tool_events(projected[key])
        return projected

    for section in ("conversations", "qa"):
        expected_rows = baseline.get(section) or []
        actual_rows = current.get(section) or []
        if not expected_rows and not actual_rows:
            continue  # 只跑了一个 section 时不把另一段判成"缺失"
        expected_by_id = {row.get("tag") or row.get("id"): row for row in expected_rows}
        actual_by_id = {row.get("tag") or row.get("id"): row for row in actual_rows}
        for key, row in expected_by_id.items():
            if key not in actual_by_id:
                line = f"{section}.{key}: missing in current"
                hard.append(line)
                by_dimension[HARD_COMPARISON_DIMENSIONS[0]].append(line)
                continue
            row_diffs = _diff(
                project_actual_tools(row), project_actual_tools(actual_by_id[key]),
                f"{section}.{key}")
            for line in row_diffs:
                if _is_observational_path(line):
                    observational.append(line)
                else:
                    hard.append(line)
                    by_dimension[_legacy_dimension(line)].append(line)
        for key in actual_by_id:
            if key not in expected_by_id:
                # 保留旧语义：新增用例登记为观察项，不抹掉已有用例的硬回归。
                observational.append(f"{section}.{key}: new case (not in baseline)")
    return hard, observational, by_dimension


def _capture_fact(snapshot: dict[str, Any], names: tuple[str, ...]) -> Any:
    containers = [snapshot]
    for key in ("capture", "current_capture", "provenance"):
        value = snapshot.get(key)
        if isinstance(value, dict):
            containers.append(value)
    for container in containers:
        for name in names:
            if name in container:
                return container[name]
    return _MISSING


def _provenance_diffs(
    baseline: dict[str, Any], current: dict[str, Any], *, strict: bool,
) -> list[str]:
    """内容相似不等于当前 REAL_RUN 可认证；历史与指纹是独立硬门。"""
    diffs: list[str] = []
    baseline_fact = _capture_fact(baseline, ("evidence_class",))
    current_fact = _capture_fact(current, ("evidence_class",))
    baseline_class = "" if baseline_fact in (_MISSING, None) else str(baseline_fact).lower()
    current_class = "" if current_fact in (_MISSING, None) else str(current_fact).lower()
    if strict and not baseline_class:
        diffs.append("provenance.baseline.evidence_class: missing REAL_RUN classification")
    if strict and not current_class:
        diffs.append("provenance.current.evidence_class: missing REAL_RUN classification")
    if strict and baseline_class and "real_run" not in baseline_class:
        diffs.append("provenance.baseline.evidence_class: not a REAL_RUN snapshot")
    if strict and current_class and "real_run" not in current_class:
        diffs.append("provenance.current.evidence_class: not a REAL_RUN snapshot")
    if strict and ("historical" in baseline_class or "non_current" in baseline_class):
        diffs.append("provenance.baseline: historical snapshot cannot certify current parity")
    if "historical" in current_class or "non_current" in current_class:
        diffs.append("provenance.current: historical snapshot cannot be promoted to current")
    matched = _capture_fact(current, ("current_fingerprint_matched_real_run_available",))
    if matched is False:
        diffs.append("provenance.current: no current-fingerprint REAL_RUN available")
    for label, names in (
        ("fingerprint", ("fingerprint", "current_fingerprint", "run_fingerprint", "code_fingerprint")),
        ("source_media_sha256", ("source_media_sha256", "media_sha256")),
    ):
        expected = _capture_fact(baseline, names)
        actual = _capture_fact(current, names)
        if expected is _MISSING and actual is _MISSING:
            if strict:
                diffs.append(f"provenance.{label}: missing in both snapshots")
            continue
        if expected is _MISSING:
            diffs.append(f"provenance.{label}: missing in baseline")
        elif actual is _MISSING:
            diffs.append(f"provenance.{label}: missing in current")
        elif expected != actual:
            diffs.append(f"provenance.{label}: {expected!r} -> {actual!r}")
    return diffs


def _result(
    hard: list[str], observational: list[str], by_dimension: dict[str, list[str]],
    provenance: list[str],
) -> dict[str, Any]:
    all_diffs = hard + observational
    return {
        "zero_diff": not hard,
        "diff_count": len(all_diffs),
        "hard_count": len(hard),
        "hard_diffs": hard[:200],
        "observational_count": len(observational),
        "observational_diffs": observational[:200],
        "diffs": all_diffs[:200],
        "hard_dimensions": {
            dimension: {
                "zero_diff": not by_dimension[dimension],
                "diff_count": len(by_dimension[dimension]),
                "diffs": by_dimension[dimension][:200],
            }
            for dimension in HARD_COMPARISON_DIMENSIONS
        },
        "provenance_diffs": provenance[:200],
    }


def _compare_impl(
    baseline: dict[str, Any], current: dict[str, Any], *, strict_current: bool,
) -> dict[str, Any]:
    if _looks_like_hard_snapshot(baseline) or _looks_like_hard_snapshot(current):
        hard, observational, by_dimension = _compare_hard_snapshots(baseline, current)
    else:
        hard, observational, by_dimension = _compare_legacy_snapshots(baseline, current)
    provenance = _provenance_diffs(baseline, current, strict=strict_current)
    hard.extend(provenance)
    return _result(hard, observational, by_dimension, provenance)


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """比较旧 parity/1 或新 parity/2；显式历史 current 永远不能通过。"""
    return _compare_impl(baseline, current, strict_current=False)


def compare_current(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """当前 REAL_RUN 认证门：要求同媒体、同指纹，且 baseline/current 均非历史冒充。"""
    has_current_metadata = any(
        key in baseline or key in current
        for key in ("capture", "current_capture", "provenance", "evidence_class", "fingerprint")
    )
    strict = has_current_metadata or _looks_like_hard_snapshot(current)
    return _compare_impl(baseline, current, strict_current=strict)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def _write_check_result(
    baseline: dict[str, Any], current: dict[str, Any], *, baseline_path: Path,
    out_arg: str, mode: str,
) -> int:
    result = compare_current(baseline, current)
    result.update({"schema_version": "parity-check/1", "baseline": str(baseline_path),
                   "mode": mode, "current": current})
    out = Path(out_arg or str(baseline_path).replace(".json", "-check.json"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"zero_diff={result['zero_diff']} hard={result['hard_count']} "
          f"observational={result['observational_count']} -> {out}")
    for line in result["hard_diffs"][:20]:
        print("  HARD", line)
    for line in result["observational_diffs"][:5]:
        print("  drift", line)
    return 0 if result["zero_diff"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="033 T122 / 043 T005 parity 快照 / 对比")
    parser.add_argument("--snapshot", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--baseline", default=str(DEFAULT_BASELINE))
    parser.add_argument("--current", default="",
                        help="纯离线比较 current JSON，不初始化平台/密钥/模型/媒体 / "
                             "compare JSON offline without platform, secrets, models or media")
    parser.add_argument("--out", default="")
    parser.add_argument("--only", choices=("all", "conversations", "qa"), default="all")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--offline", action="store_true",
                        help="不解析模型档案（接线冒烟用；真实基线不要用它）")
    parser.add_argument("--skip-tags", default="",
                        help="逗号分隔的会话 tag（如超长电影用例）")
    parser.add_argument("--case-timeout", type=int, default=240,
                        help="单例硬超时秒数（0=不限制）")
    parser.add_argument("--db-copy", default="",
                        help="平台库副本路径；默认 var/parity/parity.db（不写生产库）")
    args = parser.parse_args(argv)

    if args.current:
        if not args.check or args.snapshot:
            parser.error("--current 只与 --check 连用且不能与 --snapshot 同用 / "
                         "requires --check and is incompatible with --snapshot")
        baseline_path = Path(args.baseline)
        current_path = Path(args.current)
        for label, path in (("baseline", baseline_path), ("current", current_path)):
            if not path.is_file():
                print(f"{label} 缺失 / missing: {path}", file=sys.stderr)
                return 2
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        current = json.loads(current_path.read_text(encoding="utf-8"))
        if args.only != "all":
            baseline = {key: value for key, value in baseline.items() if key == args.only}
            current = {key: value for key, value in current.items() if key == args.only}
        return _write_check_result(
            baseline, current, baseline_path=baseline_path, out_arg=args.out, mode="offline_files")

    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database
    from panoptes.platform.secrets import SecretBox

    settings = PlatformSettings()
    settings.var_dir = Path(settings.var_dir)
    copy_path = Path(args.db_copy or (ROOT / "var/parity/parity.db"))
    copy_path.parent.mkdir(parents=True, exist_ok=True)
    source_db = Path(str(settings.db_target))
    if source_db.is_file() and (not copy_path.exists() or args.snapshot):
        shutil.copyfile(source_db, copy_path)
    settings.db_url = str(copy_path)  # 派生的 db_target/db_path 一并指向副本
    db = Database(copy_path)
    box = SecretBox(settings.secret_key_path)
    resolved = None if args.offline else _resolve_model(settings, db, box)

    limit = args.limit or 0
    skip = {item.strip() for item in str(args.skip_tags or "").split(",") if item.strip()}
    payload: dict[str, Any] = {
        "schema_version": "parity/1",
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": "offline" if args.offline else "real",
        "model": str(getattr(resolved, "fast_model", "") or "") if resolved else "",
        "notes_zh": ("硬比较用户结构、实际工具事件、证据内容、真实覆盖、源帧时基、边界/"
                     "动作结果、交付、专用结构产物与模型/本地成本；墙钟与自由措辞仅观察。"),
        "notes_en": ("hard-compares user structure, executed tools, evidence support, actual "
                     "coverage, source timing, boundaries/actions/outcomes, delivery, specialized "
                     "artifacts and model/local cost; wall clock and free wording are observational."),
        "conversations": [],
        "qa": [],
    }

    if args.snapshot:
        if args.only in ("all", "conversations"):
            cases = load_conversations(limit or 10, skip)
            for case in cases:
                row = snapshot_conversation(case, db=db, settings=settings, box=box,
                                            case_timeout=args.case_timeout)
                payload["conversations"].append(row)
                print(f"[conv] {case['tag']}: level={row.get('level')} "
                      f"status={row.get('status')} err={row.get('error', '')}")
        if args.only in ("all", "qa"):
            cases = load_qa(limit or 21)
            for case in cases:
                row = snapshot_qa(case, settings=settings, resolved=resolved,
                              case_timeout=args.case_timeout)
                payload["qa"].append(row)
                print(f"[qa] {case.get('id')}: claims="
                      f"{len((row.get('answer') or {}).get('claims') or [])} "
                      f"err={row.get('error', '')}")
        out = Path(args.out or DEFAULT_BASELINE)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"snapshot -> {out} (mode={payload['mode']}, model={payload['model'] or 'none'})")
        return 0

    if args.check:
        baseline_path = Path(args.baseline)
        if not baseline_path.is_file():
            print(f"baseline missing: {baseline_path} (先跑 --snapshot)", file=sys.stderr)
            return 2
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        if args.only != "all":
            # 只跑一个 section 时，不能把未跑的另一段判成“缺失”。
            baseline = {key: value for key, value in baseline.items()
                        if key == args.only}
        current: dict[str, Any] = {"conversations": [], "qa": []}
        if args.only in ("all", "conversations"):
            for case in load_conversations(limit or 10, skip):
                current["conversations"].append(
                    snapshot_conversation(case, db=db, settings=settings, box=box,
                                          case_timeout=args.case_timeout))
        if args.only in ("all", "qa"):
            for case in load_qa(limit or 21):
                current["qa"].append(snapshot_qa(case, settings=settings, resolved=resolved,
                                              case_timeout=args.case_timeout))
        return _write_check_result(
            baseline, current, baseline_path=baseline_path, out_arg=args.out,
            mode=payload["mode"])

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
