"""016 契约：7 个 JSON Schema 的正/负样例，pydantic 同步守门。"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.agent.superpod.contracts import CONTRACT_MODELS

REPO = Path(__file__).resolve().parents[2]
CONTRACTS = REPO / "specs" / "016-video-agent-superpod" / "contracts"

SCHEMAS = {
    "superpod-run": "superpod-run.schema.json",
    "superpod-plan": "superpod-plan.schema.json",
    "analysis-task": "analysis-task.schema.json",
    "worker-result": "worker-result.schema.json",
    "coverage-ledger": "coverage-ledger.schema.json",
    "tile-spec": "tile-spec.schema.json",
    "conflict-record": "conflict-record.schema.json",
}


def _schema(name: str) -> dict:
    return json.loads((CONTRACTS / SCHEMAS[name]).read_text(encoding="utf-8"))


def _valid(name: str, payload: dict) -> bool:
    return Draft202012Validator(_schema(name)).is_valid(payload)


def _pydantic_ok(name: str, payload: dict) -> bool:
    try:
        CONTRACT_MODELS[name].model_validate(payload)
        return True
    except Exception:  # noqa: BLE001
        return False


RUN = {
    "schema_version": 1, "run_id": "spr_abcdef", "tenant_id": "t", "user_id": "u",
    "task_id": "task_1", "media_kind": "video", "media_id": "v1",
    "media_path_digest": "0123456789abcdef", "mode": "scan",
    "question": "扫描全片", "plan_hash": "a" * 32, "granularity": "segment",
    "budget": {"max_calls": 40, "max_input_tokens": 400000, "max_usd": None,
               "deadline_s": 600},
    "status": "succeeded", "started_at": "2026-10-29T00:00:00+00:00",
    "finished_at": "2026-10-29T00:05:00+00:00", "first_evidence_at": None,
    "cost_total": 0.0, "cost_status": "exact",
    "coverage_summary": {"by_scope": {"segment": {"fine_pct": 100.0, "index_only_pct": 0.0,
                                                  "unscanned_pct": 0.0}},
                         "by_camera": {"default": {"fine_pct": 100.0}},
                         "unscanned": []},
    "degradations": [],
    "versions": {"workers": {"perception.l0_scan": "1.0.0"}, "models": {},
                 "prompts": {}, "seed": None},
    "pack": {"id": "generic", "version": "1.0.0"},
    "index_reuse": "reuse",
    "estimated": {"calls": 0, "input_tokens": 0, "usd": None, "wall_s": 1.0,
                  "coverage_pct": 100.0},
    "error": None, "created_at": "2026-10-29T00:00:00+00:00",
}

PLAN = {
    "schema_version": 1, "run_id": "spr_abcdef", "plan_id": "plan_abcdef",
    "plan_hash": "b" * 32, "mode": "focus", "granularity": "segment",
    "question_contract": {"question": "扫描", "question_type": "scan",
                          "time_range": None, "negation_eligible": False,
                          "required_coverage": "fine"},
    "nodes": [
        {"node_id": "L0.scan:video", "kind": "L0.scan", "scope_kind": "video",
         "scope": {"t0": 0.0, "t1": 30.0}, "est_calls": 0},
        {"node_id": "L1.segment:0000", "parent_id": "L0.scan:video", "kind": "L1.segment",
         "scope_kind": "segment", "scope": {"t0": 0.0, "t1": 15.0}, "est_calls": 0},
        {"node_id": "merge:video", "parent_id": "L0.scan:video", "kind": "merge",
         "scope_kind": "video", "scope": {"t0": 0.0, "t1": 30.0}, "est_calls": 0},
    ],
    "pools": {"perception_workers": 4, "vision_workers": 4, "queue_limit": 16},
    "index_reuse": "off", "index_reuse_reason": "no_index_manifest",
    "estimated": {"calls": 0, "input_tokens": 0, "usd": None, "wall_s": 1.0,
                  "coverage_pct": 100.0},
    "created_at": "2026-10-29T00:00:00+00:00",
}

TASK = {
    "schema_version": 1, "run_id": "spr_abcdef", "node_id": "L1.segment:0000",
    "parent_id": "L0.scan:video", "kind": "L1.segment", "scope_kind": "segment",
    "scope": {"t0": 0.0, "t1": 15.0}, "state": "done", "attempts": 0,
    "worker_id": "perception.segment_scan", "worker_version": "1.0.0",
    "started_at": "2026-10-29T00:00:00+00:00",
    "finished_at": "2026-10-29T00:00:01+00:00",
}

WORKER = {
    "schema_version": 1, "result_id": "res_l1_0000", "run_id": "spr_abcdef",
    "node_id": "L1.segment:0000", "worker_id": "perception.segment_scan",
    "worker_version": "1.0.0", "worker_kind": "perception", "status": "ok",
    "scope": {"t0": 0.0, "t1": 15.0}, "camera_id": "default",
    "entities": [], "measurement": None, "model_quotes": [], "confidence": None,
    "observations": [], "claims": [], "cache": None,
    "cost": {"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 15,
             "duration_ms": 10, "amount": 0.0, "amount_status": "exact"},
    "notes_zh": None, "notes_en": None,
    "started_at": "2026-10-29T00:00:00+00:00",
    "finished_at": "2026-10-29T00:00:01+00:00",
    "deterministic": True, "prompt_version": None, "source_frames": [0.0, 1.0],
}

VISION_WORKER = {
    **WORKER,
    "result_id": "res_l2_0000", "node_id": "L2.window:0", "worker_id": "vision.window_observe",
    "worker_kind": "vision", "status": "ok",
    "model_quotes": [{"text": "画面中有一个移动目标", "lang": "zh", "model": "stub"}],
    "prompt_version": "superpod.window@1.0.0",
}

COVERAGE = {
    "schema_version": 1, "run_id": "spr_abcdef", "duration_s": 15.0,
    "entries": [{"scope_kind": "segment", "scope_id": "L1.segment:0000", "t0": 0.0,
                 "t1": 15.0, "tile_id": None, "camera_id": "default", "level": "fine",
                 "frames_seen": 15, "frames_dedup": 15, "max_gap_s": 1.0,
                 "negative_finding_id": None, "sources": ["res_l1_0000"]}],
    "evidence_status": "sufficient", "negation_eligible": False,
    "negation_reason": "not_applicable", "negative_findings": [],
    "by_camera": {"default": {"fine_pct": 100.0, "index_only_pct": 0.0,
                              "unscanned_pct": 0.0}},
}

TILE = {
    "schema_version": 1, "run_id": "spr_abcdef", "tile_id": "t_0000",
    "x": 0, "y": 0, "w": 512, "h": 512, "overlap_px": 102,
    "parent_width": 4096, "parent_height": 2160,
    "affine": [0.5, 0.0, 500000.0, 0.0, -0.5, 3500000.0], "crs": "EPSG:32650",
    "geo": {"origin_x": 500000.0, "origin_y": 3500000.0, "crs": "EPSG:32650",
            "pixel_size_x": 0.5, "pixel_size_y": 0.5},
    "state": "pending",
}

CONFLICT = {
    "schema_version": 1, "conflict_id": "cf_001", "run_id": "spr_abcdef",
    "a_result_id": "res_a", "b_result_id": "res_b", "axis": "verdict",
    "resolution": "unresolved", "review_status": "pending",
    "notes_zh": "一个说没有、一个说有", "notes_en": "one says none, one says present",
    "created_at": "2026-10-29T00:00:00+00:00",
}

POSITIVE = {
    "superpod-run": RUN, "superpod-plan": PLAN, "analysis-task": TASK,
    "worker-result": WORKER, "coverage-ledger": COVERAGE, "tile-spec": TILE,
    "conflict-record": CONFLICT,
}


@pytest.mark.parametrize("name", sorted(POSITIVE))
def test_positive_fixtures_pass_schema_and_pydantic(name):
    payload = POSITIVE[name]
    errors = sorted(Draft202012Validator(_schema(name)).iter_errors(payload),
                    key=lambda err: err.path)
    assert not errors, [err.message for err in errors]
    assert _pydantic_ok(name, payload)


def _mutate(name: str, patch: dict) -> dict:
    payload = copy.deepcopy(POSITIVE[name])
    payload.update(patch)
    return payload


def test_run_frame_without_justification_is_rejected():
    payload = _mutate("superpod-run", {"granularity": "frame"})
    assert not _valid("superpod-run", payload)
    assert not _pydantic_ok("superpod-run", payload)


def test_run_index_off_without_reason_is_rejected():
    payload = _mutate("superpod-run", {"index_reuse": "off"})
    assert not _valid("superpod-run", payload)
    assert not _pydantic_ok("superpod-run", payload)


def test_run_succeeded_with_degradation_is_rejected():
    payload = _mutate("superpod-run", {"degradations": [{
        "code": "unavailable", "detail_zh": "缺", "detail_en": "missing",
        "at": "2026-10-29T00:00:00+00:00"}]})
    assert not _pydantic_ok("superpod-run", payload)


def test_plan_l3_without_trigger_is_rejected():
    payload = copy.deepcopy(PLAN)
    payload["nodes"].append({"node_id": "L3.frame:0", "parent_id": "L1.segment:0000",
                             "kind": "L3.frame_verify", "scope_kind": "frame",
                             "scope": {"t0": 1.0, "t1": 2.0},
                             "sub_question": "是否接触", "roi": {"x": 0, "y": 0}})
    assert not _valid("superpod-plan", payload)
    assert not _pydantic_ok("superpod-plan", payload)


def test_plan_frame_without_justification_is_rejected():
    payload = _mutate("superpod-plan", {"granularity": "frame"})
    assert not _valid("superpod-plan", payload)
    assert not _pydantic_ok("superpod-plan", payload)


def test_task_l3_missing_roi_is_rejected():
    payload = _mutate("analysis-task", {"kind": "L3.frame_verify",
                                        "node_id": "L3.frame:0", "sub_question": "问题"})
    assert not _valid("analysis-task", payload)
    assert not _pydantic_ok("analysis-task", payload)


def test_task_skipped_without_reason_is_rejected():
    payload = _mutate("analysis-task", {"state": "skipped", "finished_at": None})
    assert not _valid("analysis-task", payload)
    assert not _pydantic_ok("analysis-task", payload)


def test_vision_ok_without_quotes_is_rejected():
    payload = copy.deepcopy(VISION_WORKER)
    payload["model_quotes"] = []
    assert not _valid("worker-result", payload)
    assert not _pydantic_ok("worker-result", payload)


def test_vision_ok_without_prompt_version_is_rejected():
    payload = copy.deepcopy(VISION_WORKER)
    payload["prompt_version"] = None
    assert not _valid("worker-result", payload)
    assert not _pydantic_ok("worker-result", payload)


def test_non_ok_with_claims_is_rejected():
    payload = _mutate("worker-result", {"status": "timeout", "claims": [{
        "claim_id": "c1", "statement_zh": "有", "statement_en": "yes",
        "status": "suspected", "evidence_result_ids": ["r1"]}]})
    assert not _valid("worker-result", payload)
    assert not _pydantic_ok("worker-result", payload)


def test_fine_without_frames_is_rejected():
    payload = copy.deepcopy(COVERAGE)
    payload["entries"][0]["frames_seen"] = 0
    assert not _valid("coverage-ledger", payload)
    assert not _pydantic_ok("coverage-ledger", payload)


def test_negation_eligible_without_findings_is_rejected():
    payload = _mutate("coverage-ledger", {"negation_eligible": True,
                                         "negation_reason": "eligible"})
    assert not _valid("coverage-ledger", payload)
    assert not _pydantic_ok("coverage-ledger", payload)


def test_tile_with_geo_but_no_affine_is_rejected():
    payload = _mutate("tile-spec", {"affine": None})
    assert not _valid("tile-spec", payload)
    assert not _pydantic_ok("tile-spec", payload)


def test_conflict_measurement_wins_on_verdict_is_rejected():
    payload = _mutate("conflict-record", {"resolution": "measurement_wins"})
    assert not _valid("conflict-record", payload)
    assert not _pydantic_ok("conflict-record", payload)


def test_all_contract_files_exist():
    for filename in SCHEMAS.values():
        assert (CONTRACTS / filename).is_file(), filename
