"""T070：跨源时钟偏移 + 相机拓扑/通行时间门控（合成，不读视频/不调模型）。"""

from __future__ import annotations

import json

import pytest

from panoptes.agent.loop.camera_topology import (
    DEFAULT_UNKNOWN_OFFSET_WINDOW_MS,
    CameraEdge,
    CameraTopology,
    ClockOffset,
    measured_offset,
    offset_from,
    unknown_offset,
)


def _topology() -> CameraTopology:
    return CameraTopology(
        cameras=["camA", "camB"],
        edges=[CameraEdge("camA", "camB", min_pass_s=5.0, max_pass_s=30.0)],
    )


# -- 时钟偏移 ----------------------------------------------------------

def test_measured_offset_and_unknown_offset() -> None:
    offset = measured_offset(1000.0, 1400.0, confidence=0.9, window_ms=250.0)
    assert offset.offset_ms == 400.0 and offset.offset_s == 0.4
    assert offset.confidence == 0.9 and offset.unknown is False
    assert offset.source == "measured" and offset.window_ms == 250.0
    assert "锚点实测" in offset.note_zh and offset.note_en

    unknown = unknown_offset()
    assert unknown.offset_ms is None and unknown.offset_s == 0.0
    assert unknown.confidence == 0.0 and unknown.unknown is True
    assert unknown.window_ms == DEFAULT_UNKNOWN_OFFSET_WINDOW_MS
    assert unknown.source == "unknown"
    assert "不能当成已对齐" in unknown.note_zh
    assert json.loads(json.dumps(unknown.to_dict()))["unknown"] is True


def test_offset_validation_and_mapping_coercion() -> None:
    with pytest.raises(ValueError):
        measured_offset(0, 100, confidence=1.5)
    with pytest.raises(ValueError):
        measured_offset(0, 100, window_ms=-1)
    with pytest.raises(ValueError):  # 未知偏移不能带非零置信
        ClockOffset(offset_ms=None, confidence=0.7)
    with pytest.raises(ValueError):
        offset_from(400.0)  # 只给数值不带置信/窗口 → 过度自信，拒绝
    mapped = offset_from({"offset_ms": 250.0, "confidence": 0.8, "window_ms": 100.0})
    assert mapped.offset_ms == 250.0 and mapped.confidence == 0.8
    assert offset_from(None).unknown is True
    assert offset_from({"offset_ms": None}).unknown is True


# -- 拓扑 --------------------------------------------------------------

def test_topology_edges_and_serialization() -> None:
    topology = _topology()
    assert topology.cameras == ("camA", "camB")
    assert topology.edge("camA", "camB").min_pass_s == 5.0
    assert topology.edge("camB", "camA") is None  # 不自动镜像：单向拓扑必须显式
    payload = topology.to_dict()
    assert payload["method"] == "camera_topology.v1"
    assert payload["edges"][0]["to_camera"] == "camB"
    with pytest.raises(ValueError):
        CameraEdge("camA", "camA", min_pass_s=1.0)
    with pytest.raises(ValueError):
        CameraEdge("camA", "camB", min_pass_s=10.0, max_pass_s=5.0)
    with pytest.raises(ValueError):
        CameraEdge("camA", "camB", min_pass_s=-1.0)


# -- 门控 --------------------------------------------------------------

def test_reachability_possible_within_pass_time() -> None:
    result = _topology().reachability(
        "camA", "camB", t_from_s=10.0, t_to_s=20.0,
        offset=measured_offset(0.0, 0.0, confidence=0.9, window_ms=500.0))
    assert result["verdict"] == "possible"
    assert result["reason_code"] == "within_pass_time"
    assert result["elapsed_s"] == 10.0 and result["elapsed_aligned_s"] == 10.0
    assert result["confidence"] == 0.8  # min(边置信 0.8, 偏移置信 0.9)
    trace = " ".join(result["trace"])
    assert "offset:measured" in trace and "edge:camA->camB" in trace
    assert "allowed" in trace
    assert "不表示同一目标" in result["reason_zh"]
    assert json.loads(json.dumps(result))["verdict"] == "possible"


