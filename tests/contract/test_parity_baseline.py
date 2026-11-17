"""033 T122 + 043 T005 parity 基线与比较器契约。

**不在这里跑真实模型或媒体**：CI 使用既有历史 parity/1 和纯合成 parity/2。
043 的九类硬维度必须逐维自比零差异、mutation 可检出；墙钟与自由措辞保持观察项，
模型/CPU/decode/storage 成本不再忽略，QA 证据与覆盖差异不再降级为漂移。
"""

from __future__ import annotations

import builtins
import copy
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.contract

REPO = Path(__file__).resolve().parents[2]
BASELINE = REPO / "specs/033-agent-capability-system/parity/baseline-2026-11-11.json"
PARITY_MANIFEST = REPO / "specs/043-unified-investigation-session/contracts/parity-baseline.json"
DIMENSIONS = (
    "user_result_structured_fields",
    "actual_executed_tool_events",
    "evidence_references_and_content_support",
    "actual_frame_points_max_gap_roi_modality_semantic_status_measurement_validity",
    "source_frame_pts_timebase_seek_error_and_decoded_model_input_semantic_counts",
    "boundary_refinement_action_lifecycle_outcome_and_resolution_confidence",
    "delivery_existence_type_sha256_and_validation",
    "specialized_structured_artifacts",
    "model_calls_input_output_tokens_cpu_decode_storage_with_unknown_null",
)


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "parity_snapshot", REPO / "scripts/parity_snapshot.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def baseline() -> dict:
    assert BASELINE.is_file(), f"parity 基线缺失：{BASELINE}（先跑 scripts/parity_snapshot.py --snapshot）"
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def test_baseline_covers_ten_conversations_and_21_qa(baseline: dict) -> None:
    assert baseline["schema_version"] == "parity/1"
    assert baseline["mode"] == "real", "基线必须是真实模型跑出来的（用户选择 B）"
    assert baseline["model"], "基线必须记录模型名，便于日后复现"
    assert len(baseline["conversations"]) == 10
    assert len(baseline["qa"]) == 21


def test_baseline_rows_are_complete_and_error_free(baseline: dict) -> None:
    for row in baseline["conversations"]:
        assert row["tag"] and row["question"]
        assert row.get("level"), f"{row['tag']} 没有 routed level"
        assert "error" not in row, f"{row['tag']} 快照失败：{row.get('error')}"
        assert isinstance(row.get("requires_confirmation"), bool)
        assert "claims" in (row.get("answer") or {})
        assert "traceback" not in row
    for row in baseline["qa"]:
        assert row["id"] and row["question"]
        assert "error" not in row, f"{row['id']} 快照失败：{row.get('error')}"
        answer = row.get("answer") or {}
        assert "coverage" in answer and set(answer["coverage"]) == {
            "inspected", "measured", "sampled", "indexed", "unknown", "failed"}


def test_hard_dimensions_match_043_manifest() -> None:
    module = _load_module()
    manifest = json.loads(PARITY_MANIFEST.read_text(encoding="utf-8"))
    assert tuple(module.HARD_COMPARISON_DIMENSIONS) == tuple(
        manifest["hard_comparison_dimensions"]) == DIMENSIONS
    rules = manifest["comparison_rules"]
    assert rules["planned_is_not_executed"] is True
    assert rules["unknown_usage_is_null_not_zero"] is True
    assert rules["historical_snapshot_can_be_promoted_without_current_fingerprint_match"] is False


def test_compare_is_self_consistent(baseline: dict) -> None:
    module = _load_module()
    result = module.compare(baseline, baseline)
    assert result["zero_diff"] is True and result["diff_count"] == 0


def test_compare_detects_real_regression(baseline: dict) -> None:
    module = _load_module()
    mutated = copy.deepcopy(baseline)
    first = mutated["conversations"][0]
    first["level"] = "A4" if first["level"] != "A4" else "A0"
    result = module.compare(baseline, mutated)
    assert result["zero_diff"] is False
    assert any("level" in diff for diff in result["diffs"])


