"""感知与测量包（spec 008）。

设计边界：

- **零 token**：本包不导入 LLM 客户端，不读凭证；
- **不写领域词**：相机模式/类别/阈值由场景包注入；
- **诚实降级**：模型缺失/标定失败/掩码退化都返回显式状态，不返回"未检出"。

模块：
- `types`：契约数据模型（轨迹/标定/测量证据）
- `manifest`：模型清单与许可白名单
- `scene`：确定性场景路由
- `detector`：D-FINE ONNX / YOLOX 兜底
- `mot`：ByteTrack 风格跟踪
- `geometry`：单应、尺度-TTC、TTC/PET
- `contact`：掩码接触扫描与碰撞后证据
- `features` / `decision`：逐对特征与确定性判定
- `roi`：原生像素裁片
- `engine`：把一个候选窗跑成轨迹+测量+判定
"""

from __future__ import annotations

__all__ = [
    "contact",
    "decision",
    "detector",
    "engine",
    "features",
    "geometry",
    "manifest",
    "mot",
    "pose",
    "roi",
    "scene",
    "types",
]
