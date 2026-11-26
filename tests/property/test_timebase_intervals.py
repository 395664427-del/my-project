"""F0 属性测试：时基（整数微秒/帧）与区间代数（Allen 13 关系 + 集合运算）。

不引入 hypothesis：固定 seed 的随机用例可复现，且不新增依赖。
"""

from __future__ import annotations

import random

import pytest

from panoptes.intervals import (
    Interval,
    contains,
    intersect,
    is_disjoint,
    normalize,
    partition,
    relation,
    subtract_all,
    total_us,
    union,
)
from panoptes.timebase import TimeBase
from panoptes.units import US_PER_S, micros_to_seconds, seconds_to_micros


# ---------------------------------------------------------------------------
# 单位
# ---------------------------------------------------------------------------
def test_micros_seconds_round_trip() -> None:
    for value in (0.0, 0.001, 4.166, 59.94, 3600.123456):
        assert abs(micros_to_seconds(seconds_to_micros(value)) - value) < 1e-6
    for micros in (0, 1, 999_999, 59_940_000):
        assert seconds_to_micros(micros_to_seconds(micros)) == micros


# ---------------------------------------------------------------------------
# 时基
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("fps", [23.976, 25.0, 29.97, 30.0, 50.0, 60.0])
def test_constant_fps_frame_micros_monotonic(fps: float) -> None:
    tb = TimeBase.constant_fps(fps, n_frames=900)
    assert tb.frame_to_micros(0) == 0
    stamps = [tb.frame_to_micros(i) for i in range(900)]
    assert all(b > a for a, b in zip(stamps, stamps[1:], strict=False))
    for frame in (0, 1, 249, 899):
        back = tb.micros_to_frame(tb.frame_to_micros(frame))
        assert back == frame, (fps, frame, back)
    # 900 帧 ≈ 30 秒（允许 1 帧误差）
    assert abs(tb.duration_s - 900 / fps) < 1 / fps


def test_ntsc_exact_rational() -> None:
    tb = TimeBase.ntsc(n_frames=300, rate="30000/1001")
    assert tb.fps == pytest.approx(29.97002997, rel=1e-9)
    assert tb.frame_to_seconds(1) == pytest.approx(1001 / 30000, abs=1e-6)


def test_vfr_lookup_uses_pts_table() -> None:
    tb = TimeBase.from_pts_us([0, 40_000, 90_000, 130_000])
    assert tb.frame_to_micros(2) == 90_000
    assert tb.micros_to_frame(45_000) == 1
    assert tb.micros_to_frame(89_999) == 1
    assert tb.micros_to_frame(90_000) == 2
    assert tb.micros_to_frame(0) == 0
    assert tb.micros_to_frame(999_999) == 3


def test_timebase_version_is_content_fingerprint() -> None:
    a = TimeBase.constant_fps(25, n_frames=100)
    b = TimeBase.constant_fps(25, n_frames=100)
    c = TimeBase.constant_fps(30, n_frames=100)
    assert a.version == b.version
    assert a.version != c.version
    assert len(a.version) == 16


def test_container_drift_detection() -> None:
    tb = TimeBase.constant_fps(25, n_frames=250)  # 10.0s
    assert tb.drift_ms(10.0) == 0.0
    assert tb.drift_ms(10.5) == pytest.approx(500.0)
    assert tb.within_drift(10.5) is False
    assert tb.within_drift(10.05, tolerance_ms=100) is True


@pytest.mark.parametrize("bad", [0, -1])
def test_invalid_frame_count_rejected(bad: int) -> None:
    with pytest.raises(ValueError):
        TimeBase.constant_fps(25, n_frames=bad)


def test_non_monotonic_pts_rejected() -> None:
    with pytest.raises(ValueError):
        TimeBase.from_pts_us([0, 40_000, 30_000])


def test_frame_out_of_range_rejected() -> None:
    tb = TimeBase.constant_fps(25, n_frames=10)
    with pytest.raises(IndexError):
        tb.frame_to_micros(10)


# ---------------------------------------------------------------------------
# 区间代数
# ---------------------------------------------------------------------------
def _i(a: int, b: int) -> Interval:
    return Interval(a * US_PER_S, b * US_PER_S)


def test_allen_relations_are_complete_and_inverse() -> None:
    cases = {
        "before": (_i(0, 1), _i(2, 3)),
        "meets": (_i(0, 1), _i(1, 2)),
        "overlaps": (_i(0, 2), _i(1, 3)),
        "starts": (_i(0, 1), _i(0, 2)),
        "during": (_i(1, 2), _i(0, 3)),
        "finishes": (_i(1, 2), _i(0, 2)),
        "equals": (_i(0, 2), _i(0, 2)),
    }
    inverses = {"before": "after", "meets": "met_by", "overlaps": "overlapped_by",
                "starts": "started_by", "during": "contains", "finishes": "finished_by",
                "equals": "equals"}
    for expected, (a, b) in cases.items():
        assert relation(a, b) == expected
        assert relation(b, a) == inverses[expected]


def test_normalize_merges_overlaps_and_adjacent() -> None:
    merged = normalize([_i(0, 2), _i(2, 3), _i(5, 6), _i(1, 2)])
    assert [(i.start_us, i.end_us) for i in merged] == [
        (0, 3_000_000), (5_000_000, 6_000_000)]
    assert is_disjoint(merged)


def test_random_interval_laws() -> None:
    rng = random.Random(20261110)
    window = Interval(0, 60 * US_PER_S)
    for _ in range(500):
        spans = []
        for _ in range(rng.randint(1, 8)):
            a = rng.randint(0, 59 * US_PER_S)
            b = min(60 * US_PER_S, a + rng.randint(1, 10 * US_PER_S))
            spans.append(Interval(a, b))
        merged = union(spans)
        covered = total_us(merged)
        # 1) 规范结果互斥且有序
        assert is_disjoint(merged)
        # 2) 并集秒数不超过窗口
        assert 0 <= covered <= total_us([window])
        # 3) 补集与并集平账
        comp = partition(merged, start_us=window.start_us, end_us=window.end_us)
        assert is_disjoint(comp)
        assert covered + total_us(comp) == total_us([window])
        # 4) A - (A∪B) 为空；A - ∅ = A
        extra = []
        for _ in range(2):
            start = rng.randint(0, 59)
            extra.append(_i(start, min(60, start + rng.randint(1, 5))))
        assert subtract_all(merged, merged + extra) == []
        assert subtract_all(merged, []) == merged
        # 5) 交集为空 ⇔ 关系不是重叠类
        for other in extra:
            if intersect(merged[0], other) is None:
                assert relation(merged[0], other) in ("before", "meets", "after", "met_by")


def test_contains_and_subtract_examples() -> None:
    outer, inner = _i(0, 10), _i(3, 5)
    assert contains(outer, inner)
    assert [i.to_seconds() for i in subtract_all([outer], [inner])] == [
        {"t_start": 0.0, "t_end": 3.0}, {"t_start": 5.0, "t_end": 10.0}]
    assert subtract_all([outer], [outer]) == []
