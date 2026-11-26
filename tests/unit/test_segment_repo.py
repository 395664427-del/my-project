"""T018：分段仓储的覆盖、重叠与租户隔离。"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.platform.db import Database
from panoptes.retrieval import segment_repo


def _seg(seg_id: str, start: float, end: float, *, level: str = "segment",
         version: str = "free_segment_v1") -> dict:
    return {"segment_id": seg_id, "level": level, "t_start": start, "t_end": end,
            "method": "free_segment_v1", "version": version, "change_score": 0.4,
            "keyframe_count": 2, "attributes": {}}


def test_create_and_list_segments(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    created = segment_repo.create_segments(
        db, tenant_id="t1", user_id="u1", video_id="v1",
        segments=[_seg("seg_b", 10.0, 20.0), _seg("seg_a", 0.0, 10.0)])
    assert [s["segment_id"] for s in created] == ["seg_a", "seg_b"]
    rows = segment_repo.list_segments(db, "t1", "u1", "v1")
    assert [row["segment_id"] for row in rows] == ["seg_a", "seg_b"]
    assert rows[0]["time"]["start_s"] == 0.0
    assert segment_repo.latest_version(db, "t1", "u1", "v1") == "free_segment_v1"


def test_overlapping_segments_are_rejected(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    with pytest.raises(segment_repo.SegmentError) as exc:
        segment_repo.create_segments(
            db, tenant_id="t1", user_id="u1", video_id="v1",
            segments=[_seg("seg_a", 0.0, 12.0), _seg("seg_b", 10.0, 20.0)])
    assert exc.value.code == "overlapping_segments"


def test_window_level_must_cover_duration(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    with pytest.raises(segment_repo.SegmentError) as exc:
        segment_repo.create_segments(
            db, tenant_id="t1", user_id="u1", video_id="v1",
            segments=[_seg("win_a", 0.0, 30.0, level="window")], duration_s=60.0)
    assert exc.value.code == "window_coverage_gap"
    # 显式允许缺口时才写入；缺口由调用方自己声明（负记忆不得凭空否定）。
    created = segment_repo.create_segments(
        db, tenant_id="t1", user_id="u1", video_id="v1",
        segments=[_seg("win_b", 0.0, 30.0, level="window", version="v2")],
        duration_s=60.0, allow_gaps=True)
    assert len(created) == 1


def test_coverage_gaps_reports_exact_ranges() -> None:
    gaps = segment_repo.coverage_gaps(
        [{"t_start": 0.0, "t_end": 10.0}, {"t_start": 20.0, "t_end": 30.0}],
        start_s=0.0, end_s=40.0)
    assert gaps == [{"start_s": 10.0, "end_s": 20.0},
                    {"start_s": 30.0, "end_s": 40.0}]


def test_segments_are_tenant_isolated(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    segment_repo.create_segments(
        db, tenant_id="t1", user_id="u1", video_id="v1",
        segments=[_seg("seg_a", 0.0, 10.0)])
    assert segment_repo.get_segment(db, "t1", "u1", "seg_a") is not None
    assert segment_repo.get_segment(db, "t2", "u1", "seg_a") is None
    assert segment_repo.get_segment(db, "t1", "u2", "seg_a") is None
    assert segment_repo.list_segments(db, "t2", "u1", "v1") == []


def test_delete_version_only_touches_one_scope(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    segment_repo.create_segments(
        db, tenant_id="t1", user_id="u1", video_id="v1",
        segments=[_seg("seg_a", 0.0, 10.0)])
    segment_repo.create_segments(
        db, tenant_id="t1", user_id="u2", video_id="v1",
        segments=[_seg("seg_other", 0.0, 10.0)])
    deleted = segment_repo.delete_version(db, "t1", "u1", "v1", "free_segment_v1")
    assert deleted == 1
    assert segment_repo.list_segments(db, "t1", "u1", "v1") == []
    assert segment_repo.list_segments(db, "t1", "u2", "v1")
