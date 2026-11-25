"""056 媒体时基生产接线 / 后台计数 / GC 审计 / 默认配额 / capability_gap / 503 分流。

本文件钉住本轮修复的引擎/助手层语义（lead 在 app.py/platform_tools/__main__ 接线）：
- M1：probe.build_timebase 生产入口 + run_timebase 缺 PTS 自动实测（不再恒 fallback）；
- M2：platform.media.recount_video 后台精确计数（n_frames/fps 口径 + 双收窄）；
- M3：retention.apply 写 gc_apply 追加式审计（双语、dry-run 分流、审计不清理）；
- M5：新注册运营默认配额 20GB/2（旧行不回填，见 test_migrations_version_ledger）；
- H6：capability_gap 终态原件保留并提供播放（output_path=原件 + 双语受限声明）；
- LOW：VideoProbeError.dependency_missing 区分服务端依赖缺失(503)/文件不可读(422)。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.catalog import artifacts as artifacts_mod
from panoptes.catalog import timebase_stage
from panoptes.catalog.store import CatalogStore
from panoptes.media import frames, normalize as norm, probe
from panoptes.media.probe import VideoProbeError
from panoptes.platform import media as platform_media
from panoptes.platform import repo, retention
from panoptes.platform.db import Database
from panoptes.platform.storage import LocalStorage, task_key
from panoptes.timebase import TimeBase

pytestmark = pytest.mark.unit


def _gen(path: Path, *extra: str) -> Path:
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        *extra, str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    return path


@pytest.fixture(scope="module")
def mp4(tmp_path_factory) -> Path:
    return _gen(tmp_path_factory.mktemp("mediaops") / "clip.mp4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-movflags", "+faststart")


@pytest.fixture(scope="module")
def mkv(tmp_path_factory) -> Path:
    return _gen(tmp_path_factory.mktemp("mediaops") / "clip.mkv",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac")


@pytest.fixture()
def stores(tmp_path):
    root = tmp_path / "catalog" / "v1"
    root.mkdir(parents=True)
    return CatalogStore(root, video_id="v1"), artifacts_mod.ArtifactStore(root)


# ---------------------------------------------------------------------------
# M1：三源时基 PTS 生产入口
# ---------------------------------------------------------------------------
def test_build_timebase_production_entry_cfr(mp4):
    tb, source, pts = probe.build_timebase(mp4)
    assert isinstance(tb, TimeBase)
    assert source == "verified_cfr"  # 实测 PTS 证实恒定帧率
    assert len(pts) == 50  # 2s × 25fps
    assert tb.pts_us == tuple(pts)
    assert tb.n_frames == 50


def test_build_timebase_accepts_existing_profile(mp4):
    prof = probe.probe(mp4, count_frames=False)
    tb, source, pts = probe.build_timebase(mp4, profile=prof)
    assert source == "verified_cfr" and len(pts) == 50
    assert tb.duration_s == pytest.approx(2.0, abs=0.05)


def test_build_timebase_pts_failure_degrades_honestly(mp4, monkeypatch):
    def boom(path, *, timeout=180.0):
        raise VideoProbeError("ffprobe 超时（180s）：packet pts")

    monkeypatch.setattr(probe, "measure_packet_pts", boom)
    tb, source, pts = probe.build_timebase(mp4)
    assert source == "synthesized_fallback"  # 如实降级，不伪造 PTS
    assert pts == []
    assert tb.n_frames > 0


def test_build_timebase_probe_failure_propagates_dependency_flag(mp4, monkeypatch):
    def missing(cmd, *a, **k):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(probe.subprocess, "run", missing)
    with pytest.raises(VideoProbeError) as exc:
        probe.build_timebase(mp4)
    assert exc.value.dependency_missing is True  # 上层可回 503


def test_run_timebase_auto_measures_pts_in_production(stores, mp4):
    """不传 pts_us 时自动实测——生产时基不再恒 synthesized_fallback。"""
    store, artifacts = stores
    run = timebase_stage.run_timebase(store, artifacts, path=str(mp4),
                                      content_hash="sha_auto")
    assert run.record.status.value == "ready"
    art = artifacts.read("timebase")["payload"]
    assert art["timebase_source"] == "verified_cfr"
    assert len(art["vfr_json"]) == 50
    assert art["timebase_version"] == TimeBase.from_pts_us(art["vfr_json"]).version


def test_run_timebase_measure_pts_false_is_offline_fallback(stores, mp4):
    store, artifacts = stores
    run = timebase_stage.run_timebase(store, artifacts, path=str(mp4),
                                      content_hash="sha_offline", measure_pts=False)
    assert run.record.status.value == "ready"
    art = artifacts.read("timebase")["payload"]
    assert art["timebase_source"] == "synthesized_fallback"
    assert art["vfr_json"] == []


def test_run_timebase_unreadable_path_degrades_not_crash(stores):
    store, artifacts = stores
    prof = SimpleNamespace(fps=25.0, nb_frames=250, duration_s=10.0,
                           container_duration_s=10.0, stream_duration_s=10.0,
                           width=320, height=180, content_hash="sha_bad")
    run = timebase_stage.run_timebase(store, artifacts, path="/nonexistent/x.mp4",
                                      profile=prof, content_hash="sha_bad")
    assert run.record.status.value == "ready"
    art = artifacts.read("timebase")["payload"]
    assert art["timebase_source"] == "synthesized_fallback"


# ---------------------------------------------------------------------------
# LOW：依赖缺失(503) vs 文件不可读(422)
# ---------------------------------------------------------------------------
def test_probe_missing_dependency_flag(mp4, monkeypatch):
    def missing(cmd, *a, **k):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(probe.subprocess, "run", missing)
    with pytest.raises(VideoProbeError) as exc:
        probe.probe(mp4, count_frames=False)
    assert exc.value.dependency_missing is True


def test_probe_timeout_is_not_dependency_missing(mp4, monkeypatch):
    def timeout(cmd, *a, **k):
        raise subprocess.TimeoutExpired(cmd, 180.0)

    monkeypatch.setattr(probe.subprocess, "run", timeout)
    with pytest.raises(VideoProbeError) as exc:
        probe.probe(mp4, count_frames=False)
    assert exc.value.dependency_missing is False


def test_probe_undecodable_is_not_dependency_missing(tmp_path):
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(b"not a video" * 64)
    with pytest.raises(VideoProbeError) as exc:
        probe.probe(bad, count_frames=False)
    assert exc.value.dependency_missing is False


def test_frames_missing_ffmpeg_carries_dependency_flag(mp4, monkeypatch):
    def missing(cmd, *a, **k):
        raise FileNotFoundError(cmd[0])

    monkeypatch.setattr(frames.subprocess, "run", missing)
    with pytest.raises(VideoProbeError) as exc:
        frames.decode_frames(mp4, 0.0, 1.0, fps=2.0, width=320)
    assert exc.value.dependency_missing is True
    assert isinstance(exc.value, RuntimeError)  # 旧 catch RuntimeError 仍兼容


def test_normalize_error_code_uses_dependency_flag():
    assert norm._probe_error_code(  # noqa: SLF001
        VideoProbeError("x", dependency_missing=True)) == "cloud.upload.probe_dependency_missing"
    assert norm._probe_error_code(  # noqa: SLF001
        VideoProbeError("没有视频流：x")) == "cloud.upload.reason.no_video_stream"


# ---------------------------------------------------------------------------
# H6：capability_gap 原件保留并提供播放（平台可受理）
# ---------------------------------------------------------------------------
def test_capability_gap_offers_original_for_playback(mkv, tmp_path, monkeypatch):
    monkeypatch.setattr(norm, "cv2_one_frame_gate", lambda p: False)
    orig_ffmpeg = norm._ffmpeg  # noqa: SLF001

    def fail_transcode(cmd, *, timeout):
        if "libx264" in cmd:
            return False, "simulated encoder failure"
        return orig_ffmpeg(cmd, timeout=timeout)

    monkeypatch.setattr(norm, "_ffmpeg", fail_transcode)
    sha_before = norm.file_sha256(mkv)
    res = norm.normalize_video(mkv, work_dir=tmp_path / "work")
    # 受理语义：不是 failed、output_path 非空且即原件（存在、可被平台播放面消费）。
    assert res.ingest_status == "capability_gap"
    assert res.output_path is not None and res.output_path == mkv
    assert res.output_path.exists()
    assert res.profile is not None and res.profile.duration_s > 0
    assert res.provenance["capability_gap"] == "analysis_codec_incompatible"
    assert res.provenance["origin_sha256"] == sha_before  # 原件不可变
    assert norm.file_sha256(mkv) == sha_before
    assert res.analysis_limit_zh and res.analysis_limit_en  # 双语受限声明


# ---------------------------------------------------------------------------
# M2：后台精确计数
# ---------------------------------------------------------------------------
def _video_setup(tmp_path):
    db = Database(tmp_path / "t.db")
    t = repo.create_tenant(db, "T")
    u = repo.create_user(db, tenant_id=t["id"], username="u", password="Nimei1234!")
    v = repo.create_video(db, tenant_id=t["id"], user_id=u["id"], name="clip.mp4",
                          rel_path="uploads/clip.mp4", size_bytes=1,
                          probe={"duration_s": 1.9, "fps": 25.0, "n_frames": 48,
                                 "width": 160, "height": 120})
    return db, t, u, v


def test_recount_video_exact_count_and_duration_caliber(tmp_path, mp4):
    db, t, u, v = _video_setup(tmp_path)
    row = platform_media.recount_video(db, tenant_id=t["id"], user_id=u["id"],
                                       video_id=v["id"], path=mp4)
    assert row is not None
    assert row["n_frames"] == 50  # -count_frames 全解码实测
    assert row["fps"] == pytest.approx(25.0)
    assert row["duration_s"] == pytest.approx(50 / 25.0)  # n_frames/fps，非容器时长


def test_recount_video_double_narrowing(tmp_path, mp4):
    db, t, u, v = _video_setup(tmp_path)
    # 跨用户：同形 None，且不写他人的行
    assert platform_media.recount_video(db, tenant_id=t["id"], user_id="u_other",
                                        video_id=v["id"], path=mp4) is None
    assert repo.get_video(db, t["id"], v["id"], u["id"])["n_frames"] == 48
    # 跨租户：同形 None
    assert platform_media.recount_video(db, tenant_id="t_other", user_id=u["id"],
                                        video_id=v["id"], path=mp4) is None


def test_update_video_count_rejects_nonpositive(tmp_path):
    db, t, u, v = _video_setup(tmp_path)
    row = repo.update_video_count(db, t["id"], u["id"], v["id"],
                                  n_frames=0, duration_s=0.0, fps=25.0)
    assert row["n_frames"] == 48  # 不写假值，保留快探值
    row = repo.update_video_count(db, t["id"], u["id"], v["id"],
                                  n_frames=50, duration_s=2.0, fps=0.0)
    assert row["n_frames"] == 48


def test_spawn_video_recount_background(tmp_path, mp4):
    db, t, u, v = _video_setup(tmp_path)
    thread = platform_media.spawn_video_recount(db, tenant_id=t["id"], user_id=u["id"],
                                                video_id=v["id"], path=mp4)
    thread.join(timeout=60)
    assert not thread.is_alive()
    assert repo.get_video(db, t["id"], v["id"], u["id"])["n_frames"] == 50


def test_spawn_video_recount_failure_does_not_raise(tmp_path):
    db, t, u, v = _video_setup(tmp_path)
    thread = platform_media.spawn_video_recount(db, tenant_id=t["id"], user_id=u["id"],
                                                video_id=v["id"],
                                                path=tmp_path / "missing.mp4")
    thread.join(timeout=60)
    assert not thread.is_alive()
    assert repo.get_video(db, t["id"], v["id"], u["id"])["n_frames"] == 48  # 不写假值


# ---------------------------------------------------------------------------
# M3：GC 清理审计（SC-008）
# ---------------------------------------------------------------------------
def _gc_setup(tmp_path, *, retention_days=1):
    db = Database(tmp_path / "gc.db")
    t = repo.create_tenant(db, "甲")
    repo.update_tenant(db, t["id"], {"retention_days": retention_days})
    u = repo.create_user(db, tenant_id=t["id"], username="u1", password="Passw0rd-123")
    v = repo.create_video(db, tenant_id=t["id"], user_id=u["id"], name="a.mp4",
                          rel_path="uploads/a.mp4", size_bytes=1, probe={})
    task = repo.create_task(db, tenant_id=t["id"], user_id=u["id"], video_id=v["id"],
                            mode="scan", concern="", pack="traffic", strictness="normal",
                            lang="zh", model_source="none", model_label="",
                            model_fast="", model_strong="")
    repo.update_task(db, task["id"], status="succeeded",
                     ended_at="2024-01-01T00:00:00+00:00")
    storage = LocalStorage(tmp_path / "objects")
    key = task_key(t["id"], u["id"], task["id"], "report.md")
    storage.put(key, b"report", scope=(t["id"], u["id"]))
    repo.upsert_storage_object(db, tenant_id=t["id"], user_id=u["id"], kind="report",
                               object_key=key, size_bytes=6, task_id=task["id"])
    return db, t, u, v, task, storage, key


def test_apply_writes_gc_apply_audit_bilingual(tmp_path):
    db, t, u, v, task, storage, key = _gc_setup(tmp_path)
    result = retention.apply(db, storage)
    assert result["removed_objects"] == 1
    rows = repo.list_audit(db, t["id"], action="gc_apply")
    assert len(rows) == 1
    assert rows[0]["result"] == "ok"
    d = json.loads(rows[0]["detail"])
    assert d["dry_run"] is False
    assert d["retention_days"] == 1
    assert task["id"] in d["tasks"]
    assert key in d["object_keys"]
    assert d["removed_objects"] == 1 and d["bytes"] == 6
    assert d["note_zh"] and d["note_en"]  # 双语说明同批


def test_dry_run_default_writes_no_audit(tmp_path):
    db, t, u, v, task, storage, key = _gc_setup(tmp_path)
    retention.plan(db, storage)
    assert repo.list_audit(db, t["id"], action="gc_dry_run") == []
    assert repo.list_audit(db, t["id"], action="gc_apply") == []
    assert storage.head(key, scope=(t["id"], u["id"]))  # 未删


def test_dry_run_opt_in_audit_records_but_deletes_nothing(tmp_path):
    db, t, u, v, task, storage, key = _gc_setup(tmp_path)
    retention.plan(db, storage, audit=True)
    rows = repo.list_audit(db, t["id"], action="gc_dry_run")
    assert len(rows) == 1
    d = json.loads(rows[0]["detail"])
    assert d["dry_run"] is True and d["removed_objects"] == 0
    assert d["note_zh"] and d["note_en"]
    assert repo.list_audit(db, t["id"], action="gc_apply") == []  # 不是删除审计
    assert storage.head(key, scope=(t["id"], u["id"]))  # 对象仍在
    assert repo.get_task(db, t["id"], task["id"]) is not None


def test_empty_gc_run_still_leaves_audit(tmp_path):
    db, t, u, v, task, storage, key = _gc_setup(tmp_path, retention_days=0)
    result = retention.apply(db, storage, tenant_id=t["id"])
    assert result["removed_objects"] == 0 and result["tasks"] == []
    rows = repo.list_audit(db, t["id"], action="gc_apply")
    assert len(rows) == 1  # 证明 GC 跑过（即使没删东西）
    d = json.loads(rows[0]["detail"])
    assert d["task_count"] == 0 and d["removed_objects"] == 0
    # 全局空跑（tenant_id=None）：留 tenant_id="" 的全局痕。
    retention.apply(db, storage)
    assert len(repo.list_audit(db, "", action="gc_apply")) == 1


def test_gc_audit_is_never_purged(tmp_path):
    db, t, u, v, task, storage, key = _gc_setup(tmp_path)
    repo.audit(db, action="video_upload", tenant_id=t["id"], user_id=u["id"],
               target=v["id"], detail="earlier")
    retention.apply(db, storage)  # 内部 purge_task_content + soft_delete_task
    actions = [r["action"] for r in repo.list_audit(db, t["id"])]
    assert "video_upload" in actions  # 旧审计不清理
    assert "gc_apply" in actions  # 新审计留痕


def test_cross_tenant_gc_one_audit_row_per_tenant(tmp_path):
    db = Database(tmp_path / "gc2.db")
    storage = LocalStorage(tmp_path / "objects2")
    tids = []
    for name in ("甲", "乙"):
        t = repo.create_tenant(db, name)
        repo.update_tenant(db, t["id"], {"retention_days": 1})
        u = repo.create_user(db, tenant_id=t["id"], username=f"u_{name}",
                             password="Passw0rd-123")
        v = repo.create_video(db, tenant_id=t["id"], user_id=u["id"], name="a.mp4",
                              rel_path="uploads/a.mp4", size_bytes=1, probe={})
        task = repo.create_task(db, tenant_id=t["id"], user_id=u["id"], video_id=v["id"],
                                mode="scan", concern="", pack="traffic",
                                strictness="normal", lang="zh", model_source="none",
                                model_label="", model_fast="", model_strong="")
        repo.update_task(db, task["id"], status="succeeded",
                         ended_at="2024-01-01T00:00:00+00:00")
        tids.append(t["id"])
    retention.apply(db, storage)  # tenant_id=None → 跨租户
    for tid in tids:
        rows = repo.list_audit(db, tid, action="gc_apply")
        assert len(rows) == 1
        assert json.loads(rows[0]["detail"])["retention_days"] == 1


def test_gc_partial_failure_audited_as_partial(tmp_path, monkeypatch):
    db, t, u, v, task, storage, key = _gc_setup(tmp_path)
    key2 = task_key(t["id"], u["id"], task["id"], "hud.mp4")
    storage.put(key2, b"hud", scope=(t["id"], u["id"]))
    repo.upsert_storage_object(db, tenant_id=t["id"], user_id=u["id"], kind="hud",
                               object_key=key2, size_bytes=3, task_id=task["id"])
    orig_delete = storage.delete

    def flaky(k, *, scope):
        if k == key2:
            raise OSError("simulated storage failure")
        return orig_delete(k, scope=scope)

    monkeypatch.setattr(storage, "delete", flaky)
    result = retention.apply(db, storage)
    assert result["removed_objects"] == 1 and len(result["errors"]) == 1
    rows = repo.list_audit(db, t["id"], action="gc_apply")
    assert rows[0]["result"] == "partial"
    d = json.loads(rows[0]["detail"])
    assert d["removed_objects"] == 1 and len(d["errors"]) == 1
    assert d["errors"][0]["key"] == key2
