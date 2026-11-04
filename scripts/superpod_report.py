#!/usr/bin/env python3
"""指标汇总（016 FR-047 / FR-050 / SC-006 / SC-012）。

读运行产物目录，输出统一指标表：
Recall@k、时序误差、可接受率、引用可解析率、覆盖诚实率、重复/冲突率、p50/p95、
首证据时间、成本。**没有标注时 recall/时序误差为 null**——不拿 fixture 冒充召回。

用法：
    .venv/bin/python scripts/superpod_report.py var/runs/task_x/superpod
    .venv/bin/python scripts/superpod_report.py var/runs --glob "*/superpod"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return rows


def metrics_for(root: Path) -> dict:
    summary = _read(root / "summary.json", {})
    coverage = _read(root / "coverage.json", {})
    costs = _read(root / "costs.json", {})
    tasks = _read_jsonl(root / "tasks.jsonl")
    results = _read_jsonl(root / "results.jsonl")
    conflicts = _read_jsonl(root / "conflicts.jsonl")
    claims = (_read(root / "claims.json", {}) or {}).get("claims") or []
    durations = sorted(
        (float((row.get("cost") or {}).get("duration_ms") or 0) / 1000.0)
        for row in results if (row.get("cost") or {}).get("duration_ms")
    )

    def pct(p: float) -> float | None:
        if not durations:
            return None
        idx = min(len(durations) - 1, max(0, int(round(p * (len(durations) - 1)))))
        return round(durations[idx], 3)

    quotes = sum(1 for row in results if row.get("model_quotes"))
    vision_ok = sum(1 for row in results
                    if row.get("worker_kind") == "vision" and row.get("status") == "ok")
    fine = (coverage.get("by_camera") or {})
    measured = [row for row in results if (row.get("measurement") or {}).get("value") is not None]
    return {
        "run_id": summary.get("run_id") or root.parent.name,
        "status": summary.get("status"),
        "mode": summary.get("mode"),
        "recall_at_k": None,
        "time_error_s": None,
        "acceptable_rate": None,
        "citation_resolvable_rate": (round(quotes / vision_ok, 4) if vision_ok else None),
        "coverage_honesty": bool(fine) and all(
            abs(row.get("fine_pct", 0) + row.get("index_only_pct", 0)
                + row.get("unscanned_pct", 0) - 100) < 0.5 for row in fine.values()),
        "dup_rate": None,
        "conflict_rate": (round(len(conflicts) / len(claims), 4) if claims else 0.0),
        "p50_s": pct(0.5), "p95_s": pct(0.95),
        "first_evidence_s": summary.get("first_evidence_at"),
        "cost_total": summary.get("cost_total"),
        "cost_status": summary.get("cost_status"),
        "calls": (costs.get("calls") if isinstance(costs, dict) else None),
        "measurements": len(measured),
        "claims": len(claims),
        "note_zh": "recall/时序误差需要标注集；未标注时保持 null",
        "note_en": "recall/time error require labels; keep null when unlabelled",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--glob", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    roots: list[Path] = []
    for raw in args.paths:
        path = Path(raw)
        if path.is_dir() and (path / "summary.json").is_file():
            roots.append(path)
        elif path.is_dir():
            pattern = args.glob or "*/superpod"
            roots.extend(sorted(p for p in path.glob(pattern) if (p / "summary.json").is_file()))
    if not roots:
        print("✘ 没有找到含 summary.json 的运行目录", file=sys.stderr)
        return 2
    rows = [metrics_for(root) for root in roots]
    payload = {"runs": len(rows), "metrics": rows,
               "note_zh": "fixture 结果只证明契约；不得作为召回/精度结论",
               "note_en": "Fixture results prove contracts only; not recall/accuracy claims"}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print(f"{'run':20} {'status':10} {'cost':>8} {'claims':>6} {'p95':>6} honesty")
    for row in rows:
        print(f"{str(row['run_id'])[:20]:20} {str(row['status']):10} "
              f"{str(row['cost_total']):>8} {row['claims']:>6} "
              f"{str(row['p95_s']):>6} {row['coverage_honesty']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
