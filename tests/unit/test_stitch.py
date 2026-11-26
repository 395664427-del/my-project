"""轨迹事后拼接（2026-11-01）：把 2fps 下被打碎的 ID 拼回一个人。"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.perception.stitch import merge_stats, stitch_tracks


def _pt(t: float, x: float, y: float, w: float = 20.0, h: float = 40.0) -> SimpleNamespace:
    return SimpleNamespace(t_s=t, bbox=(x, y, w, h), detected=True, score=0.6)


def _track(tid: int, points: list) -> SimpleNamespace:
    return SimpleNamespace(track_id=tid, points=points)


def test_same_person_split_in_two_is_merged() -> None:
    # 一个人第 0–1 秒一段、第 1.5–3 秒一段（中间漏检 0.5s，位置只挪了半个身位）
    a = _track(1, [_pt(0.0, 100, 200), _pt(0.5, 108, 200), _pt(1.0, 116, 201)])
    b = _track(2, [_pt(1.5, 124, 202), _pt(2.0, 132, 203), _pt(3.0, 140, 204)])
    groups = stitch_tracks([a, b])
    assert len(groups) == 1
    assert groups[0].source_ids == [1, 2]
    assert groups[0].track_id == 1
    assert [round(p.t_s, 1) for p in groups[0].points] == [0.0, 0.5, 1.0, 1.5, 2.0, 3.0]


def test_two_people_side_by_side_are_not_merged() -> None:
    # 同一时刻并行：两段轨迹时间上重叠，不构成"断档接续"
    a = _track(1, [_pt(0.0, 100, 200), _pt(1.0, 120, 200)])
    b = _track(2, [_pt(0.0, 400, 200), _pt(1.0, 420, 200)])
    groups = stitch_tracks([a, b])
    assert len(groups) == 2


def test_far_apart_gap_is_not_merged() -> None:
    a = _track(1, [_pt(0.0, 100, 200)])
    b = _track(2, [_pt(0.5, 900, 200)])   # 位移远超 3 个人高
    assert len(stitch_tracks([a, b])) == 2


def test_long_gap_is_not_merged() -> None:
    a = _track(1, [_pt(0.0, 100, 200)])
    b = _track(2, [_pt(9.0, 101, 200)])   # 断档 9s > 2s
    assert len(stitch_tracks([a, b])) == 2


def test_size_jump_is_not_merged() -> None:
    a = _track(1, [_pt(0.0, 100, 200, h=20.0)])
    b = _track(2, [_pt(0.5, 102, 200, h=80.0)])   # 框高 4 倍：不是同一个人
    assert len(stitch_tracks([a, b])) == 2


def test_merge_stats_reports_both_numbers() -> None:
    stats = merge_stats(20, 6)
    assert stats == {"tracks_raw": 20, "tracks_merged": 6, "merged_away": 14}
    assert merge_stats(3, 5)["merged_away"] == 0    # 不出现负数
