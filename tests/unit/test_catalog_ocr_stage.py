"""T030：OCR BUILD stage——单帧失败不丢整批、覆盖不足/失败过多即 failed。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.catalog import artifacts as artifacts_mod
from panoptes.catalog import ocr_stage
from panoptes.catalog.store import CatalogStore


def _profile(duration: float = 10.0) -> SimpleNamespace:
    return SimpleNamespace(duration_s=duration, content_hash="sha_ocr")


@pytest.fixture()
def stores(tmp_path):
    root = tmp_path / "catalog" / "v1"
    root.mkdir(parents=True)
    return CatalogStore(root, video_id="v1"), artifacts_mod.ArtifactStore(root)


def _frames(duration: float = 10.0, fps: float = 1.0):
    return [(i / fps, "eA==") for i in range(int(duration * fps))]


def _ocr_ok(window):
    return {"ok": True, "text": f"文字@{float(window['t0']):.0f}", "confidence": None}


def _ocr_mixed(fail_every: int = 5):
    def _fn(window):
        index = int(round(float(window["t0"])))
        if index % fail_every == 0:
            return {"ok": False, "error": "backend_timeout"}
        return {"ok": True, "text": f"文字@{index}", "confidence": None}
    return _fn


def test_ocr_ready_with_mixed_single_frame_failures(stores) -> None:
    store, artifacts = stores
    run = ocr_stage.run_ocr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            frames_fn=lambda profile: _frames(),
                            ocr_fn=_ocr_mixed(fail_every=5))
    assert run.record.status.value == "ready", run.record.error
    art = artifacts.payload("ocr")
    assert art["coverage"]["processed_frames"] == art["coverage"]["expected_frames"] == 10
    assert art["failed"] == 2  # t=0 与 t=5 失败，其余照常
    assert art["text_count"] == 8


def test_ocr_too_many_failures_marks_failed(stores) -> None:
    store, artifacts = stores
    run = ocr_stage.run_ocr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            frames_fn=lambda profile: _frames(),
                            ocr_fn=_ocr_mixed(fail_every=2))  # 5/10 失败 > 30%
    assert run.record.status.value == "failed"
    assert "quality_gate_failed" in (run.record.error or "")


def test_ocr_short_coverage_marks_failed(stores) -> None:
    store, artifacts = stores
    run = ocr_stage.run_ocr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            frames_fn=lambda profile: _frames()[:5],
                            ocr_fn=_ocr_ok)
    assert run.record.status.value == "failed"
    assert "ocr_sampling_coverage" in (run.record.error or "")


def test_ocr_no_frames_is_failed_not_ready(stores) -> None:
    store, artifacts = stores
    with pytest.raises(RuntimeError):
        ocr_stage.run_ocr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                          frames_fn=lambda profile: [], ocr_fn=_ocr_ok)
    assert store.stage("ocr") is None  # fn 抛错前未进入 stage？至少不能是 ready


def test_ocr_without_vision_profile_is_failed(stores) -> None:
    store, artifacts = stores
    with pytest.raises(RuntimeError, match="vision_unavailable"):
        ocr_stage.run_ocr(store, artifacts, path="/tmp/x.mp4", profile=_profile())
    assert store.stage("ocr") is None


def test_ocr_artifact_keeps_item_times_and_reasons(stores) -> None:
    store, artifacts = stores
    run = ocr_stage.run_ocr(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                            frames_fn=lambda profile: _frames(),
                            ocr_fn=_ocr_mixed(fail_every=5))
    assert run.record.status.value == "ready"
    items = artifacts.payload("ocr")["items"]
    failed = [item for item in items if item["readability"] == "unavailable"]
    assert failed and all(item["reason_code"] == "ocr_failed" for item in failed)
    assert all("t_start" in item and "t_end" in item for item in items)
