"""043 T111 review-cost proofs over the existing T016 ledger.

All usage is synthetic mechanism evidence.  No media/model quality claim is made.
"""
from __future__ import annotations

import copy

import pytest

from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.budget_review import (
    ClaimReviewScope,
    ReviewCostAttribution,
    ReviewCostError,
    build_review_cost_proof,
    project_review_costs,
)


def _usage(*, unknown: tuple[str, ...] = (), **changes: float | None) -> dict:
    values: dict[str, float | None] = {dimension: 0 for dimension in DIMENSIONS}
    values.update(changes)
    for dimension in unknown:
        values[dimension] = None
    return {**values, "unknown_dimensions": list(unknown)}


def _entry(
    entry_id: str,
    kind: str,
    *,
    prompt_version: str | None = None,
    usage: dict | None = None,
) -> dict:
    model = kind in {"direct_model", "indirect_model"}
    return {
        "entry_id": entry_id,
        "kind": kind,
        "capability_id": "review.claim",
        "model_profile_id": "reviewer-vlm" if model else None,
        "prompt_version": prompt_version if model else None,
        "usage": usage or _usage(),
    }


def _finished(
    event_id: str,
    invocation_id: str,
    entries: list[dict],
    *,
    status: str = "succeeded",
    parent_invocation_id: str | None = None,
) -> dict:
    return {
        "schema_version": "panoptes.trace_event@1",
        "event_id": event_id,
        "event_type": "finished",
        "seq": 1,
        "invocation_id": invocation_id,
        "parent_invocation_id": parent_invocation_id,
        "recorded_at": "2026-11-16T12:00:00Z",
        "payload": {
            "scope": "invocation",
            "status": status,
            "actual_cost": {"entries": entries},
        },
    }


def _scope(**changes) -> ClaimReviewScope:
    values = {
        "claim_id": "clm_target",
        "claim_revision": 3,
        "claim_evidence_ids": ("obs_target", "obs_other"),
        "actual_evidence_ids": ("obs_target",),
        "actual_input_manifest_refs": ("art_review_input_target",),
        "claim_windows": ({
            "t_start": 0.0,
            "t_end": 20.0,
            "timebase_id": "tb_video",
            "timebase_version": "pts-v1",
        },),
        "actual_windows": ({
            "t_start": 2.0,
            "t_end": 4.0,
            "timebase_id": "tb_video",
            "timebase_version": "pts-v1",
        },),
        "actual_modalities": ("visual",),
    }
    values.update(changes)
    return ClaimReviewScope(**values)


def _attribution(
    invocation_id: str,
    operation: str,
    entry_ids: list[str],
    *,
    version: str = "review@1",
    status: str = "succeeded",
    parent: str | None = None,
    scope: ClaimReviewScope | None = None,
) -> ReviewCostAttribution:
    return ReviewCostAttribution(
        invocation_id=invocation_id,
        operation=operation,
        scope=scope or _scope(),
        cost_entry_ids=tuple(entry_ids),
        reviewer_id="reviewer-human" if operation == "human_review" else "reviewer-vlm",
        reviewer_version=version,
        status=status,
        parent_invocation_id=parent,
    )


