"""T036：窗口内建轨 + 身份连续性（FR-017/018）。

纪律：遮挡/跨镜断裂必须显式返回，不得静默拼接；合并只给建议，不自动合并；
缺检测/缺帧时如实 `available=False`，不抛异常、不假造轨迹。
"""

from __future__ import annotations

import numpy as np
import pytest

from panoptes.agent.tools import track as track_tool
from panoptes.smallmodel.types import Detection


def _frames(n: int = 5, *, width: int = 64, height: int = 64,
            levels: list[int] | None = None) -> list[np.ndarray]:
    out = []
    for i in range(n):
        level = levels[i] if levels else 0
        out.append(np.full((height, width), level, dtype=np.uint8))
    return out


def _det(label: str = "car", bbox=(10.0, 10.0, 20.0, 20.0),
         confidence: float = 0.9) -> dict:
    return {"label": label, "confidence": confidence, "bbox": bbox}


def test_no_frames_is_honest() -> None:
    result = track_tool.track_window([])
    assert result["available"] is False
    assert result["reason_code"] == "no_frames"
    assert result["reason"] and result["reason_en"]
    assert result["boxes"] == [] and result["tracks"] == []


def test_no_detector_is_honest() -> None:
    result = track_tool.track_window(_frames(3))
    assert result["available"] is False
    assert result["reason_code"] == "no_detector"
    assert "检测" in result["reason"]


def test_detection_count_mismatch_is_honest() -> None:
    result = track_tool.track_window(
        _frames(3), detections=[[_det()]], fps=10, gmc=False)
    assert result["available"] is False
    assert result["reason_code"] == "detection_count_mismatch"


def test_window_track_returns_boxes_with_method() -> None:
    dets = [[_det()], [_det()], [_det()]]
    result = track_tool.track_window(
        _frames(3), span={"t_start": 2.0, "t_end": 2.2}, detections=dets,
        fps=10, gmc=False,
    )
    assert result["available"] is True
    assert result["method"] == "perception.mot.v1"
    assert len(result["tracks"]) == 1
    track = result["tracks"][0]
    assert track["class_name"] == "car"
    assert len(track["boxes"]) == 3
    box = track["boxes"][0]
    assert box["x1"] == 10.0 and box["y1"] == 10.0
    assert box["x2"] == 30.0 and box["y2"] == 30.0
    assert box["t"] == pytest.approx(2.0)
    # 顶层扁平字段取主轨，满足单实体取用
    assert result["track_id"] == track["track_id"]
    assert result["boxes"] == track["boxes"]
    assert result["window"] == {"t_start": 2.0, "t_end": 2.2}


def test_occlusion_gap_returns_break_instead_of_stitching() -> None:
    dets = [[_det()], [_det()], [], [], [_det()]]
    result = track_tool.track_window(
        _frames(5), detections=dets, fps=10, gmc=False,
    )
    assert len(result["tracks"]) == 1
    breaks = result["tracks"][0]["breaks"]
    internal = [b for b in breaks if b["reason"].startswith("occlusion")]
    assert internal, breaks
    assert internal[0]["gap_s"] == pytest.approx(0.3)
    assert internal[0]["at_s"] == pytest.approx(0.25)
    assert internal[0]["from_s"] == pytest.approx(0.1)
    assert internal[0]["to_s"] == pytest.approx(0.4)
    # 顶层 breaks 也带出来（scope 标注是窗口级还是轨道级）
    assert any(b["reason"] == "occlusion_gap" and b["scope"] == "track"
               for b in result["breaks"])


def test_lost_before_window_end_is_marked() -> None:
    dets = [[_det()], [_det()], [], []]
    result = track_tool.track_window(
        _frames(4), detections=dets, fps=10, gmc=False,
    )
    reasons = [b["reason"] for b in result["tracks"][0]["breaks"]]
    assert "lost_before_window_end" in reasons


def test_scene_cut_is_returned_and_never_stitched() -> None:
    frames = _frames(4, levels=[0, 0, 255, 255])
    dets = [[_det("person")] for _ in range(4)]
    result = track_tool.track_window(
        frames, detections=dets, fps=10, gmc=False,
    )
    assert result["scene_cuts"], "场景切换必须留痕"
    assert result["scene_cuts"][0]["reason"] == "scene_cut"
    # 跨切不拼接：两条独立轨迹 + 合并被拒绝
    assert len(result["tracks"]) == 2
    assert result["tracks"][0]["track_id"] != result["tracks"][1]["track_id"]
    assert result["merge_suggestions"] == []
    rejected = [r for r in result["merge_rejected"] if r["reason"] == "scene_cut"]
    assert rejected, result["merge_rejected"]
    assert any(b["reason"] == "scene_cut" for b in result["breaks"])