def test_compare_ignores_wall_clock_but_detects_model_calls(baseline: dict) -> None:
    module = _load_module()
    timing_only = copy.deepcopy(baseline)
    timing_only["conversations"][0]["elapsed_s"] = 999.9
    timing_only["qa"][0]["elapsed_s"] = 999.9
    result = module.compare(baseline, timing_only)
    assert result["zero_diff"] is True, result["diffs"]

    mutated = copy.deepcopy(timing_only)
    mutated["qa"][0]["model_calls"] = 42
    result = module.compare(baseline, mutated)
    assert result["zero_diff"] is False
    assert any("model_calls" in diff for diff in result["hard_diffs"])


def test_qa_evidence_and_coverage_drift_is_hard_failure(baseline: dict) -> None:
    """043 起 QA 证据、覆盖和缺口都是用户可见事实，不再只记 observational。"""
    module = _load_module()
    mutated = copy.deepcopy(baseline)
    row = mutated["qa"][0]
    row["answer"]["coverage"]["sampled"] = round(
        float(row["answer"]["coverage"]["sampled"]) + 7.5, 1)
    row["answer"]["gaps"] = int(row["answer"]["gaps"]) + 1
    row["answer"]["claims"][0]["evidence"] += 1
    result = module.compare(baseline, mutated)
    assert result["zero_diff"] is False
    assert result["hard_count"] >= 3
    assert result["observational_count"] == 0
    assert any("coverage" in diff for diff in result["hard_diffs"])
    assert any("evidence" in diff for diff in result["hard_diffs"])


def test_compare_flags_missing_and_extra_cases(baseline: dict) -> None:
    module = _load_module()
    missing = copy.deepcopy(baseline)
    dropped = missing["qa"].pop()
    result = module.compare(baseline, missing)
    assert any(dropped["id"] in diff for diff in result["diffs"])
    extra = copy.deepcopy(baseline)
    extra["qa"].append({**extra["qa"][0], "id": "new-case"})
    result = module.compare(baseline, extra)
    assert any("new-case" in diff for diff in result["diffs"])


# ---------------------------------------------------------------------------
# 043 parity/2：纯合成、九类硬维度与逐维 mutation
# ---------------------------------------------------------------------------


