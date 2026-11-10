"""T040：`track_window` 的身份连续性（033 · T036 · FR-017/018）。

纪律：

1. **断裂必须显式**：同一实体在窗口内消失再出现、或发生场景切换，都要落在
   ``breaks`` / ``scene_cuts`` 里；**不允许把两段拼成一条平滑轨迹**（缺帧不补框）。
2. **合并只给建议**：重复轨迹/碎片轨迹只进 ``merge_suggestions``（带规则与理由），
   跨场景切换的一律进 ``merge_rejected``；本工具不做自动合并。
3. **缺能力如实说**：没有检测器时 ``available=False`` + 双语原因，
   不返回空轨迹冒充"没有目标"；"检测器跑了但没检出"则是 available=True + 空结果。
"""

from __future__ import annotations

import numpy as np
import pytest

from panoptes.agent.tools import track as track_tool

#: 默认目标框（同位置重复检测 = 同一实体）。
BOX = (10.0, 10.0, 20.0, 20.0)


def _frames(
    n: int,
    *,
    levels: list[int] | None = None,
    width: int = 64,
    height: int = 64,
) -> list[np.ndarray]:
    """纯色帧序列；`levels` 给定时按帧指定灰度（用来制造场景切换）。"""
    return [
        np.full((height, width), levels[i] if levels else 0, dtype=np.uint8)
        for i in range(n)
    ]


def _det(
    bbox: tuple[float, float, float, float] = BOX,
    *,
    label: str = "car",
    confidence: float = 0.9,
) -> dict:
    return {"label": label, "confidence": confidence, "bbox": bbox}


# ---------------------------------------------------------------------------
# 1. 无检测器：available=False，不假造轨迹
# ---------------------------------------------------------------------------
def test_missing_detector_is_unavailable_not_an_empty_result() -> None:
    result = track_tool.track_window(_frames(3))
    assert result["available"] is False
    assert result["reason_code"] == "no_detector"
    assert result["reason"] and result["reason_en"]
    assert result["method"] == track_tool.METHOD == "perception.mot.v1"
    assert result["tracks"] == []
    assert result["boxes"] == [] and result["track_id"] is None
    assert result["merge_suggestions"] == [] and result["breaks"] == []

    no_frames = track_tool.track_window([])
    assert no_frames["available"] is False
    assert no_frames["reason_code"] == "no_frames"


def test_empty_detections_are_available_but_no_tracks_are_fabricated() -> None:
    """检测器跑了但一帧都没检出：这是"没有目标"，不是"跟踪不可用"。"""
    result = track_tool.track_window(
        _frames(3), detections=[[], [], []], fps=10.0, gmc=False,
    )
    assert result["available"] is True
    assert result["tracks"] == []
    assert result["track_id"] is None
    assert "轨迹" in result["note_zh"]


# ---------------------------------------------------------------------------
# 2. 同一实体的遮挡断档：一条轨迹 + 显式 break，缺帧不补框
# ---------------------------------------------------------------------------
def test_same_identity_occlusion_gap_is_a_break_not_stitched_boxes() -> None:
    detections = [[_det()], [_det()], [], [], [_det()], [_det()]]
    result = track_tool.track_window(
        _frames(6), detections=detections, fps=10.0, gmc=False,
    )
    assert result["available"] is True
    assert len(result["tracks"]) == 1, "同一实体出现短断档不得被拆成两条轨迹"
    track = result["tracks"][0]
    # 只有真实检测帧进 boxes：缺失帧（0.2s/0.3s）不补、不拼接。
    assert [box["t"] for box in track["boxes"]] == [0.0, 0.1, 0.4, 0.5]
    assert 0.0 < track["support"] < 1.0

    occlusion = [b for b in track["breaks"] if b["reason"] == "occlusion_gap"]
    assert len(occlusion) == 1
    brk = occlusion[0]
    assert brk["from_s"] == pytest.approx(0.1)
    assert brk["to_s"] == pytest.approx(0.4)
    assert brk["gap_s"] == pytest.approx(0.3)
    assert brk["at_s"] == pytest.approx(0.25)
    assert brk["reason_zh"] and brk["reason_en"]
    # 顶层 breaks 也带出这条断档（scope 区分窗口级与轨道级）。
    assert any(
        b["reason"] == "occlusion_gap" and b["scope"] == "track"
        for b in result["breaks"]
    )


