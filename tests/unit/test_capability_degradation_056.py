"""056 T027：容器降级项 100% 经能力目录声明含原因，不伪造"未检出"/可用。"""

from __future__ import annotations

from panoptes.capabilities import catalog


def test_no_weights_detector_degraded_with_reason_not_ready():
    item = {"capability_id": "detector.yolox", "kind": "detector", "health": "unavailable",
            "version": "yolox_s", "deployment": ["central"], "tasks": ["detect"]}
    p = catalog.project(item, deployment="central")
    assert p["quality"]["status"] == "unknown"
    assert p["unknown_reason"] == "no_weights"  # 容器排除 torch/权重 → 结构化缺口


def test_embedding_unavailable_reason():
    item = {"capability_id": "embed.omni", "kind": "embedding", "health": "unknown",
            "deployment": ["central"], "tasks": ["embed"]}
    p = catalog.project(item, deployment="central")
    assert p["unknown_reason"] == "no_weights"
    assert p["quality"]["status"] != "measured"  # 未实测绝不冒充 measured


def test_edge_profile_unavailable_bilingual_reason():
    item = {"capability_id": "llm.strong", "kind": "llm", "health": "ok",
            "deployment": ["central"], "tasks": ["adjudicate"]}
    p = catalog.project(item, deployment="edge")
    assert p["applicable"] is False
    assert p["unavailable_reason"]["zh"] and p["unavailable_reason"]["en"]


def test_unmeasured_never_reported_as_negative_detection():
    # 目录是只读投影：不可用是结构化缺口，不是阴性检出
    item = {"capability_id": "ocr.frame", "kind": "ocr", "health": "unavailable",
            "deployment": ["central"], "tasks": ["ocr"]}
    p = catalog.project(item, deployment="central")
    assert p["unknown_reason"] in catalog.UNKNOWN_REASONS
    assert "quality" in p and p["quality"]["status"] == "unknown"
