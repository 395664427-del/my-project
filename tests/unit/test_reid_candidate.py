"""T050（055 US6 / FR-025）：跨源外观候选——恒候选，非身份。

覆盖 ``reid_compare`` 跨源投影 ``_cross_source_reid_payload``（复用
``camera_topology.reid_candidates``，语义不改）：

- ``candidate_only=True / identity_claim=False / calibrated=False``（顶层与逐候选）；
- 缺向量 → ``skipped``（``missing_embedding`` / ``embedding_unusable``），**不当"不像"**；
- 拓扑 rejected → ``excluded``；
- 低于 0.6 门槛 → ``skipped``（``below_similarity_floor``）；
- 同机位对跳过（交给单路跟踪）。

宪法 III：禁生物特征身份结论；omni_v1 非 re-ID 空间，余弦未标定须如实声明。
"""

from __future__ import annotations

from panoptes.agent.agent_runtime import _cross_source_reid_payload
from panoptes.agent.loop.camera_topology import CameraEdge, CameraTopology


def _topology() -> CameraTopology:
    return CameraTopology(
        cameras=["camA", "camB"],
        edges=[CameraEdge("camA", "camB", min_pass_s=5.0, max_pass_s=60.0)],
    )


def _app(camera: str, track: str, t0: float, t1: float, embedding, evidence=()) -> dict:
    return {"camera_id": camera, "track_id": track, "t_start": t0, "t_end": t1,
            "embedding": embedding, "evidence": list(evidence)}


def test_candidate_is_candidate_only_and_uncalibrated() -> None:
    res = _cross_source_reid_payload([
        _app("camA", "a1", 10.0, 12.0, [1.0, 0.0, 0.0], ["frame:a10"]),
        _app("camB", "b1", 20.0, 22.0, [0.9, 0.1, 0.0], ["frame:b20"]),
    ], topology=_topology())
    assert res["available"] is True
    assert res["candidate_only"] is True
    assert res["identity_claim"] is False
    assert res["calibrated"] is False
    assert res["requires_human_review"] is True
    assert res["identity_claim_prohibited"] is True
    assert res["count"] == 1
    cand = res["candidates"][0]
    assert cand["candidate_only"] is True and cand["identity_claim"] is False
    assert cand["requires_human_review"] is True and cand["calibrated"] is False
    # 分数是余弦相似度，不是概率/身份。
    assert cand["score_kind"] == "cosine_similarity"
    assert res["declaration_zh"] and res["declaration_en"]


def test_missing_embedding_is_skipped_not_dissimilar() -> None:
    # 少于 2 条可用向量：无法产生候选，如实 skipped，而不是"没有关联/不像"。
    res = _cross_source_reid_payload([
        _app("camA", "a1", 10.0, 12.0, None),
        _app("camB", "b1", 20.0, 22.0, [1.0, 0.0, 0.0]),
    ])
    assert res["available"] is False
    assert res["candidate_only"] is True and res["identity_claim"] is False
    assert res["calibrated"] is False
    assert res["count"] == 0
    assert res["reason_code"] == "no_appearance_embeddings"
    assert res["skipped"] and all(s["reason_code"] == "missing_embedding" for s in res["skipped"])


def test_dimension_mismatch_is_embedding_unusable() -> None:
    res = _cross_source_reid_payload([
        _app("camA", "a1", 10.0, 12.0, [1.0, 0.0, 0.0]),
        _app("camB", "b1", 20.0, 22.0, [1.0, 0.0]),  # 维度不符
    ], topology=_topology())
    assert res["available"] is True
    assert res["count"] == 0 and res["candidates"] == []
    assert any(s["reason_code"] == "embedding_unusable" for s in res["skipped"])


def test_topology_rejected_is_excluded() -> None:
    # 间隔 198s 远超通行上限 60s → 物理不可达 → excluded（不是候选）。
    res = _cross_source_reid_payload([
        _app("camA", "a1", 0.0, 2.0, [1.0, 0.0, 0.0]),
        _app("camB", "b1", 200.0, 202.0, [1.0, 0.0, 0.0]),
    ], topology=_topology())
    assert res["count"] == 0 and res["candidates"] == []
    assert len(res["excluded"]) == 1
    assert res["excluded"][0]["reachability"]["verdict"] == "rejected"


def test_below_similarity_floor_is_skipped() -> None:
    # 正交向量余弦 0 < 0.6 → skipped（below_similarity_floor），不作候选也不是"不像"。
    res = _cross_source_reid_payload([
        _app("camA", "a1", 10.0, 12.0, [1.0, 0.0, 0.0]),
        _app("camB", "b1", 20.0, 22.0, [0.0, 1.0, 0.0]),
    ], topology=_topology())
    assert res["count"] == 0 and res["candidates"] == []
    assert any(s["reason_code"] == "below_similarity_floor" for s in res["skipped"])


def test_same_camera_pair_is_skipped() -> None:
    # 同机位交给单路跟踪：不产生跨源候选，也不进 skipped/excluded。
    res = _cross_source_reid_payload([
        _app("camA", "a1", 10.0, 12.0, [1.0, 0.0, 0.0]),
        _app("camA", "a2", 20.0, 22.0, [1.0, 0.0, 0.0]),
    ], topology=_topology())
    assert res["available"] is True
    assert res["count"] == 0
    assert res["candidates"] == [] and res["excluded"] == [] and res["skipped"] == []


def test_invalid_floor_fails_closed() -> None:
    import pytest

    with pytest.raises(ValueError):
        _cross_source_reid_payload([
            _app("camA", "a1", 0.0, 1.0, [1.0, 0.0]),
            _app("camB", "b1", 2.0, 3.0, [1.0, 0.0]),
        ], min_similarity=1.5)
