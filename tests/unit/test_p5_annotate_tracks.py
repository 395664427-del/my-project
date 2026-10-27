"""P5 标注渲染：实体未绑定轨迹时，L4 轨迹仍要画成中性框（不丢框、不冒充实体）。"""

from __future__ import annotations

import numpy as np

from panoptes.models.event import Event, EventLabel, EventType, Severity
from panoptes.pipeline.p5_annotate import BoxTrack, _draw_frame, _even


def _event(**overrides) -> Event:
    data = dict(
        event_id="evt_001",
        video_id="video",
        type=EventType.COLLISION,
        severity=Severity.LOW,
        label=EventLabel.EVENT,
        t_start=0.0,
        t_end=1.0,
        name_zh="险情",
        name_en="Near miss",
        guidance_zh="建议人工复核",
        guidance_en="Request human review",
    )
    data.update(overrides)
    return Event(**data)


def _red_pixels(frame: np.ndarray, y0: int, y1: int, x0: int, x1: int) -> int:
    # OpenCV BGR：红色 = 通道 2 高、通道 0/1 低；只看框所在区域，避开底部事件标签
    region = frame[y0:y1, x0:x1]
    mask = (region[:, :, 2] > 150) & (region[:, :, 1] < 80) & (region[:, :, 0] < 80)
    return int(mask.sum())


def test_unbound_l4_track_is_still_drawn() -> None:
    """实体描述与轨迹 role 不同名时，框不能消失——用 T1 中性标签画出来。"""
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    track = BoxTrack(role="目标1", t0=0.0, fps=10.0, boxes=[(20.0, 30.0, 40.0, 50.0)] * 5)

    out = _draw_frame(frame, 0.1, [_event()], {}, 0.6, 1.0, 1.0, {"evt_001": [track]})

    assert _red_pixels(out, 30, 80, 20, 60) > 0


def test_no_tracks_draws_no_fabricated_box() -> None:
    frame = np.zeros((120, 160, 3), dtype=np.uint8)

    out = _draw_frame(frame, 0.1, [_event()], {}, 0.6, 1.0, 1.0, {})

    assert _red_pixels(out, 30, 80, 20, 60) == 0


def test_even_dimension_for_h264() -> None:
    """libx264 拒绝奇数高度；960x561 必须变成偶数高度而不是整段渲染失败。"""
    assert _even(561) == 560
    assert _even(560) == 560
    assert _even(1) == 2
    assert _even(0) == 2
