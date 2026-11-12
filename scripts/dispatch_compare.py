#!/usr/bin/env python3
"""真实对话 vs 分发影子层对比（033 T086 / S1 影子验收）。

读验收 trace JSON（`docs/upgrade-v2/evidence/acceptance/traces-*.json`），把每条用户
消息还原成 `TurnContext`，调用 `loop.dispatch.dispatch()`，与消息里记录的真实
`routing.level` 对比。**不测回答质量，只测"这一轮走哪条路"**；不一致必须落分类，
不允许"差不多"。

用法：

    .venv/bin/python scripts/dispatch_compare.py \
        --traces docs/upgrade-v2/evidence/acceptance/traces-2026-11-10.json \
                 docs/upgrade-v2/evidence/acceptance/traces-extra-2026-11-10.json \
        --out docs/upgrade-v2/evidence/acceptance/dispatch-compare-2026-11-10.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.loop.dispatch import (  # noqa: E402
    TurnContext, classify_mismatch, dispatch,
)

#: 这些 payload 字段说明 runtime 有 observe_agent（视觉可用）。
_OBSERVE_HINTS = ("execution_consistency", "agent")


def context_from_trace(trace: dict[str, Any]) -> TurnContext | None:
    """把一条验收 trace 还原成 TurnContext；没有 routing 的 trace 跳过。"""
    payload = trace.get("payload") or {}
    routing = payload.get("routing") or {}
    level = str(routing.get("level") or "")
    if not level:
        return None
    video_ids = [str(v) for v in (trace.get("video_ids") or []) if str(v)]
    question = str(trace.get("question") or "")
    explicit = str(payload.get("requested_mode") or "")
    if explicit not in ("A0", "A1", "A2", "A3", "A4"):
        explicit = ""
    signals = trace.get("_signals") or {}
    if signals:
        video_count = int(signals.get("video_count") or len(video_ids))
        observe_agent = bool(signals.get("vision_available"))
        has_index = signals.get("has_index")
        question_type = str(signals.get("question_type") or "")
    else:
        video_count = len(video_ids)
        observe_agent = bool(video_ids) and bool(
            payload.get("execution_consistency") or payload.get("agent"))
        has_index = None
        question_type = ""
    return TurnContext(
        question=question,
        video_count=video_count,
        requested=explicit,
        reasoning="auto",
        force_deep=False,
        observe_agent=observe_agent,
        open_exploration=True,
        has_index=has_index,
        question_type=question_type,
    )


def enrich_from_db(traces: list[dict[str, Any]], db_path: str) -> None:
    """用运行时消息里的 routing.signals 补齐 has_index/question_type（只读）。"""
    import sqlite3

    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    for trace in traces:
        conv = str(trace.get("conversation_id") or "")
        question = str(trace.get("question") or "")
        if not conv or not question:
            continue
        last_user = ""
        for row in db.execute(
                "SELECT role, text, payload_json FROM messages WHERE conversation_id = ?"
                " ORDER BY created_at", (conv,)):
            if row["role"] == "user":
                last_user = str(row["text"] or "")
            elif row["role"] == "assistant" and last_user == question:
                payload = json.loads(row["payload_json"] or "{}")
                trace["_signals"] = (payload.get("routing") or {}).get("signals") or {}
                break
    db.close()


def compare_traces(traces: list[dict[str, Any]]) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    matched = 0
    skipped = 0
    for trace in traces:
        context = context_from_trace(trace)
        if context is None:
            skipped += 1
            continue
        oracle = str((trace.get("payload") or {}).get("routing", {}).get("level") or "")
        plan = dispatch(context)
        ok = plan.legacy_label == oracle
        matched += int(ok)
        row = {
            "tag": trace.get("tag") or "",
            "question": trace.get("question") or "",
            "video_count": context.video_count,
            "oracle_level": oracle,
            "plan_level": plan.legacy_label,
            "match": ok,
            "reasons": plan.reasons,
        }
        if not ok:
            row["mismatch_category"] = classify_mismatch(plan.legacy_label, oracle, context)
        rows.append(row)
    considered = len(rows)
    return {
        "schema_version": "dispatch-compare/1",
        "total_traces": len(traces),
        "considered": considered,
        "skipped_without_routing": skipped,
        "matched": matched,
        "match_rate": round(matched / considered, 4) if considered else 0.0,
        "zero_level_diff": considered > 0 and matched == considered,
        "rows": rows,
        "note_zh": ("只比较'这一轮走哪条路'的 level；不比较回答内容/工具序列；"
                    "dispatch 仍是影子层，没有替换运行时"),
        "note_en": ("compares only the routing level, not answer content or tool sequence; "
                    "dispatch is still a shadow layer and does not replace runtime routing"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="真实对话 vs dispatch 影子层对比")
    parser.add_argument("--traces", nargs="+", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--db", default="", help="验收副本 DB（用于补齐 routing.signals）")
    args = parser.parse_args(argv)
    traces: list[dict[str, Any]] = []
    for path in args.traces:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        traces.extend(data.get("traces") or [])
    if args.db:
        enrich_from_db(traces, args.db)
    result = compare_traces(traces)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"compared={result['considered']} matched={result['matched']} "
          f"rate={result['match_rate']:.1%} zero_diff={result['zero_level_diff']}")
    for row in result["rows"]:
        if not row["match"]:
            print(f"  MISMATCH {row['tag']}: oracle={row['oracle_level']} "
                  f"plan={row['plan_level']} category={row['mismatch_category']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
