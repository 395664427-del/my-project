"""T026/T027：时基与分镜 stage 接目录框架。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.catalog import artifacts as artifacts_mod
from panoptes.catalog import shots_stage, timebase_stage
from panoptes.catalog.store import CatalogStore
from panoptes.platform.db import Database


def _profile(**over) -> SimpleNamespace:
    base = dict(duration_s=10.0, container_duration_s=10.0, width=320, height=180,
                fps=25.0, nb_frames=250, content_hash="sha_abc")
    base.update(over)
    return SimpleNamespace(**base)


@pytest.fixture()
def stores(tmp_path):
    root = tmp_path / "catalog" / "v1"
    root.mkdir(parents=True)
    return CatalogStore(root, video_id="v1"), artifacts_mod.ArtifactStore(root)


def _shot(t0: float, t1: float) -> SimpleNamespace:
    return SimpleNamespace(t_start=t0, t_end=t1, boundary_score=0.3)


def test_timebase_artifact_has_rational_fps_and_drift() -> None:
    art = timebase_stage.build_artifact(_profile())
    assert art["fps_num"] == 25 and art["fps_den"] == 1
    assert art["n_frames"] == 250
    assert art["drift_ms"] == 0.0
    assert art["vfr"] is False
    assert art["timebase_version"]


def test_timebase_stage_ready_then_idempotent(stores) -> None:
    store, artifacts = stores
    first = timebase_stage.run_timebase(store, artifacts, path="/tmp/x.mp4",
                                        profile=_profile())
    assert not first.skipped and first.record.status.value == "ready"
    assert artifacts.read("timebase")["payload"]["n_frames"] == 250
    second = timebase_stage.run_timebase(store, artifacts, path="/tmp/x.mp4",
                                         profile=_profile())
    assert second.skipped, "同一内容哈希+版本+参数必须跳过"


def test_timebase_drift_over_one_frame_fails_stage(stores) -> None:
    store, artifacts = stores
    # 251 帧 @25fps = 10.04s；容器 10.00s → 漂移 ~40ms > 1 帧(40ms) 边界内？
    # 用更明显的 300 帧 @25fps=12s，容器 10s → 2s 漂移，必然失败。
    run = timebase_stage.run_timebase(store, artifacts, path="/tmp/x.mp4",
                                      profile=_profile(nb_frames=300))
    assert run.record.status.value == "failed"
    assert "quality_gate_failed" in (run.record.error or "")
    assert store.stage("timebase").status.value == "failed"


def test_shots_artifact_and_coverage(stores) -> None:
    store, artifacts = stores
    shots = [_shot(0.0, 4.0), _shot(4.0, 10.0)]
    run = shots_stage.run_shots(store, artifacts, path="/tmp/x.mp4",
                                profile=_profile(), detect=lambda *a, **k: shots)
    assert run.record.status.value == "ready"
    art = artifacts.payload("shots")
    assert art["count"] == 2 and art["covered_s"] == 10.0
    assert art["shots"][1]["t_start"] == 4.0


def test_shots_gap_fails_coverage(stores) -> None:
    store, artifacts = stores
    run = shots_stage.run_shots(store, artifacts, path="/tmp/x.mp4", profile=_profile(),
                                detect=lambda *a, **k: [_shot(0.0, 8.0)])
    assert run.record.status.value == "failed"
    assert "quality_gate_failed" in (run.record.error or "")


def test_shots_exception_marks_failed_not_ready(stores) -> None:
    store, artifacts = stores

    def _boom(*args, **kwargs):
        raise RuntimeError("ffmpeg missing")

    run = shots_stage.run_shots(store, artifacts, path="/tmp/x.mp4",
                                profile=_profile(), detect=_boom)
    assert run.record.status.value == "failed"
    assert "RuntimeError" in (run.record.error or "")


def test_timebase_row_written_to_v25(tmp_path) -> None:
    db = Database(tmp_path / "tb.db")
    art = timebase_stage.build_artifact(_profile())
    tid = timebase_stage.write_timebase_row(db, tenant_id="t", user_id="u",
                                            video_id="v1", artifact=art)
    rows = db.query("SELECT timebase_id, n_frames, fps_num, fps_den FROM timebases"
                    " WHERE timebase_id = ?", (tid,))
    assert rows and dict(rows[0])["n_frames"] == 250
    # 重复写不新增（UNIQUE 幂等）
    again = timebase_stage.write_timebase_row(
        db, tenant_id="t", user_id="u", video_id="v1", artifact=art, timebase_id=tid)
    assert again == tid
