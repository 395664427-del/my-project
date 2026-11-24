"""撤回传播到报告（033 T118 / FR-061）。

**问题**：`memory_withdrawals` 只让检索过滤（T105）；撤回之前生成的报告还在原地，
打开昨天的报告仍能看到那条记忆——"撤回了但报告里还挂着"比"不能撤回"更伤信任。

本模块负责两条传播：

1. **结构化报告**（`reasoning_reports`）：正文 JSON 里出现过该记录 id 的版本，
   `status` 置为 `stale`（只改状态，不改写历史正文）。
2. **任务报告目录**（`tasks.run_dir`）：扫描 `report*.md/html` 与 `events.json`，
   命中即写 `report.stale.json` 标记（含撤回 id、原因、双语说明）。

**不做的事**：不重写历史报告正文、不假装已经重新生成。`rerun_required=True`
就是让调用方（或人）决定要不要重跑；重跑后应删掉标记文件。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..agent import memory_provenance as provenance
from ..evidence import memory as evidence_memory

_RECORD_TABLES: dict[str, tuple[str, str]] = {
    "event": ("investigation_events", "event_id"),
    "entity": ("investigation_entities", "entity_id"),
    "timeline": ("memory_summaries", "summary_id"),
    "negative": ("negative_findings", "finding_id"),
    "observation": ("observations", "observation_id"),
    "evidence_unit": ("evidence_units", "unit_id"),
}


def record_exists(db: Any, *, tenant_id: str, user_id: str, kind: str, record_id: str) -> bool:
    """Check the original row, including already-withdrawn records, for idempotent HTTP."""
    canonical = None
    try:
        canonical = evidence_memory.canonical_record_kind(kind)
    except Exception as exc:
        raise ValueError("unsupported_kind") from exc
    if canonical not in _RECORD_TABLES:
        raise ValueError("unsupported_kind")
    table, column = _RECORD_TABLES[canonical]
    row = db.one(
        f"SELECT 1 AS present FROM {table} WHERE {column} = ? AND tenant_id = ? AND user_id = ? LIMIT 1",
        (record_id, tenant_id, user_id),
    )
    return row is not None

#: 扫描的任务报告文件（相对 `run_dir`，按顺序；只读文本，不碰二进制）。
REPORT_FILES: tuple[str, ...] = (
    "report.md", "report.zh.md", "report.en.md", "report.html",
    "report.zh.html", "report.en.html", "events.json", "player_package.json",
)

#: 单个文件读取上限：超过就不扫，避免把几 GB 的产物读进内存。
MAX_SCAN_BYTES = 8 * 1024 * 1024

#: 标记文件名（放在 run_dir 根下；重跑后应删除）。
MARKER = "report.stale.json"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _resolve_run_dir(settings: Any, raw: str) -> Path | None:
    """`tasks.run_dir` 可能是绝对路径、repo 相对路径或 var 相对路径。"""
    text = str(raw or "").strip()
    if not text:
        return None
    path = Path(text)
    candidates = [path]
    if not path.is_absolute():
        repo_root = getattr(settings, "repo_root", None)
        var_dir = getattr(settings, "var_dir", None)
        if repo_root:
            candidates.append(Path(repo_root) / text)
        if var_dir:
            candidates.append(Path(var_dir) / text)
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return None


def _read_text(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_SCAN_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def scan_task_report(run_dir: Path, record_id: str) -> list[str]:
    """返回命中了该记录 id 的报告文件（相对路径）。"""
    needle = str(record_id or "")
    if not needle:
        return []
    matched: list[str] = []
    for name in REPORT_FILES:
        path = run_dir / name
        if not path.is_file():
            continue
        if needle in _read_text(path):
            matched.append(name)
    return matched


def mark_task_reports(db: Any, settings: Any, *, tenant_id: str, user_id: str,
                      record_id: str, withdrawal: dict[str, Any]) -> list[dict[str, Any]]:
    """扫描该租户/属主的任务目录，命中即写 `report.stale.json`。"""
    rows = db.query(
        "SELECT id, run_dir FROM tasks WHERE tenant_id = ? AND user_id = ?"
        " AND run_dir != '' AND deleted_at IS NULL",
        (tenant_id, user_id))
    marked: list[dict[str, Any]] = []
    for row in rows:
        run_dir = _resolve_run_dir(settings, str(dict(row).get("run_dir") or ""))
        if run_dir is None:
            continue
        matched = scan_task_report(run_dir, record_id)
        if not matched:
            continue
        marker_path = run_dir / MARKER
        payload = {
            "stale": True,
            "reason": "memory_withdrawn",
            "record_kind": str(withdrawal.get("kind") or ""),
            "record_id": str(record_id or ""),
            "withdrawal_id": str(withdrawal.get("withdrawal_id") or ""),
            "withdrawn_at": str(withdrawal.get("withdrawn_at") or _now()),
            "matched_files": matched,
            "note_zh": "本报告引用的记忆已被撤回；内容未重写，需重新生成后才可信。",
            "note_en": "A memory record cited by this report was withdrawn; the report body "
                       "was not rewritten and must be regenerated before it can be trusted.",
        }
        try:
            marker_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
        except OSError:
            # 目录只读/权限不足：如实记录失败，不假装已标记。
            marked.append({"task_id": str(dict(row).get("id") or ""),
                           "run_dir": str(run_dir), "matched_files": matched,
                           "marker": "", "written": False,
                           "error": "marker_write_failed"})
            continue
        marked.append({"task_id": str(dict(row).get("id") or ""),
                       "run_dir": str(run_dir), "matched_files": matched,
                       "marker": MARKER, "written": True})
    return marked


def mark_fused_events_for_record(db: Any, *, tenant_id: str, user_id: str,
                                 record_id: str, kind: str = "") -> dict[str, Any]:
    """055 T055：撤回传播到区域融合结论（FR-019/028）。

    **按引用**扫描区域融合事件（``repo.list_fused_events``，租户+属主双收窄）：
    融合事件的证据三元组（帧/测量/原话）、名称/局限或佐证 ``source_event_ref``
    引用了被撤回记录时，经 ``repo.mark_fused_events_stale`` 标 ``stale``——只改
    stale 标记与 version，**不改写历史审计正文**。标记粒度为 investigation/group
    （repo API 按此收窄）：同一勘查下的兄弟融合事件一并保守标 stale 待复核，
    不同勘查/属主不受影响。无 investigation/group 可收窄时如实记未标记，不误标全属主。
    """
    from ..i18n.strings import t
    from ..platform import repo

    needle = str(record_id or "").strip()
    empty = {"fused_events": [], "fused_events_marked": 0, "investigations_marked": [],
             "note_zh": t("region.withdraw.fused_stale", "zh"),
             "note_en": t("region.withdraw.fused_stale", "en")}
    if not needle:
        return empty
    fused = repo.list_fused_events(db, tenant_id=tenant_id, user_id=user_id)
    scopes: dict[tuple[str, str], list[str]] = {}
    for event in fused:
        fid = str(event.get("fused_event_id") or "")
        haystack = "\n".join(str(event.get(col) or "") for col in (
            "evidence_frames_json", "evidence_measurement_json", "evidence_quotes_json",
            "name_zh", "name_en", "limitations_zh", "limitations_en", "subject_key"))
        refs = [str(c.get("source_event_ref") or "") for c in repo.list_event_corroborations(
            db, tenant_id=tenant_id, user_id=user_id, fused_event_id=fid)]
        if needle in haystack or any(needle in ref for ref in refs):
            inv = str(event.get("investigation_id") or "")
            grp = str(event.get("group_id") or "")
            scopes.setdefault((inv, grp), []).append(fid)
    marked: list[dict[str, Any]] = []
    total = 0
    investigations: list[str] = []
    for (inv, grp), fids in scopes.items():
        if inv:
            count = repo.mark_fused_events_stale(
                db, tenant_id=tenant_id, user_id=user_id, investigation_id=inv)
            investigations.append(inv)
        elif grp:
            count = repo.mark_fused_events_stale(
                db, tenant_id=tenant_id, user_id=user_id, group_id=grp)
        else:
            count = 0  # 无可收窄范围：诚实记未标记，不把整个属主的融合事件误标 stale。
        total += count
        marked.append({"investigation_id": inv, "group_id": grp,
                       "referencing_fused_events": fids, "marked_count": count})
    return {"fused_events": marked, "fused_events_marked": total,
            "investigations_marked": investigations,
            "note_zh": t("region.withdraw.fused_stale", "zh"),
            "note_en": t("region.withdraw.fused_stale", "en")}


def withdraw_and_propagate(db: Any, settings: Any, *, tenant_id: str, user_id: str,
                           kind: str, record_id: str, reason: str = "",
                           clock: Any = None) -> dict[str, Any]:
    """撤回 + 传播：检索（本来就过滤）+ 结构化报告 + 任务报告标记 + 区域融合结论。"""
    result = provenance.withdraw(
        db, tenant_id=tenant_id, user_id=user_id, kind=kind,
        record_id=record_id, reason=reason, clock=clock)
    reports = provenance.mark_reports_stale(
        db, tenant_id=tenant_id, user_id=user_id, record_id=record_id, reason=reason)
    tasks = mark_task_reports(
        db, settings, tenant_id=tenant_id, user_id=user_id, record_id=record_id,
        withdrawal={**result, "withdrawn_at": (clock or _now)()})
    fused = mark_fused_events_for_record(
        db, tenant_id=tenant_id, user_id=user_id, record_id=record_id, kind=kind)
    propagation = dict(result.get("propagation") or {})
    propagation.update({
        "reasoning_reports": reports,
        "task_reports": tasks,
        "fused_events": fused["fused_events"],
        "fused_events_marked": fused["fused_events_marked"],
        "reports_marked": len([row for row in reports if not row.get("already_stale")]),
        "task_markers": len([row for row in tasks if row.get("written")]),
        "rerun_required": bool(reports or tasks or fused["fused_events_marked"]),
    })
    return {**result, "propagation": propagation}


__all__ = ["MARKER", "MAX_SCAN_BYTES", "REPORT_FILES", "mark_fused_events_for_record",
           "mark_task_reports", "record_exists", "scan_task_report", "withdraw_and_propagate"]
