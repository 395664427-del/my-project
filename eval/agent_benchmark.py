#!/usr/bin/env python3
"""本地确定性性能/成本基线（011 T136）。

只测不调用模型的路径（A0、A3 计划预览、能力清单、Event v4 往返）；A2/A3 的真实
模型时延与 token 成本必须在有凭证的网关上单独测，本脚本明确不伪造这些数字。
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    return round(ordered[index], 3)


def _measure(fn, iterations: int) -> dict:
    values = []
    for _ in range(iterations):
        started = time.perf_counter()
        fn()
        values.append((time.perf_counter() - started) * 1000.0)
    return {"n": len(values), "p50_ms": round(statistics.median(values), 2),
            "p95_ms": _p95(values)}


def run(iterations: int = 20) -> dict:
    from panoptes.agent import core, intent, planning
    from panoptes.capabilities.registry import build_registry
    from panoptes.models.event import Event
    from panoptes.models.event_v4 import to_v3, to_v4
    from panoptes.packs import loader as packs
    from panoptes.platform import repo
    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database

    tmp = Path(tempfile.mkdtemp())
    settings = PlatformSettings(var_dir=tmp / "var", repo_root=REPO,
                                embedded_worker=False, agent_runtime="off")
    db = Database(settings.db_path)
    repo.bootstrap_admin(db, username="bench", password="Passw0rd-123",
                         tenant_name="bench")
    user = repo.get_user_by_username(db, "bench")
    tenant = repo.get_tenant(db, user["tenant_id"])
    context = {"video_ids": ["v_bench"]}

    def a0() -> None:
        core.handle_turn(db, settings, None, tenant_id=tenant["id"], user_id=user["id"],
                         conversation_id="bench", text="你好", lang="zh")

    record = intent.classify("有没有交通事故", context=context)
    decision = planning.select_ladder(record, context=context)

    def plan_preview() -> None:
        plan = planning.plan_for(record, decision, pack=packs.load("traffic"),
                                 settings=settings, context=context)
        planning.persist_plan(db, plan, tenant_id=tenant["id"], user_id=user["id"])

    snapshot = None
    def capability_payload() -> None:
        nonlocal snapshot
        snapshot = build_registry(settings, model=None, db=db, tenant_id=tenant["id"]).capabilities_payload()

    package = REPO / "runs/jilin_tonghua_rear_end_1022/player_package.json"
    events = []
    if package.is_file():
        payload = json.loads(package.read_text(encoding="utf-8"))
        for raw in payload.get("events") or []:
            try:
                events.append(Event.model_validate(raw))
            except Exception:
                continue

    def event_roundtrip() -> None:
        for event in events[:10]:
            to_v3(to_v4(event, tenant_id="t", user_id="u"))

    results = {
        "status": "measured_local",
        "iterations": iterations,
        "paths": {
            "a0_chat": _measure(a0, iterations),
            "a3_plan_preview": _measure(plan_preview, iterations),
            "capability_list": _measure(capability_payload, iterations),
            "event_v4_roundtrip_10": _measure(event_roundtrip, max(5, iterations // 2)),
        },
        "cost": {"model_calls": 0, "input_tokens": 0, "output_tokens": 0,
                 "amount_usd": 0.0},
        "model_paths": {
            "status": "not_measured",
            "reason": {
                "zh": "A2 视觉调用与 A3 真实分析需要模型网关凭证；本机基线不发起计费调用。",
                "en": "A2 vision and real A3 need gateway credentials; this local baseline makes no billable calls.",
            },
        },
        "targets": {"A0_p95_s": 10, "A1_p95_s": 10, "A2_p95_s": 30,
                    "A3_plan_preview_p95_s": 5},
    }
    results["target_check"] = {
        "A0": results["paths"]["a0_chat"]["p95_ms"] <= 10000,
        "A3_plan_preview": results["paths"]["a3_plan_preview"]["p95_ms"] <= 5000,
    }
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--out", default=str(REPO / "eval/agent_benchmark.json"))
    parser.add_argument("--baseline", default=str(REPO / "eval/agent_baseline.json"))
    args = parser.parse_args(argv)
    result = run(max(5, args.iterations))
    out = Path(args.out)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    baseline_path = Path(args.baseline)
    if baseline_path.is_file():
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        baseline["performance"] = {
            **result,
            "status": "measured_local",
            "note": {
                "zh": "本地确定性路径已测；模型路径（A2/A3）未测。",
                "en": "Local deterministic paths measured; model paths (A2/A3) not measured.",
            },
        }
        baseline_path.write_text(json.dumps(baseline, ensure_ascii=False, indent=2) + "\n",
                                 encoding="utf-8")
    print(json.dumps({"out": str(out), "paths": result["paths"],
                      "target_check": result["target_check"]}, ensure_ascii=False, indent=2))
    return 0 if all(result["target_check"].values()) else 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
