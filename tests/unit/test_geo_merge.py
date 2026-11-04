"""父图坐标合并：NMS/WBF/并集、跨 tile 去重、geo 仅在仿射+CRS 齐全时给出。"""

from __future__ import annotations

from panoptes.geo.crs import bbox_to_geo, pixel_to_geo, unavailable_reason
from panoptes.geo.merge import Detection, iou, merge_detections, to_parent, union_merge


def test_to_parent_offsets_each_tile():
    rows = [Detection("object", [10.0, 10.0, 20.0, 20.0], 0.9, "t0"),
            Detection("object", [0.0, 0.0, 5.0, 5.0], 0.8, "t1")]
    parent = to_parent(rows, {"t0": (100, 50), "t1": (0, 0)})
    assert parent[0].bbox == [110.0, 60.0, 120.0, 70.0]
    assert parent[1].bbox == [0.0, 0.0, 5.0, 5.0]


def test_union_merges_tile_fragments_into_full_extent():
    fragments = [Detection("object", [0.0, 0.0, 68.0, 99.0], 0.9, "t0"),
                 Detection("object", [0.0, 0.0, 200.0, 99.0], 0.9, "t1")]
    merged = merge_detections(fragments, method="union")
    assert len(merged) == 1
    assert merged[0].bbox == [0.0, 0.0, 200.0, 99.0]


def test_nms_drops_duplicate_above_threshold():
    rows = [Detection("object", [0, 0, 100, 100], 0.9, "t0"),
            Detection("object", [2, 2, 98, 98], 0.8, "t1"),
            Detection("object", [300, 300, 400, 400], 0.7, "t2")]
    kept = merge_detections(rows, method="nms", iou_threshold=0.5)
    assert len(kept) == 2


def test_wbf_keeps_separate_objects():
    rows = [Detection("object", [0, 0, 10, 10], 0.9, "t0"),
            Detection("object", [50, 50, 60, 60], 0.8, "t1")]
    assert len(merge_detections(rows, method="wbf")) == 2


def test_iou_bounds():
    assert iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0


def test_geo_requires_affine_and_crs():
    affine = [0.5, 0.0, 500000.0, 0.0, -0.5, 3500000.0]
    assert pixel_to_geo(affine=affine, crs="EPSG:32650", x=10, y=20)["crs"] == "EPSG:32650"
    assert pixel_to_geo(affine=affine, crs=None, x=10, y=20) is None
    assert pixel_to_geo(affine=None, crs="EPSG:32650", x=10, y=20) is None
    assert unavailable_reason(None, None) == "missing_affine_and_crs"
    assert unavailable_reason(affine, None) == "missing_crs"
    assert bbox_to_geo([0, 0, 1, 1], affine=affine, crs=None) is None


def test_union_does_not_merge_distant_objects():
    rows = [Detection("object", [0, 0, 10, 10], 0.9, "t0"),
            Detection("object", [500, 500, 510, 510], 0.8, "t1")]
    assert len(union_merge(rows)) == 2
