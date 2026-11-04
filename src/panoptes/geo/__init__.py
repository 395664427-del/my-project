"""确定性栅格原子包（016）。

只依赖 numpy / Pillow / OpenCV；**不依赖 agent / platform**，也不引入 rasterio/pyproj/GDAL。
v1 不做重投影：有仿射就输出地理坐标，没有就只输出父图像素坐标并声明不可比（FR-067）。
"""

from __future__ import annotations

__all__ = ["crs", "merge", "raster", "tiling"]
