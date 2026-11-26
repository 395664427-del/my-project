"""055 US3/Polish T065：父上下文有界回归（SC-007）。

父侧只消费有界子案卷视图（build_dossier_view 条目上限），不随源数×时长线性膨胀；
原始帧/全量 WorkingSet 快照禁入父上下文（宪法 XI）。本测试以超量合成 WorkingSet 验证
投影上限恒定（8 源 × 超量假设/轨迹仍被截断到固定上限）。完整 N=8×30min ≥5 轮真实
网关场景待实跑（provisional）；本回归守的是有界投影机制本身。
"""

from __future__ import annotations

from panoptes.agent.session.runtime import build_dossier_view


def _oversized_working_set(n_sources: int = 8, n_hypotheses: int = 40) -> dict:
    return {
        "revision": 7,
        "fingerprints": [{"source_id": f"v{i}"} for i in range(n_sources)],
        "question_graph": {"questions": [
            {"question_id": f"q{i}", "status": "investigating",
             "text_zh": f"问题{i}", "text_en": f"Q{i}"} for i in range(30)
        ]},
        "hypothesis_set": {"hypotheses": [
            {"hypothesis_id": f"h{i}", "question_id": "q0", "status": "active",
             "statement_zh": f"假设{i}", "statement_en": f"H{i}"} for i in range(n_hypotheses)
        ]},
        "entity_graph": {"tracklets": [
            {"track_id": f"t{i}", "source_id": "v0",
             "points": [{"t": float(i), "bbox": [0, 0, 10, 10]}]} for i in range(60)
        ], "entities": [], "candidates": []},
    }


def test_dossier_view_hypotheses_bounded_regardless_of_input() -> None:
    view = build_dossier_view(_oversized_working_set(n_hypotheses=40), lang="zh")
    assert len(view["active_hypotheses"]) <= 6


def test_dossier_view_bounded_across_source_counts() -> None:
    # 源数从 2 增到 8，投影上限不随源数线性膨胀。
    sizes = []
    for n in (2, 4, 8):
        view = build_dossier_view(_oversized_working_set(n_sources=n), lang="zh")
        assert len(view["active_hypotheses"]) <= 6
        sizes.append(len(view.get("handles") or []))
    assert all(s <= 24 for s in sizes)  # 句柄有界（实体≤6+轨迹≤12 量级）


def test_dossier_view_no_raw_frames_or_full_snapshot() -> None:
    view = build_dossier_view(_oversized_working_set(), lang="zh")
    # 投影是有界摘要，不含原始帧字节/全量 coverage_cube 快照。
    assert "coverage_cube" not in view
    assert "raw_frames" not in view
    for hyp in view["active_hypotheses"]:
        assert "frames" not in hyp