def _hard_snapshot() -> dict[str, Any]:
    """采集器输入形状示例；不包含媒体、模型响应、凭证或真实用户数据。"""
    return {
        "schema_version": "parity/2",
        "mode": "real",
        "evidence_class": "current_REAL_RUN",
        "fingerprint": "synthetic-fingerprint-v1",
        "source_media_sha256": "a" * 64,
        "cases": [{
            "case_id": "synthetic_case",
            DIMENSIONS[0]: {
                "status": "answered",
                "requires_confirmation": False,
                "claims": [{"claim_id": "claim_1", "status": "supported"}],
                "answer_text": "自由措辞不参与硬门 / free wording is observational",
            },
            DIMENSIONS[1]: [
                {
                    "event_type": "planned",
                    "invocation_id": "call_1",
                    "capability": {"capability_id": "video.scan"},
                    "requested_args": {"window": [0.0, 1.0]},
                },
                {
                    "event_type": "executed",
                    "invocation_id": "call_1",
                    "capability": {"capability_id": "video.scan"},
                    "actual_args": {"window": [0.0, 1.0]},
                    "engine": "synthetic",
                    "status": "started",
                },
                {
                    "event_type": "finished",
                    "invocation_id": "call_1",
                    "payload": {"scope": "invocation", "status": "succeeded"},
                },
            ],
            DIMENSIONS[2]: {
                "references": [{
                    "kind": "observation", "id": "obs_1",
                    "content_hash": "sha256:" + "1" * 64,
                }],
                "content_support": {
                    "status": "supported", "method": "pixel_review",
                    "supports_claim": True,
                },
            },
            DIMENSIONS[3]: {
                "timestamps": [
                    {"t": 0.0, "frame_no": 0, "observation_id": "obs_1"},
                    {"t": 0.5, "frame_no": 1, "observation_id": "obs_2"},
                ],
                "max_gap_s": 0.5,
                "roi": {
                    "kind": "bounding_box", "coordinate_space": "pixel_xyxy",
                    "bbox": [10, 20, 100, 200], "frame_width": 640,
                    "frame_height": 360,
                },
                "modality": "visual",
                "semantic_status": "succeeded",
                "measurement_validity": "valid",
            },
            DIMENSIONS[4]: {
                "frames": [{
                    "decode_index": 0,
                    "pts_ticks": 1000,
                    "codec_time_base": {"numerator": 1, "denominator": 1000},
                    "source_start_pts_ticks": 1000,
                    "pts_time_s": 1.0,
                    "normalized_t_s": 0.0,
                    "decode_status": "decoded",
                    "clock_source": "decoded_pts",
                    "estimated": False,
                }],
                "seeks": [{
                    "seek_id": "seek_1", "target_t_s": 1.0,
                    "landed_pts_ticks": 1000, "error_s": 0.01,
                }],
                "counts": {"decoded": 12, "model_input": 12, "semantic_success": 12},
            },
            DIMENSIONS[5]: {
                "boundary_reviews": [{
                    "execution_status": "performed", "decision": "localized",
                    "uncertainty": {"lower_s": 0.9, "upper_s": 1.1},
                }],
                "segments": [{
                    "activity_status": "completed",
                    "activity_observed": True,
                    "outcome_observed": True,
                    "outcome_status": "succeeded",
                    "end_visibility": "visible",
                    "resolution_status": "resolved",
                    "confidence": {
                        "level": "high", "policy_ref": "evidence-policy-v1",
                        "producer_score": None,
                    },
                }],
            },
            DIMENSIONS[6]: [{
                "artifact_id": "art_report", "kind": "report", "exists": True,
                "media_type": "application/json", "sha256": "b" * 64,
                "validation": {"status": "valid", "schema": "delivery@1"},
            }],
            DIMENSIONS[7]: {
                "traffic": {
                    "event_count": 1,
                    "events": [{"event_id": "evt_1", "measurement_valid": True}],
                    "ledger_rows": 2,
                },
            },
            DIMENSIONS[8]: {
                "model_calls": 2,
                "input_tokens": 100,
                "output_tokens": 20,
                "cpu_s": 1.5,
                "wall_s": 2.0,
                "decode_s": 0.25,
                "decoded_frames": 12,
                "storage_bytes": 1024,
                "unknown_dimensions": [],
            },
        }],
    }


def _dimension(snapshot: dict[str, Any], dimension: str) -> Any:
    return snapshot["cases"][0][dimension]


def _set_path(root: Any, path: tuple[Any, ...], value: Any) -> None:
    target = root
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value


@pytest.mark.parametrize(("dimension", "path", "mutation"), [
    (DIMENSIONS[0], ("status",), "failed"),
    (DIMENSIONS[1], (1, "actual_args", "window"), [2.0, 3.0]),
    (DIMENSIONS[2], ("content_support", "status"), "unsupported"),
    (DIMENSIONS[3], ("max_gap_s",), 4.5),
    (DIMENSIONS[4], ("frames", 0, "pts_ticks"), 1001),
    (DIMENSIONS[5], ("segments", 0, "outcome_status"), "undeterminable"),
    (DIMENSIONS[6], (0, "sha256"), "c" * 64),
    (DIMENSIONS[7], ("traffic", "event_count"), 2),
    (DIMENSIONS[8], ("cpu_s",), 9.5),
], ids=[dimension for dimension in DIMENSIONS])
def test_each_hard_dimension_self_zero_and_mutation_detected(
    dimension: str, path: tuple[Any, ...], mutation: Any,
) -> None:
    module = _load_module()
    baseline = _hard_snapshot()
    self_result = module.compare(baseline, copy.deepcopy(baseline))
    assert self_result["zero_diff"] is True, self_result["diffs"]
    assert self_result["hard_dimensions"][dimension]["zero_diff"] is True

    mutated = copy.deepcopy(baseline)
    _set_path(_dimension(mutated, dimension), path, mutation)
    result = module.compare(baseline, mutated)
    assert result["zero_diff"] is False
    assert result["hard_dimensions"][dimension]["zero_diff"] is False
    assert result["hard_dimensions"][dimension]["diff_count"] >= 1
    assert any(dimension in diff for diff in result["hard_diffs"])


