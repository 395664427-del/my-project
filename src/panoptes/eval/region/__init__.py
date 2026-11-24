"""055 区域多路联合勘查评测（US7）：独立 GT 登记 + provisional 门禁。"""

from .gt_registry import GTRegistry, GTSlot, load_registry
from .score import score_region_fusion

__all__ = ["GTRegistry", "GTSlot", "load_registry", "score_region_fusion"]
