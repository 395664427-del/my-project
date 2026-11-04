"""片段合并规则（学 VSS：同视频相邻结果合并、过短片段补齐）。

纯函数测试，不碰数据库与编码器。
"""

from __future__ import annotations

from panoptes.retrieval.search import _merge_adjacent_clips


def _clip(video_id: str, start: float, end: float, score: float = 0.8, **kw) -> dict:
    base = {
        "content_type": "clip",
        "video_id": video_id,
        "t_start": start,
        "t_end": end,
        "score": score,
        "thumb_url": f"thumb-{start}",
        "snippet": {},
    }
    base.update(kw)
    return base


def test_adjacent_clips_merge_into_one_window():
    hits = [_clip("v1", 10.0, 12.0, 0.9), _clip("v1", 12.5, 14.0, 0.7)]
    out = _merge_adjacent_clips(hits)
    assert len(out) == 1
    assert out[0]["t_start"] == 10.0 and out[0]["t_end"] == 14.0
    assert out[0]["score"] == 0.9
    assert out[0]["merged_count"] == 2
    assert out[0]["merged_windows"] == [[10.0, 12.0], [12.5, 14.0]]


def test_far_apart_clips_stay_separate():
    hits = [_clip("v1", 10.0, 12.0), _clip("v1", 20.0, 22.0)]
    out = _merge_adjacent_clips(hits)
    assert len(out) == 2
    assert all(h["merged_count"] == 1 for h in out)


def test_same_time_different_videos_never_merge():
    hits = [_clip("v1", 10.0, 12.0), _clip("v2", 10.0, 12.0)]
    out = _merge_adjacent_clips(hits)
    assert len(out) == 2


def test_short_clip_is_padded_to_one_second():
    hits = [_clip("v1", 5.0, 5.2)]
    out = _merge_adjacent_clips(hits)
    assert out[0]["t_end"] - out[0]["t_start"] == 1.0


def test_non_clip_hits_pass_through_untouched():
    frame = {"content_type": "frame", "video_id": "v1", "t_start": 3.0, "t_end": 3.0, "score": 0.5}
    out = _merge_adjacent_clips([frame])
    assert out == [frame]


def test_merge_keeps_highest_score_thumbnail():
    hits = [_clip("v1", 10.0, 12.0, 0.6), _clip("v1", 12.2, 14.0, 0.95)]
    out = _merge_adjacent_clips(hits)
    assert out[0]["score"] == 0.95
    assert out[0]["thumb_url"] == "thumb-12.2"
