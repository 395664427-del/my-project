"""跨 tile 合并：父图坐标 NMS / WBF 与去重。

坐标一律先换到**父图像素**再比较；直接比较 tile 内坐标会把不同位置的同一目标
当成两个（或把同一位置的不同目标合并）。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Detection:
    class_name: str
    bbox: list[float]
    score: float
    tile_id: str = ""
    geo: list[dict] | None = None

    def as_dict(self) -> dict:
        return {"class": self.class_name, "bbox": list(self.bbox), "score": round(self.score, 4),
                "tile_id": self.tile_id, "geo": self.geo}


def iou(a: list[float], b: list[float]) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    iw, ih = max(0.0, ix1 - ix0), max(0.0, iy1 - iy0)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
    area_b = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def to_parent(detections: list[Detection], tiles: dict[str, tuple[int, int]]) -> list[Detection]:
    out: list[Detection] = []
    for det in detections:
        ox, oy = tiles.get(det.tile_id, (0, 0))
        out.append(Detection(class_name=det.class_name,
                             bbox=[det.bbox[0] + ox, det.bbox[1] + oy,
                                   det.bbox[2] + ox, det.bbox[3] + oy],
                             score=det.score, tile_id=det.tile_id, geo=det.geo))
    return out


def nms(detections: list[Detection], *, iou_threshold: float = 0.5) -> list[Detection]:
    kept: list[Detection] = []
    by_class: dict[str, list[Detection]] = {}
    for det in detections:
        by_class.setdefault(det.class_name, []).append(det)
    for rows in by_class.values():
        rows = sorted(rows, key=lambda d: d.score, reverse=True)
        while rows:
            best = rows.pop(0)
            kept.append(best)
            rows = [row for row in rows if iou(best.bbox, row.bbox) <= iou_threshold]
    return sorted(kept, key=lambda d: d.score, reverse=True)


def wbf(detections: list[Detection], *, iou_threshold: float = 0.5) -> list[Detection]:
    """加权框融合：同簇按置信度加权平均（不是简单挑最高分）。"""
    by_class: dict[str, list[Detection]] = {}
    for det in detections:
        by_class.setdefault(det.class_name, []).append(det)
    out: list[Detection] = []
    for class_name, rows in by_class.items():
        rows = sorted(rows, key=lambda d: d.score, reverse=True)
        while rows:
            seed = rows.pop(0)
            cluster = [seed]
            rest: list[Detection] = []
            for row in rows:
                (cluster if iou(seed.bbox, row.bbox) > iou_threshold else rest).append(row)
            rows = rest
            total = sum(max(1e-6, det.score) for det in cluster)
            fused = [sum(det.bbox[idx] * max(1e-6, det.score) for det in cluster) / total
                     for idx in range(4)]
            out.append(Detection(class_name=class_name, bbox=fused,
                                 score=max(det.score for det in cluster),
                                 tile_id="+".join(sorted({det.tile_id for det in cluster})),
                                 geo=cluster[0].geo))
    return sorted(out, key=lambda d: d.score, reverse=True)


def union_merge(detections: list[Detection], *, iou_threshold: float = 0.2) -> list[Detection]:
    """跨 tile 片段融合：同一目标的框常常被 tile 边界切成两半。

    对同类别、IoU ≥ 阈值的框取**并集**（不是平均、不是择一），保留最高分。
    与 NMS 的区别：NMS 会丢掉被切开的那一半，导致坐标误差随 tile 尺寸放大。
    """
    by_class: dict[str, list[Detection]] = {}
    for det in detections:
        by_class.setdefault(det.class_name, []).append(det)
    out: list[Detection] = []
    for class_name, rows in by_class.items():
        rows = sorted(rows, key=lambda d: d.score, reverse=True)
        while rows:
            seed = rows.pop(0)
            cluster = [seed]
            rest: list[Detection] = []
            for row in rows:
                (cluster if iou(seed.bbox, row.bbox) >= iou_threshold else rest).append(row)
            rows = rest
            bbox = [min(d.bbox[0] for d in cluster), min(d.bbox[1] for d in cluster),
                    max(d.bbox[2] for d in cluster), max(d.bbox[3] for d in cluster)]
            out.append(Detection(class_name=class_name, bbox=bbox,
                                 score=max(d.score for d in cluster),
                                 tile_id="+".join(sorted({d.tile_id for d in cluster if d.tile_id})),
                                 geo=cluster[0].geo))
    return sorted(out, key=lambda d: d.score, reverse=True)


def merge_detections(detections: list[Detection], *, method: str = "union",
                     iou_threshold: float | None = None) -> list[Detection]:
    if method not in ("nms", "wbf", "union"):
        raise ValueError(f"unknown merge method: {method}")
    if method == "union":
        return union_merge(detections, iou_threshold=iod(iou_threshold, 0.2))
    return (wbf if method == "wbf" else nms)(
        detections, iou_threshold=iod(iou_threshold, 0.5))


def iod(value: float | None, fallback: float) -> float:
    return fallback if value is None else float(value)