def test_direct_indirect_reads_human_and_failed_costs_share_one_t016_ledger() -> None:
    ledger = BudgetLedger("inv_review")
    original = _finished("evt_producer", "call_producer", [
        _entry("cost_producer_model", "direct_model", prompt_version="produce@1", usage=_usage(
            model_calls=1, input_tokens=10_000, output_tokens=500, decoded_frames=0, wall_s=4.0,
        )),
        _entry("cost_producer_decode", "media_decode", usage=_usage(decoded_frames=1_000, cpu_s=2.0)),
    ])
    direct = _finished("evt_direct", "call_review_direct", [
        _entry("cost_direct_model", "direct_model", prompt_version="review@1", usage=_usage(
            model_calls=1, input_tokens=100, output_tokens=20, wall_s=0.4,
        )),
        _entry("cost_direct_decode", "media_decode", usage=_usage(decoded_frames=4, cpu_s=0.1)),
        _entry("cost_direct_storage", "storage", usage=_usage(storage_bytes=100)),
    ])
    indirect = _finished("evt_indirect", "call_review_indirect", [
        _entry("cost_indirect_model", "indirect_model", prompt_version="review@1", usage=_usage(
            model_calls=1, input_tokens=50, output_tokens=10, wall_s=0.3,
        )),
    ], status="failed", parent_invocation_id="call_compound")
    pixels = _finished("evt_pixels", "call_pixels", [
        _entry("cost_pixel_decode", "media_decode", usage=_usage(decoded_frames=2, cpu_s=0.05)),
        _entry("cost_pixel_tool", "tool", usage=_usage(wall_s=0.1)),
    ])
    audio = _finished("evt_audio", "call_audio", [
        _entry("cost_audio_cpu", "local_compute", usage=_usage(cpu_s=0.02, wall_s=0.1)),
        _entry("cost_audio_storage", "storage", usage=_usage(storage_bytes=20)),
    ])
    human = _finished("evt_human", "call_human", [
        _entry("cost_human_tool", "tool", usage=_usage(wall_s=5.0)),
    ])
    events = [original, direct, indirect, pixels, audio, human]
    attributions = [
        _attribution("call_producer", "investigation", ["cost_producer_model", "cost_producer_decode"],
                     version="produce@1", scope=_scope(actual_windows=(), actual_modalities=())),
        _attribution("call_review_direct", "direct_vlm",
                     ["cost_direct_model", "cost_direct_decode", "cost_direct_storage"]),
        _attribution("call_review_indirect", "indirect_vlm", ["cost_indirect_model"],
                     status="failed", parent="call_compound"),
        _attribution("call_pixels", "pixel_read", ["cost_pixel_decode", "cost_pixel_tool"]),
        _attribution("call_audio", "audio_read", ["cost_audio_cpu", "cost_audio_storage"],
                     scope=_scope(actual_modalities=("audio",))),
        _attribution("call_human", "human_review", ["cost_human_tool"],
                     scope=_scope(actual_modalities=("metadata",))),
    ]

    proof = project_review_costs(ledger, events, attributions)

    assert proof["meets_target"] is True
    assert proof["attribution_rate"] == pytest.approx(1.0)
    assert proof["unattributed_entry_ids"] == []
    assert proof["reviewer_vlm"]["direct"]["usage"]["input_tokens"] == 100
    assert proof["reviewer_vlm"]["indirect"]["usage"]["input_tokens"] == 50
    # The 10,000-token producer call stays investigation cost; it is not copied
    # into the target-Claim reviewer-VLM bucket.
    assert proof["investigation"]["usage"]["input_tokens"] == 10_150
    assert proof["review"]["usage"]["input_tokens"] == 150
    assert proof["failed_review"]["usage"]["input_tokens"] == 50
    assert proof["review"]["usage"]["decoded_frames"] == 6
    assert proof["review"]["usage"]["storage_bytes"] == 120
    assert proof["review"]["usage"]["cpu_s"] == pytest.approx(0.17)
    assert set(proof["by_kind"]) == {
        "direct_model", "indirect_model", "media_decode", "storage", "tool", "local_compute",
    }
    assert proof["second_cost_ledger_created"] is False
    assert proof["whole_video_cost_copied_to_reviewer"] is False
    assert proof["unknown_usage_written_as_zero_count"] == 0


def test_unknown_failed_reviewer_usage_is_null_and_target_is_not_faked() -> None:
    ledger = BudgetLedger("inv_review_unknown")
    event = _finished("evt_failed", "call_failed", [
        _entry("cost_failed", "direct_model", prompt_version="review@1", usage=_usage(
            unknown=("input_tokens", "output_tokens"), model_calls=1, wall_s=0.2,
        )),
    ], status="failed")
    proof = project_review_costs(
        ledger,
        [event],
        [_attribution("call_failed", "direct_vlm", ["cost_failed"], status="failed")],
    )

    assert proof["review"]["usage"]["input_tokens"] is None
    assert proof["review"]["usage"]["output_tokens"] is None
    assert proof["review"]["usage"]["model_calls"] == 1
    assert proof["dimensions"]["input_tokens"]["total"] is None
    assert proof["dimensions"]["input_tokens"]["attribution_rate"] is None
    assert proof["dimensions"]["input_tokens"]["meets_target"] is None
    assert proof["attribution_rate"] is None
    assert proof["meets_target"] is None
    assert proof["status"] == "unknown"
    assert proof["unknown_usage_written_as_zero_count"] == 0
    assert ledger.snapshot()["limits"]["input_tokens"]["used"] is None


def test_conservative_dimension_rate_enforces_95_percent_target() -> None:
    ledger = BudgetLedger("inv_below")
    attributed_event = _finished("evt_direct", "call_direct", [
        _entry("cost_direct", "direct_model", prompt_version="review@1", usage=_usage(
            model_calls=1, input_tokens=95,
        )),
    ])
    other_event = _finished("evt_other", "call_other", [
        _entry("cost_other", "tool", usage=_usage(input_tokens=10)),
    ])
    ledger.consume_trace_events([attributed_event, other_event])
    proof = build_review_cost_proof(
        ledger,
        [_attribution("call_direct", "direct_vlm", ["cost_direct"])],
        trace_events=[attributed_event, other_event],
    )

    assert proof["dimensions"]["input_tokens"]["attribution_rate"] == pytest.approx(95 / 105)
    assert proof["meets_target"] is False
    assert proof["status"] == "below_target"
    assert proof["unattributed_entry_ids"] == ["cost_other"]


