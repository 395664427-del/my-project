from panoptes.agent.reasoning.costs import CostLedger, ModelCallRecord


def test_unknown_cost_is_null_not_zero() -> None:
    ledger = CostLedger()
    ledger.add(ModelCallRecord.started(call_id="call_1", task_id="task_1", purpose="vision"))
    summary = ledger.summary()
    assert summary["amount"] is None
    assert summary["amount_status"] == "unavailable"
    assert summary["call_count"] == 1


def test_cost_is_sum_of_completed_and_failed_calls() -> None:
    ledger = CostLedger()
    first = ModelCallRecord.started(call_id="call_1", task_id="task_1", purpose="vision")
    first.finish(input_tokens=10, output_tokens=2, amount=0.01)
    second = ModelCallRecord.started(call_id="call_2", task_id="task_1", purpose="interpretation")
    second.finish(input_tokens=5, output_tokens=1, amount=0.02, error_code="bad_response")
    ledger.add(first)
    ledger.add(second)
    assert ledger.summary()["amount"] == 0.03
    assert ledger.summary()["input_tokens"] == 15
    assert ledger.summary()["vision_call_count"] == 1


def test_budget_degradation_preserves_all_hit_anchors_in_constitutional_order() -> None:
    from panoptes.agent.reasoning.budget import plan_budget_degradation

    windows = [
        {"start_s": 10.0, "end_s": 20.0, "anchor_start_s": 14.0, "anchor_end_s": 15.0, "mode": "fine"},
        {"start_s": 22.0, "end_s": 32.0, "anchor_start_s": 26.0, "anchor_end_s": 27.0, "mode": "fine"},
        {"start_s": 90.0, "end_s": 100.0, "anchor_start_s": 95.0, "anchor_end_s": 96.0, "mode": "fine"},
    ]
    merged, frames_per_call, degs = plan_budget_degradation(
        windows, remaining_frames=4, remaining_calls=1, default_frames_per_call=6)
    assert [item["action"] for item in degs] == [
        "reduce_fps",
        "merge_or_expand_windows",
        "skip_optional_continuous_validation",
    ]
    assert frames_per_call >= 1
    assert len(merged) == 1
    assert merged[0]["start_s"] <= 14.0
    assert merged[0]["end_s"] >= 96.0
    for item in degs:
        assert item["reason_text"]["zh"] and item["reason_text"]["en"]
