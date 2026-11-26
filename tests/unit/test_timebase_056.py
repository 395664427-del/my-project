"""056 T018/T019 聚焦单测：时基 stage V25 加法列 + PTS 口径 + 管线时基消费。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from panoptes.catalog import artifacts as artifacts_mod
from panoptes.catalog import timebase_stage
from panoptes.catalog.store import CatalogStore
from panoptes.models.profile import VideoProfile
from panoptes.platform.db import Database
from panoptes.timebase import TimeBase

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))


def _profile(**over) -> SimpleNamespace:
    base = dict(duration_s=10.0, container_duration_s=10.0, stream_duration_s=10.0,
                width=320, height=180, fps=25.0, nb_frames=250, content_hash="sha_abc")
    base.update(over)
    return SimpleNamespace(**base)


@pytest.fixture()
def stores(tmp_path):
    root = tmp_path / "catalog" / "v1"
    root.mkdir(parents=True)
    return CatalogStore(root, video_id="v1"), artifacts_mod.ArtifactStore(root)


# ---------------------------------------------------------------------------
# T018：build_artifact 的 PTS 口径
# ---------------------------------------------------------------------------
def test_no_pts_is_synthesized_fallback():
    art = timebase_stage.build_artifact(_profile())
    assert art["timebase_source"] == "synthesized_fallback"
    assert art["vfr"] is False
    assert art["vfr_json"] == []
    assert art["stream_duration_s"] == 10.0


def test_cfr_pts_verified():
    pts = [i * 40_000 for i in range(250)]
    art = timebase_stage.build_artifact(_profile(), pts_us=pts)
    assert art["timebase_source"] == "verified_cfr"
    assert art["vfr"] is False
    assert art["vfr_json"] == pts
    tb = TimeBase.from_pts_us(pts)
    assert art["timebase_version"] == tb.version  # 口径不变：hash(n|fps|pts)
    assert art["duration_s"] == 10.0


def test_vfr_pts_must_use_measured_packet_pts():
    pts = [0, 40_000, 80_000, 200_000, 240_000, 400_000]
    prof = _profile(fps=25.0, nb_frames=6, duration_s=0.24, container_duration_s=0.56)
    art = timebase_stage.build_artifact(prof, pts_us=pts)
    assert art["timebase_source"] == "measured_packet_pts"
    assert art["vfr"] is True
    assert art["vfr_json"] == pts
    tb = TimeBase.from_pts_us(pts)
    assert art["timebase_version"] == tb.version
    assert art["duration_s"] == round(tb.duration_s, 6)
    # 禁线性估算：VFR 下 n_frames/声明fps 与实测时长不同，必须取后者。
    assert art["duration_s"] != pytest.approx(6 / 25.0)


def test_header_deviation_over_2pct_forces_measured():
    # 均匀 ~8.5fps 实测 PTS，流声明 25fps（047 MPEG-PS 虚标场景）。
    pts = [i * 117_647 for i in range(85)]
    art = timebase_stage.build_artifact(_profile(fps=25.0, nb_frames=85), pts_us=pts)
    assert art["timebase_source"] == "measured_packet_pts"


def test_run_timebase_with_pts_ready(stores):
    store, artifacts = stores
    pts = [0, 40_000, 80_000, 200_000, 240_000, 400_000]
    tb = TimeBase.from_pts_us(pts)
    prof = _profile(fps=25.0, nb_frames=6, duration_s=tb.duration_s,
                    container_duration_s=tb.duration_s)
    run = timebase_stage.run_timebase(store, artifacts, path="/tmp/x.mp4",
                                      profile=prof, pts_us=pts)
    assert run.record.status.value == "ready"
    art = artifacts.read("timebase")["payload"]
    assert art["timebase_source"] == "measured_packet_pts"
    assert art["vfr_json"] == pts


def test_measured_pts_drift_gate_is_three_source_0_1s(stores):
    store, artifacts = stores
    pts = [i * 40_000 for i in range(250)]  # 25fps CFR 实测表，10s
    # 漂移 60ms = 1.5 帧：旧"1 帧"门会误杀，三口径 <0.1s 门应通过。
    prof = _profile(container_duration_s=10.06)
    run = timebase_stage.run_timebase(store, artifacts, path="/tmp/x.mp4",
                                      profile=prof, pts_us=pts)
    assert run.record.status.value == "ready"


def test_measured_pts_drift_over_0_1s_fails(stores):
    store, artifacts = stores
    pts = [i * 40_000 for i in range(250)]
    prof = _profile(container_duration_s=10.2)  # 200ms > 0.1s → 诚实失败
    run = timebase_stage.run_timebase(store, artifacts, path="/tmp/x.mp4",
                                      profile=prof, pts_us=pts)
    assert run.record.status.value == "failed"


# ---------------------------------------------------------------------------
# T018：write_timebase_row 写 V36 加法列（V25 表）
# ---------------------------------------------------------------------------
def test_write_row_persists_additive_columns(tmp_path):
    db = Database(tmp_path / "tb056.db")
    pts = [i * 40_000 for i in range(250)]
    art = timebase_stage.build_artifact(_profile(), pts_us=pts)
    tid = timebase_stage.write_timebase_row(db, tenant_id="t", user_id="u",
                                            video_id="v1", artifact=art)
    row = db.one(
        "SELECT timebase_source, stream_duration_s, container_duration_s, vfr_json"
        " FROM timebases WHERE timebase_id = ?", (tid,))
    assert row is not None
    assert row["timebase_source"] == "verified_cfr"
    assert row["stream_duration_s"] == pytest.approx(10.0)
    assert row["container_duration_s"] == pytest.approx(10.0)
    assert json.loads(row["vfr_json"]) == pts
    # 幂等：重复写不新增
    again = timebase_stage.write_timebase_row(db, tenant_id="t", user_id="u",
                                              video_id="v1", artifact=art,
                                              timebase_id=tid)
    assert again == tid
    rows = db.query("SELECT timebase_id FROM timebases WHERE video_id = 'v1'")
    assert len(rows) == 1


def test_write_row_defaults_for_legacy_artifact(tmp_path):
    db = Database(tmp_path / "tb056_legacy.db")
    art = timebase_stage.build_artifact(_profile())
    art.pop("timebase_source")
    art.pop("stream_duration_s")
    tid = timebase_stage.write_timebase_row(db, tenant_id="t", user_id="u",
                                            video_id="v2", artifact=art)
    row = db.one("SELECT timebase_source, stream_duration_s FROM timebases"
                 " WHERE timebase_id = ?", (tid,))
    assert row["timebase_source"] == "synthesized_fallback"
    assert row["stream_duration_s"] is None


# ---------------------------------------------------------------------------
# T019：管线消费统一 VideoProfile/TimeBase（不再 cv2 容器声明）
# ---------------------------------------------------------------------------
W, H, FPS, SECONDS = 160, 120, 8.0, 2.0


@pytest.fixture(scope="module")
def tiny_video(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("tb056vid") / "tiny.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    assert writer.isOpened()
    for _i in range(int(FPS * SECONDS)):
        frame = np.full((H, W, 3), (40, 40, 40), dtype=np.uint8)
        cv2.rectangle(frame, (20, 20), (60, 50), (200, 200, 200), -1)
        writer.write(frame)
    writer.release()
    return path


class _NoDets:
    def detect_tiled(self, frame, *, t_s, frame_index, grid=1, overlap=0.0):
        return []


def _fake_profile() -> VideoProfile:
    # 与 cv2 容器声明（8fps/16帧）故意不同：证明管线消费的是统一档案。
    return VideoProfile(video_id="tiny", path="tiny.mp4", n_frames=8, fps=4.0,
                        width=W, height=H, container="mov,mp4,m4a,3gp,3g2,mj2",
                        codec="mpeg4")


def test_stats_pipeline_consumes_unified_profile(tiny_video, tmp_path, monkeypatch):
    from panoptes.pipeline import stats_pipeline
    from panoptes.scenario.packs.flow_stats import PACK

    seen: list[str] = []

    def fake_probe(path, **kw):
        seen.append(str(path))
        assert kw.get("count_frames") is False  # 快探，不在任务内全解码
        return _fake_profile()

    monkeypatch.setattr(stats_pipeline, "probe", fake_probe)
    result = stats_pipeline.run_statistics(
        tiny_video, out_dir=tmp_path / "stats", pack=PACK, lang="zh",
        detector=_NoDets(), render_hud=False)
    assert seen == [str(tiny_video)]
    assert result.fps == pytest.approx(4.0)  # 来自统一档案，非 cv2.CAP_PROP_FPS
    assert result.duration_s == pytest.approx(2.0)  # n_frames/fps，非 FRAME_COUNT/FPS
    assert result.width == W and result.height == H


def test_stats_pipeline_consumes_injected_timebase(tiny_video, tmp_path):
    from panoptes.pipeline import stats_pipeline
    from panoptes.scenario.packs.flow_stats import PACK

    # VFR 时基（16 帧非均匀 PTS）：时长必须取 PTS 口径。
    pts = [i * 125_000 + (i % 3) * 20_000 for i in range(16)]
    tb = TimeBase.from_pts_us(pts)
    result = stats_pipeline.run_statistics(
        tiny_video, out_dir=tmp_path / "stats_tb", pack=PACK, lang="zh",
        detector=_NoDets(), render_hud=False,
        profile=_fake_profile(), timebase=tb)
    assert result.duration_s == pytest.approx(tb.duration_s)
    assert result.fps == pytest.approx(tb.fps)


def test_zone_pipeline_consumes_unified_profile(tiny_video, tmp_path, monkeypatch):
    from panoptes.pipeline import zone_pipeline
    from panoptes.scenario.packs.zone_intrusion import PACK

    seen: list[str] = []

    def fake_probe(path, **kw):
        seen.append(str(path))
        return _fake_profile()

    monkeypatch.setattr(zone_pipeline, "probe", fake_probe)
    zones = [{"name": "全画面", "polygon": [[0, 0], [1280, 0], [1280, 720], [0, 720]]}]
    result = zone_pipeline.run_zone_monitoring(
        tiny_video, zones=zones, out_dir=tmp_path / "zone", pack=PACK, lang="zh",
        detector=_NoDets(), render_hud=False, preset_intervals=[])
    assert seen == [str(tiny_video)]
    assert result.fps == pytest.approx(4.0)
    assert result.duration_s == pytest.approx(2.0)


def test_stats_pipeline_probe_failure_honest(tiny_video, tmp_path, monkeypatch):
    from panoptes.media.probe import VideoProbeError
    from panoptes.pipeline import stats_pipeline
    from panoptes.scenario.packs.flow_stats import PACK

    def boom(path, **kw):
        raise VideoProbeError("ffprobe 失败（1）：moov atom not found")

    monkeypatch.setattr(stats_pipeline, "probe", boom)
    with pytest.raises(stats_pipeline.StatsError) as exc:
        stats_pipeline.run_statistics(tiny_video, out_dir=tmp_path / "s", pack=PACK,
                                      detector=_NoDets(), render_hud=False)
    assert exc.value.code == "video_unreadable"
