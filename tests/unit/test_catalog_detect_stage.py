"""T028：检测 + 跟踪 BUILD stage（全画幅 2fps、块内建轨、质量门）。

一律用 fake frames_fn（合成 ndarray）+ fake detector，不跑真实视频/权重/网关。
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from panoptes.catalog import artifacts as artifacts_mod
from panoptes.catalog import detect_stage
from panoptes.catalog.stages import stage_key
from panoptes.catalog.store import CatalogStore
from panoptes.smallmodel.types import Detection


def _profile(**over) -> SimpleNamespace:
    base = dict(duration_s=10.0, container_duration_s=10.0, width=320, height=180,
                fps=25.0, nb_frames=250, content_hash="sha_detect")
    base.update(over)
    return SimpleNamespace(**base)


@pytest.fixture()
def stores(tmp_path):
    root = tmp_path / "catalog" / "v1"
    root.mkdir(parents=True)
    return CatalogStore(root, video_id="v1"), artifacts_mod.ArtifactStore(root)


def _frames_for(chunk) -> list[np.ndarray]:
    """按期望帧数返回合成帧（稳定、可数）。"""
    count = int(chunk.get("expected_frames") or 0)
    return [np.zeros((64, 96, 3), dtype=np.uint8) for _ in range(count)]


class FakeDetector:
    """与 `YoloXRoadUserDetector` 同形的假检测器（`.available` / `.detect`）。"""

    available = True
    model_id = "fake_yolox"

    def __init__(self, *, box=(10.0, 10.0, 20.0, 20.0), label="car",
                 confidence=0.9, fail_after: int | None = None,
                 empty: bool = False, frames_with_boxes: set[int] | None = None,
                 frames_expected: int | None = None) -> None:
        self.box = tuple(float(v) for v in box)
        self.label = label
        self.confidence = confidence
        self.fail_after = fail_after
        self.empty = empty
        self.frames_with_boxes = frames_with_boxes
        self.frames_expected = frames_expected
        self.calls: list[tuple[float, int]] = []

    def detect(self, frame, *, t_s: float, frame_index: int):
        self.calls.append((float(t_s), int(frame_index)))
        if self.fail_after is not None and len(self.calls) > self.fail_after:
            raise RuntimeError("gpu oom")
        if self.empty:
            return []
        if self.frames_with_boxes is not None and int(frame_index) not in self.frames_with_boxes:
            return []
        return [Detection(t_s=float(t_s), frame_index=int(frame_index),
                          label=self.label, confidence=self.confidence,
                          bbox=self.box, source="fake")]


# ---------------------------------------------------------------------------
# 就绪路径：产物字段 + 质量报告
# ---------------------------------------------------------------------------
def test_ready_artifact_has_required_fields(stores) -> None:
    store, artifacts = stores
    detector = FakeDetector()
    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=detector, frames_fn=_frames_for,
    )
    assert run.record.status.value == "ready", run.record.error
    assert run.ok
    artifact = artifacts.payload("tracks")
    assert artifact["method"] and artifact["fps"] == 2.0
    assert artifact["coverage"] == {
        "expected_frames": 20, "processed_frames": 20, "fps": 2.0}
    assert artifact["tracks_count"] == 1
    assert artifact["detections_count"] == 20
    assert artifact["breaks_count"] == 0
    assert artifact["track_continuity_rate"] == 1.0
    chunk = artifact["chunks"][0]
    assert chunk["t_start"] == 0.0 and chunk["t_end"] == 10.0
    assert chunk["frames"] == 20
    track = chunk["tracks"][0]
    assert track["track_id"].startswith("c0:")
    assert track["class_name"] == "car"
    assert len(track["boxes"]) == 20
    box = track["boxes"][0]
    assert box["x1"] == 10.0 and box["y2"] == 30.0
    # 质量报告：两道门都在，且通过
    quality = run.record.quality
    assert [check["name"] for check in quality["checks"]] == [
        "detect_coverage", "track_continuity"]
    assert quality["ok"] is True and quality["failed"] == []


def test_frames_fn_receives_chunk_context_and_times(stores) -> None:
    store, artifacts = stores
    seen: list[dict] = []

    def frames_fn(chunk):
        seen.append(dict(chunk))
        count = int(chunk["expected_frames"])
        times = [round(chunk["t_start"] + i * 0.5, 6) for i in range(count)]
        return [np.zeros((8, 8, 3), np.uint8) for _ in range(count)], times

    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(duration_s=4.0),
        detector=FakeDetector(), frames_fn=frames_fn,
    )
    assert run.ok, run.record.error
    assert seen[0]["path"] == "/tmp/x.mp4"
    assert seen[0]["fps"] == 2.0
    assert seen[0]["width"] == 640
    assert seen[0]["expected_frames"] == 8
    assert seen[0]["t_end"] == 4.0
    artifact = artifacts.payload("tracks")
    assert artifact["chunks"][0]["frames"] == 8
    assert artifact["tracks_count"] == 1


# ---------------------------------------------------------------------------
# 块边界：必须显式记 break，不得静默拼接
# ---------------------------------------------------------------------------
def test_chunk_boundaries_are_explicit_breaks(stores) -> None:
    store, artifacts = stores
    detector = FakeDetector()
    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4",
        profile=_profile(duration_s=6.0), fps=2.0, chunk_s=2.0,
        detector=detector, frames_fn=_frames_for,
    )
    assert run.ok, run.record.error
    artifact = artifacts.payload("tracks")
    assert len(artifact["chunks"]) == 3
    assert [chunk["frames"] for chunk in artifact["chunks"]] == [4, 4, 4]

    boundaries = [
        [b for b in chunk["breaks"] if b["reason"] == "chunk_boundary"]
        for chunk in artifact["chunks"]
    ]
    assert boundaries[0] and boundaries[0][0]["at_s"] == 2.0
    assert boundaries[1] and boundaries[1][0]["at_s"] == 4.0
    assert boundaries[2] == [], "最后一块没有后续块，不应有块边界断点"
    assert artifact["breaks_count"] == 2
    assert artifact["track_continuity_rate"] == pytest.approx(round(1 - 2 / 12, 6))

    # 轨道 ID 按块前缀：三块各自独立，跨块没有同 ID 的"同一条轨迹"
    ids = [chunk["tracks"][0]["track_id"] for chunk in artifact["chunks"]]
    assert ids == ["c0:1", "c1:1", "c2:1"]
    assert len({track["track_id"]
                for chunk in artifact["chunks"] for track in chunk["tracks"]}) == 3
    # 框的 frame_index 归一到全局时间轴（不是块内下标）
    first_box = artifact["chunks"][2]["tracks"][0]["boxes"][0]
    assert first_box["t"] == 4.0
    assert first_box["frame_index"] == 8  # 4.0s × 2fps
    # 产物自述：未做跨块 stitching
    assert "stitching" in artifact["note_en"]


def test_track_breaks_are_counted_and_prefixed(stores) -> None:
    """块内断档（目标消失再出现）也要算进 breaks_count 与连续率。"""
    store, artifacts = stores
    # 只在全局帧 0 与 10（0.0s / 5.0s）有检测 → 断档 + 末尾丢失
    detector = FakeDetector(frames_with_boxes={0, 10})
    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=detector, frames_fn=_frames_for,
    )
    artifact = artifacts.payload("tracks")
    assert artifact["detections_count"] == 2
    track_breaks = [
        b for chunk in artifact["chunks"] for b in chunk["breaks"]
        if b["scope"] == "track"
    ]
    assert track_breaks, artifact["chunks"][0]["breaks"]
    assert all(b["track_id"].startswith("c0:") for b in track_breaks)
    assert artifact["breaks_count"] == len(track_breaks)
    assert artifact["track_continuity_rate"] < 0.5
    assert run.record.status.value == "failed"
    assert "track_continuity" in (run.record.error or "")


# ---------------------------------------------------------------------------
# 失败路径：检测器异常 / 缺权重 / 覆盖不足 / 0 轨迹
# ---------------------------------------------------------------------------
def test_detector_error_fails_stage_with_bilingual_reason(stores) -> None:
    store, artifacts = stores
    detector = FakeDetector(fail_after=3)
    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=detector, frames_fn=_frames_for,
    )
    assert run.record.status.value == "failed"
    assert not run.ok
    error = run.record.error or ""
    assert "DetectUnavailable" in error
    assert "检测器在第" in error          # 中文原因
    assert "the detector failed on frame" in error  # 英文原因
    assert store.stage("detect").status.value == "failed"
    assert artifacts.payload("tracks") is None, "失败不得留下半份产物"


def test_missing_detector_weights_fails_stage(stores, tmp_path, monkeypatch) -> None:
    store, artifacts = stores
    missing = tmp_path / "no-such-weights.onnx"
    monkeypatch.setenv(detect_stage.DETECTOR_ENV, str(missing))
    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=None, frames_fn=_frames_for,
    )
    assert run.record.status.value == "failed"
    error = run.record.error or ""
    assert "detector_missing" in error
    assert "检测权重不存在" in error
    assert "detector weights are missing" in error
    assert artifacts.payload("tracks") is None


def test_coverage_shortfall_fails_stage(stores) -> None:
    store, artifacts = stores

    def short_frames(chunk):
        count = max(0, int(chunk["expected_frames"]) - 2)
        return [np.zeros((8, 8, 3), np.uint8) for _ in range(count)]

    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=FakeDetector(), frames_fn=short_frames,
    )
    assert run.record.status.value == "failed"
    assert "detect_coverage" in (run.record.error or "")
    quality = run.record.quality or {}
    failed = [check for check in quality["checks"] if not check["ok"]]
    assert [check["name"] for check in failed] == ["detect_coverage"]
    assert failed[0]["value"] == pytest.approx(0.9)
    # 产物如实记录缺口（状态仍是 failed，不是 ready）
    artifact = artifacts.payload("tracks")
    assert artifact["coverage"] == {
        "expected_frames": 20, "processed_frames": 18, "fps": 2.0}


def test_no_detections_cannot_claim_continuity(stores) -> None:
    """0 检测框 → 连续率 None（空轨迹既不是 0% 也不是 100%）→ stage failed。"""
    store, artifacts = stores
    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=FakeDetector(empty=True), frames_fn=_frames_for,
    )
    artifact = artifacts.payload("tracks")
    assert artifact["tracks_count"] == 0
    assert artifact["detections_count"] == 0
    assert artifact["track_continuity_rate"] is None
    assert run.record.status.value == "failed"
    assert "track_continuity" in (run.record.error or "")


def test_empty_chunk_frames_fail_coverage(stores) -> None:
    """抽帧返回空块：不硬建轨，覆盖率门判 failed。"""
    store, artifacts = stores

    def empty_second_chunk(chunk):
        if int(chunk["index"]) == 1:
            return []
        return _frames_for(chunk)

    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(duration_s=6.0),
        chunk_s=2.0, detector=FakeDetector(), frames_fn=empty_second_chunk,
    )
    artifact = artifacts.payload("tracks")
    assert artifact["chunks"][1]["frames"] == 0
    assert artifact["chunks"][1]["reason_code"] == "frames_unavailable"
    assert artifact["coverage"]["processed_frames"] == 8  # 缺第 2 块的 4 帧
    assert run.record.status.value == "failed"
    assert "detect_coverage" in (run.record.error or "")


def test_frames_fn_error_becomes_failed_stage(stores) -> None:
    store, artifacts = stores

    def broken(chunk):
        raise RuntimeError("ffmpeg not found")

    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=FakeDetector(), frames_fn=broken,
    )
    assert run.record.status.value == "failed"
    error = run.record.error or ""
    assert "frames_unavailable" in error
    assert "抽帧失败" in error and "frame extraction failed" in error


# ---------------------------------------------------------------------------
# 幂等 / 参数指纹 / 分块口径
# ---------------------------------------------------------------------------
def test_second_run_is_skipped_without_detecting(stores) -> None:
    store, artifacts = stores
    detector = FakeDetector()
    first = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=detector, frames_fn=_frames_for,
    )
    assert first.record.status.value == "ready"
    calls = len(detector.calls)
    second = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=detector, frames_fn=_frames_for,
    )
    assert second.skipped is True
    assert len(detector.calls) == calls, "命中幂等时不得再检测/抽帧"


def test_stage_key_uses_params_hash(stores) -> None:
    store, artifacts = stores
    run = detect_stage.run_detect(
        store, artifacts, path="/tmp/x.mp4", profile=_profile(),
        detector=FakeDetector(), frames_fn=_frames_for,
    )
    expected = stage_key("sha_detect", "detect", "1",
                         params_hash=detect_stage.params_hash(
                             fps=2.0, chunk_s=120.0, width=640))
    assert run.record.key == expected
    assert (detect_stage.params_hash(fps=2.0)
            != detect_stage.params_hash(fps=1.0))
    assert (detect_stage.params_hash(chunk_s=120.0)
            != detect_stage.params_hash(chunk_s=60.0))


def test_plan_chunks_expected_frames() -> None:
    assert detect_stage.plan_chunks(10.0, fps=2.0, chunk_s=120.0) == [
        {"index": 0, "t_start": 0.0, "t_end": 10.0, "expected_frames": 20}]
    assert detect_stage.plan_chunks(5.0, fps=2.0, chunk_s=2.0) == [
        {"index": 0, "t_start": 0.0, "t_end": 2.0, "expected_frames": 4},
        {"index": 1, "t_start": 2.0, "t_end": 4.0, "expected_frames": 4},
        {"index": 2, "t_start": 4.0, "t_end": 5.0, "expected_frames": 2},
    ]
    with pytest.raises(detect_stage.DetectUnavailable) as excinfo:
        detect_stage.plan_chunks(0.0)
    assert excinfo.value.code == "duration_invalid"
    assert excinfo.value.zh and excinfo.value.en


def test_detect_coverage_gate_semantics() -> None:
    ok = detect_stage.detect_coverage(20, 20)
    assert ok.ok is True and ok.value == 1.0 and ok.threshold == 1.0
    assert ok.note_zh and ok.note_en
    assert detect_stage.detect_coverage(19, 20).ok is False
    assert detect_stage.detect_coverage(21, 20).ok is False
    assert detect_stage.detect_coverage(0, 0).ok is False
    assert detect_stage.detect_coverage(None, 20).ok is False


def test_quality_checks_include_both_gates() -> None:
    checks = detect_stage.quality_checks({
        "coverage": {"expected_frames": 10, "processed_frames": 10},
        "track_continuity_rate": 0.8,
    })
    assert [check.name for check in checks] == ["detect_coverage", "track_continuity"]
    assert all(check.ok for check in checks)
    failed = detect_stage.quality_checks({
        "coverage": {"expected_frames": 10, "processed_frames": 9},
        "track_continuity_rate": 0.2,
    })
    assert [check.name for check in failed if not check.ok] == [
        "detect_coverage", "track_continuity"]
