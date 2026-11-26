"""观察层 ROI 精看（spec 018）：先扫全片，再凑近放大看。"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from panoptes.agent import roi_focus


def _frame(w: int = 320, h: int = 180, box: tuple[int, int, int, int] | None = None,
           value: int = 30) -> np.ndarray:
    img = np.full((h, w, 3), value, dtype=np.uint8)
    if box:
        x, y, bw, bh = box
        img[y:y + bh, x:x + bw] = 220
    return img


def test_static_scene_has_no_focus() -> None:
    frames = [_frame() for _ in range(6)]
    assert roi_focus.detect_motion_region(frames, [i * 0.5 for i in range(6)]) is None


def test_moving_block_is_detected() -> None:
    frames = []
    for i in range(6):
        frames.append(_frame(box=(20 + i * 30, 60, 40, 60)))
    ts = [i * 0.5 for i in range(6)]
    region = roi_focus.detect_motion_region(frames, ts)
    assert region is not None
    assert region.reason == "motion"
    # 逐间隔选峰：区域是"运动最剧烈那一瞬"的块，不是整条轨迹的并集
    assert region.w >= 30 and region.h >= 40
    assert 0 <= region.x < 320 and region.x + region.w <= 320
    assert region.t_end > region.t_start
    # 窗口只覆盖峰值前后各 2 个采样点，不能一口气吃掉全片
    assert region.t_end - region.t_start <= 3.0


def test_tiny_noise_does_not_trigger() -> None:
    frames = [_frame() for _ in range(6)]
    for i, f in enumerate(frames):
        f[0:2, i: i + 2] = 250       # 只有几十像素的噪声
    assert roi_focus.detect_motion_region(frames, [i * 0.5 for i in range(6)]) is None


def test_padded_region_stays_inside_frame() -> None:
    region = roi_focus.FocusRegion(x=2, y=2, w=50, h=50, t_start=0.0, t_end=1.0,
                                   area_ratio=0.1, reason="motion")
    padded = region.padded(0.2, frame_w=100, frame_h=100)
    assert padded.x >= 0 and padded.y >= 0
    assert padded.x + padded.w <= 100 and padded.y + padded.h <= 100


def test_question_terms_trigger_focus() -> None:
    assert roi_focus.should_focus("那个人手里拿的是刀吗？")
    assert roi_focus.should_focus("放大看看这个包裹")
    assert roi_focus.should_focus("zoom into the box")
    assert not roi_focus.should_focus("这个路口交通怎么样")


@pytest.fixture()
def sample_video(tmp_path):
    path = tmp_path / "move.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 180))
    for i in range(40):
        writer.write(_frame(box=(20 + i * 5 % 200, 60, 40, 60)))
    writer.release()
    return path


def test_extract_focus_frames_upscales_and_stamps(sample_video) -> None:
    region = roi_focus.FocusRegion(x=40, y=50, w=60, h=70, t_start=0.5, t_end=1.5,
                                   area_ratio=0.1, reason="motion")
    payloads, stamps, scale = roi_focus.extract_focus_frames(
        sample_video, region, frame_w=320, frame_h=180, fps=6.0, max_frames=8)
    assert payloads, "应当抽出至少一帧"
    assert len(payloads) == len(stamps)
    assert stamps == sorted(stamps)
    assert 1.0 <= scale <= 2.5


def test_extract_focus_frames_missing_video_is_empty(tmp_path) -> None:
    region = roi_focus.FocusRegion(x=0, y=0, w=10, h=10, t_start=0.0, t_end=1.0,
                                   area_ratio=0.1, reason="motion")
    payloads, stamps, scale = roi_focus.extract_focus_frames(
        tmp_path / "nope.mp4", region, frame_w=320, frame_h=180)
    assert payloads == [] and stamps == [] and scale == 1.0
