"""T071：跨源 ReID 候选（外观相似 + 时空可达 → 只给候选，不确认身份）。"""

from __future__ import annotations

import json

import pytest

from panoptes.agent.loop.camera_topology import (
    CameraEdge,
    CameraTopology,
    measured_offset,
    reid_candidates,
)


def _topology() -> CameraTopology:
    return CameraTopology(
        cameras=["camA", "camB"],
        edges=[CameraEdge("camA", "camB", min_pass_s=5.0, max_pass_s=60.0)],
    )


def _appearance(camera: str, track: str, t0: float, t1: float, embedding,
                evidence=()) -> dict:
    return {"camera_id": camera, "track_id": track, "t_start": t0, "t_end": t1,
            "embedding": embedding, "evidence": list(evidence)}


def test_cross_camera_candidate_is_candidate_only() -> None:
    result = reid_candidates([
        _appearance("camA", "a1", 10.0, 12.0, [1.0, 0.0, 0.0], ["frame:a10"]),
        _appearance("camB", "b1", 20.0, 22.0, [0.9, 0.1, 0.0], ["frame:b20"]),
    ], topology=_topology())
    assert result["available"] is True
    assert result["candidate_only"] is True and result["identity_claim"] is False
    assert result["count"] == 1
    candidate = result["candidates"][0]
    assert candidate["candidate_only"] is True and candidate["identity_claim"] is False
    assert candidate["requires_human_review"] is True
    assert candidate["score_kind"] == "cosine_similarity"
    assert candidate["similarity"] > 0.99
    assert 0.0 < candidate["score"] <= 1.0
    assert candidate["from"]["camera_id"] == "camA"
    assert candidate["to"]["camera_id"] == "camB"
    assert candidate["time_gap_s"] == 8.0
    assert candidate["temporal_relation"] == "after"
    assert candidate["reachability"]["verdict"] in ("possible", "unknown")
    assert candidate["evidence"] == ["frame:a10", "frame:b20"]
    assert "仅候选" in candidate["reason_zh"]
    assert "identity is not confirmed" in candidate["reason_en"]
    assert json.loads(json.dumps(result))["candidate_only"] is True


def test_same_camera_pairs_are_not_cross_source_candidates() -> None:
    result = reid_candidates([
        _appearance("camA", "a1", 0.0, 1.0, [1.0, 0.0]),
        _appearance("camA", "a2", 5.0, 6.0, [1.0, 0.0]),
    ])
    assert result["available"] is True
    assert result["count"] == 0 and result["candidates"] == []


def test_missing_embeddings_are_unavailable_not_dissimilar() -> None:
    result = reid_candidates([
        _appearance("camA", "a1", 0.0, 1.0, None),
        _appearance("camB", "b1", 2.0, 3.0, None),
    ])
    assert result["available"] is False
    assert result["reason_code"] == "no_appearance_embeddings"
    assert result["candidates"] == []
    assert len(result["skipped"]) == 2
    assert all(item["reason_code"] == "missing_embedding" for item in result["skipped"])
    assert "不等于没有关联" in result["reason_zh"]
    assert "not evidence of no link" in result["reason_en"]


def test_embedding_dimension_mismatch_is_skipped_not_dissimilar() -> None:
    result = reid_candidates([
        _appearance("camA", "a1", 0.0, 1.0, [1.0, 0.0, 0.0]),
        _appearance("camB", "b1", 2.0, 3.0, [1.0, 0.0]),
    ])
    assert result["available"] is True and result["count"] == 0
    assert result["skipped"][-1]["reason_code"] == "embedding_unusable"
    assert "不是“不像”" in result["skipped"][-1]["reason_zh"]