def test_reachability_rejects_too_fast_and_too_slow() -> None:
    topology = _topology()
    exact = measured_offset(0.0, 0.0, confidence=1.0, window_ms=0.0)
    too_fast = topology.reachability("camA", "camB", t_from_s=10.0, t_to_s=11.0,
                                     offset=exact)
    assert too_fast["verdict"] == "rejected" and too_fast["reason_code"] == "too_fast"
    assert "物理上不可能" in too_fast["reason_zh"]
    assert "physically impossible" in too_fast["reason_en"]
    too_slow_edge = CameraTopology(cameras=["camA", "camB"],
                                   edges=[CameraEdge("camA", "camB", 1.0, 10.0)])
    too_slow = too_slow_edge.reachability("camA", "camB", t_from_s=10.0, t_to_s=40.0,
                                          offset=exact)
    assert too_slow["verdict"] == "rejected" and too_slow["reason_code"] == "too_slow"


def test_unknown_offset_widens_window_instead_of_hard_reject() -> None:
    topology = _topology()
    # 已知无偏移时 1s 会被判 too_fast（最短通行 5s，容差 2s）
    exact = measured_offset(0.0, 0.0, confidence=1.0, window_ms=0.0)
    assert topology.reachability("camA", "camB", t_from_s=10.0, t_to_s=11.0,
                                 offset=exact)["verdict"] == "rejected"
    # 未知偏移 ±60s：窗口盖住通行边界 → 不确定（不是"不可能"），confidence=0
    widened = topology.reachability("camA", "camB", t_from_s=10.0, t_to_s=11.0)
    assert widened["verdict"] == "unknown"
    assert widened["reason_code"] == "boundary_uncertain"
    assert widened["window_s"]["low"] < 0 < widened["window_s"]["high"]
    assert widened["confidence"] == 0.0
    assert widened["offset"]["unknown"] is True
    # 即使按最宽窗口也过慢 → 仍然可以拒绝（不确定不等于永远不拒绝）
    definitely_late = topology.reachability("camA", "camB", t_from_s=0.0,
                                            t_to_s=200.0)
    assert definitely_late["verdict"] == "rejected"
    assert definitely_late["reason_code"] == "too_slow"


def test_no_topology_edge_is_unknown_not_impossible() -> None:
    result = CameraTopology(cameras=["camA", "camB"]).reachability(
        "camA", "camB", t_from_s=0.0, t_to_s=10.0)
    assert result["verdict"] == "unknown" and result["reason_code"] == "no_topology_edge"
    assert "缺拓扑不等于不可能" in result["note_zh"]
    assert "missing topology is not impossibility" in result["note_en"]
    assert result["edge"] is None and result["confidence"] == 0.0


def test_relay_window_expands_with_unknown_offset() -> None:
    topology = _topology()
    known = topology.relay_window(
        "camA", "camB", t_from_s=10.0,
        offset=measured_offset(0.0, 0.0, confidence=0.9, window_ms=500.0))
    assert known["available"] is True
    assert known["window"]["t_start"] == pytest.approx(12.5, abs=1e-6)  # 10+5-2-0.5
    assert known["window"]["t_end"] == pytest.approx(42.5, abs=1e-6)  # 10+30+2+0.5

    unknown = topology.relay_window("camA", "camB", t_from_s=10.0)
    assert unknown["window"]["t_start"] == 0.0  # 夹到 0，不出现负时刻
    assert unknown["window"]["t_end"] == pytest.approx(102.0, abs=1e-6)
    assert unknown["offset"]["unknown"] is True

    missing = CameraTopology(cameras=["camA", "camB"]).relay_window(
        "camA", "camB", t_from_s=1.0)
    assert missing["available"] is False
    assert missing["reason_code"] == "no_topology_edge"
    assert missing["window"] is None


def test_reachability_requires_time_inputs() -> None:
    with pytest.raises(ValueError):
        _topology().reachability("camA", "camB")
    with pytest.raises(ValueError):
        _topology().reachability("camA", "camB", elapsed_s="soon")
