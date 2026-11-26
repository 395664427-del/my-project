"""040 任务 A：关键帧缓存键必须绑定**内容**，不能只绑镜头序号。

旧坑：`kf_<index:05d>.jpg` 让"同一 video_id、不同镜头数"的重建静默复用旧帧
（刘三姐 2587→861 时，序号 0/1/2 的旧帧其实是旧切分的中点）。产物里的"证据帧"
会属于另一刀——这是正确性问题，不是性能问题。

这里用假的 `extract_frame`（只写文件，不碰 ffmpeg）验证：
1. 同一切分重跑 → 全部 `reused`，不再解码；
2. 镜头数/中点变了 → 不复用旧帧，全部 `extracted`；
3. 中点偏差 ≤50ms → 记为 `stitched_from_other`（不是精确中点帧）；
4. 内容哈希不符 → 当缓存未命中；
5. 旧命名文件被忽略（`legacy_ignored`），不会被当成缓存。
"""

from __future__ import annotations

import re

import pytest

from panoptes.film import frames as frames_mod
from panoptes.film.frames import (
    KEYFRAME_CACHE_VERSION,
    KeyframeResult,
    extract_keyframes,
)
from panoptes.film.probe import Shot

CACHE_RE = re.compile(r"^kf_(\d{5})_(\d{9})_([0-9a-f]{8})\.jpg$")


def _shots(count: int, span: float = 10.0) -> list[Shot]:
    return [Shot(index=i, t_start=i * span, t_end=(i + 1) * span) for i in range(count)]


@pytest.fixture()
def fake_extract(monkeypatch):
    calls: list[float] = []

    def _fake(video_path, t, dest, *, width=320, fallbacks=None):
        calls.append(float(t))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(f"frame@{float(t):.6f}".encode())
        return dest

    monkeypatch.setattr(frames_mod, "extract_frame", _fake)
    return calls


def test_cache_name_binds_midpoint_and_content(tmp_path, fake_extract):
    result = extract_keyframes("video.mp4", _shots(5), "v1", root=tmp_path)

    assert isinstance(result, KeyframeResult)
    assert result.extracted == 5 and result.reused == 0
    assert result.cache_version == KEYFRAME_CACHE_VERSION
    for path in result.frames.values():
        match = CACHE_RE.match(path.name)
        assert match, f"缓存名必须是 kf_<index>_<t_ms>_<sha8>.jpg：{path.name}"
        assert len(match.group(3)) == 8
        assert int(match.group(2)) == 5000 + int(match.group(1)) * 10000  # 中点毫秒


def test_same_split_rerun_reuses_everything(tmp_path, fake_extract):
    shots = _shots(5)
    first = extract_keyframes("video.mp4", shots, "v1", root=tmp_path)
    fake_extract.clear()
    second = extract_keyframes("video.mp4", shots, "v1", root=tmp_path)

    assert second.reused == 5 and second.extracted == 0
    assert fake_extract == [], "命中缓存时不应再调用抽帧"
    assert set(second.frames) == set(first.frames)


def test_new_split_does_not_reuse_old_frames(tmp_path, fake_extract):
    """同一 video_id 从 5 镜头换成 3 镜头：绝不能命中旧帧。"""
    extract_keyframes("video.mp4", _shots(5), "v1", root=tmp_path)
    fake_extract.clear()
    shifted = [Shot(index=i, t_start=i * 20.0, t_end=(i + 1) * 20.0) for i in range(3)]
    result = extract_keyframes("video.mp4", shifted, "v1", root=tmp_path)

    assert result.reused == 0 and result.stitched_from_other == 0
    assert result.extracted == 3
    assert len(fake_extract) == 3, "必须重新抽帧，不允许复用序号 0/1/2 的旧帧"


def test_within_tolerance_is_marked_stitched(tmp_path, fake_extract):
    shots = _shots(3)
    extract_keyframes("video.mp4", shots, "v1", root=tmp_path)
    fake_extract.clear()
    # 中点整体偏移 40ms（≤50ms）：允许复用，但必须标 stitched_from_other
    nudged = [Shot(index=s.index, t_start=s.t_start + 0.04, t_end=s.t_end + 0.04)
              for s in shots]
    result = extract_keyframes("video.mp4", nudged, "v1", root=tmp_path)

    assert result.reused == 0
    assert result.stitched_from_other == 3
    assert result.extracted == 0
    assert fake_extract == []


def test_beyond_tolerance_re_extracts(tmp_path, fake_extract):
    shots = _shots(3)
    extract_keyframes("video.mp4", shots, "v1", root=tmp_path)
    fake_extract.clear()
    nudged = [Shot(index=s.index, t_start=s.t_start + 0.2, t_end=s.t_end + 0.2)
              for s in shots]
    result = extract_keyframes("video.mp4", nudged, "v1", root=tmp_path)

    assert result.extracted == 3 and result.reused == 0
    assert len(fake_extract) == 3


def test_corrupted_cache_file_is_not_reused(tmp_path, fake_extract):
    shots = _shots(2)
    first = extract_keyframes("video.mp4", shots, "v1", root=tmp_path)
    victim = first.frames[0]
    victim.write_bytes(b"corrupted")
    fake_extract.clear()

    result = extract_keyframes("video.mp4", shots, "v1", root=tmp_path)

    assert result.reused == 1, "另一张没坏的应复用"
    assert result.extracted == 1, "哈希不符的那张必须重抽"
    assert fake_extract == [5.0], "只重抽坏掉的那个镜头（t=5s）"


def test_legacy_named_frames_are_ignored_and_counted(tmp_path, fake_extract):
    legacy_dir = tmp_path / "v1" / "frames"
    legacy_dir.mkdir(parents=True)
    (legacy_dir / "kf_00000.jpg").write_bytes(b"old frame from another split")

    result = extract_keyframes("video.mp4", _shots(1), "v1", root=tmp_path)

    assert result.legacy_ignored == 1
    assert result.extracted == 1 and result.reused == 0
    assert not result.frames[0].name.startswith("kf_00000.jpg")
