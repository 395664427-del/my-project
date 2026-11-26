"""055 US7 T058：区域融合 vs 逐源独立 vs 无融合 三臂对照（结构计数，provisional）。

复用融合归约器输出构建对照表：A 区域融合（去重+独立性门控）、B 逐源独立（不跨源合并）、
C 无融合朴素拼接（不去重）。**只产结构计数，不产准确率**——事件级 P/R/去重正确率须独立
GT 就绪后由 score 门禁放行（宪法 VI）；本对照恒 provisional，quality_conclusion=null。
"""

from __future__ import annotations

from typing import Any


def build_fusion_comparison(fusion_result: dict[str, Any],
                            per_source_events: dict[str, list]) -> dict[str, Any]:
    """三臂结构对照。

    ``fusion_result``：fuse_region_events 输出（fused_events/independent_events_kept）。
    ``per_source_events``：source_id -> 该源原始事件列表（测量+语义）。
    返回 ``{provisional: True, quality_conclusion: None, arms: {...}, notes_zh/en}``。
    """
    fused = list(fusion_result.get("fused_events") or ())
    independent_kept = list(fusion_result.get("independent_events_kept") or ())
    raw_total = sum(len(v or ()) for v in per_source_events.values())
    per_source_total = raw_total  # B 臂：逐源独立，不跨源合并
    fused_total = len(fused) + len(independent_kept)
    merged_away = max(0, raw_total - fused_total)
    arms = {
        "region_fusion": {
            "event_count": fused_total,
            "fused_multi_camera": len(fused),
            "independent_kept": len(independent_kept),
            "dedup_merged_away": merged_away,
            "independent_corroboration_total": sum(
                int(e.get("independent_corroboration_count") or 0) for e in fused),
        },
        "per_source_independent": {
            "event_count": per_source_total,
            "cross_source_merge": False,
        },
        "no_fusion_naive": {
            "event_count": raw_total,
            "dedup": False,
        },
    }
    return {
        "provisional": True,
        "quality_conclusion": None,
        "arms": arms,
        "notes_zh": [
            "结构计数对照，非准确率结论；事件级 P/R/去重正确率待独立 GT（score 门禁）。",
            "无融合朴素拼接不去重，事件数≥逐源独立≥区域融合（合并去重）。",
        ],
        "notes_en": [
            "Structural count comparison, not accuracy; event P/R/dedup correctness await independent GT.",
            "Naive concat does not dedup; counts: no_fusion >= per_source >= region_fusion.",
        ],
    }
