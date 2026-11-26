#!/usr/bin/env python3
"""运行轨迹评测（011 T125）。

从 `var/agent_runs/*.json`（或 --runs 目录）读取 RunRecord，统计意图/计划/步骤/
证据/降级/成本是否被记录。它不评价“判断对不对”，只评价轨迹是否可审计。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def summarize(records: list[dict]) -> dict:
    total = len(records)
    def has(record: dict, key: str) -> bool:
        value = record.get(key)
        return bool(value)
    levels: dict[str, int] = {}
    for record in records:
        level = str((record.get("plan") or {}).get("level") or "unknown")
        levels[level] = levels.get(level, 0) + 1
    return {
        "runs": total,
        "with_intent": sum(1 for r in records if has(r, "intent")),
        "with_plan": sum(1 for r in records if has(r, "plan")),
        "with_steps": sum(1 for r in records if r.get("steps")),
        "with_evidence": sum(1 for r in records if r.get("evidence_ids")),
        "with_claims": sum(1 for r in records if r.get("claim_ids")),
        "with_degradations": sum(1 for r in records if r.get("degradations")),
        "avg_steps": round(sum(len(r.get("steps") or []) for r in records) / total, 2)
        if total else 0.0,
        "levels": levels,
        "replayable": sum(1 for r in records if (r.get("replay") or {}).get("command")),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", default=str(REPO / "var/agent_runs"))
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    directory = Path(args.runs)
    records = []
    for path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        try:
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    result = summarize(records)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if records else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
