"""055 US5（T041）：确定性区域融合归约器 fixture 门（quickstart §6）。

覆盖：同事件去重→1 融合+2 独立佐证；独立事件不合并；副本→佐证计数 1+非独立声明；
缺三元组→只进局限 body_eligible=False；未知对齐禁 confirmed；跨机位 occupancy 不求和/
level 不跨机位比较；model_calls=0；reachability=rejected 不合并；track_local 跨源不可比；
外观候选恒 candidate_only；契约 schema 对齐；案卷双语投影/全子失败 degraded。

全部为纯函数确定性测试（db=None，零模型调用，同输入同输出）。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema
import pytest
from referencing import Registry
from referencing.jsonschema import DRAFT7

from panoptes.agent.session.region_fusion import (
    MODEL_CALLS,
    build_region_dossier,
    fuse_region_events,
)

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "specs" / "055-region-multisource-investigation" / "contracts"

WALL = "2026-11-23T08:00:00+00:00"
TENANT = "t_region"
USER = "u_region"


# ---------------------------------------------------------------------------
# fixture 构造
# ---------------------------------------------------------------------------

def _source(source_id: str, camera_id: str, content_hash: str, *,
            group: str | None = None, duplicate_of: str | None = None,
            offset: float | None = 0.0, uncertainty: float | None = 0.5,
            semantics: str = "camera_relative", wall: str | None = WALL) -> dict:
    return {
        "source_id": source_id,
        "camera_id": camera_id,
        "content_hash": content_hash,
        "independence_group_id": group or source_id,
        "duplicate_of": duplicate_of,
        "timebase_id": f"tb_{source_id}",
        "timebase_version": "v1",
        "media_kind": "video",
        "time_semantics": semantics,
        "clock_offset_s": offset,
        "clock_uncertainty_s": uncertainty,
        "media_start_wall_time": wall,
    }


def _zone_artifact(source_id: str, *, zone: str = "zone1", track_id: str = "7",
                   t_enter: float = 10.0, t_exit: float = 20.0, event_id: str | None = None) -> dict:
    return {
        "source_id": source_id,
        "kind": "zone_ledger",
        "tile_grid": 6,
        "payload": {
            "tracks": [{"track_id": track_id, "t_first": t_enter, "t_last": t_exit}],
            "events": [{
                "event_id": event_id or f"{zone}_{track_id}_1",
                "zone": zone, "track_id": track_id,
                "t_enter": t_enter, "t_exit": t_exit,
                "dwell_s": round(t_exit - t_enter, 2),
                "max_h_px": 140.0, "max_conf": 0.8, "train_state": "",
            }],
            "train_intervals": [],
        },
    }


def _claim(claim_id: str, *, status: str = "suspected", event_type: str = "zone_intrusion",
           subject_key: str = "zone1", kind: str = "zone_region",
           t_start: float = 10.0, t_end: float = 20.0,
           quotes: list[str] | None = None, measurement: dict | None = None,
           track_id: str = "") -> dict:
    claim = {
        "claim_id": claim_id, "status": status, "event_type": event_type,
        "subject_key": subject_key, "subject_key_kind": kind,
        "t_start": t_start, "t_end": t_end,
        "model_quotes": quotes if quotes is not None else ["有人进入该区域并停留。"],
    }
    if measurement is not None:
        claim["measurement"] = measurement
    if track_id:
        claim["track_id"] = track_id
    return claim


def _two_camera_inputs(**overrides) -> dict:
    inputs = {
        "investigation_id": "inv_region_055",
        "group_id": "rg_fixture",
        "sources": [
            _source("v_a", "camA", "hash_aaaa1111"),
            _source("v_b", "camB", "hash_bbbb2222"),
        ],
        "measurement_track": [_zone_artifact("v_a"), _zone_artifact("v_b", track_id="3", t_enter=11.0, t_exit=19.0)],
        "semantic_track": [
            {"source_id": "v_a", "child_investigation_id": "inv_child_a",
             "claims": [_claim("clm_a1", measurement={"dwell_s": 10.0})]},
            {"source_id": "v_b", "child_investigation_id": "inv_child_b",
             "claims": [_claim("clm_b1", t_start=11.0, t_end=19.0, measurement={"dwell_s": 8.0})]},
        ],
    }
    inputs.update(overrides)
    return inputs


def _fuse(inputs: dict) -> dict:
    return fuse_region_events(inputs, tenant_id=TENANT, user_id=USER)


@pytest.fixture(scope="module")
def contract_registry() -> Registry:
    resources = []
    for name in ("region-fusion.schema.json", "region-dossier.schema.json", "region-source-set.schema.json"):
        schema = json.loads((CONTRACTS / name).read_text(encoding="utf-8"))
        resources.append((name, DRAFT7.create_resource(schema)))
        resources.append((schema["$id"], DRAFT7.create_resource(schema)))
    return Registry().with_resources(resources)


def _validate_fusion(inputs: dict, output: dict, registry: Registry) -> None:
    schema = json.loads((CONTRACTS / "region-fusion.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft7Validator(schema, registry=registry).validate({"inputs": inputs, "output": output})


def _validate_dossier(dossier: dict, registry: Registry) -> None:
    schema = json.loads((CONTRACTS / "region-dossier.schema.json").read_text(encoding="utf-8"))
    jsonschema.Draft7Validator(schema, registry=registry).validate(dossier)


def _coverage(source_ids: list[str], status: str = "completed") -> dict:
    return {
        "per_source": [
            {"source_id": sid, "status": status,
             "partitions": {"inspected": 20.0, "sampled": 0.0, "indexed": 0.0,
                            "unseen": 0.0, "failed": 0.0, "not_applicable": 0.0}}
            for sid in source_ids
        ],
        "region_gaps": [],
        "unexplained_periods": [],
    }


# ---------------------------------------------------------------------------
# fixture 门：同事件去重 / 独立不合并 / 副本 / 缺三元组
# ---------------------------------------------------------------------------

def test_same_event_two_cameras_fuses_one_event_two_independent_corroborations():
    out = _fuse(_two_camera_inputs())
    assert len(out["fused_events"]) == 1
    event = out["fused_events"][0]
    assert event["camera_ids"] == ["camA", "camB"]
    assert event["independent_corroboration_count"] == 2
    assert event["subject_key"] == "zone1"
    assert event["subject_key_kind"] == "zone_region"
    # 证据门：测量 + 原话 + 三元组 + 对齐已知 → confirmed。
    assert event["status"] == "confirmed"
    assert event["body_eligible"] is True
    assert event["alignment"] == "measured"
    assert event["wall_start"] == "2026-11-23T08:00:10.000Z"
    assert event["wall_end"] == "2026-11-23T08:00:20.000Z"
    # 两轨四行佐证：每源测量独立，语义行与本源测量同组（非独立）。
    assert len(event["corroborations"]) == 4
    independent_rows = [c for c in event["corroborations"] if c["independent"]]
    assert {c["source_video_id"] for c in independent_rows} == {"v_a", "v_b"}
    assert out["independent_events_kept"] == []


def test_independent_events_different_subject_not_merged():
    inputs = _two_camera_inputs()
    inputs["measurement_track"][1] = _zone_artifact("v_b", zone="zone2", track_id="3")
    inputs["semantic_track"][1]["claims"] = [_claim("clm_b1", subject_key="zone2")]
    out = _fuse(inputs)
    assert len(out["fused_events"]) == 2
    assert all(len(e["camera_ids"]) == 1 for e in out["fused_events"])
    assert {e["subject_key"] for e in out["fused_events"]} == {"zone1", "zone2"}
    assert len(out["independent_events_kept"]) == 2


def test_same_key_non_overlapping_windows_not_merged():
    inputs = _two_camera_inputs()
    # camB 事件在 camA 事件结束很久之后（墙钟不重叠）。
    inputs["measurement_track"][1] = _zone_artifact("v_b", track_id="3", t_enter=100.0, t_exit=110.0)
    inputs["semantic_track"][1]["claims"] = [_claim("clm_b1", t_start=100.0, t_end=110.0)]
    out = _fuse(inputs)
    assert len(out["fused_events"]) == 2
    assert all(e["independent_corroboration_count"] == 1 for e in out["fused_events"])
    assert len(out["independent_events_kept"]) == 2


def test_duplicate_media_one_independent_corroboration_with_declaration():
    inputs = _two_camera_inputs()
    # v_b 是 v_a 的副本：同内容哈希 + 同独立组 + duplicate_of 指向 v_a。
    inputs["sources"][1] = _source("v_b", "camB", "hash_aaaa1111",
                                   group="grp_shared", duplicate_of="v_a")
    inputs["sources"][0]["independence_group_id"] = "grp_shared"
    out = _fuse(inputs)
    assert len(out["fused_events"]) == 1
    event = out["fused_events"][0]
    assert event["independent_corroboration_count"] == 1
    non_independent = [c for c in event["corroborations"] if not c["independent"]]
    assert non_independent
    assert all(c["non_independent_reason"] in {"duplicate_of", "same_group"} for c in non_independent)
    assert any(c["non_independent_reason"] == "duplicate_of" for c in non_independent)
    assert any("非独立佐证" in s for s in out["limitations_zh"])
    assert any("non-independent" in s for s in out["limitations_en"])


def test_same_independence_group_different_hash_non_independent():
    inputs = _two_camera_inputs()
    inputs["sources"][1]["independence_group_id"] = inputs["sources"][0]["independence_group_id"]
    out = _fuse(inputs)
    event = out["fused_events"][0]
    assert event["independent_corroboration_count"] == 1
    reasons = {c["non_independent_reason"] for c in event["corroborations"] if not c["independent"]}
    assert "same_group" in reasons


def test_missing_triplet_body_ineligible_and_limitations_only():
    # 单源 claim：有原话 + 帧区间，但缺测量值 → 三元组不齐。
    inputs = {
        "sources": [_source("v_m", "camM", "hash_mmmm1111")],
        "measurement_track": [],
        "semantic_track": [{"source_id": "v_m", "claims": [
            _claim("clm_no_measurement", measurement=None, quotes=["有人进入区域。"]),
        ]}],
    }
    out = _fuse(inputs)
    assert len(out["fused_events"]) == 1
    event = out["fused_events"][0]
    assert event["body_eligible"] is False
    assert event["status"] in {"suspected", "unreviewed"}
    assert event["evidence"]["measurement"] is None
    assert any(event["fused_event_id"] in s for s in out["limitations_zh"])
    # 案卷：缺三元组事件不进正文，只进 limitations.events_missing_triplet。
    dossier = build_region_dossier(out, [], _coverage(["v_m"]), None, lang="zh")
    assert dossier["fused_events"] == []
    assert dossier["limitations"]["events_missing_triplet"] == [event["fused_event_id"]]
    assert any(event["fused_event_id"] in s for s in dossier["limitations"]["zh"])


def test_unsupported_claim_excluded_from_corroboration_count():
    # 无原话且无测量的裸断言不得抬高独立佐证计数（宪法 I/V）。
    inputs = _two_camera_inputs()
    bare = _claim("clm_bare", t_start=11.0, t_end=19.0, quotes=[])
    bare.pop("model_quotes", None)
    inputs["semantic_track"][1]["claims"] = [bare]
    out = _fuse(inputs)
    assert any("clm_bare" in s for s in out["limitations_zh"])
    assert any("not verifiable corroboration" in s for s in out["limitations_en"])
    for event in out["fused_events"]:
        assert all(c["source_event_ref"] != "clm_bare" for c in event["corroborations"])
    # camB 测量仍在：与 camA 合并后独立佐证计数=2（测量轨），裸断言不计入。
    merged = next(e for e in out["fused_events"] if len(e["camera_ids"]) == 2)
    assert merged["independent_corroboration_count"] == 2


def test_measurement_only_event_stays_unreviewed():
    inputs = _two_camera_inputs()
    inputs["semantic_track"] = []
    out = _fuse(inputs)
    # 两源测量事件墙钟重叠 + 同 zone 键 → 合并，但无模型原话 → 未复核、不进正文。
    assert len(out["fused_events"]) == 1
    event = out["fused_events"][0]
    assert event["status"] == "unreviewed"
    assert event["body_eligible"] is False
    assert event["evidence"]["model_quotes"] == []
    assert any("未经语义复核" in s for s in out["limitations_zh"])


# ---------------------------------------------------------------------------
# fixture 门：未知对齐 / 拓扑 rejected / unknown 带声明
# ---------------------------------------------------------------------------

def test_unknown_alignment_forbids_confirmed_and_cross_camera_merge():
    inputs = _two_camera_inputs()
    inputs["sources"][1] = _source("v_b", "camB", "hash_bbbb2222", offset=None, uncertainty=None)
    out = _fuse(inputs)
    # 未知对齐 → 不判同一事件：两路保持独立。
    assert len(out["fused_events"]) == 2
    assert all(len(e["camera_ids"]) == 1 for e in out["fused_events"])
    event_b = next(e for e in out["fused_events"] if "camB" in e["camera_ids"])
    assert event_b["alignment"] == "unknown"
    assert event_b["status"] in {"suspected", "unreviewed"}
    assert event_b["wall_start"] is None and event_b["wall_end"] is None
    # 仅候选重叠陈述（双语）。
    assert any("候选陈述" in s for s in out["limitations_zh"])
    assert any("candidate statement" in s for s in out["limitations_en"])
    assert any("未做墙钟对齐" in s for s in out["limitations_zh"])


def test_unknown_alignment_never_confirmed_even_single_camera():
    inputs = {
        "sources": [_source("v_s", "camS", "hash_ssss1111", offset=None, uncertainty=None)],
        "measurement_track": [_zone_artifact("v_s")],
        "semantic_track": [{"source_id": "v_s", "claims": [_claim("clm_s", measurement={"dwell_s": 10.0})]}],
    }
    out = _fuse(inputs)
    event = out["fused_events"][0]
    assert event["alignment"] == "unknown"
    assert event["status"] != "confirmed"
    assert event["wall_start"] is None and event["wall_end"] is None


def test_rejected_reachability_not_merged():
    inputs = _two_camera_inputs()
    # 登记 camA→camB 最短通行 60s：重叠事件（elapsed≈0）物理不可达 → rejected。
    inputs["topology"] = {"edges": [
        {"from_camera": "camA", "to_camera": "camB", "min_pass_s": 60.0, "max_pass_s": 120.0},
    ]}
    out = _fuse(inputs)
    assert len(out["fused_events"]) == 2
    assert all(len(e["camera_ids"]) == 1 for e in out["fused_events"])
    assert len(out["independent_events_kept"]) == 2
    assert any("保持独立不合并" in s for s in out["limitations_zh"])
    assert any(tr["verdict"] == "rejected" for tr in out["reachability_traces"])


def test_possible_reachability_merges():
    inputs = _two_camera_inputs()
    inputs["topology"] = {"edges": [
        {"from_camera": "camA", "to_camera": "camB", "min_pass_s": 0.0, "max_pass_s": 30.0},
        {"from_camera": "camB", "to_camera": "camA", "min_pass_s": 0.0, "max_pass_s": 30.0},
    ]}
    out = _fuse(inputs)
    assert len(out["fused_events"]) == 1
    assert out["fused_events"][0]["reachability_verdict"] == "possible"


def test_unknown_topology_merges_with_declaration():
    out = _fuse(_two_camera_inputs())  # 无拓扑登记
    assert len(out["fused_events"]) == 1
    assert out["fused_events"][0]["reachability_verdict"] == "unknown"
    assert any("未登记拓扑" in s for s in out["limitations_zh"])
    assert any("unknown (not rejected)" in s for s in out["limitations_en"])


# ---------------------------------------------------------------------------
# fixture 门：测量轨红线（occupancy 不求和 / level 不跨机位比较）
# ---------------------------------------------------------------------------

def _station_artifact(source_id: str, *, occ_peak: int, level: str = "crowded") -> dict:
    return {
        "source_id": source_id,
        "kind": "station_scan",
        "tile_grid": 1,
        "level_basis": "per-camera percentiles p40/p85/p97",
        "payload": {
            "percentiles": {"p40": 2, "p85": 6, "p97": 12},
            "level_share": {level: 1.0},
            "bins": [
                {"t_s": 0.0, "t_end": 10.0, "occ_peak": occ_peak, "occ_mean": float(occ_peak), "level": level},
                {"t_s": 10.0, "t_end": 20.0, "occ_peak": occ_peak, "occ_mean": float(occ_peak), "level": level},
            ],
            "windows": [],
        },
    }


def test_cross_camera_occupancy_not_summed_and_level_not_compared():
    inputs = {
        "sources": [_source("v_s1", "camS1", "hash_s111aaaa"), _source("v_s2", "camS2", "hash_s222bbbb")],
        "measurement_track": [_station_artifact("v_s1", occ_peak=9), _station_artifact("v_s2", occ_peak=16)],
        "semantic_track": [],
    }
    out = _fuse(inputs)
    # station 分级是本机位分位数 → track_local，跨机位不合并、不比较。
    assert len(out["fused_events"]) == 2
    assert all(len(e["camera_ids"]) == 1 for e in out["fused_events"])
    assert all(e["subject_key_kind"] == "track_local" for e in out["fused_events"])
    peaks = []
    for event in out["fused_events"]:
        measurement = event["evidence"]["measurement"]
        assert measurement["aggregation"] == "none_cross_camera"
        assert len(measurement["per_source"]) == 1  # 逐源并列，无跨源聚合
        entry = measurement["per_source"][0]
        peaks.append(entry["values"]["occ_peak"])
        assert entry["values"]["tile_grid"] == 1
        assert "percentiles" in entry["values"]["level_basis"] or entry["values"]["level_basis"]
    assert sorted(peaks) == [9, 16]  # 原值保留
    assert 25 not in peaks  # 绝不做 9+16 的区域求和
    # 逐源 basis 声明 + 估计值/不可比局限（双语）。
    assert len(out["measurement_declarations"]) == 2
    assert all(d["tile_grid"] == 1 for d in out["measurement_declarations"])
    assert any("估计值" in s and "跨机位" in s for s in out["limitations_zh"])
    assert any("estimate" in s and "not comparable across cameras" in s for s in out["limitations_en"])


def test_zone_measurements_kept_per_source_without_summation():
    out = _fuse(_two_camera_inputs())
    measurement = out["fused_events"][0]["evidence"]["measurement"]
    assert measurement["aggregation"] == "none_cross_camera"
    # 测量轨逐源并列（语义轨 claim 测量同样按源保留，不做跨源聚合）。
    measurement_rows = [m for m in measurement["per_source"] if m["track"] == "measurement"]
    assert len(measurement_rows) == 2
    dwells = sorted(m["values"]["dwell_s"] for m in measurement_rows)
    assert dwells == [8.0, 10.0]  # 并列保留，不求和（18.0 不出现）
    assert all(m["values"]["tile_grid"] == 6 for m in measurement_rows)
    all_dwells = [m["values"].get("dwell_s") for m in measurement["per_source"]]
    assert 18.0 not in all_dwells


# ---------------------------------------------------------------------------
# fixture 门：零模型调用 + 确定性 + 机位内去重 + 可比性
# ---------------------------------------------------------------------------

def test_model_calls_zero():
    out = _fuse(_two_camera_inputs())
    assert out["model_calls"] == MODEL_CALLS == 0


def test_model_calls_input_nonzero_rejected():
    with pytest.raises(ValueError):
        _fuse(_two_camera_inputs(model_calls=1))


def test_deterministic_same_input_same_output():
    inputs = _two_camera_inputs()
    assert _fuse(inputs) == _fuse(copy.deepcopy(inputs))


def test_deterministic_under_input_order_permutation():
    inputs = _two_camera_inputs()
    shuffled = copy.deepcopy(inputs)
    shuffled["sources"].reverse()
    shuffled["measurement_track"].reverse()
    shuffled["semantic_track"].reverse()
    shuffled["semantic_track"][0]["claims"].reverse()
    assert _fuse(inputs) == _fuse(shuffled)


def test_within_camera_dedup_overlapping_activity_windows():
    inputs = {
        "sources": [_source("v_a", "camA", "hash_aaaa1111")],
        "measurement_track": [{
            "source_id": "v_a", "kind": "zone_ledger", "tile_grid": 6,
            "payload": {"events": [
                {"event_id": "zone1_7_1", "zone": "zone1", "track_id": "7", "t_enter": 10.0, "t_exit": 20.0},
                {"event_id": "zone1_7_2", "zone": "zone1", "track_id": "7", "t_enter": 15.0, "t_exit": 25.0},
                {"event_id": "zone1_7_3", "zone": "zone1", "track_id": "7", "t_enter": 60.0, "t_exit": 70.0},
            ]},
        }],
        "semantic_track": [],
    }
    out = _fuse(inputs)
    # 重叠的两段 → 1 源事件；不重叠的第三段独立。
    assert len(out["fused_events"]) == 2
    merged = next(e for e in out["fused_events"] if e["wall_start"] == "2026-11-23T08:00:10.000Z")
    assert merged["wall_end"] == "2026-11-23T08:00:25.000Z"
    refs = {c["source_event_ref"] for c in merged["corroborations"]}
    assert refs == {"camA:zone1_7_1", "camA:zone1_7_2"}


def test_ledger_event_ref_prefixed_with_camera():
    out = _fuse(_two_camera_inputs())
    refs = {c["source_event_ref"] for e in out["fused_events"] for c in e["corroborations"]}
    assert "camA:zone1_7_1" in refs
    assert "camB:zone1_3_1" in refs
    assert all(":" in ref for ref in refs if ref.startswith("cam"))


def test_track_local_keys_not_comparable_cross_camera_without_link():
    inputs = {
        "sources": [_source("v_a", "camA", "hash_aaaa1111"), _source("v_b", "camB", "hash_bbbb2222")],
        "measurement_track": [],
        "semantic_track": [
            {"source_id": "v_a", "claims": [_claim("clm_a", subject_key="7", kind="track_local", track_id="7")]},
            # 另一机位恰好也有 track_id "7"：机位内键，跨源不可直接比。
            {"source_id": "v_b", "claims": [_claim("clm_b", subject_key="7", kind="track_local", track_id="7")]},
        ],
    }
    out = _fuse(inputs)
    assert len(out["fused_events"]) == 2
    assert all(len(e["camera_ids"]) == 1 for e in out["fused_events"])


def test_appearance_link_merges_track_local_as_candidate_only():
    inputs = {
        "sources": [_source("v_a", "camA", "hash_aaaa1111"), _source("v_b", "camB", "hash_bbbb2222")],
        "measurement_track": [],
        "semantic_track": [
            {"source_id": "v_a", "claims": [_claim("clm_a", subject_key="person_bag", kind="track_local",
                                                    track_id="t1", measurement={"dwell_s": 10.0})]},
            {"source_id": "v_b", "claims": [_claim("clm_b", subject_key="person_bag", kind="track_local",
                                                    track_id="t2", t_start=11.0, t_end=19.0,
                                                    measurement={"dwell_s": 8.0})]},
        ],
        "appearances": [
            {"camera_id": "camA", "track_id": "t1", "t_start": 10.0, "t_end": 20.0, "embedding": [1.0, 0.0, 0.0]},
            {"camera_id": "camB", "track_id": "t2", "t_start": 11.0, "t_end": 19.0, "embedding": [0.9, 0.1, 0.0]},
        ],
    }
    out = _fuse(inputs)
    assert len(out["fused_events"]) == 1
    event = out["fused_events"][0]
    assert event["subject_key_kind"] == "appearance_candidate"
    assert event["camera_ids"] == ["camA", "camB"]
    # 候选级合并禁身份结论：不得 confirmed。
    assert event["status"] != "confirmed"
    assert event["body_eligible"] is False
    assert any("候选" in s for s in out["limitations_zh"])
    assert out["candidates"]
    for candidate in out["candidates"]:
        assert candidate["candidate_only"] is True
        assert candidate["identity_claim"] is False
        assert candidate["calibrated"] is False
        assert candidate["score_kind"] == "cosine_similarity"


def test_candidates_missing_embedding_skipped_not_dissimilar():
    inputs = _two_camera_inputs()
    inputs["appearances"] = [
        {"camera_id": "camA", "track_id": "t1", "t_start": 10.0, "t_end": 20.0, "embedding": [1.0, 0.0]},
        {"camera_id": "camB", "track_id": "t2", "t_start": 11.0, "t_end": 19.0, "embedding": None},
    ]
    out = _fuse(inputs)
    skipped = [c for c in out["candidates"] if c.get("skipped_reason")]
    assert skipped
    assert all(c["skipped_reason"] in {"embedding_unusable", "no_appearance_embeddings"} for c in skipped)
    assert all(c["candidate_only"] is True and c["identity_claim"] is False for c in out["candidates"])


def test_unsubmitted_and_failed_sources_become_region_gaps():
    inputs = _two_camera_inputs()
    inputs["sources"].append(_source("v_c", "camC", "hash_cccc3333"))
    inputs["unsubmitted_sources"] = [{"source_id": "v_d"}]
    inputs["source_failures"] = [{"source_id": "v_c", "t_start": 0.0, "t_end": 30.0}]
    out = _fuse(inputs)
    kinds = {(g.get("source_id"), g["kind"]) for g in out["region_coverage_gaps"]}
    assert ("v_d", "unsubmitted") in kinds
    assert ("v_c", "child_failed") in kinds
    assert any("未提交" in s for s in out["limitations_zh"]) or out["region_coverage_gaps"]


# ---------------------------------------------------------------------------
# 契约 schema 对齐
# ---------------------------------------------------------------------------

def test_fusion_output_matches_region_fusion_contract(contract_registry):
    for inputs in (
        _two_camera_inputs(),
        _two_camera_inputs(topology={"edges": [
            {"from_camera": "camA", "to_camera": "camB", "min_pass_s": 60.0}]}),
    ):
        out = _fuse(inputs)
        _validate_fusion(inputs, out, contract_registry)


def test_fusion_unknown_alignment_matches_contract(contract_registry):
    inputs = _two_camera_inputs()
    inputs["sources"][1] = _source("v_b", "camB", "hash_bbbb2222", offset=None, uncertainty=None)
    _validate_fusion(inputs, _fuse(inputs), contract_registry)


# ---------------------------------------------------------------------------
# 案卷投影（双语 / 缺三元组 / 全子失败 / 成本双账）
# ---------------------------------------------------------------------------

def test_dossier_projection_bilingual_and_complete(contract_registry):
    out = _fuse(_two_camera_inputs())
    timeline = [
        {"source_camera_id": "camA", "source_video_id": "v_a", "alignment": "measured",
         "local_t_start": 0.0, "local_t_end": 60.0,
         "wall_start": WALL, "wall_end": "2026-11-23T08:01:00Z", "uncertainty_s": 0.5},
        {"source_camera_id": "camB", "source_video_id": "v_b", "alignment": "unknown",
         "local_t_start": 0.0, "local_t_end": 60.0},
    ]
    cost = {"parent": {"model_calls": 4, "input_tokens": 1200, "output_tokens": 300,
                       "cpu_s": 12.5, "wall_s": 80.0},
            "children": [{"source_id": "v_a", "account": {"model_calls": 2}},
                         {"source_id": "v_b", "account": {"model_calls": 2}}],
            "queue_wall_s": 3.0}
    for lang in ("zh", "en"):
        dossier = build_region_dossier(out, timeline, _coverage(["v_a", "v_b"]), cost, lang=lang)
        _validate_dossier(dossier, contract_registry)
        assert dossier["lang"] == lang
        assert dossier["schema_version"] == "region-dossier@1"
        assert dossier["investigation_id"] == "inv_region_055"
        assert len(dossier["fused_events"]) == 1
        assert dossier["cross_source_candidates"] == out["candidates"]
        assert len(dossier["coverage"]["per_source"]) == 2
        assert dossier["cost"]["parent"]["model_calls"] == 4
        assert len(dossier["cost"]["children"]) == 2
        assert dossier["cost"]["queue_wall_s"] == 3.0
        assert dossier["limitations"]["zh"] and dossier["limitations"]["en"]
        # unknown 时间线条目显式声明，墙钟置空。
        unknown_row = next(r for r in dossier["timeline"] if r["alignment"] == "unknown")
        assert unknown_row["wall_start"] is None
        assert unknown_row["declaration_zh"] and unknown_row["declaration_en"]
    zh = build_region_dossier(out, timeline, _coverage(["v_a", "v_b"]), cost, lang="zh")
    en = build_region_dossier(out, timeline, _coverage(["v_a", "v_b"]), cost, lang="en")
    assert zh["limitations"]["zh"] != en["limitations"]["en"]


def test_dossier_traceability_every_body_event_has_triplet_and_sources():
    out = _fuse(_two_camera_inputs())
    dossier = build_region_dossier(out, [], _coverage(["v_a", "v_b"]), None, lang="zh")
    assert dossier["fused_events"]
    for event in dossier["fused_events"]:
        assert event["camera_ids"]
        evidence = event["evidence"]
        assert evidence["frames"] and evidence["measurement"] and evidence["model_quotes"]
        for frame in evidence["frames"]:
            assert frame["source_camera_id"] in event["camera_ids"]
            assert frame["t_start"] is not None and frame["t_end"] is not None
        assert event["corroborations"]
        for corroboration in event["corroborations"]:
            assert corroboration["source_video_id"]
            assert corroboration["source_event_ref"]


def test_dossier_cost_unknown_dimensions_stay_null():
    out = _fuse(_two_camera_inputs())
    dossier = build_region_dossier(out, [], _coverage(["v_a", "v_b"]), None, lang="zh")
    parent = dossier["cost"]["parent"]
    assert parent["model_calls"] is None
    assert parent["input_tokens"] is None
    assert parent["cpu_s"] is None
    assert parent["balance_state"] == "unknown"
    assert dossier["cost"]["queue_wall_s"] is None


def test_dossier_all_children_failed_degraded_empty_timeline_declaration():
    out = _fuse({"sources": [_source("v_a", "camA", "hash_aaaa1111"),
                             _source("v_b", "camB", "hash_bbbb2222")],
                 "measurement_track": [], "semantic_track": []})
    coverage = _coverage(["v_a", "v_b"], status="failed")
    for lang in ("zh", "en"):
        dossier = build_region_dossier(out, [], coverage, None, lang=lang)
        assert dossier["status"] == "degraded"
        assert dossier["fused_events"] == []
        key = "时间线为空不代表没有异常" if lang == "zh" else "empty timeline does not mean"
        assert any(key in s for s in dossier["limitations"][lang])
        for row in dossier["coverage"]["per_source"]:
            assert row["failure_declaration_zh"] and row["failure_declaration_en"]


def test_dossier_no_artifacts_at_all_degraded():
    dossier = build_region_dossier({"fused_events": []}, [], None, None, lang="zh")
    assert dossier["status"] == "degraded"
    assert any("没有已分析产物" in s for s in dossier["limitations"]["zh"])


def test_dossier_lang_invalid_rejected():
    with pytest.raises(ValueError):
        build_region_dossier({"fused_events": []}, [], None, None, lang="fr")
