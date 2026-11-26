"""T032（055 US4）：时钟对齐三态 / 未知 offset null≠0 / 拓扑门控 / 修正 stale 传播。

合成单测：不读视频、不调模型。时间线投影走 `session/region_timeline`（复用
`SourceSpec.to_shared_window` 语义），拓扑门控走 `loop/camera_topology` 原语，
修正传播走 V35 repo 助手（真 SQLite，零重解码）。
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.loop.camera_topology import (  # noqa: E402
    CameraEdge,
    CameraTopology,
    measured_offset,
    unknown_offset,
)
from panoptes.agent.session.multisource import MultiSourceError, SourceSpec  # noqa: E402
from panoptes.agent.session.contracts import Window  # noqa: E402
from panoptes.agent.session.region_timeline import (  # noqa: E402
    DEFAULT_UNCERTAINTY_S,
    build_region_timeline,
)
from panoptes.platform import repo  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402

pytestmark = pytest.mark.unit

CAPTURE = "2026-11-23T10:00:00+08:00"


def _source(source_id: str, camera_id: str, *, capture: str | None = CAPTURE,
            duration: float = 10.0) -> dict:
    return {"source_id": source_id, "camera_id": camera_id,
            "capture_time": capture or "", "timezone": "Asia/Shanghai",
            "duration_s": duration}


def _wall(item: dict) -> datetime | None:
    raw = item.get("wall_start")
    return datetime.fromisoformat(raw) if raw else None


# -- 对齐三态（FR-016/017，SC-004 三口径误差 <0.1s） --------------------

def test_alignment_three_states_and_wall_projection() -> None:
    sources = [_source("v_a", "camA"), _source("v_b", "camB"), _source("v_c", "camC")]
    calibrations = {
        "v_a": {"alignment": "shared", "offset_s": None, "uncertainty_s": 0.0},
        "v_b": {"alignment": "measured", "offset_s": 2.5, "uncertainty_s": 0.2},
        # v_c 无标定 → unknown
    }
    out = build_region_timeline(sources, calibrations)
    items = {item["source_video_id"]: item for item in out["items"]}
    assert [items[k]["alignment"] for k in ("v_a", "v_b", "v_c")] == \
        ["shared", "measured", "unknown"]
    # 三口径：本路 0–10s；共享口径 measured = local + offset；墙钟 = capture + 共享。
    a, b = items["v_a"], items["v_b"]
    assert a["local_t_start"] == 0.0 and a["local_t_end"] == 10.0
    assert a["shared_t_start"] == 0.0 and a["shared_t_end"] == 10.0
    assert b["shared_t_start"] == pytest.approx(2.5, abs=1e-6)
    assert b["shared_t_end"] == pytest.approx(12.5, abs=1e-6)
    anchor = datetime.fromisoformat(CAPTURE)
    assert abs((_wall(a) - anchor).total_seconds()) < 0.1
    assert abs((_wall(b) - anchor).total_seconds() - 2.5) < 0.1
    assert a["wall_end"] and b["wall_end"]
    # 墙钟是 tz-aware ISO8601（UTC 投影）。
    assert _wall(a).utcoffset().total_seconds() == 0
    assert out["unaligned_sources"] and out["unaligned_sources"][0]["source_id"] == "v_c"


def test_unknown_offset_is_null_not_zero() -> None:
    out = build_region_timeline([_source("v_x", "camX")], {})
    item = out["items"][0]
    assert item["alignment"] == "unknown"
    # 未知偏移绝不写 0：共享时刻与墙钟一律 null，只给 ±60s 扩窗边界。
    assert item["shared_t_start"] is None and item["shared_t_end"] is None
    assert item["wall_start"] is None and item["wall_end"] is None
    assert item["uncertainty_s"] == DEFAULT_UNCERTAINTY_S == 60.0
    assert item["lower_t_start"] == pytest.approx(-60.0)
    assert item["upper_t_end"] == pytest.approx(70.0)
    # camera_topology 原语同口径：未知偏移 offset_ms=None、置信 0。
    clock = unknown_offset()
    assert clock.offset_ms is None and clock.confidence == 0.0 and clock.unknown is True


def test_missing_capture_time_forces_unknown_even_with_calibration() -> None:
    source = _source("v_noanchor", "camN", capture=None)
    calibrations = {"v_noanchor": {"alignment": "measured", "offset_s": 1.0,
                                   "uncertainty_s": 0.5}}
    out = build_region_timeline([source], calibrations)
    item = out["items"][0]
    assert item["alignment"] == "unknown"
    assert item["wall_start"] is None and item["wall_end"] is None
    assert out["unaligned_sources"][0]["reason_code"] == "missing_capture_time"


def test_unaligned_declaration_is_bilingual_and_explicit() -> None:
    out = build_region_timeline([_source("v_u", "camU")], {})
    item = out["items"][0]
    assert "未做墙钟对齐" in item["declaration_zh"]
    assert "No wall-clock alignment" in item["declaration_en"]
    entry = out["unaligned_sources"][0]
    assert entry["declaration_zh"] and entry["declaration_en"]
    assert entry["uncertainty_s"] == 60.0


def test_each_source_keeps_its_own_timebase() -> None:
    out = build_region_timeline([_source("v_a", "camA"), _source("v_b", "camB")], {})
    bases = [item["timebase_id"] for item in out["items"]]
    assert bases == ["tb_v_a", "tb_v_b"] and len(set(bases)) == 2
    # 混用彼此时基被既有契约拒绝（不另造第二套时钟逻辑）。
    spec = SourceSpec(
        source_id="v_a", content_hash="hash-v_a-0001", timebase_id="tb_v_a",
        timebase_version="unverified@1", media_kind="video", duplicate_of=None,
        independence_group_id="v_a", camera_id="camA",
    )
    foreign = Window(t_start=0.0, t_end=5.0, timebase_id="tb_v_b",
                     timebase_version="unverified@1")
    with pytest.raises(MultiSourceError) as exc:
        spec.to_shared_window(foreign)
    assert exc.value.code == "source_timebase_mismatch"


def test_correction_recomputes_without_decode() -> None:
    source = _source("v_m", "camM")
    before = build_region_timeline(
        [source], {"v_m": {"alignment": "measured", "offset_s": 1.0, "uncertainty_s": 0.1}})
    after = build_region_timeline(
        [source], {"v_m": {"alignment": "measured", "offset_s": 4.0, "uncertainty_s": 0.1}})
    delta = (_wall(after["items"][0]) - _wall(before["items"][0])).total_seconds()
    assert delta == pytest.approx(3.0, abs=1e-6)  # 纯投影重算，零重解码


def test_invalid_capture_time_degrades_to_unknown() -> None:
    out = build_region_timeline([_source("v_bad", "camB", capture="not-a-date")], {})
    assert out["items"][0]["alignment"] == "unknown"
    assert out["unaligned_sources"][0]["reason_code"] == "invalid_capture_time"


# -- 拓扑门控（FR-018：无边 unknown 非 rejected） -----------------------

def _topology() -> CameraTopology:
    return CameraTopology(edges=[CameraEdge("camA", "camB", min_pass_s=8.0, max_pass_s=20.0)])


def test_reachability_possible_and_rejected_with_trace() -> None:
    topo = _topology()
    offset = measured_offset(0.0, 0.0, confidence=0.9, window_ms=500.0)
    ok = topo.reachability("camA", "camB", elapsed_s=12.0, offset=offset)
    assert ok["verdict"] == "possible" and ok["reason_code"] == "within_pass_time"
    assert ok["trace"] and ok["edge"]["min_pass_s"] == 8.0
    fast = topo.reachability("camA", "camB", elapsed_s=1.0, offset=offset)
    assert fast["verdict"] == "rejected" and fast["reason_code"] == "too_fast"
    slow = topo.reachability("camA", "camB", elapsed_s=60.0, offset=offset)
    assert slow["verdict"] == "rejected" and slow["reason_code"] == "too_slow"


def test_no_topology_edge_is_unknown_not_rejected() -> None:
    topo = CameraTopology()  # 未登记任何边
    result = topo.reachability("camA", "camB", elapsed_s=12.0)
    assert result["verdict"] == "unknown"
    assert result["reason_code"] == "no_topology_edge"
    assert result["verdict"] != "rejected"


def test_unknown_offset_widens_window_to_unknown_boundary() -> None:
    topo = _topology()
    # 未知偏移 ±60s：窗口盖住通行边界 → unknown（不硬拒）。
    result = topo.reachability("camA", "camB", elapsed_s=12.0, offset=unknown_offset())
    assert result["verdict"] == "unknown"
    assert result["reason_code"] == "boundary_uncertain"
    assert result["offset"]["unknown"] is True
    assert result["uncertainty_s"] == 60.0


# -- 修正 version+1 + stale 传播（FR-019，V35 repo 助手） ----------------

@pytest.fixture()
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "region_clock.db")


def _owner(db: Database) -> tuple[str, str]:
    tenant = repo.create_tenant(db, "区域时钟测试租户")
    user = repo.create_user(db, tenant_id=tenant["id"], username="clock_u1",
                            password="Passw0rd-123")
    return tenant["id"], user["id"]


def test_calibration_correction_bumps_version_and_supersedes(db: Database) -> None:
    tid, uid = _owner(db)
    video = repo.create_video(db, tenant_id=tid, user_id=uid, name="c.mp4",
                              rel_path="uploads/c.mp4", size_bytes=1,
                              probe={"duration_s": 10.0})
    cal = repo.create_clock_calibration(
        db, tenant_id=tid, user_id=uid, video_id=video["id"],
        offset_s=1.0, uncertainty_s=0.5, offset_source="manual", alignment="measured")
    assert cal["version"] == 1 and cal["offset_s"] == 1.0
    updated = repo.update_clock_calibration(db, tid, uid, cal["calibration_id"],
                                            {"offset_s": 2.0})
    assert updated["version"] == 2
    assert updated["supersedes"] == cal["calibration_id"]
    assert updated["offset_s"] == 2.0
    # 未知对齐修正：偏移必须落 NULL，绝不写 0。
    unknown = repo.update_clock_calibration(db, tid, uid, cal["calibration_id"],
                                            {"alignment": "unknown", "offset_s": None})
    assert unknown["alignment"] == "unknown" and unknown["offset_s"] is None
    assert unknown["version"] == 3


def test_unknown_calibration_never_stores_zero_offset(db: Database) -> None:
    tid, uid = _owner(db)
    video = repo.create_video(db, tenant_id=tid, user_id=uid, name="u.mp4",
                              rel_path="uploads/u.mp4", size_bytes=1,
                              probe={"duration_s": 5.0})
    cal = repo.create_clock_calibration(db, tenant_id=tid, user_id=uid,
                                        video_id=video["id"], alignment="unknown")
    assert cal["offset_s"] is None  # NULL ≠ 0
    assert cal["uncertainty_s"] == 60.0


def test_edge_correction_and_fused_event_stale_propagation(db: Database) -> None:
    tid, uid = _owner(db)
    group = repo.create_region_group(db, tenant_id=tid, user_id=uid,
                                     name_zh="区域", name_en="Region")
    edge = repo.create_topology_edge(db, tenant_id=tid, user_id=uid,
                                     group_id=group["group_id"],
                                     from_camera="camA", to_camera="camB",
                                     min_pass_s=8.0, max_pass_s=20.0)
    assert edge["version"] == 1
    video = repo.create_video(db, tenant_id=tid, user_id=uid, name="s.mp4",
                              rel_path="uploads/s.mp4", size_bytes=1,
                              probe={"duration_s": 10.0})
    event = repo.create_fused_event(
        db, tenant_id=tid, user_id=uid, investigation_id="inv_clock_test",
        subject_key="zone:gate", subject_key_kind="zone_region",
        event_type="intrusion", camera_ids=["camA", "camB"],
        group_id=group["group_id"], name_zh="闯入", name_en="Intrusion")
    repo.add_event_corroboration(db, tenant_id=tid, user_id=uid,
                                 fused_event_id=event["fused_event_id"],
                                 source_video_id=video["id"],
                                 source_event_ref="evt_1", track="measurement")
    assert event["stale"] == 0 and event["version"] == 1
    # 拓扑修正 → version+1，依赖融合事件 stale=true/version+1（不改写历史审计）。
    updated = repo.update_topology_edge(db, tid, uid, edge["edge_id"], {"min_pass_s": 6.0})
    assert updated["version"] == 2
    marked = repo.mark_fused_events_stale(db, tenant_id=tid, user_id=uid,
                                          group_id=group["group_id"])
    assert marked == 1
    after = repo.get_fused_event(db, tid, event["fused_event_id"], uid)
    assert after["stale"] == 1 and after["version"] == 2
    assert after["name_zh"] == "闯入"  # 历史事实保留
    # 删边后 reachability 退 unknown（非 rejected）。
    assert repo.delete_topology_edge(db, tid, uid, edge["edge_id"]) is True
    topo = CameraTopology(edges=repo.list_topology_edges(
        db, tenant_id=tid, user_id=uid, group_id=group["group_id"]))
    assert topo.reachability("camA", "camB", elapsed_s=12.0)["verdict"] == "unknown"


def test_timeline_reflects_corrected_calibration_zero_decode(db: Database) -> None:
    tid, uid = _owner(db)
    video = repo.create_video(db, tenant_id=tid, user_id=uid, name="t.mp4",
                              rel_path="uploads/t.mp4", size_bytes=1,
                              probe={"duration_s": 10.0})
    repo.update_video_metadata(db, tid, uid, video["id"], {
        "camera_id": "camT", "capture_time": CAPTURE, "timezone": "Asia/Shanghai"})
    cal = repo.create_clock_calibration(
        db, tenant_id=tid, user_id=uid, video_id=video["id"],
        offset_s=1.0, uncertainty_s=0.1, offset_source="manual", alignment="measured")
    row = repo.get_video(db, tid, video["id"], uid)
    source = {"source_id": row["id"], "camera_id": row["camera_id"],
              "capture_time": row["capture_time"], "timezone": row["timezone"],
              "duration_s": row["duration_s"]}
    first = build_region_timeline([source], {video["id"]: cal})
    repo.update_clock_calibration(db, tid, uid, cal["calibration_id"], {"offset_s": 5.0})
    latest = repo.latest_clock_calibration(db, tenant_id=tid, user_id=uid,
                                           video_id=video["id"])
    second = build_region_timeline([source], {video["id"]: latest})
    delta = (_wall(second["items"][0]) - _wall(first["items"][0])).total_seconds()
    assert delta == pytest.approx(4.0, abs=1e-6)
