"""L1 片段 worker：1fps 抽帧 + 帧差活动 + 可选检测/跟踪。

**不调用模型**（成本档 free）：粗扫的职责是"找出值得细看的地方"，不是下结论。
检测器缺失时如实降级为纯活动分数（不把"没装权重"写成"没有目标"）。
"""

from __future__ import annotations

import time

from ....media.frames import decode_frames
from ..workers.base import (WorkerContext, WorkerSpec, activity_summary, build_result,
                            change_points, elapsed_ms, frame_diff_scores)

SEGMENT_WIDTH = 320


class SegmentWorker:
    spec = WorkerSpec(
        worker_id="perception.segment_scan", version="1.0.0", kind="perception",
        deterministic=True, inputs=("video", "frames"), outputs=("activity", "entities"),
        cost_tier="free", latency_p50_ms=250, latency_p95_ms=1200,
    )

    def run(self, node, ctx: WorkerContext) -> dict:
        from ....platform.db import now_iso

        started, t_mono = now_iso(), time.monotonic()
        t0, t1 = float(node.scope.get("t0", 0.0)), float(node.scope.get("t1", 0.0))
        fps = float(node.fps or 1.0)
        if t1 <= t0:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh="片段范围为空", notes_en="Empty segment range",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        try:
            frames = decode_frames(ctx.media_path, t0, t1 - t0, fps=fps, width=SEGMENT_WIDTH)
        except Exception as exc:  # noqa: BLE001 - 解码失败按缺口记录
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh=f"片段解码失败：{exc}", notes_en=f"Segment decode failed: {exc}",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        if not frames:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh="解码成功但没有任何帧（输入不足）",
                notes_en="Decode succeeded but returned no frames (insufficient input)",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        times = [round(t0 + idx / fps, 3) for idx in range(len(frames))]
        scores = frame_diff_scores(frames)
        summary = activity_summary(scores)
        observations = [{
            "kind": "activity", "t0": t0, "t1": t1, "score": summary["mean"],
            "text_zh": f"{t0:.1f}-{t1:.1f}s 活动分数 {summary['mean']:.4f}（峰值 {summary['peak']:.4f}）",
            "text_en": f"{t0:.1f}-{t1:.1f}s activity {summary['mean']:.4f} (peak {summary['peak']:.4f})",
            "payload": {"frames": len(frames), "fps": fps,
                        "max_gap_s": round(1.0 / fps, 3) if len(frames) > 1 else 0.0},
        }]
        for point in change_points(scores, offset_s=t0, fps=fps):
            observations.append({
                "kind": "change_point", "t0": point["t"], "t1": point["t"], "score": point["score"],
                "text_zh": f"{point['t']:.1f}s 画面变化",
                "text_en": f"visual change at {point['t']:.1f}s",
            })
        entities: list[dict] = []
        notes_zh = notes_en = ""
        if ctx.detector is not None:
            try:
                entities = list(ctx.detector(frames, times) or [])
            except Exception as exc:  # noqa: BLE001 - 检测器失败不推翻活动分数
                notes_zh = f"检测器不可用，仅保留活动分数（{exc}）"
                notes_en = f"Detector unavailable; activity scores only ({exc})"
        else:
            notes_zh = "未配置检测器：本片段只有活动分数，没有实体编号"
            notes_en = "No detector configured: activity scores only, no entity IDs"
        return build_result(
            ctx, node, self.spec, status="ok", started_at=started,
            observations=observations, source_frames=times, entities=entities,
            confidence={"value": min(1.0, summary["mean"] * 8), "basis": "frame_diff_v1",
                        "calibrated": False},
            notes_zh=notes_zh, notes_en=notes_en,
            cost={"calls": 0, "input_tokens": None, "output_tokens": None,
                  "frames": len(frames), "duration_ms": elapsed_ms(t_mono),
                  "amount": 0.0, "amount_status": "exact"},
        )
