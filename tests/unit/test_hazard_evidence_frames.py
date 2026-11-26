"""hazard 证据帧的落盘位置与命名。

平台媒体面只从 `<run>/frames/<name>` 取图，且前端用 `f_(\\d+)_(\\d+)s`
从文件名解析时刻。这两条都是对外契约，单独钉住，避免再出现"四条缩略图全 404"
或"四张图都显示事件开始时间"。
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from panoptes.smallmodel.hazard import (
    _EvidenceWriter,
    evidence_frame_name,
    evidence_times,
)
from panoptes.smallmodel.types import SmallModelEvent, Track, TrackPoint

UI_FRAME_TIME = re.compile(r"f_(\d+)_(\d+)s")


def _event(t_start: float = 4.12, t_end: float = 7.0) -> SmallModelEvent:
    track = Track(
        track_id=1,
        label="white_object",
        source="white_blob",
        points=[
            TrackPoint(t_s=t_start, frame_index=1, bbox=(100.0, 100.0, 40.0, 20.0), confidence=0.8),
            TrackPoint(t_s=t_end, frame_index=20, bbox=(140.0, 120.0, 40.0, 20.0), confidence=0.8),
        ],
    )
    return SmallModelEvent(
        type_id="debris_spill",
        t_start=t_start,
        t_end=t_end,
        confidence=0.8,
        metric="white_static",
        tracks=[track],
        evidence=[],  # writer 负责填充
    )


def test_evidence_frame_name_is_parseable_by_ui():
    name = evidence_frame_name("debris_spill", 0, 4.12)
    assert name == "debris_spill_00_f_0004_12s.jpg"
    match = UI_FRAME_TIME.search(name)
    assert match is not None
    assert float(f"{match.group(1)}.{match.group(2)}") == 4.12


def test_evidence_times_cover_window_without_duplicates():
    short = evidence_times(4.12, 4.72)
    assert short == [4.12, 4.42, 4.72]
    long = evidence_times(4.12, 7.0)
    assert long[0] > 4.12 and long[-1] < 7.0
    assert len(set(long)) == 4


def test_evidence_writer_writes_frames_dir_with_distinct_times(tmp_path: Path):
    frames = [
        np.full((180, 320, 3), 40 + i, dtype=np.uint8) for i in range(30)
    ]
    event = _event()
    written = _EvidenceWriter(tmp_path).write(
        event, frames, 4.0, index=0, primary=event.tracks[0]
    )
    assert len(written) == 4
    for item in written:
        assert item.image.startswith("frames/")
        assert not item.image.startswith("frames/frames/")
        path = tmp_path / item.image
        assert path.is_file(), item.image
        assert UI_FRAME_TIME.search(path.name), path.name
    times = {
        float(f"{m.group(1)}.{m.group(2)}")
        for item in written
        for m in [UI_FRAME_TIME.search(Path(item.image).name)]
        if m
    }
    assert times == {round(t, 2) for t in evidence_times(event.t_start, event.t_end)}
    # 只保留诊断用的 crop/sheet 在 smallmodel/，完整证据帧不能再写在那里
    old_style = re.compile(r"^debris_spill_00_\d+\.jpg$")
    assert not [p for p in (tmp_path / "smallmodel").iterdir() if old_style.match(p.name)]
    assert list((tmp_path / "smallmodel").glob("*_crop.jpg"))
    assert list((tmp_path / "smallmodel").glob("*_sheet.jpg"))
