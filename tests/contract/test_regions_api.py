"""T033（055 US4）：`/api/regions/*` 契约测试。

组/边/标定 CRUD、双收窄同形 404、unknown 标定 422、自环 422、reachability 三态、
墙钟时间线三态与 unknown 声明、修正 stale 传播、案卷只读投影（schema 校验）、
fuse 占位 501。真平台 TestClient（support 夹具），零模型调用。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient
from referencing import Registry, Resource

from panoptes.platform import repo
from support import H, client, login_admin, register_user, settings  # noqa: F401

pytestmark = pytest.mark.contract

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "specs/055-region-multisource-investigation/contracts"
CAPTURE = "2026-11-23T10:00:00+08:00"


def _admin_ids(client: TestClient) -> tuple[str, str]:
    db = client.app.state.db
    row = db.one("SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",))
    return row["tenant_id"], row["id"]


def _seed_video(client: TestClient, name: str = "clip.mp4", **metadata) -> dict:
    tid, uid = _admin_ids(client)
    video = repo.create_video(client.app.state.db, tenant_id=tid, user_id=uid,
                              name=name, rel_path=f"uploads/{name}", size_bytes=1,
                              probe={"duration_s": 10.0, "fps": 25.0,
                                     "n_frames": 250, "width": 320, "height": 240})
    if metadata:
        repo.update_video_metadata(client.app.state.db, tid, uid, video["id"], metadata)
        video = repo.get_video(client.app.state.db, tid, video["id"], uid)
    return video


def _seed_group(client: TestClient, **extra) -> dict:
    r = client.post("/api/regions/groups", headers=H,
                    json={"name_zh": "测试区域", "name_en": "Test Region", **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _error_shape(response) -> dict:
    """同形 404 比较：剔除请求标识后必须完全一致。"""
    body = response.json()
    assert body.get("error"), body
    return {k: v for k, v in body["error"].items() if k != "request_id"}


def _dossier_validator() -> jsonschema.Draft7Validator:
    dossier = json.loads((CONTRACTS / "region-dossier.schema.json").read_text(encoding="utf-8"))
    fusion = json.loads((CONTRACTS / "region-fusion.schema.json").read_text(encoding="utf-8"))
    registry = Registry().with_resources([
        ("region-fusion.schema.json", Resource.from_contents(fusion)),
        ("panoptes:055:region-fusion", Resource.from_contents(fusion)),
    ])
    return jsonschema.Draft7Validator(dossier, registry=registry)


# -- 区域组 CRUD（FR-015） ----------------------------------------------

def test_group_crud_lifecycle(client: TestClient) -> None:
    login_admin(client)
    group = _seed_group(client, site_id="site-1")
    gid = group["group_id"]
    assert group["name_zh"] and group["name_en"]
    r = client.get("/api/regions/groups", headers=H)
    assert r.status_code == 200
    assert any(item["group_id"] == gid for item in r.json()["items"])
    video = _seed_video(client, camera_id="camA")
    r = client.post(f"/api/regions/groups/{gid}/cameras", headers=H,
                    json={"camera_id": "camA", "video_id": video["id"]})
    assert r.status_code == 201, r.text
    r = client.get(f"/api/regions/groups/{gid}", headers=H)
    assert r.status_code == 200
    assert r.json()["cameras"][0]["camera_id"] == "camA"
    r = client.patch(f"/api/regions/groups/{gid}", headers=H,
                     json={"name_zh": "改名区域", "name_en": "Renamed Region"})
    assert r.status_code == 200 and r.json()["name_en"] == "Renamed Region"
    r = client.delete(f"/api/regions/groups/{gid}", headers=H)
    assert r.status_code == 200 and r.json()["deleted"] is True
    assert client.get(f"/api/regions/groups/{gid}", headers=H).status_code == 404


def test_group_name_bilingual_required(client: TestClient) -> None:
    login_admin(client)
    for payload in ({"name_zh": "只有中文"}, {"name_en": "English only"},
                    {"name_zh": "  ", "name_en": "x"}):
        r = client.post("/api/regions/groups", headers=H, json=payload)
        assert r.status_code == 422, r.text
        assert r.json()["error"]["code"] == "name_bilingual_required"
        assert r.json()["error"]["detail_zh"] and r.json()["error"]["detail_en"]
    group = _seed_group(client)
    r = client.patch(f"/api/regions/groups/{group['group_id']}", headers=H,
                     json={"name_zh": "只改中文"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "name_bilingual_required"


def test_group_cross_user_and_missing_are_same_shape_404(client: TestClient) -> None:
    login_admin(client)
    group = _seed_group(client)
    register_user(client, "region_bob")  # cookie 切到 bob
    cross = client.get(f"/api/regions/groups/{group['group_id']}", headers=H)
    missing = client.get("/api/regions/groups/rg_does_not_exist", headers=H)
    assert cross.status_code == missing.status_code == 404
    assert _error_shape(cross) == _error_shape(missing)
    for method, path in (
        ("patch", f"/api/regions/groups/{group['group_id']}"),
        ("delete", f"/api/regions/groups/{group['group_id']}"),
        ("post", f"/api/regions/groups/{group['group_id']}/cameras"),
        ("get", f"/api/regions/groups/{group['group_id']}/edges"),
    ):
        kwargs = {"headers": H}
        if method in ("patch", "post"):
            kwargs["json"] = {"camera_id": "camX"}
        r = getattr(client, method)(path, **kwargs)
        assert r.status_code == 404, r.text
    # bob 的列表里看不到 admin 的组。
    r = client.get("/api/regions/groups", headers=H)
    assert all(item["group_id"] != group["group_id"] for item in r.json()["items"])


def test_camera_member_video_must_be_owned(client: TestClient) -> None:
    login_admin(client)
    group = _seed_group(client)
    gid = group["group_id"]
    video = _seed_video(client)
    r = client.post(f"/api/regions/groups/{gid}/cameras", headers=H,
                    json={"camera_id": "camA", "video_id": video["id"]})
    assert r.status_code == 201
    register_user(client, "region_carol")
    cross = client.post(f"/api/regions/groups/{gid}/cameras", headers=H,
                        json={"camera_id": "camB", "video_id": video["id"]})
    missing = client.post(f"/api/regions/groups/{gid}/cameras", headers=H,
                          json={"camera_id": "camB", "video_id": "v_nope"})
    # 组本身也跨用户 → 同形 404（组不存在于 bob/carol 名下）。
    assert cross.status_code == missing.status_code == 404
    assert _error_shape(cross) == _error_shape(missing)


def test_camera_remove_and_missing_member(client: TestClient) -> None:
    login_admin(client)
    group = _seed_group(client)
    gid = group["group_id"]
    client.post(f"/api/regions/groups/{gid}/cameras", headers=H, json={"camera_id": "camA"})
    r = client.delete(f"/api/regions/groups/{gid}/cameras/camA", headers=H)
    assert r.status_code == 200 and r.json()["deleted"] is True
    r = client.delete(f"/api/regions/groups/{gid}/cameras/camA", headers=H)
    assert r.status_code == 404


# -- 拓扑边与 reachability（FR-018） ------------------------------------

def test_edge_crud_and_validation(client: TestClient) -> None:
    login_admin(client)
    gid = _seed_group(client)["group_id"]
    r = client.post(f"/api/regions/groups/{gid}/edges", headers=H,
                    json={"from_camera": "camA", "to_camera": "camB",
                          "min_pass_s": 8.0, "max_pass_s": 20.0})
    assert r.status_code == 201, r.text
    edge = r.json()
    assert edge["version"] == 1
    r = client.get(f"/api/regions/groups/{gid}/edges", headers=H)
    assert r.status_code == 200 and r.json()["count"] == 1
    r = client.patch(f"/api/regions/edges/{edge['edge_id']}", headers=H,
                     json={"min_pass_s": 6.0})
    assert r.status_code == 200 and r.json()["edge"]["version"] == 2
    # 自环 / min>max → 422 invalid_topology_edge（双语）。
    for payload in (
        {"from_camera": "camA", "to_camera": "camA", "min_pass_s": 1.0},
        {"from_camera": "camA", "to_camera": "camB", "min_pass_s": 30.0, "max_pass_s": 10.0},
    ):
        r = client.post(f"/api/regions/groups/{gid}/edges", headers=H, json=payload)
        assert r.status_code == 422, r.text
        assert r.json()["error"]["code"] == "invalid_topology_edge"
        assert r.json()["error"]["detail_zh"] and r.json()["error"]["detail_en"]
    r = client.patch(f"/api/regions/edges/{edge['edge_id']}", headers=H,
                     json={"min_pass_s": 50.0})  #  merged max=20 < 50
    assert r.status_code == 422
    r = client.delete(f"/api/regions/edges/{edge['edge_id']}", headers=H)
    assert r.status_code == 200 and r.json()["deleted"] is True
    assert client.patch(f"/api/regions/edges/{edge['edge_id']}", headers=H,
                        json={"min_pass_s": 1.0}).status_code == 404


def test_reachability_three_states_with_trace(client: TestClient) -> None:
    login_admin(client)
    gid = _seed_group(client)["group_id"]
    client.post(f"/api/regions/groups/{gid}/edges", headers=H,
                json={"from_camera": "camA", "to_camera": "camB",
                      "min_pass_s": 8.0, "max_pass_s": 20.0})
    offset = {"offset_ms": 0.0, "confidence": 0.9, "window_ms": 500.0}
    r = client.post("/api/regions/reachability", headers=H,
                    json={"group_id": gid, "from_camera": "camA", "to_camera": "camB",
                          "elapsed_s": 12.0, "offset": offset})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] == "possible" and body["reason_code"] == "within_pass_time"
    assert body["trace"] and body["trace_summary"]["edge"]["min_pass_s"] == 8.0
    assert body["trace_summary"]["allowed_window"]["allowed_min"] == 6.0
    r = client.post("/api/regions/reachability", headers=H,
                    json={"group_id": gid, "from_camera": "camA", "to_camera": "camB",
                          "elapsed_s": 1.0, "offset": offset})
    assert r.json()["verdict"] == "rejected" and r.json()["reason_code"] == "too_fast"
    # 未登记边 → unknown（非 rejected），带双语声明。
    r = client.post("/api/regions/reachability", headers=H,
                    json={"group_id": gid, "from_camera": "camC", "to_camera": "camD",
                          "elapsed_s": 12.0})
    body = r.json()
    assert body["verdict"] == "unknown" and body["reason_code"] == "no_topology_edge"
    assert body["declaration_zh"] and body["declaration_en"]
    # 未知偏移 ±60s 跨越边界 → unknown。
    r = client.post("/api/regions/reachability", headers=H,
                    json={"group_id": gid, "from_camera": "camA", "to_camera": "camB",
                          "elapsed_s": 12.0})
    assert r.json()["verdict"] == "unknown"
    assert r.json()["reason_code"] == "boundary_uncertain"
    # 缺时刻输入 → 422（双语）。
    r = client.post("/api/regions/reachability", headers=H,
                    json={"group_id": gid, "from_camera": "camA", "to_camera": "camB"})
    assert r.status_code == 422
    assert r.json()["error"]["detail_zh"] and r.json()["error"]["detail_en"]


def test_reachability_degrades_to_unknown_after_edge_delete(client: TestClient) -> None:
    login_admin(client)
    gid = _seed_group(client)["group_id"]
    r = client.post(f"/api/regions/groups/{gid}/edges", headers=H,
                    json={"from_camera": "camA", "to_camera": "camB", "min_pass_s": 8.0})
    edge_id = r.json()["edge_id"]
    offset = {"offset_ms": 0.0, "confidence": 0.9, "window_ms": 500.0}
    before = client.post("/api/regions/reachability", headers=H,
                         json={"group_id": gid, "from_camera": "camA",
                               "to_camera": "camB", "elapsed_s": 12.0, "offset": offset})
    assert before.json()["verdict"] == "possible"
    client.delete(f"/api/regions/edges/{edge_id}", headers=H)
    after = client.post("/api/regions/reachability", headers=H,
                        json={"group_id": gid, "from_camera": "camA",
                              "to_camera": "camB", "elapsed_s": 12.0, "offset": offset})
    assert after.json()["verdict"] == "unknown"
    assert after.json()["reason_code"] == "no_topology_edge"


# -- 时钟标定（FR-016） --------------------------------------------------

def test_calibration_crud_and_unknown_offset_rules(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client, camera_id="camA")
    # unknown + offset 非 null → 422（未知≠0）。
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "unknown", "offset_s": 0.0})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "unknown_offset_must_be_null"
    assert r.json()["error"]["detail_zh"] and r.json()["error"]["detail_en"]
    # unknown 不带 offset → 201，offset_s 落 NULL。
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "unknown"})
    assert r.status_code == 201, r.text
    assert r.json()["offset_s"] is None
    # measured 缺 offset/uncertainty → 422。
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "measured",
                          "offset_source": "manual"})
    assert r.status_code == 422
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "measured",
                          "offset_source": "manual", "offset_s": 1.0})
    assert r.status_code == 422
    # anchor 来源缺锚点 → 422；给锚点则偏移可推导。
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "measured",
                          "offset_source": "anchor", "uncertainty_s": 0.5})
    assert r.status_code == 422
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "measured",
                          "offset_source": "anchor", "uncertainty_s": 0.5,
                          "anchor_from_ms": 1000.0, "anchor_to_ms": 3500.0,
                          "basis_zh": "同一广播锚点", "basis_en": "same broadcast anchor"})
    assert r.status_code == 201, r.text
    cal = r.json()
    assert cal["offset_s"] == pytest.approx(2.5)
    assert cal["version"] == 1
    # 修正 → version+1 + supersedes 链。
    r = client.patch(f"/api/regions/calibrations/{cal['calibration_id']}", headers=H,
                     json={"offset_s": 3.0})
    assert r.status_code == 200, r.text
    updated = r.json()["calibration"]
    assert updated["version"] == 2 and updated["supersedes"] == cal["calibration_id"]
    assert updated["offset_s"] == 3.0
    # 列表含 supersedes 链，按 video_id 收窄。
    r = client.get(f"/api/regions/calibrations?video_id={video['id']}", headers=H)
    assert r.status_code == 200 and r.json()["count"] >= 2
    assert all(item["video_id"] == video["id"] for item in r.json()["items"])


def test_calibration_patch_derives_offset_from_anchors(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client)
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "unknown"})
    cal_id = r.json()["calibration_id"]
    # unknown → measured（锚点实测）：偏移由锚点差推导并落库，version+1。
    r = client.patch(f"/api/regions/calibrations/{cal_id}", headers=H,
                     json={"alignment": "measured", "offset_source": "anchor",
                           "uncertainty_s": 0.5,
                           "anchor_from_ms": 1000.0, "anchor_to_ms": 3500.0})
    assert r.status_code == 200, r.text
    cal = r.json()["calibration"]
    assert cal["offset_s"] == pytest.approx(2.5)
    assert cal["version"] == 2 and cal["alignment"] == "measured"
    # 修正回 unknown 必须显式 null 偏移（未知≠0）。
    r = client.patch(f"/api/regions/calibrations/{cal_id}", headers=H,
                     json={"alignment": "unknown", "offset_s": None})
    assert r.status_code == 200 and r.json()["calibration"]["offset_s"] is None
    r = client.patch(f"/api/regions/calibrations/{cal_id}", headers=H,
                     json={"alignment": "unknown", "offset_s": 1.0})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "unknown_offset_must_be_null"


def test_calibration_cross_user_video_is_404(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client)
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "measured",
                          "offset_source": "manual", "offset_s": 1.0, "uncertainty_s": 0.5})
    cal_id = r.json()["calibration_id"]
    register_user(client, "region_dave")
    cross_create = client.post("/api/regions/calibrations", headers=H,
                               json={"video_id": video["id"], "alignment": "unknown"})
    missing_create = client.post("/api/regions/calibrations", headers=H,
                                 json={"video_id": "v_nope", "alignment": "unknown"})
    assert cross_create.status_code == missing_create.status_code == 404
    assert _error_shape(cross_create) == _error_shape(missing_create)
    cross_patch = client.patch(f"/api/regions/calibrations/{cal_id}", headers=H,
                               json={"offset_s": 9.0})
    missing_patch = client.patch("/api/regions/calibrations/cal_nope", headers=H,
                                 json={"offset_s": 9.0})
    assert cross_patch.status_code == missing_patch.status_code == 404
    assert _error_shape(cross_patch) == _error_shape(missing_patch)
    assert client.get(f"/api/regions/calibrations?video_id={video['id']}",
                      headers=H).status_code == 404


# -- 墙钟时间线（FR-017） ------------------------------------------------

def test_timeline_three_states_and_unknown_declaration(client: TestClient) -> None:
    login_admin(client)
    va = _seed_video(client, "a.mp4", camera_id="camA",
                     capture_time=CAPTURE, timezone="Asia/Shanghai")
    vb = _seed_video(client, "b.mp4", camera_id="camB")  # 缺 capture_time
    client.post("/api/regions/calibrations", headers=H,
                json={"video_id": va["id"], "alignment": "measured",
                      "offset_source": "manual", "offset_s": 2.5, "uncertainty_s": 0.2})
    gid = _seed_group(client)["group_id"]
    for cam, video in (("camA", va), ("camB", vb)):
        client.post(f"/api/regions/groups/{gid}/cameras", headers=H,
                    json={"camera_id": cam, "video_id": video["id"]})
    r = client.post("/api/regions/timeline", headers=H, json={"group_id": gid})
    assert r.status_code == 200, r.text
    body = r.json()
    items = {item["source_camera_id"]: item for item in body["items"]}
    assert items["camA"]["alignment"] == "measured"
    assert items["camA"]["wall_start"] == "2026-11-23T02:00:02.500000+00:00"
    assert items["camA"]["local_t_start"] == 0.0 and items["camA"]["local_t_end"] == 10.0
    # 缺 capture_time → unknown + null 墙钟 + ±60s 扩窗 + 双语显式声明。
    b = items["camB"]
    assert b["alignment"] == "unknown"
    assert b["wall_start"] is None and b["wall_end"] is None
    assert b["uncertainty_s"] == 60.0
    assert b["lower_t_start"] == -60.0 and b["upper_t_end"] == 70.0
    assert "未做墙钟对齐" in b["declaration_zh"]
    assert "No wall-clock alignment" in b["declaration_en"]
    assert body["unaligned_sources"][0]["source_id"] == vb["id"]
    # 逐源唯一 TimeBase。
    assert items["camA"]["timebase_id"] != items["camB"]["timebase_id"]


def test_timeline_explicit_sources_and_narrowing(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client, capture_time=CAPTURE, timezone="Asia/Shanghai")
    r = client.post("/api/regions/timeline", headers=H, json={"source_ids": [video["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 1
    # 无源输入 → 422。
    r = client.post("/api/regions/timeline", headers=H, json={})
    assert r.status_code == 422
    assert r.json()["error"]["detail_zh"] and r.json()["error"]["detail_en"]
    # 跨用户/不存在源 → 同形 404。
    register_user(client, "region_erin")
    cross = client.post("/api/regions/timeline", headers=H, json={"source_ids": [video["id"]]})
    missing = client.post("/api/regions/timeline", headers=H, json={"source_ids": ["v_nope"]})
    assert cross.status_code == missing.status_code == 404
    assert _error_shape(cross) == _error_shape(missing)


def test_timeline_recomputes_after_calibration_patch(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client, camera_id="camA", capture_time=CAPTURE,
                        timezone="Asia/Shanghai")
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "measured",
                          "offset_source": "manual", "offset_s": 1.0, "uncertainty_s": 0.1})
    cal_id = r.json()["calibration_id"]
    before = client.post("/api/regions/timeline", headers=H,
                         json={"source_ids": [video["id"]]}).json()["items"][0]
    r = client.patch(f"/api/regions/calibrations/{cal_id}", headers=H, json={"offset_s": 5.0})
    assert r.status_code == 200
    after = client.post("/api/regions/timeline", headers=H,
                        json={"source_ids": [video["id"]]}).json()["items"][0]
    t0 = datetime.fromisoformat(before["wall_start"])
    t1 = datetime.fromisoformat(after["wall_start"])
    assert (t1 - t0).total_seconds() == pytest.approx(4.0, abs=0.1)  # 零重解码重算


# -- 修正传播（FR-019）与案卷（FR-024） ----------------------------------

def _seed_investigation(client: TestClient, investigation_id: str, video_id: str = "") -> None:
    tid, uid = _admin_ids(client)
    now = datetime.now(UTC).isoformat()
    with client.app.state.db.tx() as cur:
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, video_id,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (investigation_id, tid, uid, video_id, now, now))


def _seed_fused_event(client: TestClient, investigation_id: str, group_id: str,
                      video_id: str, *, body_eligible: bool) -> dict:
    tid, uid = _admin_ids(client)
    event = repo.create_fused_event(
        client.app.state.db, tenant_id=tid, user_id=uid,
        investigation_id=investigation_id, subject_key="zone:gate",
        subject_key_kind="zone_region", event_type="intrusion",
        camera_ids=["camA", "camB"], group_id=group_id,
        alignment="measured", uncertainty_s=0.2,
        wall_start="2026-11-23T02:00:00+00:00", wall_end="2026-11-23T02:00:10+00:00",
        status="confirmed" if body_eligible else "suspected",
        body_eligible=body_eligible,
        evidence_frames=[{"video_id": video_id, "t_start": 0.0, "t_end": 5.0}] if body_eligible else [],
        evidence_measurement={"dwell_s": 5.0} if body_eligible else {},
        evidence_quotes=["有人进入区域"] if body_eligible else [],
        independent_corroboration_count=2 if body_eligible else 1,
        reachability_verdict="possible",
        name_zh="区域闯入", name_en="Region intrusion")
    repo.add_event_corroboration(client.app.state.db, tenant_id=tid, user_id=uid,
                                 fused_event_id=event["fused_event_id"],
                                 source_video_id=video_id, source_event_ref="evt_1",
                                 track="measurement")
    return event


def test_edge_and_calibration_patch_mark_dependents_stale(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client, camera_id="camA")
    gid = _seed_group(client)["group_id"]
    r = client.post(f"/api/regions/groups/{gid}/edges", headers=H,
                    json={"from_camera": "camA", "to_camera": "camB", "min_pass_s": 8.0})
    edge_id = r.json()["edge_id"]
    _seed_investigation(client, "inv_region_stale")
    event = _seed_fused_event(client, "inv_region_stale", gid, video["id"],
                              body_eligible=True)
    # 拓扑修正 → 依赖融合事件 stale。
    r = client.patch(f"/api/regions/edges/{edge_id}", headers=H, json={"min_pass_s": 6.0})
    assert r.status_code == 200 and r.json()["stale_fused_events"] >= 1
    tid, uid = _admin_ids(client)
    after = repo.get_fused_event(client.app.state.db, tid, event["fused_event_id"], uid)
    assert after["stale"] == 1 and after["version"] == 2
    # 标定修正 → 按佐证来源传播 stale（独立勘查的新事件，避免已 stale 幂等）。
    _seed_investigation(client, "inv_region_stale_cal")
    event2 = _seed_fused_event(client, "inv_region_stale_cal", gid, video["id"],
                               body_eligible=True)
    r = client.post("/api/regions/calibrations", headers=H,
                    json={"video_id": video["id"], "alignment": "measured",
                          "offset_source": "manual", "offset_s": 1.0, "uncertainty_s": 0.5})
    cal_id = r.json()["calibration_id"]
    r = client.patch(f"/api/regions/calibrations/{cal_id}", headers=H, json={"offset_s": 2.0})
    assert r.status_code == 200 and r.json()["stale_fused_events"] >= 1
    after2 = repo.get_fused_event(client.app.state.db, tid, event2["fused_event_id"], uid)
    assert after2["stale"] == 1 and after2["version"] == 2


def test_dossier_projection_validates_schema_and_narrows(client: TestClient) -> None:
    login_admin(client)
    video = _seed_video(client, camera_id="camA", capture_time=CAPTURE,
                        timezone="Asia/Shanghai")
    gid = _seed_group(client)["group_id"]
    client.post(f"/api/regions/groups/{gid}/cameras", headers=H,
                json={"camera_id": "camA", "video_id": video["id"]})
    _seed_investigation(client, "inv_region_dossier", video_id=video["id"])
    good = _seed_fused_event(client, "inv_region_dossier", gid, video["id"],
                             body_eligible=True)
    bad = _seed_fused_event(client, "inv_region_dossier", gid, video["id"],
                            body_eligible=False)
    r = client.get(f"/api/regions/dossier/inv_region_dossier?group_id={gid}", headers=H)
    assert r.status_code == 200, r.text
    payload = r.json()
    _dossier_validator().validate(payload)  # region-dossier@1 契约
    assert payload["investigation_id"] == "inv_region_dossier"
    assert payload["status"] == "partial"  # 融合未执行（US5），如实 partial
    ids = [event["fused_event_id"] for event in payload["fused_events"]]
    assert good["fused_event_id"] in ids
    assert bad["fused_event_id"] not in ids  # 缺三元组只进局限
    assert bad["fused_event_id"] in payload["limitations"]["events_missing_triplet"]
    assert payload["limitations"]["zh"] and payload["limitations"]["en"]
    assert payload["timeline"] and payload["timeline"][0]["source_camera_id"] == "camA"
    assert payload["cost"]["parent"]["balance_state"] == "unknown"  # 未知不以 0 冒充
    # 双收窄：跨用户与不存在同形 404。
    register_user(client, "region_frank")
    cross = client.get("/api/regions/dossier/inv_region_dossier", headers=H)
    missing = client.get("/api/regions/dossier/inv_nope", headers=H)
    assert cross.status_code == missing.status_code == 404
    assert _error_shape(cross) == _error_shape(missing)


def test_dossier_empty_investigation_is_honest(client: TestClient) -> None:
    login_admin(client)
    _seed_investigation(client, "inv_region_empty")
    r = client.get("/api/regions/dossier/inv_region_empty", headers=H)
    assert r.status_code == 200, r.text
    payload = r.json()
    _dossier_validator().validate(payload)
    assert payload["fused_events"] == [] and payload["timeline"] == []
    assert any("时间线为空不代表没有异常" in text for text in payload["limitations"]["zh"])


# -- fuse 确定性融合（US5 T047 接线，零模型）与鉴权 ---------------------

def test_fuse_runs_deterministic_zero_model_reduction(client: TestClient) -> None:
    login_admin(client)
    # 不存在勘查 → 同形 404（不泄露存在性）
    missing = client.post("/api/regions/fuse", headers=H,
                          json={"investigation_id": "inv_nope", "source_ids": ["v_x"]})
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "not_found"
    # 真实勘查 + 双源 → 确定性融合（零模型调用），案卷 schema 合法
    _seed_investigation(client, "inv_region_fuse")
    v1 = _seed_video(client, "f1.mp4", camera_id="camA",
                     capture_time="2026-11-23T10:00:00", timezone="Asia/Shanghai")
    v2 = _seed_video(client, "f2.mp4", camera_id="camB",
                     capture_time="2026-11-23T10:00:00", timezone="Asia/Shanghai")
    r = client.post("/api/regions/fuse", headers=H,
                    json={"investigation_id": "inv_region_fuse",
                          "source_ids": [v1["id"], v2["id"]],
                          "measurement_track": [], "semantic_track": []})
    assert r.status_code == 200, r.text
    payload = r.json()
    assert payload["fusion"]["model_calls"] == 0
    _dossier_validator().validate(payload["dossier"])
    # 缺 investigation_id → 422
    bad = client.post("/api/regions/fuse", headers=H, json={"source_ids": [v1["id"]]})
    assert bad.status_code == 422, bad.text


def test_regions_require_authentication(client: TestClient) -> None:
    r = client.get("/api/regions/groups", headers=H)
    assert r.status_code == 401
