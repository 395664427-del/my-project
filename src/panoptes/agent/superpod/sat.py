"""卫星/大图编排：全局 overview → 重叠 tile → 批量检测 → 候选 tile 视觉 → 父图坐标合并。

纪律：
- **先全局后局部**：先出缩略概览，再逐 tile 检测；不把整幅大图塞给视觉模型。
- **只有候选 tile 调视觉**：每个调用都带明确问题；没有候选就不调用。
- **坐标先换到父图**：跨 tile 用父图像素比较，合并用 NMS/WBF。
- **无仿射/CRS 只输出像素**：`geo=null`，并在结果里声明不可比（FR-067）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ...geo import merge as geo_merge
from ...geo.crs import bbox_to_geo, unavailable_reason
from ...geo.raster import RasterError, overview, read_raster
from ...geo.tiling import tile_grid
from .contracts import TileSpec
from .workers.base import WorkerContext
from .workers.tile import TileDetectWorker

SAT_TILE = 768
SAT_OVERLAP_RATIO = 0.2


def build_satellite_plan(*, run_id: str, image_path: str, question: str,
                         affinity: dict | None = None,
                         max_mp: float = 200.0) -> tuple[list[dict], dict]:
    """生成 tile 规格与 plan 字典（不改 task graph 的时序语义）。"""
    info = read_raster(image_path, max_mp=max_mp)
    tiles = tile_grid(info.width, info.height, tile_size=SAT_TILE,
                      overlap_ratio=SAT_OVERLAP_RATIO)
    # 保留 null：`affine`/`crs`/`geo` 是必填字段，删掉它们就不是合法的 TileSpec。
    specs = [TileSpec.model_validate(tile.as_spec(run_id=run_id, affine=info.affine,
                                                  crs=info.crs)).model_dump(
        mode="json", exclude_none=False) for tile in tiles]
    nodes = [{
        "node_id": "L0.scan:overview", "parent_id": None, "kind": "L0.scan",
        "scope_kind": "tile",
        "scope": {"tile_id": "overview", "x": 0, "y": 0, "w": info.width, "h": info.height},
        "camera_id": "default", "worker_id": "perception.tile_detect",
        "worker_version": "1.0.0", "est_calls": 0, "priority": 1.0,
    }]
    for tile in tiles:
        nodes.append({
            "node_id": f"tile.detect:{tile.tile_id}", "parent_id": "L0.scan:overview",
            "kind": "tile.detect", "scope_kind": "tile",
            "scope": {"tile_id": tile.tile_id, "x": tile.x, "y": tile.y,
                      "w": tile.w, "h": tile.h},
            "camera_id": "default", "worker_id": "perception.tile_detect",
            "worker_version": "1.0.0", "est_calls": 0, "priority": 0.5,
        })
    nodes.append({
        "node_id": "merge:image", "parent_id": "L0.scan:overview", "kind": "merge",
        "scope_kind": "tile",
        "scope": {"tile_id": "overview", "x": 0, "y": 0, "w": info.width, "h": info.height},
        "camera_id": "default", "worker_id": "merge.evidence", "worker_version": "1.0.0",
        "est_calls": 0, "priority": 0.1,
    })
    plan = {
        "schema_version": 1, "run_id": run_id, "plan_id": f"plan_{run_id[-8:]}",
        "plan_hash": (affinity or {}).get("plan_hash") or _hash_image(image_path),
        "mode": "satellite", "granularity": "segment",
        "question_contract": {
            "question": question[:2000], "question_type": "satellite_search",
            "time_range": None, "negation_eligible": False, "required_coverage": "fine",
        },
        "nodes": nodes,
        "pools": (affinity or {}).get("pools") or {
            "perception_workers": 4, "vision_workers": 4, "queue_limit": 16},
        "index_reuse": "off", "index_reuse_reason": "image_has_no_temporal_index",
        "estimated": {"calls": 0, "input_tokens": 0, "usd": None,
                      "wall_s": round(len(tiles) * 0.4 / 4, 2),
                      "coverage_pct": 100.0 if tiles else 0.0},
        "created_at": (affinity or {}).get("created_at") or "",
    }
    return specs, plan


def _hash_image(path: str) -> str:
    import hashlib

    try:
        data = Path(path).read_bytes()
    except OSError:
        data = str(path).encode("utf-8")
    return hashlib.sha256(data).hexdigest()[:32]


def detect_tiles(*, specs: list[dict], ctx: WorkerContext,
                 run_node: Callable[[dict, Any], dict],
                 submit: Callable[..., Any] | None = None) -> list[dict]:
    """逐 tile 跑 `TileDetectWorker`（由调用方提供统一的执行器，便于记账/覆盖）。

    `submit` 用于把 tile 派发到感知池；不传则串行执行。结果按 `specs` 顺序返回，
    产物写入由调用方在 `run_node` 内串行化。
    """
    from .graph import TaskNode

    results: list[dict] = []
    worker = TileDetectWorker()
    pending: list[tuple[dict, Any]] = []
    for spec in specs:
        node = TaskNode(node_id=f"tile.detect:{spec['tile_id']}", kind="tile.detect",
                        scope_kind="tile",
                        scope={"tile_id": spec["tile_id"], "x": spec["x"], "y": spec["y"],
                               "w": spec["w"], "h": spec["h"]},
                        parent_id="L0.scan:overview", worker_id=worker.spec.worker_id,
                        worker_version=worker.spec.version)
        if submit is None:
            results.append(run_node(node, worker))
        else:
            pending.append((spec, submit(run_node, node, worker)))
    for _spec, future in pending:
        # 保持与 specs 同序，避免合并阶段依赖完成顺序。
        results.append(future.result())
    return results


def merge_tiles(*, specs: list[dict], tile_results: list[dict], run_id: str,
                method: str = "union") -> dict:
    tiles = {spec["tile_id"]: (spec["x"], spec["y"]) for spec in specs}
    detections: list[geo_merge.Detection] = []
    for result in tile_results:
        tile_id = (result.get("scope") or {}).get("tile_id") or ""
        for entity in result.get("entities") or []:
            bbox = entity.get("bbox")
            if not bbox:
                continue
            local = [float(bbox[0]) - tiles.get(tile_id, (0, 0))[0],
                     float(bbox[1]) - tiles.get(tile_id, (0, 0))[1],
                     float(bbox[2]) - tiles.get(tile_id, (0, 0))[0],
                     float(bbox[3]) - tiles.get(tile_id, (0, 0))[1]]
            detections.append(geo_merge.Detection(
                class_name=str(entity.get("class") or "object"), bbox=local,
                score=float(entity.get("score") or 1.0), tile_id=tile_id))
    parent = geo_merge.to_parent(detections, tiles)
    merged = geo_merge.merge_detections(parent, method=method)
    pairs = len(merged) * (len(merged) - 1) / 2
    duplicate_pairs = 0
    for idx, a in enumerate(merged):
        for b in merged[idx + 1:]:
            if a.class_name == b.class_name and geo_merge.iou(a.bbox, b.bbox) > 0.5:
                duplicate_pairs += 1
    return {
        "run_id": run_id, "method": method,
        "raw": len(parent), "merged": len(merged),
        # 剩余重复（合并后仍互相重叠的目标）才是质量指标；吸收掉的 tile 片段单独记。
        "duplicate_rate": round(duplicate_pairs / pairs, 4) if pairs else 0.0,
        "fragment_absorption_rate": (round(1.0 - len(merged) / len(parent), 4)
                                     if parent else 0.0),
        "detections": [det.as_dict() for det in merged],
    }


def attach_geo(detections: list[dict], *, affine: list[float] | None,
               crs: str | None) -> tuple[list[dict], str]:
    """给父图检测框补 geo；缺仿射/CRS 时全部为 null，并返回不可比原因。"""
    out = []
    for det in detections:
        row = dict(det)
        row["geo"] = bbox_to_geo(row.get("bbox") or [], affine=affine, crs=crs)
        out.append(row)
    return out, unavailable_reason(affine, crs)


def write_overview(image_path: str, target: Path, *, max_side: int = 1024,
                   reader=None) -> dict:
    target.parent.mkdir(parents=True, exist_ok=True)
    img = reader.overview(max_side=max_side) if reader is not None else overview(
        image_path, max_side=max_side)
    img.save(target, "JPEG", quality=80)
    return {"path": str(target), "width": img.width, "height": img.height}


__all__ = ["RasterError", "attach_geo", "build_satellite_plan", "detect_tiles",
           "merge_tiles", "write_overview"]