@pytest.mark.parametrize(("dimension", "path", "mutation"), [
    (DIMENSIONS[2], ("references", 0, "content_hash"), "sha256:" + "2" * 64),
    (DIMENSIONS[3], ("timestamps", 0, "t"), 0.25),
    (DIMENSIONS[3], ("roi", "bbox"), [0, 0, 10, 10]),
    (DIMENSIONS[3], ("modality",), "ocr"),
    (DIMENSIONS[3], ("semantic_status",), "failed"),
    (DIMENSIONS[3], ("measurement_validity",), "invalid"),
    (DIMENSIONS[4], ("seeks", 0, "error_s"), 0.5),
    (DIMENSIONS[4], ("counts", "decoded"), 13),
    (DIMENSIONS[4], ("counts", "model_input"), 11),
    (DIMENSIONS[4], ("counts", "semantic_success"), 10),
    (DIMENSIONS[5], ("boundary_reviews", 0, "uncertainty", "upper_s"), 2.0),
    (DIMENSIONS[5], ("segments", 0, "activity_status"), "candidate"),
    (DIMENSIONS[5], ("segments", 0, "outcome_observed"), False),
    (DIMENSIONS[5], ("segments", 0, "resolution_status"), "observation_unavailable"),
    (DIMENSIONS[5], ("segments", 0, "confidence", "level"), "low"),
    (DIMENSIONS[6], (0, "exists"), False),
    (DIMENSIONS[6], (0, "media_type"), "text/plain"),
    (DIMENSIONS[6], (0, "validation", "status"), "invalid"),
    (DIMENSIONS[8], ("model_calls",), 3),
    (DIMENSIONS[8], ("input_tokens",), 101),
    (DIMENSIONS[8], ("output_tokens",), 21),
    (DIMENSIONS[8], ("decode_s",), 0.5),
    (DIMENSIONS[8], ("decoded_frames",), 24),
    (DIMENSIONS[8], ("storage_bytes",), 2048),
])
def test_critical_subfield_mutations_are_hard(
    dimension: str, path: tuple[Any, ...], mutation: Any,
) -> None:
    module = _load_module()
    baseline = _hard_snapshot()
    mutated = copy.deepcopy(baseline)
    _set_path(_dimension(mutated, dimension), path, mutation)
    result = module.compare(baseline, mutated)
    assert result["zero_diff"] is False
    assert result["hard_dimensions"][dimension]["diff_count"] >= 1


def test_parity2_missing_dimension_is_fail_closed_even_on_both_sides() -> None:
    module = _load_module()
    snapshot = _hard_snapshot()
    del snapshot["cases"][0][DIMENSIONS[6]]
    result = module.compare(snapshot, copy.deepcopy(snapshot))
    assert result["zero_diff"] is False
    assert result["hard_dimensions"][DIMENSIONS[6]]["diff_count"] == 1
    assert any("missing in both" in diff for diff in result["hard_diffs"])


def test_planned_is_not_executed() -> None:
    module = _load_module()
    baseline = _hard_snapshot()
    changed_plan = copy.deepcopy(baseline)
    changed_plan["cases"][0][DIMENSIONS[1]][0]["requested_args"]["window"] = [8.0, 9.0]
    result = module.compare(baseline, changed_plan)
    assert result["zero_diff"] is True, result["diffs"]

    planned_only = copy.deepcopy(baseline)
    planned_only["cases"][0][DIMENSIONS[1]] = planned_only["cases"][0][DIMENSIONS[1]][:1]
    result = module.compare(baseline, planned_only)
    assert result["zero_diff"] is False
    assert result["hard_dimensions"][DIMENSIONS[1]]["diff_count"] >= 1


def test_unknown_usage_is_not_zero() -> None:
    module = _load_module()
    baseline = _hard_snapshot()
    baseline_cost = _dimension(baseline, DIMENSIONS[8])
    baseline_cost["storage_bytes"] = None
    baseline_cost["unknown_dimensions"] = ["storage_bytes"]
    current = copy.deepcopy(baseline)
    current_cost = _dimension(current, DIMENSIONS[8])
    current_cost["storage_bytes"] = 0
    current_cost["unknown_dimensions"] = []
    result = module.compare(baseline, current)
    assert result["zero_diff"] is False
    assert any("storage_bytes" in diff and "None" in diff for diff in result["hard_diffs"])
    assert any("unknown_dimensions" in diff for diff in result["hard_diffs"])


