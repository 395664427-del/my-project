#!/usr/bin/env python3
"""池扩展实测（016 T113）：1/2/4/8 线程的 L1 墙钟与 CPU 利用率。

结论只用于**决定默认池大小**，不是性能承诺：解码常是瓶颈，线程收益随机器变化。
脚本会写 `pool_bench.json`，并把结果登记到 `specs/016.../validation.md`（人工）。

用法：
    .venv/bin/python scripts/superpod_pool_bench.py clip.mp4 --out var/pool-bench
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.superpod.plan import PlanBudget  # noqa: E402
from panoptes.agent.superpod.run import RunOptions, run_superpod  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", default="1,2,4,8")
    ap.add_argument("--budget-calls", type=int, default=40)
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for worker in [int(item) for item in args.workers.split(",") if item.strip()]:
        target = out / f"pool-{worker}"
        started = time.monotonic()
        summary = run_superpod(RunOptions(
            media_path=args.video, out_dir=target, run_id=f"spr_pool_{worker}",
            tenant_id="bench", user_id="bench", media_id=Path(args.video).name,
            mode="scan", granularity="segment", question="池扩展实测",
            lang="zh", pack_id="generic",
            budget=PlanBudget(max_calls=args.budget_calls, deadline_s=900),
            pool_sizes={"perception_workers": worker, "vision_workers": worker,
                        "queue_limit": max(2, worker * 2)},
        ))
        wall = round(time.monotonic() - started, 3)
        costs = json.loads((target / "superpod" / "costs.json").read_text(encoding="utf-8"))
        rows.append({
            "workers": worker, "wall_s": wall, "status": summary["status"],
            "l1_results": len([1 for line in (target / "superpod" / "tasks.jsonl")
                               .read_text(encoding="utf-8").splitlines()
                               if '"kind": "L1.segment"' in line]),
            "p50_s": (costs.get("pool_metrics") or {}).get("p50_s"),
            "p95_s": (costs.get("pool_metrics") or {}).get("p95_s"),
            "utilization": (costs.get("pool_metrics") or {}).get("utilization"),
        })
        print(f"  workers={worker} wall={wall}s status={summary['status']}")
    payload = {"video": args.video, "rows": rows,
               "note_zh": "线程收益随机器/解码瓶颈变化；默认池大小以此实测为准，不对外宣称加速比",
               "note_en": "Thread gains vary by machine/decode; pick defaults from this run, "
                          "not as a public speed-up claim"}
    (out / "pool_bench.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    print(f"-> {out / 'pool_bench.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