def test_scope_version_and_parent_mismatches_fail_closed() -> None:
    with pytest.raises(ReviewCostError, match="review_window_outside_claim"):
        _scope(actual_windows=({
            "t_start": 19.0,
            "t_end": 21.0,
            "timebase_id": "tb_video",
            "timebase_version": "pts-v1",
        },))

    with pytest.raises(ReviewCostError, match="review_evidence_outside_claim"):
        _scope(actual_evidence_ids=("obs_unrelated",))
    with pytest.raises(ReviewCostError, match="indirect_review_parent_required"):
        _attribution("call_indirect", "indirect_vlm", ["cost_indirect"])


def test_reviewer_version_must_match_actual_model_cost_entry() -> None:
    ledger = BudgetLedger("inv_version")
    event = _finished("evt_direct", "call_direct", [
        _entry("cost_direct", "direct_model", prompt_version="review@2", usage=_usage(model_calls=1)),
    ])
    with pytest.raises(ReviewCostError, match="reviewer_version_mismatch"):
        project_review_costs(
            ledger,
            [event],
            [_attribution("call_direct", "direct_vlm", ["cost_direct"], version="review@1")],
        )


def test_direct_review_cannot_hide_an_indirect_model_entry() -> None:
    ledger = BudgetLedger("inv_model_kind")
    event = _finished("evt_direct", "call_direct", [
        _entry("cost_direct", "direct_model", prompt_version="review@1", usage=_usage(model_calls=1)),
        _entry("cost_indirect", "indirect_model", prompt_version="review@1", usage=_usage(model_calls=1)),
    ], parent_invocation_id="call_parent")
    with pytest.raises(ReviewCostError, match="review_operation_model_kind_mismatch"):
        project_review_costs(
            ledger,
            [event],
            [_attribution("call_direct", "direct_vlm", ["cost_direct", "cost_indirect"])],
        )


def test_failed_status_and_late_provenance_cannot_be_relabelled() -> None:
    ledger = BudgetLedger("inv_status")
    event = _finished("evt_failed", "call_failed", [
        _entry("cost_failed", "direct_model", prompt_version="review@1", usage=_usage(model_calls=1)),
    ], status="failed")
    with pytest.raises(ReviewCostError, match="review_status_mismatch"):
        project_review_costs(
            ledger,
            [event],
            [_attribution("call_failed", "direct_vlm", ["cost_failed"], status="succeeded")],
        )
    with pytest.raises(ReviewCostError, match="late_review_trace_required"):
        build_review_cost_proof(
            ledger,
            [_attribution("call_failed", "direct_vlm", ["cost_failed"], status="late_rejected")],
        )


def test_read_operations_require_their_actual_modality_and_models_are_not_hidden() -> None:
    audio_ledger = BudgetLedger("inv_audio")
    audio_event = _finished("evt_audio", "call_audio", [
        _entry("cost_audio", "local_compute", usage=_usage(cpu_s=0.1)),
    ])
    with pytest.raises(ReviewCostError, match="actual_audio_scope_required"):
        project_review_costs(
            audio_ledger,
            [audio_event],
            [_attribution("call_audio", "audio_read", ["cost_audio"])],
        )
    # A well-formed read attribution with a direct_model entry is independently rejected.
    ledger = BudgetLedger("inv_pixel_model")
    event = _finished("evt_pixel", "call_pixel", [
        _entry("cost_pixel_model", "direct_model", prompt_version="review@1", usage=_usage(model_calls=1)),
    ])
    with pytest.raises(ReviewCostError, match="review_operation_model_kind_mismatch"):
        project_review_costs(
            ledger,
            [event],
            [_attribution("call_pixel", "pixel_read", ["cost_pixel_model"])],
        )


def test_shared_entry_and_duplicate_scope_cannot_double_count_cost() -> None:
    ledger = BudgetLedger("inv_shared")
    event = _finished("evt_direct", "call_direct", [
        _entry("cost_direct", "direct_model", prompt_version="review@1", usage=_usage(model_calls=1)),
    ])
    ledger.consume_trace_events([event])
    row = _attribution("call_direct", "direct_vlm", ["cost_direct"])
    with pytest.raises(ReviewCostError, match="shared_review_cost_requires_entry_allocation"):
        build_review_cost_proof(ledger, [row, row])


def test_proof_is_a_pure_projection_and_does_not_mutate_ledger_or_attribution() -> None:
    ledger = BudgetLedger("inv_pure")
    event = _finished("evt_direct", "call_direct", [
        _entry("cost_direct", "direct_model", prompt_version="review@1", usage=_usage(model_calls=1)),
    ])
    ledger.consume_trace_events([event])
    before = ledger.snapshot()
    row = _attribution("call_direct", "direct_vlm", ["cost_direct"])
    metadata = copy.deepcopy(row.to_dict())
    proof = build_review_cost_proof(ledger, [row], trace_events=[event])
    proof["attributions"][0]["scope"]["actual_evidence_ids"].append("obs_mutation")
    assert ledger.snapshot() == before
    assert row.to_dict() == metadata
