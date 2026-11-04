#!/usr/bin/env python3
"""SP0 基线采集（016 FR-045 / SC-011）：同预算、同视频、同输入。

两种基线：
- `serial_012`：同一 L0/L1 代码路径，但池大小=1（串行），用于比较并行带来的墙钟差；
- `single_pass_12f`：全片均匀 12 帧、一次视觉调用（不覆盖全片，不能作为可否定基线）。

**费用纪律**：默认不发起模型调用（`--allow-model-calls` 才建网关适配器），
避免脚本在无人值守时产生真实支出。没有模型调用时 token/成本记为 null（不写 0）。

用法：
    .venv/bin/python scripts/superpod_baseline.py clip.mp4 --out var/baselines --kind serial_012
    .venv/bin/python scripts/superpod_baseline.py clip.mp4 --out var/baselines --kind single_pass_12f --allow-model-calls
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
from panoptes.media.frames import extract  # noqa: E402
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
        print(f"  · 网关不可用（{type(exc).__name__}）：基线不含模型调用", file=sys.stderr)
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--out", required=True)
    ap.add_argument("--kind", choices=["serial_012", "single_pass_12f"], default="serial_012")
    ap.add_argument("--budget-calls", type=int, default=240)
    ap.add_argument("--deadline-s", type=int, default=600)
    ap.add_argument("--lang", choices=["zh", "en"], default="zh")
    ap.add_argument("--allow-model-calls", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.kind == "single_pass_12f":
        started = time.monotonic()
        profile = probe(args.video, count_frames=True)
        calls, tokens, text, amount = 0, None, "", None
        vision = _vision(None) if args.allow_model_calls else None
        if vision is not None:
            frames = extract(args.video, 0.0, profile.duration_s, fps=0.2, max_frames=12)
            try:
                response = vision(prompt="描述这段影像中值得关注的内容。",
                                  frames_b64=frames.b64_jpegs, max_tokens=500)
                calls, tokens = 1, int(response.get("input_tokens") or 0)
                amount = response.get("amount")
                text = str(response.get("text") or "")[:400]
            except Exception as exc:  # noqa: BLE001
                print(f"  · 基线调用失败：{exc}", file=sys.stderr)
        metrics = {
            "kind": args.kind, "video": args.video,
            "duration_s": round(profile.duration_s, 3),
            "wall_s": round(time.monotonic() - started, 3), "calls": calls,
            "input_tokens": tokens, "amount": amount,
            "coverage_pct": 0.0, "recall_at_k": None, "time_error_s": None,
            "first_evidence_s": None, "sample_text": text,
            "note_zh": "单次均匀抽帧基线：不覆盖全片，不能当作可否定基线",
            "note_en": "Single uniform-sample baseline: not full coverage, not negation-eligible",
        }
    else:
        options = RunOptions(
            media_path=args.video, out_dir=out / args.kind,
            run_id="spr_base_serial", tenant_id="baseline", user_id="baseline",
            media_id=Path(args.video).name, mode="scan", granularity="segment",
            question="同代码串行基线", lang=args.lang, pack_id="generic",
            budget=PlanBudget(max_calls=args.budget_calls, deadline_s=args.deadline_s),
            vision=_vision(None) if args.allow_model_calls else None,
            pool_sizes={"perception_workers": 1, "vision_workers": 1, "queue_limit": 1},
        )
        summary = run_superpod(options)
        actual = summary.get("actual") or {}
        metrics = {
            "kind": args.kind, "video": args.video, "run_id": summary["run_id"],
            "status": summary["status"], "wall_s": actual.get("wall_s"),
            "calls": actual.get("calls"), "input_tokens": actual.get("input_tokens"),
            "amount": actual.get("usd"),
            "coverage_pct": ((summary.get("coverage_summary") or {})
                             .get("by_scope", {}).get("segment", {}).get("fine_pct")),
            "recall_at_k": None, "time_error_s": None,
            "first_evidence_s": summary.get("first_evidence_at"),
            "note_zh": "同代码串行基线；未标注前 recall 必须为 null",
            "note_en": "Serial baseline on the same code path; recall stays null until labelled",
        }
    target = out / f"baseline_{args.kind}.json"
    target.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False, indent=2) if args.json
          else f"✔ {args.kind} -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
