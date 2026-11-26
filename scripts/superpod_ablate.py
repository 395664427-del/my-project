#!/usr/bin/env python3
"""粒度 / 池 / 缓存 / 协调器消融（016 FR-046 / SC-011 / SC-019）。

四组对照，同视频、同预算：
1. 粒度：segment / 3s / 1s / frame（frame 需要 justification，脚本生成全帧 ROI）
2. 池大小：1 / 2 / 4 / 8（视觉与感知同值）
3. 缓存：on / off
4. 协调器：focus（开）/ scan（关）

**费用纪律**：默认不发起模型调用；`--allow-model-calls` 才会建网关适配器。
没有模型调用时 `calls/tokens/amount/claims` 如实为 0/null，不伪造加速比。

用法：
    .venv/bin/python scripts/superpod_ablate.py clip.mp4 --out var/ablations
    .venv/bin/python scripts/superpod_ablate.py clip.mp4 --out var/ablations --allow-model-calls
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.superpod.plan import PlanBudget  # noqa: E402
from panoptes.agent.superpod.run import RunOptions, run_superpod  # noqa: E402
from panoptes.media.probe import probe  # noqa: E402


def _vision(call_log: Path | None):
    try:
        from panoptes.config import RunConfig
        from panoptes.llm.client import LLMClient
        from panoptes.llm.credentials import get_gateway

        cfg = RunConfig(out_dir=Path("."), lang="zh")
        client = LLMClient(get_gateway(), cfg)

        def call(*, prompt: str, frames_b64: list[str], max_tokens: int = 600) -> dict:
            result = client.call_vision(frames_b64, prompt, model=cfg.fast_model,
                                        max_tokens=max_tokens)
            if result.error:
                raise RuntimeError(result.error)
            return {"text": result.text, "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens, "model": result.model,
                    "version": cfg.fast_model, "amount": None,
                    "latency_ms": int(result.latency_s * 1000)}

        return call
    except Exception as exc:  # noqa: BLE001
        print(f"  · 网关不可用（{type(exc).__name__}）：消融不含模型调用", file=sys.stderr)
        return None


def _run(label: str, video: str, out: Path, *, granularity: str, pool: int,
         cache: bool, mode: str, budget: int, vision) -> dict:
    duration = probe(video, count_frames=False).duration_s
    justification = None
    if granularity == "frame":
        justification = {
            "sub_question": "画面中是否出现需要逐帧确认的变化？",
            "roi": {"x": 0, "y": 0, "w": 640, "h": 360},
            "trigger": "ablation_frame_probe",
            "budget_override": {"max_calls": budget},
            "ablation_ref": "sp_ablate_frame",
        }
    summary = run_superpod(RunOptions(
        media_path=video, out_dir=out / label, run_id=f"spr_abl_{label.replace('-', '_')}",
        tenant_id="ablate", user_id="ablate", media_id=Path(video).name,
        mode=mode, granularity=granularity, question="消融运行",
        lang="zh", pack_id="generic",
        budget=PlanBudget(max_calls=budget, deadline_s=900),
        frame_justification=justification,
        cache_dir=(out / label / "cache") if cache else None,
        vision=vision,
        pool_sizes={"perception_workers": pool, "vision_workers": pool,
                    "queue_limit": max(2, pool * 2)},
    ))
    claims = json.loads((out / label / "superpod" / "claims.json").read_text(
        encoding="utf-8")).get("claims") or []
    actual = summary.get("actual") or {}
    return {
        "label": label, "duration_s": round(duration, 3),
        "granularity": granularity, "pool": pool, "cache": cache, "mode": mode,
        "status": summary["status"], "wall_s": actual.get("wall_s"),
        "calls": actual.get("calls"), "input_tokens": actual.get("input_tokens"),
        "amount": actual.get("usd"), "claims": len(claims),
        "fine_pct": ((summary.get("coverage_summary") or {})
                     .get("by_scope", {}).get("segment", {}).get("fine_pct")),
        "degradations": [row["code"] for row in summary.get("degradations") or []],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", required=True)
    ap.add_argument("--budget-calls", type=int, default=120)
    ap.add_argument("--allow-model-calls", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    vision = _vision(None) if args.allow_model_calls else None
    rows = []
    for granularity in ("segment", "3s", "1s", "frame"):
        rows.append(_run(f"gran-{granularity}", args.video, out, granularity=granularity,
                         pool=4, cache=False, mode="focus", budget=args.budget_calls,
                         vision=vision))
    for pool in (1, 2, 4, 8):
        rows.append(_run(f"pool-{pool}", args.video, out, granularity="segment",
                         pool=pool, cache=False, mode="scan", budget=args.budget_calls,
                         vision=vision))
    for cache in (True, False):
        rows.append(_run(f"cache-{'on' if cache else 'off'}", args.video, out,
                         granularity="segment", pool=4, cache=cache, mode="scan",
                         budget=args.budget_calls, vision=vision))
    for mode in ("focus", "scan"):
        rows.append(_run(f"coord-{mode}", args.video, out, granularity="segment",
                         pool=4, cache=False, mode=mode, budget=args.budget_calls,
                         vision=vision))
    payload = {"video": args.video, "budget_calls": args.budget_calls,
               "model_calls_allowed": bool(args.allow_model_calls), "rows": rows,
               "note_zh": "同视频同预算对照；缺少模型调用时不得宣称质量提升",
               "note_en": "Same video and budget; no quality claim without model calls"}
    target = out / "ablation.json"
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{'label':16} {'status':10} {'wall_s':>7} {'calls':>6} {'claims':>6} degr")
        for row in rows:
            print(f"{row['label']:16} {row['status']:10} {str(row['wall_s']):>7} "
                  f"{str(row['calls']):>6} {row['claims']:>6} {','.join(row['degradations'])}")
        print(f"-> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
