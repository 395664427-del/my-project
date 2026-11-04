"""L0：全片免费信号扫描（零模型调用，覆盖 100% 时长）。

宪法 II 的结构化保证：`L0.scan` 是所有运行的必选前置，预算=1 时也要先跑完。
实现按 60s 分块解码（每块一次 ffmpeg），逐块算相邻帧差与变化点；
`source_frames` 记录**真实读到的帧时刻**，覆盖账本据此算 `fine`，不是拿配置值冒充。
"""

from __future__ import annotations

import time

from ....media.frames import decode_frames
from ..workers.base import (WorkerContext, WorkerSpec, activity_summary, build_result,
                            change_points, elapsed_ms, frame_diff_scores)

CHUNK_S = 60.0
SCAN_FPS = 1.0
SCAN_WIDTH = 160


class L0Worker:
    spec = WorkerSpec(
        worker_id="perception.l0_scan", version="1.0.0", kind="perception",
        deterministic=True, inputs=("video",), outputs=("coverage", "activity"),
        cost_tier="free", latency_p50_ms=800, latency_p95_ms=4000,
    )

    def run(self, node, ctx: WorkerContext) -> dict:
        started, t_mono = None, time.monotonic()
        from ....platform.db import now_iso

        started = now_iso()
        frames_seen: list[float] = []
        observations: list[dict] = []
        duration = max(0.0, float(ctx.duration_s))
        cursor = 0.0
        while cursor < duration - 1e-6 and not ctx.cancelled():
            span = min(CHUNK_S, duration - cursor)
            try:
                frames = decode_frames(ctx.media_path, cursor, span, fps=SCAN_FPS,
                                       width=SCAN_WIDTH, gray=True)
            except Exception as exc:  # noqa: BLE001 - 解码失败按缺口记录
                return build_result(
                    ctx, node, self.spec, status="unavailable", started_at=started,
                    notes_zh=f"L0 解码失败（{cursor:.1f}s 起）：{exc}",
                    notes_en=f"L0 decode failed from {cursor:.1f}s: {exc}",
                    cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                          "duration_ms": elapsed_ms(t_mono), "amount": 0.0,
                          "amount_status": "exact"},
                )
            chunk_times = [round(cursor + idx / SCAN_FPS, 3) for idx in range(len(frames))]
            frames_seen.extend(chunk_times)
            scores = frame_diff_scores(frames)
            summary = activity_summary(scores)
            observations.append({
                "kind": "activity", "t0": round(cursor, 3), "t1": round(cursor + span, 3),
                "score": summary["mean"],
                "text_zh": f"{cursor:.0f}-{cursor + span:.0f}s 平均帧差 {summary['mean']:.4f}",
                "text_en": f"{cursor:.0f}-{cursor + span:.0f}s mean frame diff {summary['mean']:.4f}",
                "payload": {"frames": len(frames), "peak": summary["peak"],
                            "max_gap_s": round(1.0 / SCAN_FPS, 3) if len(frames) > 1 else 0.0},
            })
            for point in change_points(scores, offset_s=cursor, fps=SCAN_FPS):
                observations.append({
                    "kind": "change_point", "t0": point["t"], "t1": point["t"],
                    "score": point["score"],
                    "text_zh": f"{point['t']:.1f}s 出现明显画面变化",
                    "text_en": f"visible change at {point['t']:.1f}s",
                })
            cursor += span

        status = "ok" if frames_seen else "unavailable"
        return build_result(
            ctx, node, self.spec, status=status, started_at=started,
            observations=observations, source_frames=frames_seen,
            notes_zh=(f"L0 覆盖 {len(frames_seen)} 帧 / {duration:.1f}s，零模型调用"
                      if frames_seen else "L0 未读到任何帧，全片按未覆盖处理"),
            notes_en=(f"L0 read {len(frames_seen)} frames over {duration:.1f}s with zero model calls"
                      if frames_seen else "L0 read no frames; the whole video is marked unscanned"),
            cost={"calls": 0, "input_tokens": None, "output_tokens": None,
                  "frames": len(frames_seen), "duration_ms": elapsed_ms(t_mono),
                  "amount": 0.0, "amount_status": "exact"},
        )
