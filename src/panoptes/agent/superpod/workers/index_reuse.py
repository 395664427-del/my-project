"""索引复用决策（FR-064）：能复用就不重新解码；重解码必须带理由与耗时。

索引清单由平台/CLI 以 JSON 传入（引擎子进程不读 DB）：
`{index_version, duration_s, segments:[{t0,t1}], frames, stale}`。
没有清单 → `off` + 具体理由，且本次解码耗时如实进结果。
"""

from __future__ import annotations

import time

from ..workers.base import WorkerContext, WorkerSpec, build_result, elapsed_ms


class IndexReuseWorker:
    spec = WorkerSpec(
        worker_id="index.reuse", version="1.0.0", kind="index", deterministic=True,
        inputs=("index_manifest",), outputs=("coverage", "index_reuse"),
        cost_tier="free", latency_p50_ms=2, latency_p95_ms=10,
    )

    def run(self, node, ctx: WorkerContext) -> dict:
        from ....platform.db import now_iso

        started, t_mono = now_iso(), time.monotonic()
        manifest = ctx.index_manifest
        if not manifest:
            return build_result(
                ctx, node, self.spec, status="ok", started_at=started,
                observations=[{
                    "kind": "note", "score": 0.0,
                    "text_zh": "没有可用索引清单：本次重新解码全片",
                    "text_en": "No usable index manifest: the run decodes the source",
                    "payload": {"level": "off", "reason": "no_index_manifest"},
                }],
                notes_zh="索引复用=off（无清单）", notes_en="index reuse=off (no manifest)",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        if manifest.get("stale"):
            return build_result(
                ctx, node, self.spec, status="ok", started_at=started,
                observations=[{
                    "kind": "note", "score": 0.0,
                    "text_zh": "索引已过期：本运行不把它当作事实源",
                    "text_en": "The index is stale: this run does not treat it as truth",
                    "payload": {"level": "off", "reason": "index_stale",
                                "source_index_version": manifest.get("index_version")},
                }],
                notes_zh="索引复用=off（索引过期）", notes_en="index reuse=off (stale index)",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        segments = [seg for seg in (manifest.get("segments") or [])
                    if isinstance(seg, dict) and seg.get("t1", 0) > seg.get("t0", 0)]
        covered = sum(float(seg["t1"]) - float(seg["t0"]) for seg in segments)
        duration = max(0.001, float(ctx.duration_s))
        ratio = min(1.0, covered / duration)
        level = "reuse" if ratio >= 0.95 else ("partial" if ratio > 0 else "off")
        return build_result(
            ctx, node, self.spec, status="ok", started_at=started,
            observations=[{
                "kind": "note", "score": round(ratio, 4),
                "text_zh": f"索引复用={level}（覆盖 {ratio * 100:.1f}% 时长）",
                "text_en": f"index reuse={level} ({ratio * 100:.1f}% duration covered)",
                "payload": {"level": level, "ratio": round(ratio, 4),
                            "source_index_version": manifest.get("index_version"),
                            "frames": manifest.get("frames")},
            }],
            source_frames=[],
            notes_zh="复用的是分段索引，不代表语义完备",
            notes_en="Reused segment index; this does not imply semantic completeness",
            cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                  "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
        )
