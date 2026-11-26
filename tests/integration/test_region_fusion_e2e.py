"""055 US5（T049）：合成双路区域融合端到端（测量轨 + 语义轨）。

链路：合成双路输入 → fuse_region_events（可选临时 DB 落 V35）→ build_region_dossier
→ 案卷正确性 + 可追溯率（SC-006：每条融合事件可回溯源相机 + 帧区间 + 测量/原话，
可追溯率 100%；缺三元组事件进正文率 0%）。

落库只经既有 repo 助手（create_fused_event/add_event_corroboration/list_*，
tenant+user 双收窄）；临时 SQLite 由 Database 自动应用 V35 迁移。零模型调用。
"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry
from referencing.jsonschema import DRAFT7

from panoptes.agent.session.region_fusion import build_region_dossier, fuse_region_events
from panoptes.platform import repo
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "specs" / "055-region-multisource-investigation" / "contracts"

TENANT = "t_region_e2e"
USER = "u_region_e2e"
INV = "inv_region_e2e_055"
WALL = "2026-11-23T08:00:00+00:00"


# ---------------------------------------------------------------------------
# 合成双路 fixture（两轨）
# ---------------------------------------------------------------------------

def _source(source_id: str, camera_id: str, content_hash: str, *,
            group: str | None = None, duplicate_of: str | None = None) -> dict:
    return {
        "source_id": source_id,
        "camera_id": camera_id,
        "content_hash": content_hash,
        "independence_group_id": group or source_id,
        "duplicate_of": duplicate_of,
        "timebase_id": f"tb_{source_id}",
        "timebase_version": "measured-v1",
        "media_kind": "video",
        "time_semantics": "camera_relative",
        "clock_offset_s": 0.0,
        "clock_uncertainty_s": 0.5,
        "media_start_wall_time": WALL,
    }


def _zone_artifact(source_id: str, *, zone: str, track_id: str,
                   t_enter: float, t_exit: float) -> dict:
    return {
        "source_id": source_id,
        "kind": "zone_ledger",
        "tile_grid": 6,
        "payload": {
            "tracks": [{"track_id": track_id, "t_first": t_enter, "t_last": t_exit}],
            "events": [{
                "event_id": f"{zone}_{track_id}_1", "zone": zone, "track_id": track_id,
                "t_enter": t_enter, "t_exit": t_exit,
                "dwell_s": round(t_exit - t_enter, 2),
                "max_h_px": 150.0, "max_conf": 0.82, "train_state": "",
                "crop": f"crops/{zone}_{track_id}_enter.jpg",
                "context_frame": f"crops/{zone}_{track_id}_ctx.jpg",
            }],
            "train_intervals": [],
            "signal_curve": [],
        },
    }


def _semantic_view(source_id: str, claims: list[dict]) -> dict:
    return {"source_id": source_id, "child_investigation_id": f"inv_child_{source_id}", "claims": claims}


def _claim(claim_id: str, *, zone: str, t_start: float, t_end: float,
           quotes: list[str] | None = None, measurement: dict | None = None) -> dict:
    return {
        "claim_id": claim_id, "status": "suspected", "event_type": "zone_intrusion",
        "subject_key": zone, "subject_key_kind": "zone_region",
        "t_start": t_start, "t_end": t_end,
        "model_quotes": quotes if quotes is not None else [f"在 {zone} 区域看到人员进入并停留。"],
        "measurement": measurement if measurement is not None else {"dwell_s": round(t_end - t_start, 2)},
    }


def _synthetic_inputs() -> dict:
    """双路：zone1 同事件（墙钟重叠）+ camB 独立 zone2 事件（晚些时候）。"""
    return {
        "investigation_id": INV,
        "group_id": "rg_e2e",
        "sources": [_source("v_a", "camA", "hash_aaaa1111"), _source("v_b", "camB", "hash_bbbb2222")],
        "measurement_track": [
            _zone_artifact("v_a", zone="zone1", track_id="7", t_enter=10.0, t_exit=20.0),
            _zone_artifact("v_b", zone="zone1", track_id="3", t_enter=11.0, t_exit=19.0),
            _zone_artifact("v_b", zone="zone2", track_id="5", t_enter=100.0, t_exit=115.0),
        ],
        "semantic_track": [
            _semantic_view("v_a", [_claim("clm_a1", zone="zone1", t_start=10.0, t_end=20.0)]),
            _semantic_view("v_b", [
                _claim("clm_b1", zone="zone1", t_start=11.0, t_end=19.0),
                _claim("clm_b2", zone="zone2", t_start=100.0, t_end=115.0),
            ]),
        ],
        "topology": {"edges": [
            {"from_camera": "camA", "to_camera": "camB", "min_pass_s": 0.0, "max_pass_s": 30.0},
            {"from_camera": "camB", "to_camera": "camA", "min_pass_s": 0.0, "max_pass_s": 30.0},
        ]},
    }


def _timeline() -> list[dict]:
    """US4 region_timeline 形态的注入输入（本任务不实现时间线）。"""
    return [
        {"source_camera_id": "camA", "source_video_id": "v_a", "alignment": "measured",
         "local_t_start": 0.0, "local_t_end": 180.0,
         "wall_start": WALL, "wall_end": "2026-11-23T08:03:00Z", "uncertainty_s": 0.5},
        {"source_camera_id": "camB", "source_video_id": "v_b", "alignment": "measured",
         "local_t_start": 0.0, "local_t_end": 180.0,
         "wall_start": WALL, "wall_end": "2026-11-23T08:03:00Z", "uncertainty_s": 0.5},
    ]


def _coverage() -> dict:
    partitions = {"inspected": 30.0, "sampled": 10.0, "indexed": 140.0,
                  "unseen": 0.0, "failed": 0.0, "not_applicable": 0.0}
    return {
        "per_source": [
            {"source_id": "v_a", "partitions": dict(partitions), "status": "completed"},
            {"source_id": "v_b", "partitions": dict(partitions), "status": "completed"},
        ],
        "region_gaps": [],
        "unexplained_periods": [{"t_start": 60.0, "t_end": 90.0,
                                 "reason_zh": "该时段两路均未细看", "reason_en": "Neither camera inspected this period"}],
    }


def _cost() -> dict:
    return {
        "parent": {"model_calls": 6, "input_tokens": 2400, "output_tokens": 600,
                   "cpu_s": 18.0, "wall_s": 120.0, "decoded_frames": 360,
                   "balance_state": "within_limit"},
        "children": [
            {"source_id": "v_a", "account": {"model_calls": 3, "input_tokens": 1200,
                                             "output_tokens": 300, "cpu_s": 9.0, "wall_s": 60.0}},
            {"source_id": "v_b", "account": {"model_calls": 3, "input_tokens": 1200,
                                             "output_tokens": 300, "cpu_s": 9.0, "wall_s": 60.0}},
        ],
        "queue_wall_s": 2.5,
    }


@pytest.fixture(scope="module")
def contract_registry() -> Registry:
    resources = []
    for name in ("region-fusion.schema.json", "region-dossier.schema.json", "region-source-set.schema.json"):
        schema = json.loads((CONTRACTS / name).read_text(encoding="utf-8"))
        resources.append((name, DRAFT7.create_resource(schema)))
        resources.append((schema["$id"], DRAFT7.create_resource(schema)))
    return Registry().with_resources(resources)


def _traceable(event: dict) -> bool:
    """SC-006：源相机 + 帧区间 + 测量/原话 + 源事件引用全部可回溯。"""
    if not event.get("camera_ids"):
        return False
    evidence = event.get("evidence") or {}
    if not (evidence.get("frames") and evidence.get("measurement") and evidence.get("model_quotes")):
        return False
    for frame in evidence["frames"]:
        if frame.get("source_camera_id") not in event["camera_ids"]:
            return False
        if frame.get("t_start") is None or frame.get("t_end") is None:
            return False
    for corroboration in event.get("corroborations") or ():
        if not corroboration.get("source_video_id") or not corroboration.get("source_event_ref"):
            return False
    return True


# ---------------------------------------------------------------------------
# 端到端：融合 → 案卷 → 可追溯率
# ---------------------------------------------------------------------------

def test_two_track_fusion_dossier_correctness_and_traceability(contract_registry):
    inputs = _synthetic_inputs()
    out = fuse_region_events(inputs, tenant_id=TENANT, user_id=USER)
    assert out["model_calls"] == 0

    # zone1 同事件合并（2 独立佐证）；zone2 独立事件保留。
    assert len(out["fused_events"]) == 2
    merged = next(e for e in out["fused_events"] if e["subject_key"] == "zone1")
    independent = next(e for e in out["fused_events"] if e["subject_key"] == "zone2")
    assert merged["camera_ids"] == ["camA", "camB"]
    assert merged["independent_corroboration_count"] == 2
    assert merged["status"] == "confirmed" and merged["body_eligible"] is True
    assert merged["reachability_verdict"] == "possible"
    assert independent["camera_ids"] == ["camB"]
    assert independent["independent_corroboration_count"] == 1
    assert any(ref.startswith("camB:zone2_") for ref in out["independent_events_kept"])

    fusion_schema = json.loads((CONTRACTS / "region-fusion.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft7Validator(fusion_schema, registry=contract_registry).validate(
        {"inputs": inputs, "output": out})

    # 案卷（双语）：正文只含 body_eligible 事件；六分区覆盖/缺口/未解释时段/成本双账齐全。
    dossier_schema = json.loads((CONTRACTS / "region-dossier.schema.json").read_text(encoding="utf-8"))
    for lang in ("zh", "en"):
        dossier = build_region_dossier(out, _timeline(), _coverage(), _cost(), lang=lang)
        jsonschema.Draft7Validator(dossier_schema, registry=contract_registry).validate(dossier)
        assert dossier["lang"] == lang
        assert dossier["investigation_id"] == INV
        assert len(dossier["timeline"]) == 2
        assert all(row["wall_start"] for row in dossier["timeline"])
        assert len(dossier["coverage"]["per_source"]) == 2
        for row in dossier["coverage"]["per_source"]:
            assert set(row["partitions"]) == {"inspected", "sampled", "indexed",
                                              "unseen", "failed", "not_applicable"}
        assert dossier["coverage"]["unexplained_periods"]
        assert dossier["cost"]["parent"]["model_calls"] == 6
        assert len(dossier["cost"]["children"]) == 2
        assert dossier["cost"]["queue_wall_s"] == 2.5
        assert dossier["limitations"]["zh"] and dossier["limitations"]["en"]
        assert dossier["status"] == "partial"  # 存在未解释时段 → 诚实部分交付

        # SC-006 可追溯率 100%：每条正文融合事件可回溯源相机 + 帧区间 + 测量/原话。
        body = dossier["fused_events"]
        assert body
        assert all(_traceable(event) for event in body)
        assert sum(_traceable(event) for event in body) / len(body) == 1.0
        # 缺三元组事件进正文率 0%。
        assert all(event["body_eligible"] for event in body)
        # 源事件引用可回溯到输入 ledger event_id（补 camera 前缀）或 claim_id。
        input_refs = {"camA:zone1_7_1", "camB:zone1_3_1", "camB:zone2_5_1",
                      "clm_a1", "clm_b1", "clm_b2"}
        for event in body:
            for corroboration in event["corroborations"]:
                assert corroboration["source_event_ref"] in input_refs


def test_fused_event_frames_reference_source_camera_and_interval():
    out = fuse_region_events(_synthetic_inputs(), tenant_id=TENANT, user_id=USER)
    merged = next(e for e in out["fused_events"] if e["subject_key"] == "zone1")
    cameras_with_frames = {f["source_camera_id"] for f in merged["evidence"]["frames"]}
    assert cameras_with_frames == {"camA", "camB"}
    for frame in merged["evidence"]["frames"]:
        assert frame["t_end"] > frame["t_start"]
        assert frame["source_video_id"] in {"v_a", "v_b"}
    # 测量逐源并列（zone1 两路 dwell 10/8，不求和）。
    rows = [m for m in merged["evidence"]["measurement"]["per_source"] if m["track"] == "measurement"]
    assert sorted(m["values"]["dwell_s"] for m in rows) == [8.0, 10.0]
    assert merged["evidence"]["model_quotes"]


# ---------------------------------------------------------------------------
# 临时 DB 落 V35（双收窄）
# ---------------------------------------------------------------------------

def test_v35_persistence_and_tenant_user_narrowing(tmp_path):
    db = Database(tmp_path / "region_fusion.db")
    inputs = _synthetic_inputs()
    pure = fuse_region_events(inputs, tenant_id=TENANT, user_id=USER)
    out = fuse_region_events(inputs, tenant_id=TENANT, user_id=USER, db=db)

    # 核心输出与纯函数模式一致（落库是旁路，不改融合结论）。
    for key in ("fused_events", "independent_events_kept", "candidates",
                "region_coverage_gaps", "limitations_zh", "limitations_en", "model_calls"):
        assert out[key] == pure[key]
    id_map = out["persistence"]["fused_event_id_map"]
    assert len(id_map) == len(pure["fused_events"])
    assert out["persistence"]["corroborations_written"] == sum(
        len(e["corroborations"]) for e in pure["fused_events"])

    rows = repo.list_fused_events(db, tenant_id=TENANT, user_id=USER, investigation_id=INV)
    assert len(rows) == len(pure["fused_events"])
    by_id = {row["fused_event_id"]: row for row in rows}
    for event in pure["fused_events"]:
        row = by_id[id_map[event["fused_event_id"]]]
        assert row["subject_key"] == event["subject_key"]
        assert row["subject_key_kind"] == event["subject_key_kind"]
        assert row["event_type"] == event["event_type"]
        assert json.loads(row["camera_ids_json"]) == event["camera_ids"]
        assert row["status"] == event["status"]
        assert bool(row["body_eligible"]) == event["body_eligible"]
        assert row["alignment"] == event["alignment"]
        assert row["wall_start"] == event["wall_start"]
        assert row["wall_end"] == event["wall_end"]
        assert row["independent_corroboration_count"] == event["independent_corroboration_count"]
        assert row["reachability_verdict"] == event["reachability_verdict"]
        assert row["name_zh"] and row["name_en"]
        assert json.loads(row["evidence_frames_json"]) == event["evidence"]["frames"]
        assert json.loads(row["evidence_measurement_json"]) == event["evidence"]["measurement"]
        assert json.loads(row["evidence_quotes_json"]) == event["evidence"]["model_quotes"]
        assert row["version"] == 1 and row["stale"] == 0

        corroborations = repo.list_event_corroborations(
            db, tenant_id=TENANT, user_id=USER, fused_event_id=row["fused_event_id"])
        assert len(corroborations) == len(event["corroborations"])
        persisted = {(c["source_video_id"], c["source_event_ref"]): c for c in corroborations}
        for corroboration in event["corroborations"]:
            saved = persisted[(corroboration["source_video_id"], corroboration["source_event_ref"])]
            assert saved["track"] == corroboration["track"]
            assert bool(saved["independent"]) == corroboration["independent"]
            assert saved["source_camera_id"] == corroboration["source_camera_id"]
            assert saved["non_independent_reason"] == corroboration["non_independent_reason"]

    # 双收窄：跨用户/跨租户读不到（同形空/None）。
    assert repo.list_fused_events(db, tenant_id=TENANT, user_id="u_other", investigation_id=INV) == []
    assert repo.list_fused_events(db, tenant_id="t_other", user_id=USER, investigation_id=INV) == []
    some_db_id = next(iter(id_map.values()))
    assert repo.get_fused_event(db, TENANT, some_db_id, "u_other") is None
    assert repo.get_fused_event(db, "t_other", some_db_id, USER) is None
    assert repo.list_event_corroborations(db, tenant_id=TENANT, user_id="u_other",
                                          fused_event_id=some_db_id) == []


def test_v35_duplicate_media_corroboration_independence(tmp_path):
    db = Database(tmp_path / "region_dup.db")
    inputs = _synthetic_inputs()
    inputs["sources"][1] = _source("v_b", "camB", "hash_aaaa1111",
                                   group="grp_shared", duplicate_of="v_a")
    inputs["sources"][0]["independence_group_id"] = "grp_shared"
    out = fuse_region_events(inputs, tenant_id=TENANT, user_id=USER, db=db)
    merged = next(e for e in out["fused_events"] if e["subject_key"] == "zone1")
    assert merged["independent_corroboration_count"] == 1
    db_id = out["persistence"]["fused_event_id_map"][merged["fused_event_id"]]
    rows = repo.list_event_corroborations(db, tenant_id=TENANT, user_id=USER, fused_event_id=db_id)
    zone1_rows = [r for r in rows if "zone1" in r["source_event_ref"] or r["source_event_ref"].startswith("clm_")]
    independent = [r for r in zone1_rows if r["independent"] == 1]
    assert len(independent) == 1
    non_independent = [r for r in zone1_rows if r["independent"] == 0]
    assert non_independent
    assert all(r["non_independent_reason"] in {"duplicate_of", "same_group"} for r in non_independent)
    stored = repo.get_fused_event(db, TENANT, db_id, USER)
    assert stored["independent_corroboration_count"] == 1


def test_v35_missing_triplet_event_body_ineligible(tmp_path):
    db = Database(tmp_path / "region_missing.db")
    inputs = {
        "investigation_id": INV,
        "sources": [_source("v_a", "camA", "hash_aaaa1111")],
        "measurement_track": [],
        "semantic_track": [_semantic_view("v_a", [
            # 有原话 + 帧区间，缺测量 → 三元组不齐。
            {"claim_id": "clm_partial", "status": "suspected", "event_type": "zone_intrusion",
             "subject_key": "zoneX", "subject_key_kind": "zone_region",
             "t_start": 5.0, "t_end": 9.0, "model_quotes": ["看到有人进入区域。"]},
        ])],
    }
    out = fuse_region_events(inputs, tenant_id=TENANT, user_id=USER, db=db)
    event = out["fused_events"][0]
    assert event["body_eligible"] is False
    db_id = out["persistence"]["fused_event_id_map"][event["fused_event_id"]]
    stored = repo.get_fused_event(db, TENANT, db_id, USER)
    assert stored["body_eligible"] == 0
    assert stored["status"] in {"suspected", "unreviewed"}
    assert stored["limitations_zh"] and stored["limitations_en"]

    dossier = build_region_dossier(out, [], {"per_source": [
        {"source_id": "v_a", "partitions": {"inspected": 9.0}, "status": "completed"}]},
        None, lang="zh")
    assert dossier["fused_events"] == []
    assert dossier["limitations"]["events_missing_triplet"] == [event["fused_event_id"]]


def test_all_children_failed_dossier_degraded():
    inputs = {
        "investigation_id": INV,
        "sources": [_source("v_a", "camA", "hash_aaaa1111"), _source("v_b", "camB", "hash_bbbb2222")],
        "measurement_track": [],
        "semantic_track": [],
        "source_failures": [{"source_id": "v_a", "t_start": 0.0, "t_end": 180.0},
                            {"source_id": "v_b", "t_start": 0.0, "t_end": 180.0}],
    }
    out = fuse_region_events(inputs, tenant_id=TENANT, user_id=USER)
    assert out["fused_events"] == []
    assert len(out["region_coverage_gaps"]) >= 2
    coverage = {"per_source": [
        {"source_id": "v_a", "partitions": {"failed": 180.0}, "status": "failed"},
        {"source_id": "v_b", "partitions": {"failed": 180.0}, "status": "failed"},
    ], "region_gaps": [], "unexplained_periods": []}
    for lang in ("zh", "en"):
        dossier = build_region_dossier(out, [], coverage, None, lang=lang)
        assert dossier["status"] == "degraded"
        assert dossier["timeline"] == []
        key = "时间线为空不代表没有异常" if lang == "zh" else "empty timeline does not mean"
        assert any(key in s for s in dossier["limitations"][lang])
        assert dossier["coverage"]["region_gaps"]
