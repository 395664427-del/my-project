"""055 US7 T058：三臂融合对照结构计数（provisional，非准确率）。"""

from __future__ import annotations

from panoptes.eval.region.compare import build_fusion_comparison


def test_three_arm_structural_counts_provisional() -> None:
    fusion_result = {
        "fused_events": [
            {"fused_event_id": "f1", "independent_corroboration_count": 2},
        ],
        "independent_events_kept": ["e3"],
    }
    per_source = {"camA": ["e1", "e2"], "camB": ["e1dup", "e3"]}
    out = build_fusion_comparison(fusion_result, per_source)
    assert out["provisional"] is True and out["quality_conclusion"] is None
    arms = out["arms"]
    assert arms["no_fusion_naive"]["event_count"] == 4
    assert arms["per_source_independent"]["event_count"] == 4
    assert arms["region_fusion"]["event_count"] == 2  # 1 fused + 1 kept
    assert arms["region_fusion"]["dedup_merged_away"] == 2
    assert arms["region_fusion"]["independent_corroboration_total"] == 2
    assert out["notes_zh"] and out["notes_en"]


def test_empty_inputs_no_fabrication() -> None:
    out = build_fusion_comparison({}, {})
    assert out["arms"]["region_fusion"]["event_count"] == 0
    assert out["arms"]["no_fusion_naive"]["event_count"] == 0
    assert out["quality_conclusion"] is None
