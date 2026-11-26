"""046 US6 (T039) & 043 T177: SC-009 exact statistical achievability gate & pilot-20 dual-annotation registry."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from panoptes.eval.investigation.statistics import (
    clopper_pearson_one_sided_upper_bound,
    evaluate_sc009_false_confirmation_bound,
)

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[3]
PILOT_20_PATH = REPO / "specs" / "043-unified-investigation-session" / "eval" / "pilot-20" / "pilot-20-intake.jsonl"
THRESHOLDS_V2_PATH = REPO / "specs" / "043-unified-investigation-session" / "eval" / "thresholds-v2.json"


def test_sc009_statistical_bound_rejects_n30_zero_errors_and_accepts_n60_zero_errors() -> None:
    """043 T177 counterfactual: threshold stays 0.05; n=30/0 errors is >5%, n=60/0 errors is <=5%."""
    upper_30 = clopper_pearson_one_sided_upper_bound(0, 30, confidence=0.95)
    assert upper_30 == pytest.approx(1.0 - (0.05 ** (1.0 / 30.0)), abs=1e-6)
    assert upper_30 > 0.09  # ~9.5% cannot satisfy <=5%

    upper_60 = clopper_pearson_one_sided_upper_bound(0, 60, confidence=0.95)
    assert upper_60 == pytest.approx(1.0 - (0.05 ** (1.0 / 60.0)), abs=1e-6)
    assert upper_60 <= 0.05  # ~4.87% satisfies <=5%

    res_n30 = evaluate_sc009_false_confirmation_bound(false_confirmations=0, n_independent_groups=30, max_rate=0.05)
    assert res_n30["max_rate"] == 0.05
    assert res_n30["observed_rate"] == 0.0
    assert res_n30["upper_bound"] > 0.05
    assert res_n30["statistically_achievable"] is False
    assert res_n30["meets_threshold"] is False
    assert res_n30["certification_status"] == "provisional_unachievable_at_sample_size"
    assert res_n30["min_independent_groups_at_zero_errors"] == math.ceil(math.log(0.05) / math.log(0.95))

    res_n60 = evaluate_sc009_false_confirmation_bound(false_confirmations=0, n_independent_groups=60, max_rate=0.05)
    assert res_n60["max_rate"] == 0.05
    assert res_n60["upper_bound"] <= 0.05
    assert res_n60["statistically_achievable"] is True
    assert res_n60["meets_threshold"] is True
    assert res_n60["certification_status"] == "certified"

    res_n60_one_err = evaluate_sc009_false_confirmation_bound(false_confirmations=1, n_independent_groups=60, max_rate=0.05)
    assert res_n60_one_err["statistically_achievable"] is True
    assert res_n60_one_err["upper_bound"] > 0.05
    assert res_n60_one_err["meets_threshold"] is False
    assert res_n60_one_err["certification_status"] == "failed"

    res_zero = evaluate_sc009_false_confirmation_bound(false_confirmations=0, n_independent_groups=0, max_rate=0.05)
    assert res_zero["upper_bound"] is None
    assert res_zero["meets_threshold"] is False
    assert res_zero["certification_status"] == "unmeasured"


def test_thresholds_v2_records_t177_one_sided_95_upper_bound_without_lowering_threshold() -> None:
    doc = json.loads(THRESHOLDS_V2_PATH.read_text(encoding="utf-8"))
    sc009 = next(g for g in doc["thresholds"] if g["id"] == "SC009-FALSE-CONFIDENCE")
    assert sc009["value"] == 0.05
    assert sc009["operator"] == "<="
    assert sc009["min_independent_source_groups_for_certification"] == 60
    assert sc009["statistical_bound"] == "one_sided_clopper_pearson_95_upper <= 0.05"
    assert sc009["n30_certification_eligible"] is False
    gate_def = doc["metric_definitions"]["sc009_statistical_gate"]
    assert gate_def["threshold_never_lowered"] is True
    assert gate_def["min_independent_groups_at_zero_errors"] == 60


def test_pilot_20_intake_registry_quotas_isolation_and_honest_blocked_state() -> None:
    assert PILOT_20_PATH.is_file()
    rows = [json.loads(line) for line in PILOT_20_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 20
    assert len({r["case_id"] for r in rows}) == 20
    assert {r["split"] for r in rows} == {"dev", "test"}
    assert sum(r["split"] == "dev" for r in rows) == 10
    assert sum(r["split"] == "test" for r in rows) == 10

    dev_groups = {r["source_group_id"] for r in rows if r["split"] == "dev"}
    test_groups = {r["source_group_id"] for r in rows if r["split"] == "test"}
    assert dev_groups.isdisjoint(test_groups)

    for task_type in ("temporal_state", "object_relation", "repeat_attribution", "adversarial"):
        assert sum(r["task_type"] == task_type for r in rows) == 5

    multi_dev = sum(r["task_type"] == "temporal_state" and r["split"] == "dev" and r.get("multi_segment_required") for r in rows)
    multi_test = sum(r["task_type"] == "temporal_state" and r["split"] == "test" and r.get("multi_segment_required") for r in rows)
    assert multi_dev >= 2 and multi_test >= 2

    adv_tags = {tag for r in rows if r["task_type"] == "adversarial" for tag in r.get("adversarial_tags", [])}
    assert {
        "appearance_not_process",
        "residual_trace_not_outcome",
        "presence_or_contact_not_action",
        "afterstate_not_ongoing",
        "action_not_success",
    } <= adv_tags

    for row in rows:
        assert row["status"] == "blocked"
        assert row["block_reason"]["code"] == "awaiting_licensed_media_and_human_dual_annotation"
        assert row["gold_origin"] == "human_raw_media"
        assert row["system_output_seen"] is False
        assert row["double_annotation_required"] is True
        assert row["annotator_a"] is None and row["annotator_b"] is None and row["adjudicator"] is None
