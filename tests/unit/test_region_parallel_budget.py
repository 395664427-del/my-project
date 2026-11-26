"""055 T025（US3 · FR-011–014）：有界并行预算单测。

覆盖：
- max_parallel_children 投影（medium=1/high=2/max=4，各时长桶一致）；
- 每源 effort 分桶独立投影（不平均摊派）+ 区域墙钟=逐源之和/并行折减（provisional）；
- 平台 fan-out 排队投影（task_concurrency=1/tenant=2 默认串行，调参文档化）；
- 实际并发 ≤ 投影上限 + 排队位置可审计 + 失败隔离；
- 成本双账无串账（逐源独立向量，未知轴 null 不以 0 冒充）；
- T028 显式七项指纹 + CacheLookup 命中声明（match/fingerprint_match 唯一判据）；
- A4 案卷自动融合（确定性零模型 + V35 落库 + 加法字段 region_dossier）。

零模型调用、零网络、零密钥；合成执行器 + 临时 SQLite（V35 自动迁移）。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

from panoptes.agent import effort as effort_mod
from panoptes.agent import investigation
from panoptes.agent.loop import fingerprint as fp
from panoptes.agent.loop import multisource as multisource_mod
from panoptes.media import frame_cache
from panoptes.platform import repo
from panoptes.platform.config import PlatformSettings, region_queue_projection
from panoptes.platform.db import Database

TENANT = "t_region_parallel"
USER = "u_region_parallel"


# ---------------------------------------------------------------------------
# 投影（T027）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("level,cap", [("medium", 1), ("high", 2), ("max", 4)])
def test_max_parallel_children_projection(level: str, cap: int) -> None:
    for duration in (10.0, 300.0, 1200.0, 1800.0, 3600.0):
        prof = effort_mod.project_effort_profile(level, duration)
        assert prof.max_parallel_children == cap
        # 语义不得与窗口级并行混用（R3）。
        assert prof.max_parallel_windows >= 1


def test_region_projection_per_source_buckets() -> None:
    sources = [
        {"source_id": "a", "duration_s": 30.0},     # short
        {"source_id": "b", "duration_s": 300.0},    # medium
        {"source_id": "c", "duration_s": 1200.0},   # long
        {"source_id": "d", "duration_s": 1800.0},   # long_30m
    ]
    proj = effort_mod.project_region_effort("high", sources)
    assert proj["provisional"] is True
    assert proj["parallel_cap"] == 2
    rows = {row["source_id"]: row for row in proj["per_source"]}
    assert [rows[k]["duration_bucket"] for k in "abcd"] == ["short", "medium", "long", "long_30m"]
    # 每源预算 = 该源自己桶的独立投影，不是平均摊派。
    for row in proj["per_source"]:
        own = effort_mod.project_effort_profile("high", row["duration_s"])
        assert row["max_model_calls"] == own.max_model_calls
        assert row["max_wall_s"] == own.max_wall_s
    assert proj["totals"]["max_model_calls"] == sum(r["max_model_calls"] for r in rows.values())
    serial = proj["totals"]["serial_wall_s"]
    assert serial == pytest.approx(sum(r["max_wall_s"] for r in rows.values()))
    # 并行折减：投影墙钟 ≤ 串行和，且 ≥ 最长单源（物理下界）+ 父合成余量。
    assert proj["region_wall_projection_s"] <= serial + proj["parent_synthesis_wall_s"]
    assert proj["region_wall_projection_s"] >= max(r["max_wall_s"] for r in rows.values())


def test_region_projection_platform_queue_default_serial() -> None:
    proj = effort_mod.project_region_effort(
        "high", [{"source_id": "a", "duration_s": 1800.0},
                 {"source_id": "b", "duration_s": 1800.0}],
        task_concurrency=1, tenant_concurrency=2)
    queue = proj["platform_queue"]
    assert queue["effective_parallel"] == 1
    assert queue["queue_wall_projection_s"] >= proj["totals"]["serial_wall_s"]
    assert queue["applies_to"] == "platform_task_fanout"
    # 调参文档化（非静默）：声明里必须给出环境变量名。
    assert "PANOPTES_TASK_CONCURRENCY" in queue["note_zh"]
    assert "PANOPTES_TASK_CONCURRENCY" in queue["note_en"]
    settings = PlatformSettings()
    gate = region_queue_projection(settings)
    assert gate["task_concurrency"] == settings.task_concurrency
    assert gate["effective_parallel"] == min(settings.task_concurrency, settings.tenant_concurrency)
    assert gate["serial_by_default"] == (gate["effective_parallel"] == 1)


# ---------------------------------------------------------------------------
# 有界并行（T026）
# ---------------------------------------------------------------------------

class _ConcurrencyProbe:
    """注入执行器：记录真实并发峰值（线程安全）。"""

    def __init__(self, *, fail_ids: set[str] | None = None, delay: float = 0.04) -> None:
        self.lock = threading.Lock()
        self.active = 0
        self.peak = 0
        self.calls: list[str] = []
        self.fail_ids = fail_ids or set()
        self.delay = delay

    def __call__(self, video, tasks):
        video_id = str(video.get("id") or "")
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.calls.append(video_id)
        try:
            time.sleep(self.delay)
            if video_id in self.fail_ids:
                raise RuntimeError(f"synthetic failure for {video_id}")
            return {
                "status": "completed",
                "duration_s": float(video.get("duration_s") or 0.0),
                "coverage": {},
                "claims": [],
                "cost": {"calls": 2, "input_tokens": 100, "output_tokens": 20,
                         "wall_ms": None, "amount": None},
            }
        finally:
            with self.lock:
                self.active -= 1


def _videos(n: int, *, duration: float = 45.0) -> list[dict]:
    return [{"id": f"v{i}", "duration_s": duration, "name": f"cam{i}",
             "sha256": f"distinct-synthetic-hash-{i}"} for i in range(n)]


def _investigate(videos: list[dict], probe, *, effort: str = "high", db=None, **kwargs):
    return investigation.investigate(
        db, PlatformSettings(), tenant_id=TENANT, user_id=USER,
        video_ids=[v["id"] for v in videos], videos=videos,
        run_child=probe, effort=effort, **kwargs)


@pytest.mark.parametrize("effort,cap", [("medium", 1), ("high", 2), ("max", 4)])
def test_actual_concurrency_within_projection(effort: str, cap: int) -> None:
    videos = _videos(6)
    probe = _ConcurrencyProbe()
    result = _investigate(videos, probe, effort=effort)
    assert result["status"] == "ok"
    assert probe.peak <= cap
    scheduling = result["scheduling"]
    assert scheduling["parallel_cap"] == cap
    assert scheduling["peak_concurrency"] <= cap
    assert scheduling["mode"] == "bounded_gather"
    assert scheduling["serial_fallback"] is False
    # 排队位置可审计：0..N-1 各一次，逐源带等待/执行墙钟与起止时刻。
    positions = sorted(row["queue_position"] for row in scheduling["queue"])
    assert positions == list(range(6))
    for view in result["child_views"]:
        assert view["parallel_cap"] == cap
        assert view["queue_wait_s"] >= 0.0
        assert view["child_wall_s"] > 0.0
        assert view["started_at"] and view["finished_at"]
    # ChildRun 账本携带起止时刻（落 trace 可审计）。
    for child in result["children"]:
        assert child["started_at"] and child["finished_at"]


def test_medium_is_serial_and_honest() -> None:
    probe = _ConcurrencyProbe()
    result = _investigate(_videos(4), probe, effort="medium")
    assert probe.peak == 1
    assert result["scheduling"]["peak_concurrency"] == 1


def test_failure_isolation_does_not_sink_siblings() -> None:
    videos = _videos(4)
    probe = _ConcurrencyProbe(fail_ids={"v1"})
    result = _investigate(videos, probe)
    assert result["status"] == "ok"  # 非全失败
    by_id = {c["video_id"]: c for c in result["children"]}
    assert by_id["v1"]["status"] == "failed"
    assert by_id["v1"]["error_zh"] and by_id["v1"]["error_en"]
    for vid in ("v0", "v2", "v3"):
        assert by_id[vid]["status"] == "completed"
    assert any("v1" in line for line in result["dossier"]["limitations"])


def test_all_children_failed_degraded() -> None:
    probe = _ConcurrencyProbe(fail_ids={f"v{i}" for i in range(3)})
    result = _investigate(_videos(3), probe)
    assert result["status"] == "degraded"
    assert result["reason"] == "all_children_failed"


def test_max_children_cap_and_skipped_declaration() -> None:
    # 062：MAX_CHILDREN 8→16；用 18 路验证封顶与显式未提交声明（055 语义不变）。
    probe = _ConcurrencyProbe(delay=0.0)
    result = _investigate(_videos(18), probe)
    assert result["migration"]["children_submitted"] == multisource_mod.MAX_CHILDREN == 16
    assert result["migration"]["children_skipped"] == 2
    assert len(probe.calls) == 16
    not_submitted = [row for row in result["merge"]["coverage"]["videos"]
                     if row["status"] == "not_submitted"]
    assert len(not_submitted) == 2
    declared = result["dossier"]["unsubmitted_sources"]
    assert len(declared) == 2
    assert all(row.get("reason_zh") and row.get("reason_en") for row in declared)


# ---------------------------------------------------------------------------
# 成本双账无串账（FR-014 / 051 隔离回归）
# ---------------------------------------------------------------------------

def test_cost_dual_account_no_cross_booking() -> None:
    videos = _videos(3)

    def distinct_child(video, tasks):
        idx = int(str(video["id"])[1:])
        return {
            "status": "completed", "duration_s": 45.0, "coverage": {}, "claims": [],
            "cost": {"calls": idx + 1, "input_tokens": 100 * (idx + 1),
                     "output_tokens": 10 * (idx + 1)},
        }

    result = _investigate(videos, distinct_child)
    account = result["region_cost_account"]
    children = {row["source_id"]: row["account"] for row in account["children"]}
    # 逐源独立向量：各源 token 只属于自己，不串账。
    for idx in range(3):
        acc = children[f"v{idx}"]
        assert acc["model_calls"] == idx + 1
        assert acc["input_tokens"] == 100 * (idx + 1)
        assert acc["output_tokens"] == 10 * (idx + 1)
        assert acc["wall_s"] is not None and acc["wall_s"] >= 0.0
        # 未知维度保持 null，不以 0 冒充。
        assert acc["cpu_s"] is None
        assert acc["decoded_frames"] is None
        assert acc["storage_bytes"] is None
    parent = account["parent"]
    assert parent["model_calls"] == 0  # 确定性合并零模型调用（已知 0，非未知）
    assert parent["input_tokens"] is None  # 未提供复核 token ⇒ 未知 null
    assert parent["wall_s"] >= 0.0 and parent["cpu_s"] >= 0.0  # 本轮实测
    # 父账本分列（loop.multisource）：子合计=逐源之和，公共成本不摊进子预算。
    breakdown = result["merge"]["cost"]
    assert breakdown["fields_separate"] is True
    assert breakdown["children_total"]["tokens"] is None or breakdown["children_total"]["tokens"] >= 0
    for idx in range(3):
        assert breakdown["children"][f"v{idx}"]["unknown_axes"]  # 未给轴单列未知


# ---------------------------------------------------------------------------
# T028：显式七项指纹 + CacheLookup 命中声明
# ---------------------------------------------------------------------------

def test_child_fingerprint_seven_items_explicit(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("PANOPTES_FRAME_CACHE_DIR", str(tmp_path / "cache"))
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"synthetic-media-bytes")
    # 字节哈希是权威（make_key 同款语义）：显式指纹必须携带真实内容哈希。
    actual_hash = frame_cache.file_fingerprint(media)["content_hash"]
    fingerprint = frame_cache.child_fingerprint(
        source_id="vA", content_hash=actual_hash, timebase_version="measured-v1",
        model_profile_id="profile-x", criteria_version="pixel-params@1",
        prompt_version="not-applicable@1", kind="frames.extract",
        params={"start": 0.0, "duration": 10.0, "fps": 1.0})
    assert fp.unknown_items(fingerprint) == ()
    for item in ("timebase_version", "model_profile_id", "criteria_version", "prompt_version"):
        assert fingerprint[item]
    key = frame_cache.make_key(media, kind="frames.extract",
                               params={"start": 0.0, "duration": 10.0, "fps": 1.0},
                               fingerprint=fingerprint)
    frame_cache.store(key, {"frames": ["ok"]}, fingerprint=fingerprint,
                      kind="frames.extract", params={"start": 0.0, "duration": 10.0, "fps": 1.0})
    declaration = frame_cache.lookup_declaration(key, fingerprint=fingerprint)
    assert declaration["status"] == "match"
    assert declaration["reason_code"] == "fingerprint_match"
    assert declaration["changed_items"] == []
    assert declaration["reusable"] is True
    assert "payload" not in declaration  # 帧载荷不得进轨迹声明
    assert declaration["declaration_zh"] and declaration["declaration_en"]
    # 时基换代 ⇒ 指纹失配，不得复用（changed_items 可审计）。
    changed = dict(fingerprint, timebase_version="measured-v2")
    stale = frame_cache.lookup_declaration(key, fingerprint=changed)
    assert stale["reusable"] is False
    assert "timebase_version" in stale["changed_items"]


def test_non_frame_kind_unknown_stays_unknown() -> None:
    fingerprint = frame_cache.child_fingerprint(
        source_id="vA", content_hash="abc", timebase_version="v1", kind="ocr")
    assert "model_profile_id" in fp.unknown_items(fingerprint)
    assert fingerprint["model_profile_id"] == "unknown"


def test_cache_audit_passthrough_and_honest_not_declared() -> None:
    videos = _videos(2)
    lookup_hit = {"status": "match", "reason_code": "fingerprint_match", "changed_items": []}
    lookup_miss = {"status": "miss", "reason_code": "cache_miss", "changed_items": []}

    def declaring_child(video, tasks):
        return {"status": "completed", "duration_s": 45.0, "coverage": {}, "claims": [],
                "cost": {}, "cache_lookups": [lookup_hit, lookup_miss]}

    result = _investigate(videos, declaring_child)
    for view in result["child_views"]:
        audit = view["cache_reuse"]
        assert audit["status"] == "declared_by_executor"
        assert audit["hit_count"] == 1  # 只有严格 match 计命中
        assert fp.unknown_items(audit["fingerprint"]) == ()

    def silent_child(video, tasks):
        return {"status": "completed", "duration_s": 45.0, "coverage": {}, "claims": [], "cost": {}}

    result = _investigate(videos, silent_child)
    for view in result["child_views"]:
        audit = view["cache_reuse"]
        assert audit["status"] == "not_declared"
        assert audit["hit_count"] == 0
        assert audit["reusable"] is False
        assert audit["declaration_zh"] and audit["declaration_en"]
        assert fp.unknown_items(audit["fingerprint"]) == ()


# ---------------------------------------------------------------------------
# A4 案卷自动融合（确定性零模型 + V35 + 加法字段）
# ---------------------------------------------------------------------------

def _fusion_fixture(tmp_path: Path, db: Database) -> tuple[list[dict], list[dict]]:
    videos, tasks = [], []
    for i, cam in enumerate(("camA", "camB")):
        vid = f"v_{cam}"
        videos.append({
            "id": vid, "duration_s": 120.0, "name": cam, "camera_id": cam,
            "capture_time": "2026-11-23T08:00:00+00:00", "timezone": "UTC",
            "sha256": f"distinct-hash-{i}",
        })
        run_dir = tmp_path / f"run_{cam}"
        run_dir.mkdir()
        (run_dir / "ledger.json").write_text(json.dumps({"events": [{
            "event_id": "z1_t1_1", "zone": "platform", "track_id": "t1",
            "t_enter": 10.0, "t_exit": 25.0, "dwell_s": 15.0, "max_conf": 0.8,
        }]}), encoding="utf-8")
        tasks.append({"video_id": vid, "run_dir": str(run_dir)})
    group = repo.create_region_group(db, tenant_id=TENANT, user_id=USER,
                                     name_zh="站台", name_en="Platform")
    for video in videos:
        repo.add_region_camera(db, tenant_id=TENANT, user_id=USER,
                               group_id=group["group_id"],
                               camera_id=video["camera_id"], video_id=video["id"])
        repo.create_clock_calibration(db, tenant_id=TENANT, user_id=USER,
                                      video_id=video["id"], alignment="shared")
    return videos, tasks


def test_auto_fusion_persists_and_projects(tmp_path: Path, monkeypatch) -> None:
    db = Database(tmp_path / "fusion.db")
    videos, tasks = _fusion_fixture(tmp_path, db)
    monkeypatch.setattr(repo, "list_tasks", lambda *a, **k: tasks)
    probe = _ConcurrencyProbe(delay=0.0)
    result = _investigate(videos, probe, db=db, investigation_id="inv_t025_fusion")
    fusion = result["region_fusion"]
    assert fusion["model_calls"] == 0
    assert fusion["measurement_artifacts"] == 2
    assert fusion["fused_event_count"] >= 1
    assert fusion["investigation_id"] == "inv_t025_fusion"
    assert fusion["persistence"]["corroborations_written"] >= 2
    dossier = result["dossier"]["region_dossier"]
    assert dossier["schema_version"] == "region-dossier@1"
    assert dossier["lang"] in ("zh", "en")
    assert len(dossier["timeline"]) == 2
    assert dossier["cost"]["parent"]["wall_s"] is not None
    # chat 的 _region_dossier_summary 按同 investigation_id 读持久融合事件。
    rows = repo.list_fused_events(db, tenant_id=TENANT, user_id=USER,
                                  investigation_id="inv_t025_fusion")
    assert len(rows) == fusion["fused_event_count"]
    # 双收窄：他人读不到。
    assert repo.list_fused_events(db, tenant_id=TENANT, user_id="someone_else",
                                  investigation_id="inv_t025_fusion") == []
    # 缺三元组（仅测量轨、无模型原话）的事件不进正文，只进局限（FR-023）。
    assert all(e.get("body_eligible") for e in dossier["fused_events"])
    assert dossier["limitations"]["zh"] and dossier["limitations"]["en"]


def test_single_video_has_no_region_dossier() -> None:
    result = _investigate(_videos(1), _ConcurrencyProbe(delay=0.0))
    assert "region_dossier" not in result
    assert "region_dossier" not in result["dossier"]


def test_rerun_with_derived_id_marks_prior_fused_stale(tmp_path: Path, monkeypatch) -> None:
    db = Database(tmp_path / "rerun.db")
    videos, tasks = _fusion_fixture(tmp_path, db)
    monkeypatch.setattr(repo, "list_tasks", lambda *a, **k: tasks)
    probe = _ConcurrencyProbe(delay=0.0)
    first = _investigate(videos, probe, db=db)  # 不传 investigation_id ⇒ 派生确定性 id
    inv_id = first["region_fusion"]["investigation_id"]
    assert inv_id.startswith("inv_a4_")
    second = _investigate(videos, probe, db=db)
    assert second["region_fusion"]["investigation_id"] == inv_id  # 同源集合确定性一致
    rows = repo.list_fused_events(db, tenant_id=TENANT, user_id=USER, investigation_id=inv_id)
    stale = [r for r in rows if r["stale"]]
    fresh = [r for r in rows if not r["stale"]]
    assert stale, "重跑必须把旧融合结论标 stale（不改写历史审计）"
    assert fresh, "重跑落新融合行"
    assert all(r["version"] >= 2 for r in stale)


def test_fusion_failure_is_honest_not_fabricated(tmp_path: Path, monkeypatch) -> None:
    db = Database(tmp_path / "fusion_fail.db")
    videos, tasks = _fusion_fixture(tmp_path, db)
    monkeypatch.setattr(repo, "list_tasks", lambda *a, **k: tasks)

    def _boom(*a, **k):
        raise RuntimeError("synthetic fusion failure")

    monkeypatch.setattr("panoptes.agent.session.region_fusion.fuse_region_events", _boom)
    result = _investigate(videos, _ConcurrencyProbe(delay=0.0), db=db)
    assert result["status"] == "ok"  # 子勘查成功；融合失败不拖垮案卷
    assert "region_dossier" not in result
    error = result["dossier"]["region_fusion_error"]
    assert error["declaration_zh"] and error["declaration_en"]
    assert "不伪造" in error["declaration_zh"]
