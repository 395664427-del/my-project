"""区域判定纯函数单测（spec 014，US1）。

同输入同输出、无 IO（宪法质量门）。坐标沿用原型实测的多边形（v2 走廊）。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))

from panoptes.perception.zone import (  # noqa: E402
    event_train_state,
    events_from_track,
    point_in_zone,
)

POLY = [(300, 720), (640, 720), (500, 420), (380, 420)]  # v2 走廊（原型实测）


def _pt(bbox):
    """底部中心点。"""
    x, y, w, h = bbox
    return (x + w / 2, y + h)


def test_point_in_zone_feet_point():
    # 走廊内（远端），脚点在多边形内
    assert point_in_zone(_pt((440, 440, 20, 24)), POLY)
    # 走廊外（右下前景植物位置）
    assert not point_in_zone(_pt((1100, 560, 60, 143)), POLY)
    # 边界外（脚点 y=416 在多边形上缘 420 之上——目标已越过区域远端）
    assert not point_in_zone(_pt((440, 392, 20, 24)), POLY)


def test_events_dwell_threshold_and_merge():
    # 2fps 采样点：0–2.0s 在区（5 点，跨 2.0s），2.5–3.0 出区，3.5–6.0 再入
    pts = [
        (0.0, True), (0.5, True), (1.0, True), (1.5, True), (2.0, True),
        (2.5, False), (3.0, False),
        (3.5, True), (4.0, True), (4.5, True), (5.0, True), (5.5, True), (6.0, True),
    ]
    # merge_gap=2：2.0→3.5 之间隔 2 个 False（≤2）→ 合并成 0–6.0 一段（6.0s）
    evs = events_from_track(pts, min_dwell_s=3.0, merge_gap_samples=2,
                            risk_fn=lambda t: "")
    assert len(evs) == 1 and abs(evs[0]["dwell_s"] - 6.0) < 1e-6
    # merge_gap=1：2 个 False 间隔 >1 → 不合并；min_dwell=2.0 两段各自成立
    evs = events_from_track(pts, min_dwell_s=2.0, merge_gap_samples=1,
                            risk_fn=lambda t: "")
    assert len(evs) == 2
    assert abs(evs[0]["dwell_s"] - 2.0) < 1e-6
    assert abs(evs[1]["dwell_s"] - 2.5) < 1e-6
    # min_dwell=3.0 且不合并：第一段 2.0s 不成立、第二段 2.5s 也不成立
    evs = events_from_track(pts, min_dwell_s=3.0, merge_gap_samples=1,
                            risk_fn=lambda t: "")
    assert evs == []


def test_events_merge_trailing_gap():
    # 区间末尾的 False（目标离区后不再检出）不计入滞留
    pts = [(0.0, True), (0.5, True), (1.0, True), (1.5, True), (2.0, True),
           (2.5, False), (3.0, False), (3.5, False)]
    evs = events_from_track(pts, min_dwell_s=2.0, merge_gap_samples=5,
                            risk_fn=lambda t: "")
    assert len(evs) == 1 and abs(evs[0]["dwell_s"] - 2.0) < 1e-6


def test_event_train_state_confirmed_beats_suspected():
    runs = [
        {"start": 2.5, "end": 15.0, "confirmed": True},
        {"start": 17.0, "end": 21.0, "confirmed": None},
    ]
    # 与确认区间相交（±1s 容差）→ confirmed 优先
    assert event_train_state(14.8, 16.0, runs) == "confirmed"
    # 只与未复核区间相交 → suspected
    assert event_train_state(16.5, 18.0, runs) == "suspected"
    # 均不相交（容差外）→ ""
    assert event_train_state(23.0, 25.0, runs) == ""


def test_event_train_state_rejected_is_none():
    runs = [{"start": 11.5, "end": 19.0, "confirmed": False}]
    # 被否决区间不产生任何列车状态（已证实无列车）
    assert event_train_state(12.0, 15.0, runs) == ""


def test_event_train_state_occlusion_bridge():
    # 列车区间 [10,14]，事件 [8,16]：事件区间相交即 confirmed（检出断点不改判定）
    runs = [{"start": 10.0, "end": 14.0, "confirmed": True}]
    assert event_train_state(8.0, 16.0, runs) == "confirmed"
