"""坐标：仿射应用与"有没有地理坐标"的判定。

v1 **不做重投影**：`affine` 或 `crs` 任一缺失时 `geo` 必须是 null。
伪造一个地理坐标比不给更糟——它会被下游当成可比数据进行跨图分析（FR-067）。
"""

from __future__ import annotations


def apply_affine(affine: list[float], x: float, y: float) -> tuple[float, float]:
    if len(affine) != 6:
        raise ValueError("affine must be [a,b,c,d,e,f]")
    a, b, c, d, e, f = (float(v) for v in affine)
    return (a * x + b * y + c, d * x + e * y + f)


def pixel_to_geo(*, affine: list[float] | None, crs: str | None, x: float,
                 y: float) -> dict | None:
    if not affine or not crs:
        return None
    origin_x, origin_y = apply_affine(affine, x, y)
    return {"origin_x": origin_x, "origin_y": origin_y, "crs": crs,
            "pixel_size_x": abs(float(affine[0])) if affine[0] else None,
            "pixel_size_y": abs(float(affine[4])) if affine[4] else None}


def geo_available(affine: list[float] | None, crs: str | None) -> bool:
    return bool(affine) and bool(crs)


def unavailable_reason(affine: list[float] | None, crs: str | None) -> str:
    if not affine and not crs:
        return "missing_affine_and_crs"
    if not affine:
        return "missing_affine"
    if not crs:
        return "missing_crs"
    return ""


def bbox_to_parent(bbox: list[float], *, x: int, y: int) -> list[float]:
    """tile 内像素框 → 父图像素框（不做任何缩放）。"""
    return [float(bbox[0]) + x, float(bbox[1]) + y,
            float(bbox[2]) + x, float(bbox[3]) + y]


def bbox_to_geo(bbox: list[float], *, affine: list[float] | None,
                crs: str | None) -> list[dict] | None:
    if not affine or not crs:
        return None
    corners = [(bbox[0], bbox[1]), (bbox[2], bbox[3])]
    return [pixel_to_geo(affine=affine, crs=crs, x=x, y=y) for x, y in corners]