def test_duplicate_tracks_are_suggested_for_merge_not_merged() -> None:
    dets = [[_det(), _det()] for _ in range(4)]
    result = track_tool.track_window(
        _frames(4), detections=dets, fps=10, gmc=False,
    )
    assert len(result["tracks"]) == 2, "重复轨迹不得被静默合并"
    assert result["merge_suggestions"], "同一实体的重复轨迹必须给合并建议"
    suggestion = result["merge_suggestions"][0]
    assert suggestion["rule"] == "concurrent_duplicate_v1"
    assert 0.0 < suggestion["confidence"] <= 1.0
    assert suggestion["note_zh"] and suggestion["note_en"]
    # FR-018：规则与置信度都在建议上，且没有真的改动轨迹数量
    assert {suggestion["a"], suggestion["b"]} == {t["track_id"] for t in result["tracks"]}


def test_class_filter_and_track_id_selection() -> None:
    dets = [
        [_det("car"), _det("person", bbox=(40.0, 10.0, 15.0, 15.0))]
        for _ in range(3)
    ]
    result = track_tool.track_window(
        _frames(3), detections=dets, fps=10, gmc=False, classes=["person"],
    )
    assert [t["class_name"] for t in result["tracks"]] == ["person"]
    person_id = result["tracks"][0]["track_id"]
    picked = track_tool.track_window(
        _frames(3),
        detections=[[_det("car"), _det("person", bbox=(40.0, 10.0, 15.0, 15.0))]
                    for _ in range(3)],
        fps=10, gmc=False, track_id=person_id,
    )
    assert picked["track_id"] == person_id
    assert picked["class_name"] == "person"
    # 只取指定轨迹作主轨，别的轨迹仍然保留
    assert len(picked["tracks"]) == 2


def test_detector_callable_path_and_errors_do_not_break_window() -> None:
    calls: list[tuple[float, int]] = []

    def detector(frame, t_s, frame_index):
        calls.append((t_s, frame_index))
        if frame_index == 1:
            raise RuntimeError("gpu oom")
        return [_det()]

    result = track_tool.track_window(
        _frames(3), detector=detector, fps=10, gmc=False,
    )
    assert result["available"] is True
    assert len(calls) == 3
    assert any("detector_error" in w["reason"] for w in result["warnings"])
    assert result["tracks"], "单帧检测失败不得丢掉整窗轨迹"


def test_detection_objects_are_accepted() -> None:
    det = Detection(t_s=0.0, frame_index=0, label="car", confidence=0.9,
                    bbox=(5.0, 5.0, 10.0, 10.0))
    result = track_tool.track_window(
        _frames(2), detections=[[det], [det]], fps=10, gmc=False,
    )
    assert result["available"] is True
    assert result["tracks"][0]["boxes"][0]["x1"] == 5.0


def test_bad_frames_are_recorded_not_fatal() -> None:
    frames = _frames(3)
    frames[1] = None  # type: ignore[assignment]
    result = track_tool.track_window(
        frames, detections=[[_det()], [_det()], [_det()]], fps=10, gmc=False,
    )
    assert result["available"] is True
    assert any(w["reason"] == "frame_unavailable" for w in result["warnings"])


def test_no_detections_at_all_is_available_but_empty() -> None:
    """检测器跑了但一个目标都没有：这是"没有检测到"，不是"跟踪不可用"。"""
    result = track_tool.track_window(
        _frames(3), detections=[[], [], []], fps=10, gmc=False,
    )
    assert result["available"] is True
    assert result["tracks"] == []
    assert result["track_id"] is None
    assert "轨迹" in result["note_zh"]


def test_unknown_track_id_does_not_substitute_another_track() -> None:
    """点名一条不存在的轨迹：不能拿别的轨迹顶替（会把 A 的框当成 B 的）。"""
    result = track_tool.track_window(
        _frames(3), detections=[[_det()] for _ in range(3)],
        fps=10, gmc=False, track_id=9999,
    )
    assert result["available"] is True
    assert result["track_id"] is None
    assert result["boxes"] == []
    assert result["requested_track_id"] == 9999
    assert len(result["tracks"]) == 1  # 数据还在，只是没被当成主轨
