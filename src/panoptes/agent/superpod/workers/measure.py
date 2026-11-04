"""确定性测量 worker：只做能写清方法/单位/不确定性的量。

测量是 `confirmed` 的必要条件之一（宪法 I）。没有实体可测时返回 `unavailable`，
**不是** `not_found`：没测到 ≠ 观察过全范围并确认不存在。
"""

from __future__ import annotations

import math
import time

from ..workers.base import WorkerContext, WorkerSpec, build_result, elapsed_ms


class MeasureWorker:
    spec = WorkerSpec(
        worker_id="measure.geometry", version="1.0.0", kind="measure",
        deterministic=True, inputs=("entities",), outputs=("measurement",),
        cost_tier="free", latency_p50_ms=1, latency_p95_ms=5,
    )

    def run(self, node, ctx: WorkerContext) -> dict:
        from ....platform.db import now_iso

        started, t_mono = now_iso(), time.monotonic()
        entities: list[dict] = []
        for result_id in node.input_result_ids or []:
            row = ctx.result_index.get(result_id) or {}
            if row.get("status") == "ok":
                entities.extend(row.get("entities") or [])
        if not entities:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh="上游没有可用实体：测量未执行（不是“没有目标”）",
                notes_en="No usable entities upstream: measurement not run (not “no target”)",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        method = node.method or ("bbox_edge_gap_v1" if len(entities) >= 2 else "track_visible_duration_v1")
        measurement = None
        if method == "bbox_edge_gap_v1" and len(entities) >= 2:
            gap = _edge_gap(entities[0].get("bbox"), entities[1].get("bbox"))
            if gap is not None:
                measurement = {"name": "visible_separation_px", "value": round(gap, 3),
                               "unit": "px", "method": method, "uncertainty": None}
        elif method == "track_visible_duration_v1":
            first = entities[0].get("first_seen")
            last = entities[0].get("last_seen")
            if isinstance(first, (int, float)) and isinstance(last, (int, float)) and last >= first:
                measurement = {"name": "track_visible_duration_s",
                               "value": round(float(last) - float(first), 3),
                               "unit": "s", "method": method, "uncertainty": None}
        if measurement is None:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh=f"实体缺少可测字段（method={method}）",
                notes_en=f"Entities lack measurable fields (method={method})",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        return build_result(
            ctx, node, self.spec, status="ok", started_at=started,
            measurement=measurement,
            observations=[{"kind": "note", "score": 1.0,
                           "text_zh": f"测量 {measurement['name']}={measurement['value']}{measurement['unit']}",
                           "text_en": (f"measured {measurement['name']}="
                                       f"{measurement['value']}{measurement['unit']}"),
                           "payload": {"method": method,
                                       "input_result_ids": list(node.input_result_ids or [])}}],
            notes_zh="确定性测量；像素口径，不代表真实世界距离",
            notes_en="Deterministic pixel-space measurement; not real-world distance",
            cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                  "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
        )


def _edge_gap(a, b) -> float | None:
    if not a or not b or len(a) < 4 or len(b) < 4:
        return None
    ax0, ay0, ax1, ay1 = (float(value) for value in a[:4])
    bx0, by0, bx1, by1 = (float(value) for value in b[:4])
    dx = max(0.0, max(ax0, bx0) - min(ax1, bx1))
    dy = max(0.0, max(ay0, by0) - min(ay1, by1))
    return math.hypot(dx, dy)