def test_wall_clock_and_free_wording_remain_observational() -> None:
    module = _load_module()
    baseline = _hard_snapshot()
    current = copy.deepcopy(baseline)
    _dimension(current, DIMENSIONS[8])["wall_s"] = 999.0
    _dimension(current, DIMENSIONS[0])["answer_text"] = "完全不同的自由措辞"
    result = module.compare(baseline, current)
    assert result["zero_diff"] is True, result["hard_diffs"]
    assert result["observational_count"] == 2
    assert any("wall_s" in diff for diff in result["observational_diffs"])
    assert any("answer_text" in diff for diff in result["observational_diffs"])


@pytest.mark.parametrize("field", ("fingerprint", "source_media_sha256"))
def test_current_requires_same_media_and_fingerprint(field: str) -> None:
    module = _load_module()
    baseline = _hard_snapshot()
    current = copy.deepcopy(baseline)
    current[field] = "different-" + field
    result = module.compare_current(baseline, current)
    assert result["zero_diff"] is False
    assert any(field in diff for diff in result["provenance_diffs"])


def test_current_certification_requires_real_run_classification() -> None:
    module = _load_module()
    baseline = _hard_snapshot()
    current = copy.deepcopy(baseline)
    del current["evidence_class"]
    result = module.compare_current(baseline, current)
    assert result["zero_diff"] is False
    assert any("missing REAL_RUN" in diff for diff in result["provenance_diffs"])


def test_historical_snapshot_cannot_be_promoted_to_current() -> None:
    module = _load_module()
    historical = _hard_snapshot()
    historical["evidence_class"] = "historical_REAL_RUN_non_current"
    result = module.compare(historical, copy.deepcopy(historical))
    assert result["zero_diff"] is False
    assert any("cannot be promoted" in diff for diff in result["provenance_diffs"])

    current = _hard_snapshot()
    result = module.compare_current(historical, current)
    assert result["zero_diff"] is False
    assert any("cannot certify current" in diff for diff in result["provenance_diffs"])


def test_current_fingerprint_real_run_flag_is_fail_closed() -> None:
    module = _load_module()
    baseline = _hard_snapshot()
    current = copy.deepcopy(baseline)
    current["current_capture"] = {"current_fingerprint_matched_real_run_available": False}
    result = module.compare_current(baseline, current)
    assert result["zero_diff"] is False
    assert any("no current-fingerprint" in diff for diff in result["provenance_diffs"])


def test_offline_file_check_does_not_initialize_platform(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--current 在平台/SecretBox import 之前返回；这里只用两个临时 JSON。"""
    real_import = builtins.__import__

    def no_platform_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("panoptes."):
            raise AssertionError(f"offline comparator imported platform code: {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_platform_import)
    module = _load_module()
    snapshot = _hard_snapshot()
    baseline_path = tmp_path / "baseline.json"
    current_path = tmp_path / "current.json"
    out_path = tmp_path / "check.json"
    baseline_path.write_text(json.dumps(snapshot), encoding="utf-8")
    current_path.write_text(json.dumps(snapshot), encoding="utf-8")
    code = module.main([
        "--check", "--baseline", str(baseline_path), "--current", str(current_path),
        "--out", str(out_path),
    ])
    assert code == 0
    result = json.loads(out_path.read_text(encoding="utf-8"))
    assert result["zero_diff"] is True
    assert result["mode"] == "offline_files"
    assert set(result["hard_dimensions"]) == set(DIMENSIONS)

    mutated = copy.deepcopy(snapshot)
    _dimension(mutated, DIMENSIONS[8])["decode_s"] = 99.0
    current_path.write_text(json.dumps(mutated), encoding="utf-8")
    code = module.main([
        "--check", "--baseline", str(baseline_path), "--current", str(current_path),
        "--out", str(out_path),
    ])
    assert code == 1
    result = json.loads(out_path.read_text(encoding="utf-8"))
    assert any("decode_s" in diff for diff in result["hard_diffs"])