def test_topology_rejects_physically_impossible_pair() -> None:
    # camA 10–12s，camB 13–15s：间隔 1s，短于最短通行 5s（容差 2s）→ 排除
    result = reid_candidates([
        _appearance("camA", "a1", 10.0, 12.0, [1.0, 0.0]),
        _appearance("camB", "b1", 13.0, 15.0, [1.0, 0.0]),
    ], topology=_topology(),
        offsets={("camA", "camB"): measured_offset(0, 0, confidence=1.0, window_ms=0.0)})
    assert result["count"] == 0
    assert len(result["excluded"]) == 1
    excluded = result["excluded"][0]
    assert excluded["reason_code"] == "too_fast"
    assert excluded["reachability"]["verdict"] == "rejected"
    assert "物理上不可能" in excluded["reason_zh"]


def test_unknown_offset_does_not_hard_reject() -> None:
    # 同样 1s 间隔，但偏移未知 → 窗口扩大为不确定，不能硬断"不可能"
    result = reid_candidates([
        _appearance("camA", "a1", 10.0, 12.0, [1.0, 0.0]),
        _appearance("camB", "b1", 13.0, 15.0, [1.0, 0.0]),
    ], topology=_topology())
    assert result["count"] == 1 and len(result["excluded"]) == 0
    candidate = result["candidates"][0]
    assert candidate["offset"]["unknown"] is True
    assert candidate["reachability"]["verdict"] == "unknown"
    assert candidate["reachability"]["reason_code"] == "boundary_uncertain"
    assert candidate["requires_human_review"] is True


def test_similarity_floor_and_top_k() -> None:
    appearances = [
        _appearance("camA", "a1", 0.0, 1.0, [1.0, 0.0, 0.0]),
        _appearance("camB", "b1", 10.0, 11.0, [1.0, 0.0, 0.0]),  # 1.0
        _appearance("camB", "b2", 20.0, 21.0, [0.0, 1.0, 0.0]),  # 0.0（低于门槛）
        _appearance("camB", "b3", 30.0, 31.0, [0.8, 0.2, 0.0]),  # ~0.97
    ]
    result = reid_candidates(appearances, min_similarity=0.6, top_k=1)
    assert result["count"] == 2  # 1.0 与 ~0.97 过门槛，0.0 被过滤
    assert len(result["candidates"]) == 1
    assert result["candidates"][0]["to"]["track_id"] == "b1"
    assert result["truncated"] is True
    # 低于门槛的进 skipped（“不作候选”不是“不像”）
    skipped_codes = {item["reason_code"] for item in result["skipped"]}
    assert "below_similarity_floor" in skipped_codes


def test_reverse_direction_offset_is_derived_by_negation() -> None:
    result = reid_candidates([
        _appearance("camA", "a1", 30.0, 31.0, [1.0, 0.0]),
        _appearance("camB", "b1", 20.0, 21.0, [1.0, 0.0]),
    ], offsets={("camA", "camB"): measured_offset(0, 0, confidence=0.9, window_ms=100.0)})
    candidate = result["candidates"][0]
    assert candidate["from"]["camera_id"] == "camB"  # 时间更早者在前
    assert candidate["to"]["camera_id"] == "camA"
    assert "reversed" in candidate["offset"]["basis"]


def test_reid_validation_and_determinism() -> None:
    with pytest.raises(ValueError):
        reid_candidates([{"camera_id": "camA"}] * 2)  # 缺 t_start/t_end
    with pytest.raises(ValueError):
        reid_candidates([_appearance("camA", "a", 0, 1, [1.0])], min_similarity=2.0)
    appearances = [
        _appearance("camA", "a1", 0.0, 1.0, [1.0, 0.0]),
        _appearance("camB", "b1", 10.0, 11.0, [0.9, 0.1]),
        _appearance("camB", "b2", 20.0, 21.0, [0.8, 0.2]),
    ]
    first = reid_candidates(appearances)
    second = reid_candidates(list(reversed(appearances)))
    assert [(row["from"]["track_id"], row["to"]["track_id"], row["similarity"])
            for row in first["candidates"]] == [
        (row["from"]["track_id"], row["to"]["track_id"], row["similarity"])
        for row in second["candidates"]]
