"""证据合并：去重、冲突保留、Claim 组装。

三条硬纪律：
- **去重按输入摘要**：hedge 克隆与缓存命中不得被算成两份独立证据（SC-022）；
- **冲突双方保留**：同一轴上不一致时写 `ConflictRecord`，不平均、不静默择一（FR-022）；
- **confirmed 门槛**：`fine` 覆盖 + （测量 或 ≥2 条独立证据）+ 模型原话；缺一降为 `suspected`。
"""

from __future__ import annotations

import hashlib
from typing import Any

from ...platform.db import now_iso

NEGATIVE_MARKERS = (
    "无异常", "未发现", "未见", "没有发现", "没有异常", "未出现",
    "no anomaly", "nothing", "not found", "not seen", "no object", "no event",
)


def is_negative(text: str) -> bool:
    lowered = (text or "").lower()
    return any(marker in lowered for marker in NEGATIVE_MARKERS)


def _quote_text(result: dict) -> str:
    return " ".join(str(q.get("text") or "") for q in (result.get("model_quotes") or []))


def dedupe_key(result: dict) -> str:
    scope = result.get("scope") or {}
    raw = "|".join([
        str(result.get("worker_id")), str(result.get("worker_version")),
        f"{float(scope.get('t0') or 0):.2f}", f"{float(scope.get('t1') or 0):.2f}",
        _quote_text(result)[:400],
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def dedupe(results: list[dict]) -> tuple[list[dict], int]:
    seen: dict[str, dict] = {}
    kept: list[dict] = []
    duplicates = 0
    for result in results:
        key = dedupe_key(result)
        if key in seen:
            duplicates += 1
            continue
        seen[key] = result
        kept.append(result)
    return kept, duplicates


def _overlaps(a: dict, b: dict, *, tolerance: float = 2.0) -> bool:
    sa, sb = a.get("scope") or {}, b.get("scope") or {}
    a0, a1 = float(sa.get("t0") or 0), float(sa.get("t1") or 0)
    b0, b1 = float(sb.get("t0") or 0), float(sb.get("t1") or 0)
    return not (a1 + tolerance < b0 or b1 + tolerance < a0)


def detect_conflicts(run_id: str, results: list[dict]) -> list[dict]:
    """只在"同一时段、一个说没有、一个说有"时判冲突；其余差异留作并列观察。"""
    conflicts: list[dict] = []
    model_results = [r for r in results
                     if r.get("status") == "ok" and r.get("model_quotes")]
    for idx, a in enumerate(model_results):
        for b in model_results[idx + 1:]:
            if not _overlaps(a, b):
                continue
            neg_a, neg_b = is_negative(_quote_text(a)), is_negative(_quote_text(b))
            if neg_a == neg_b:
                continue
            negative, positive = (a, b) if neg_a else (b, a)
            conflict_id = f"cf_{len(conflicts) + 1:03d}"
            conflicts.append({
                "schema_version": 1,
                "conflict_id": conflict_id,
                "run_id": run_id,
                "a_result_id": a.get("result_id", ""),
                "b_result_id": b.get("result_id", ""),
                "node_a_id": a.get("node_id"),
                "node_b_id": b.get("node_id"),
                "axis": "verdict",
                "resolution": "unresolved",
                "review_status": "pending",
                "scope": {k: v for k, v in (a.get("scope") or {}).items() if v is not None} or None,
                "a_summary_zh": _quote_text(a)[:300] or None,
                "b_summary_zh": _quote_text(b)[:300] or None,
                "notes_zh": "同一时段一个结论为“未发现”、另一个给出观察；未消解前最高只能 suspected",
                "notes_en": ("One result reports “not found” while another reports an observation "
                             "in the same interval; until resolved the claim is at most suspected"),
                "created_at": now_iso(),
            })
            a["_conflict_id"] = conflict_id
            b["_conflict_id"] = conflict_id
    return conflicts


def _coverage_level(entries: list[dict], t0: float, t1: float) -> str:
    """返回覆盖该范围的最强等级；没有任何覆盖 → unscanned。"""
    best = "unscanned"
    for entry in entries:
        start, stop = entry.get("t0"), entry.get("t1")
        if start is None or stop is None:
            continue
        if float(start) <= t0 + 1e-6 and float(stop) >= t1 - 1e-6:
            level = entry.get("level") or "unscanned"
            if level == "fine":
                return "fine"
            if level == "index_only":
                best = "index_only"
    return best


def _fine_coverage(entries: list[dict], t0: float, t1: float) -> bool:
    return _coverage_level(entries, t0, t1) == "fine"


def _has_measurement(results: list[dict], t0: float, t1: float) -> bool:
    for result in results:
        if result.get("worker_kind") != "measure" or result.get("status") != "ok":
            continue
        if not result.get("measurement"):
            continue
        if _overlaps(result, {"scope": {"t0": t0, "t1": t1}}):
            return True
    return False


def build_claims(*, run_id: str, results: list[dict], coverage_entries: list[dict],
                 conflicts: list[dict], max_claims: int = 20) -> list[dict]:
    conflict_ids = {row["conflict_id"] for row in conflicts}
    claims: list[dict] = []
    seen_statements: set[str] = set()
    model_results = [r for r in results
                     if r.get("status") == "ok" and r.get("worker_kind") == "vision"
                     and r.get("model_quotes")]
    for result in model_results:
        scope = result.get("scope") or {}
        t0 = float(scope.get("t0") or 0.0)
        t1 = float(scope.get("t1") or 0.0)
        observation = next((o for o in (result.get("observations") or [])
                            if o.get("text_zh") or o.get("text_en")), None)
        text_zh = str((observation or {}).get("text_zh") or _quote_text(result)[:400])
        text_en = str((observation or {}).get("text_en") or text_zh)
        if not text_zh.strip():
            continue
        statement_key = hashlib.sha256(text_zh.strip().encode("utf-8")).hexdigest()[:16]
        if statement_key in seen_statements:
            continue
        seen_statements.add(statement_key)
        independent = [r.get("result_id") for r in model_results
                       if _overlaps(r, result) and not (r.get("cache") or {}).get("hit")
                       and (is_negative(_quote_text(r)) == is_negative(_quote_text(result)))]
        evidence_ids = [rid for rid in independent if rid]
        if result.get("result_id") and result["result_id"] not in evidence_ids:
            evidence_ids.insert(0, result["result_id"])
        conflict_id = result.get("_conflict_id")
        fine = _fine_coverage(coverage_entries, t0, t1)
        measured = _has_measurement(results, t0, t1)
        confirmed = (fine and bool(result.get("model_quotes"))
                     and (measured or len(evidence_ids) >= 2)
                     and conflict_id is None)
        claims.append({
            "claim_id": f"clm_{len(claims) + 1:03d}",
            "statement_zh": text_zh[:1000],
            "statement_en": text_en[:1000],
            "status": "confirmed" if confirmed else "suspected",
            "evidence_result_ids": evidence_ids[:6],
            "coverage_level": _coverage_level(coverage_entries, t0, t1),
            "conflict_id": conflict_id if conflict_id in conflict_ids else None,
            "node_id": result.get("node_id"),
            "worker_id": result.get("worker_id"),
            "run_id": run_id,
            "t0": t0, "t1": t1,
        })
        if len(claims) >= max_claims:
            break
    return claims


def build_negative_finding(*, scope_id: str, method: str, coverage_level: str = "index_only",
                           finding_id: str = "nf_001") -> dict:
    return {"id": finding_id, "scope_id": scope_id, "method": method,
            "coverage_level": coverage_level, "created_at": now_iso()}


def merge(*, run_id: str, results: list[dict], coverage_entries: list[dict]) -> dict[str, Any]:
    kept, duplicates = dedupe(results)
    conflicts = detect_conflicts(run_id, kept)
    claims = build_claims(run_id=run_id, results=kept, coverage_entries=coverage_entries,
                          conflicts=conflicts)
    return {"results": kept, "duplicates": duplicates, "conflicts": conflicts, "claims": claims}
