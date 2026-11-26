"""P1-A：帧缓存 v0——key 随内容/参数变化，重复抽帧命中缓存。"""

from __future__ import annotations

import os

import pytest

from panoptes.media import frame_cache, frames as frames_mod


@pytest.fixture(autouse=True)
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("PANOPTES_FRAME_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("PANOPTES_FRAME_CACHE", "1")
    frame_cache.clear()
    yield
    frame_cache.clear()


def _video(tmp_path, name="v.mp4", payload=b"video-1"):
    path = tmp_path / name
    path.write_bytes(payload)
    return path


def test_key_changes_with_content_and_params(tmp_path) -> None:
    video = _video(tmp_path)
    base = {"fps": 2.0, "max_frames": 12}
    k1 = frame_cache.make_key(video, kind="frames.extract", params=base)
    assert k1 == frame_cache.make_key(video, kind="frames.extract", params=dict(base))
    assert k1 != frame_cache.make_key(video, kind="frames.extract",
                                      params={**base, "fps": 4.0})
    # 文件内容变化（即使同名）必须让旧缓存失效
    video.write_bytes(b"video-2-longer")
    k2 = frame_cache.make_key(video, kind="frames.extract", params=base)
    assert k2 != k1


def test_store_load_and_clear(tmp_path) -> None:
    key = "a" * 32
    frame_cache.store(key, {"frames": ["x"], "stamps": [0.0], "scale": 1.0})
    assert frame_cache.load(key) == {"frames": ["x"], "stamps": [0.0], "scale": 1.0}
    stats = frame_cache.stats()
    assert stats["entries"] == 1 and stats["bytes"] > 0
    assert frame_cache.clear() == 1
    assert frame_cache.load(key) is None


def test_disabled_never_touches_disk(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("PANOPTES_FRAME_CACHE", "0")
    key = "b" * 32
    frame_cache.store(key, {"frames": ["x"]})
    assert frame_cache.load(key) is None
    assert frame_cache.stats()["entries"] == 0


def test_extract_second_call_hits_cache(tmp_path, monkeypatch) -> None:
    video = _video(tmp_path)
    calls: list[int] = []

    def fake_extract(*args, **kwargs):
        calls.append(1)
        return frames_mod.ExtractedFrames(
            timestamps=[0.0], b64_jpegs=["b64"], kept_indices=[0],
            total_frames=1, dedup_threshold=None, width=640, height=360)

    monkeypatch.setattr(frames_mod, "_extract_uncached", fake_extract)
    first = frames_mod.extract(video, 0.0, 1.0, fps=2.0)
    second = frames_mod.extract(video, 0.0, 1.0, fps=2.0)
    assert len(calls) == 1, "第二次必须命中缓存，不得再解码"
    assert second.b64_jpegs == first.b64_jpegs == ["b64"]
    assert frame_cache.stats()["entries"] == 1


def test_empty_result_is_not_cached(tmp_path, monkeypatch) -> None:
    video = _video(tmp_path)
    monkeypatch.setattr(frames_mod, "_extract_uncached", lambda *a, **k: frames_mod.ExtractedFrames(
        [], [], [], 0, None, 640, 0))
    frames_mod.extract(video, 0.0, 1.0, fps=2.0)
    assert frame_cache.stats()["entries"] == 0


def test_file_replacement_invalidates_cache(tmp_path, monkeypatch) -> None:
    video = _video(tmp_path)
    calls: list[int] = []

    def fake_extract(*args, **kwargs):
        calls.append(1)
        return frames_mod.ExtractedFrames([0.0], [str(len(calls))], [0], 1, None, 640, 360)

    monkeypatch.setattr(frames_mod, "_extract_uncached", fake_extract)
    frames_mod.extract(video, 0.0, 1.0, fps=2.0)
    frames_mod.extract(video, 0.0, 1.0, fps=2.0)
    assert len(calls) == 1
    video.write_bytes(b"replaced-content")
    os.utime(video, None)
    frames_mod.extract(video, 0.0, 1.0, fps=2.0)
    assert len(calls) == 2, "文件变化后必须重新抽帧"
