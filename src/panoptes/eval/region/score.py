"""055 US7 T060：区域融合评测的 provisional 纪律门禁（宪法 VI）。

GT 采标完成前所有准确率指标一律 ``provisional``，无达标宣称；自产 gold 只作回归。
本模块不做真实指标计算（待独立 GT 就绪）；只强制门禁：任何评分调用必须先过
``GTRegistry.certification``，未认证则拒绝产出认证分数，如实返回 provisional。
"""

from __future__ import annotations

from typing import Any

from .gt_registry import GTRegistry


def score_region_fusion(registry: GTRegistry, *, kind: str = "event",
                        gold_origin: str = "human_raw_media") -> dict[str, Any]:
    """区域融合评分门禁。

    - ``gold_origin`` 必须独立（``human_raw_media``）；自产（``system_output``）只作回归，
      不得用于对外准确率声明（宪法 VI gold 必须独立）。
    - GT 未认证（blocked/underpowered）→ 返回 ``provisional=True, certified=False,
      metrics=None``，绝不产出达标分数。
    - 认证通过才允许后续真实指标计算（本骨架返回 ``eligible=True`` 占位，真实比对
      待 GT 就绪后接入；不硬编码指标）。
    """
    if gold_origin != "human_raw_media":
        return {
            "provisional": True,
            "certified": False,
            "regression_only": True,
            "metrics": None,
            "reason_zh": "自产 gold 只作回归，不得用于对外准确率声明（gold 必须独立）。",
            "reason_en": "System-produced gold is regression-only; independent gold is required for accuracy claims.",
        }
    cert = registry.certification(kind)
    if not cert["certified"]:
        return {
            "provisional": True,
            "certified": False,
            "regression_only": False,
            "metrics": None,
            "blocked_count": cert["blocked_count"],
            "ready_count": cert["ready_count"],
            "reason_zh": "；".join(cert["reasons_zh"]) or "GT 未就绪，指标 provisional。",
            "reason_en": "; ".join(cert["reasons_en"]) or "GT not ready; metrics provisional.",
        }
    # GT 已认证：允许真实指标计算接入（此处不硬编码分数）。
    return {
        "provisional": False,
        "certified": True,
        "regression_only": False,
        "eligible": True,
        "metrics": None,  # 真实比对由后续评分器填充；本门禁只判定资格。
        "ready_count": cert["ready_count"],
        "reason_zh": "独立 GT 已就绪，可计算真实指标。",
        "reason_en": "Independent GT ready; real metrics may be computed.",
    }