# ---------------------------------------------------------------------------
# 3. 身份被切断（长断档 + 位置跳变）：两条轨迹 + 合并建议，但不自动合并
# ---------------------------------------------------------------------------
def test_split_identity_gets_a_merge_suggestion_but_is_not_merged() -> None:
    detections = [
        [_det((10.0, 10.0, 20.0, 20.0))],
        [_det((10.0, 10.0, 20.0, 20.0))],
        [], [], [], [],
        [_det((40.0, 10.0, 20.0, 20.0))],
        [_det((40.0, 10.0, 20.0, 20.0))],
    ]
    result = track_tool.track_window(
        _frames(8), detections=detections, fps=1.0, gmc=False,
    )
    assert result["available"] is True
    assert len(result["tracks"]) == 2, "断档 5s 且位置跳变：必须分成两条轨迹"
    first, second = sorted(result["tracks"], key=lambda trk: trk["t_start"])
    assert first["t_end"] == pytest.approx(1.0)
    assert second["t_start"] == pytest.approx(6.0)
    assert first["track_id"] != second["track_id"]

    # 两段之间（1.0–6.0s）没有任何桥接框：不是"拼接出来的平滑轨迹"。
    all_times = [box["t"] for trk in result["tracks"] for box in trk["boxes"]]
    assert not [t for t in all_times if 1.0 < t < 6.0]

    assert len(result["merge_suggestions"]) == 1
    suggestion = result["merge_suggestions"][0]
    assert suggestion["rule"] == "temporal_gap_proximity_v1"
    assert suggestion["gap_s"] == pytest.approx(5.0)
    assert {suggestion["a"], suggestion["b"]} == {
        first["track_id"], second["track_id"],
    }
    assert "只是合并建议" in suggestion["note_zh"]
    assert suggestion["note_en"]
    # 建议没有被执行：轨迹数、每条轨迹的框都没变，主轨仍只取一条轨迹。
    assert len(result["tracks"]) == 2
    assert all(len(trk["boxes"]) == 2 for trk in result["tracks"])
    primary_times = [box["t"] for box in result["boxes"]]
    assert primary_times in ([0.0, 1.0], [6.0, 7.0])


# ---------------------------------------------------------------------------
# 4. 并行重复轨迹：合并建议（同类别）但不静默合并
# ---------------------------------------------------------------------------
def test_duplicate_tracks_are_suggested_for_merge_not_silently_merged() -> None:
    detections = [[_det(), _det()] for _ in range(4)]
    result = track_tool.track_window(
        _frames(4), detections=detections, fps=10.0, gmc=False,
    )
    assert len(result["tracks"]) == 2, "重复轨迹不得被静默合并成一条"
    assert len(result["merge_suggestions"]) == 1
    suggestion = result["merge_suggestions"][0]
    assert suggestion["rule"] == "concurrent_duplicate_v1"
    assert 0.0 < suggestion["confidence"] <= 1.0
    assert {suggestion["a"], suggestion["b"]} == {
        trk["track_id"] for trk in result["tracks"]
    }
    assert "只是合并建议" in suggestion["note_zh"]
    assert all(len(trk["boxes"]) == 4 for trk in result["tracks"])
    assert result["merge_rejected"] == []


def test_merge_suggestions_do_not_cross_different_classes() -> None:
    """同位置但不同类别（车 × 人）：不得给合并建议，更不得合并。"""
    detections = [
        [_det(BOX, label="car"), _det(BOX, label="person")]
        for _ in range(3)
    ]
    result = track_tool.track_window(
        _frames(3), detections=detections, fps=10.0, gmc=False,
    )
    assert result["available"] is True
    assert len(result["tracks"]) == 2
    assert sorted(trk["class_name"] for trk in result["tracks"]) == ["car", "person"]
    assert result["merge_suggestions"] == []


# ---------------------------------------------------------------------------
# 5. 场景切换：breaks + scene_cuts 留痕，跨切合并被拒绝
# ---------------------------------------------------------------------------
def test_scene_cut_breaks_identity_and_rejects_cross_cut_merge() -> None:
    frames = _frames(4, levels=[0, 0, 255, 255])
    detections = [[_det(label="person")] for _ in range(4)]
    result = track_tool.track_window(
        frames, detections=detections, fps=10.0, gmc=False,
    )
    assert result["available"] is True
    assert len(result["scene_cuts"]) == 1
    cut = result["scene_cuts"][0]
    assert cut["reason"] == "scene_cut"
    assert cut["reason_zh"] and cut["reason_en"]

    assert len(result["tracks"]) == 2, "场景切换后必须重建轨迹，不得跨切拼成一条"
    first, second = sorted(result["tracks"], key=lambda trk: trk["t_start"])
    assert first["t_end"] < second["t_start"]
    # 切换本身进 breaks（窗口级），前一条轨迹的"窗口末丢失"也显式留痕。
    assert any(
        b["reason"] == "scene_cut" and b["scope"] == "window"
        for b in result["breaks"]
    )
    assert any(b["reason"] == "lost_before_window_end" for b in first["breaks"])

    assert result["merge_suggestions"] == []
    rejected = [item for item in result["merge_rejected"] if item["reason"] == "scene_cut"]
    assert len(rejected) == 1
    assert {rejected[0]["a"], rejected[0]["b"]} == {
        first["track_id"], second["track_id"],
    }
    assert "禁止跨切" in rejected[0]["reason_zh"]
    assert rejected[0]["reason_en"]


# ---------------------------------------------------------------------------
# 6. 点名的身份不存在：不得拿别的轨迹顶替
# ---------------------------------------------------------------------------
def test_requested_identity_is_not_substituted() -> None:
    result = track_tool.track_window(
        _frames(3),
        detections=[[_det()] for _ in range(3)],
        fps=10.0,
        gmc=False,
        track_id=9999,
    )
    assert result["available"] is True
    assert result["requested_track_id"] == 9999
    assert result["track_id"] is None
    assert result["boxes"] == []
    assert len(result["tracks"]) == 1, "数据仍在，只是没被当成主轨"
