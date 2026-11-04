"""tile 检测 worker：读取一个切片、跑批量检测器、把框换到父图坐标。

检测器缺失时返回 `unavailable`（不是"没有目标"）。检测是感知层，零模型调用；
视觉模型只在**候选 tile** 上带明确问题调用（sat.py 编排）。
"""

from __future__ import annotations

import time

from ....geo.raster import read_block
from .base import WorkerContext, WorkerSpec, build_result, elapsed_ms


class TileDetectWorker:
    spec = WorkerSpec(
        worker_id="perception.tile_detect", version="1.0.0", kind="perception",
        deterministic=True, inputs=("tile_block",), outputs=("entities",),
        cost_tier="free", latency_p50_ms=400, latency_p95_ms=2000,
    )

    def run(self, node, ctx: WorkerContext) -> dict:
        from ....platform.db import now_iso

        started, t_mono = now_iso(), time.monotonic()
        scope = dict(node.scope)
        x, y = int(scope.get("x") or 0), int(scope.get("y") or 0)
        w, h = int(scope.get("w") or 0), int(scope.get("h") or 0)
        if ctx.detector is None:
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh="未配置批量检测器：该 tile 未被检测（不是“没有目标”）",
                notes_en="No batch detector: this tile was not scanned (not “no target”)",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        try:
            reader = getattr(ctx, "raster", None)
            block = (reader.read_block(x, y, w, h) if reader is not None
                     else read_block(ctx.media_path, x, y, w, h))
        except Exception as exc:  # noqa: BLE001
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh=f"切片读取失败：{exc}", notes_en=f"Tile read failed: {exc}",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        try:
            raw = list(ctx.detector([block], [scope.get("tile_id") or ""]) or [])
        except Exception as exc:  # noqa: BLE001
            return build_result(
                ctx, node, self.spec, status="unavailable", started_at=started,
                notes_zh=f"检测器失败：{exc}", notes_en=f"Detector failed: {exc}",
                cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                      "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
            )
        entities = []
        for det in raw:
            bbox = [float(v) for v in (det.get("bbox") or [])][:4]
            if len(bbox) < 4:
                continue
            entities.append({
                "track_id": str(det.get("track_id") or det.get("id") or f"{scope.get('tile_id')}-{len(entities)}"),
                "class": str(det.get("class") or det.get("class_name") or "object"),
                "bbox": [bbox[0] + x, bbox[1] + y, bbox[2] + x, bbox[3] + y],
                "first_seen": None, "last_seen": None,
            })
        return build_result(
            ctx, node, self.spec, status="ok", started_at=started, entities=entities,
            observations=[{"kind": "object", "score": float(len(entities)),
                           "text_zh": f"tile {scope.get('tile_id')} 检出 {len(entities)} 个目标",
                           "text_en": f"tile {scope.get('tile_id')} yielded {len(entities)} target(s)",
                           "payload": {"tile_id": scope.get("tile_id")}}],
            notes_zh="" if entities else "该 tile 检测完成且未命中（有覆盖证明）",
            notes_en="" if entities else "Tile scanned with no hit (coverage proven)",
            cost={"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 0,
                  "duration_ms": elapsed_ms(t_mono), "amount": 0.0, "amount_status": "exact"},
        )
