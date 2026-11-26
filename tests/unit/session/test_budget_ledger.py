"""043 T016: the session budget is a loss-preserving projection of 041 costs."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent.session.budget import BudgetError, BudgetLedger

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = ROOT / "specs/043-unified-investigation-session/contracts/investigation-session.schema.json"
KINDS = ("direct_model", "indirect_model", "tool", "local_compute", "media_decode", "storage")


def _limits(**changes: float | None) -> dict[str, float | None]:
    values: dict[str, float | None] = {
        "model_calls": 20,
        "input_tokens": 10_000,
        "output_tokens": 2_000,
        "cpu_s": 100,
        "wall_s": 300,
        "decoded_frames": 1_000,
        "storage_bytes": 1_000_000,
    }
    values.update(changes)
    return values


def _usage(*, unknown: tuple[str, ...] = (), **changes: float | None) -> dict:
    values: dict[str, float | None] = {
        "model_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cpu_s": 0,
        "wall_s": 0,
        "decoded_frames": 0,
        "storage_bytes": 0,
    }
    values.update(changes)
    for dimension in unknown:
        values[dimension] = None
    return {**values, "unknown_dimensions": list(unknown)}


def _entry(
    entry_id: str,
    kind: str,
    *,
    capability_id: str = "video.zoom",
    usage: dict | None = None,
) -> dict:
    model = kind in {"direct_model", "indirect_model"}
    return {
        "entry_id": entry_id,
        "kind": kind,
        "capability_id": capability_id,
        "model_profile_id": "visual-demo" if model else None,
        "prompt_version": "zoom@1.0" if model else None,
        "usage": usage or _usage(),
    }


def _finished(
    event_id: str,
    invocation_id: str,
    entries: list[dict],
    *,
    seq: int = 1,
    parent_invocation_id: str | None = None,
) -> dict:
    return {
        "schema_version": "panoptes.trace_event@1",
        "event_id": event_id,
        "event_type": "finished",
        "seq": seq,
        "invocation_id": invocation_id,
        "parent_invocation_id": parent_invocation_id,
        "occurred_at": "2026-11-16T04:00:00Z",
        "recorded_at": "2026-11-16T04:00:00Z",
        "payload": {
            "scope": "invocation",
            "status": "succeeded",
            "actual_cost": {
                "entries": entries,
                # Deliberately not a ledger input: the session recomputes from entries.
                "totals": _usage(model_calls=999),
                "budget_left": None,
                "money": {"amount": None, "currency": None},
            },
        },
    }


def _late(event_id: str, invocation_id: str, entries: list[dict], *, seq: int = 2) -> dict:
    return {
        "schema_version": "panoptes.trace_event@1",
        "event_id": event_id,
        "event_type": "rejected",
        "seq": seq,
        "invocation_id": invocation_id,
        "parent_invocation_id": None,
        "occurred_at": "2026-11-16T04:01:00Z",
        "recorded_at": "2026-11-16T04:01:00Z",
        "payload": {
            "rejection_kind": "late_result",
            "state_effect": "audit_only",
            "late_result": {
                "actual_cost": {
                    "entries": entries,
                    "totals": _usage(),
                    "budget_left": None,
                    "money": {"amount": None, "currency": None},
                },
                "merge_policy": "audit_only_no_working_set_merge",
            },
        },
    }


def _policy(**changes: object) -> dict:
    value: dict[str, object] = {
        "policy_ref": "spend.demo@1",
        "threshold_amount": 1.0,
        "estimated_amount": 0.5,
        "currency": "USD",
        "balance_state": "known",
        "approval_ref": "approval_demo_001",
        "approval_kind": "user",
    }
    value.update(changes)
    return value


def _approval(kind: str = "user", *, config_hash: str = "cfg_demo_a") -> dict:
    return {
        "ref": "approval_demo_001",
        "kind": kind,
        "config_hash": config_hash,
        "approved_by": "user_demo",
        "approved_at": "2026-11-16T03:59:00Z",
    }


def _reason() -> dict[str, str]:
    return {"zh": "需要更多预算完成必要复核。", "en": "More budget is needed for required verification."}


def _schema_validator() -> Draft202012Validator:
    root = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    schema = {"$schema": root["$schema"], "$defs": root["$defs"], **root["$defs"]["BudgetLedger"]}
    return Draft202012Validator(schema, format_checker=FormatChecker())


def test_all_six_entry_kinds_sum_from_041_entries_and_match_schema() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    for seq, kind in enumerate(KINDS, start=1):
        usage = _usage(
            model_calls=1 if kind in {"direct_model", "indirect_model"} else 0,
            input_tokens=10 if kind in {"direct_model", "indirect_model"} else 0,
            output_tokens=2 if kind in {"direct_model", "indirect_model"} else 0,
            cpu_s=seq * 0.25,
            wall_s=seq * 0.5,
            decoded_frames=seq,
            storage_bytes=seq * 100,
        )
        accepted = ledger.consume_trace_event(_finished(
            f"evt_{kind}", f"call_{kind}", [_entry(f"cost_{kind}", kind, usage=usage)],
            seq=seq,
            parent_invocation_id="call_compound_parent" if kind == "indirect_model" else None,
        ))
        assert accepted is True

    snapshot = ledger.snapshot()
    assert [entry["kind"] for entry in snapshot["entries"]] == list(KINDS)
    assert snapshot["entries"][1]["tool_invocation_id"] == "call_indirect_model"
    assert snapshot["entries"][1]["trace_event_id"] == "evt_indirect_model"
    assert snapshot["limits"]["model_calls"]["used"] == 2
    assert snapshot["limits"]["input_tokens"]["used"] == 20
    assert snapshot["limits"]["output_tokens"]["used"] == 4
    assert snapshot["limits"]["cpu_s"]["used"] == pytest.approx(5.25)
    assert snapshot["limits"]["wall_s"]["used"] == pytest.approx(10.5)
    assert snapshot["limits"]["decoded_frames"]["used"] == 21
    assert snapshot["limits"]["storage_bytes"]["used"] == 2100
    assert snapshot["limits"]["input_tokens"]["remaining"] == 9980
    assert snapshot["balance_state"] == "within_limit"
    assert not list(_schema_validator().iter_errors(snapshot))


def test_unknown_source_makes_only_that_dimension_unknown_and_zero_is_measured() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    ledger.consume_trace_event(_finished(
        "evt_unknown", "call_unknown", [_entry(
            "cost_unknown", "direct_model",
            usage=_usage(unknown=("input_tokens",), model_calls=1, output_tokens=0),
        )],
    ))
    snapshot = ledger.snapshot()
    assert snapshot["entries"][0]["usage"]["input_tokens"] is None
    assert snapshot["entries"][0]["unknown_dimensions"] == ["input_tokens"]
    assert snapshot["limits"]["input_tokens"]["used"] is None
    assert snapshot["limits"]["input_tokens"]["remaining"] is None
    assert snapshot["limits"]["output_tokens"]["used"] == 0
    assert snapshot["limits"]["output_tokens"]["remaining"] == 2000
    assert snapshot["limits"]["model_calls"]["used"] == 1
    assert snapshot["balance_state"] == "unknown"

    before = ledger.snapshot()
    with pytest.raises(BudgetError, match="usage_unknown_mismatch"):
        ledger.consume_trace_event(_finished(
            "evt_bad_unknown", "call_bad_unknown", [_entry(
                "cost_bad_unknown", "direct_model",
                usage={**_usage(output_tokens=0), "unknown_dimensions": ["output_tokens"]},
            )], seq=2,
        ))
    assert ledger.snapshot() == before


def test_unknown_none_must_be_declared_not_silently_summed() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    usage = _usage()
    usage["cpu_s"] = None
    with pytest.raises(BudgetError, match="usage_unknown_mismatch"):
        ledger.consume_trace_event(_finished(
            "evt_missing_unknown", "call_missing_unknown", [
                _entry("cost_missing_unknown", "local_compute", usage=usage),
            ],
        ))
    assert ledger.snapshot()["entries"] == []


def test_overrun_is_visible_and_only_approved_expansion_can_resume() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits(model_calls=1))
    ledger.consume_trace_event(_finished(
        "evt_overrun", "call_overrun", [
            _entry("cost_overrun", "direct_model", usage=_usage(model_calls=2)),
        ],
    ))
    snapshot = ledger.snapshot()
    assert snapshot["limits"]["model_calls"]["used"] == 2
    assert snapshot["limits"]["model_calls"]["remaining"] == -1
    assert snapshot["status"] == "exhausted"
    assert snapshot["balance_state"] == "exhausted"
    assert snapshot["stopped_by_budget"] is True
    assert ledger.can_answer() is False
    with pytest.raises(BudgetError, match="budget_stopped_cannot_answer"):
        ledger.close("answered", at="2026-11-16T04:02:00Z")

    with pytest.raises(BudgetError, match="expansion_approval_required"):
        ledger.expand(
            delta={"model_calls": 2}, reason=_reason(), approval_source="user",
            approved_by="", approved_at="2026-11-16T04:02:00Z",
        )
    ledger.expand(
        delta={"model_calls": 2}, reason=_reason(), approval_source="user",
        approved_by="user_demo", approved_at="2026-11-16T04:02:00Z",
    )
    expanded = ledger.snapshot()
    assert expanded["limits"]["model_calls"]["limit"] == 3
    assert expanded["limits"]["model_calls"]["remaining"] == 1
    assert expanded["status"] == "active"
    assert expanded["stopped_by_budget"] is False
    assert expanded["expansions"][0]["approval_source"] == "user"
    assert ledger.can_answer() is True


def test_degradation_is_audited_and_budget_stop_not_answered() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    ledger.record_degradation(
        code="reduce_fps",
        parameter_changes={"fps": 2, "previous_fps": 4, "optional_recheck": False},
        reason={"zh": "预算不足，降低抽帧密度。", "en": "Budget constrained; reduced sampling density."},
        recorded_at="2026-11-16T04:00:00Z",
    )
    assert ledger.snapshot()["degradations"] == [{
        "code": "reduce_fps",
        "parameter_changes": {"fps": 2, "previous_fps": 4, "optional_recheck": False},
        "reason": {"zh": "预算不足，降低抽帧密度。", "en": "Budget constrained; reduced sampling density."},
        "recorded_at": "2026-11-16T04:00:00Z",
    }]
    # Degradation alone is not a forbidden complete answer; an actual budget stop is.
    ledger.close("answered", at="2026-11-16T04:01:00Z")
    assert ledger.snapshot()["balance_state"] == "closed"


def test_closed_accepts_only_late_audit_cost_without_changing_stop_conclusion() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    ledger.consume_trace_event(_finished(
        "evt_initial", "call_initial", [
            _entry("cost_initial", "direct_model", usage=_usage(model_calls=1, input_tokens=10)),
        ],
    ))
    ledger.close("partial", at="2026-11-16T04:02:00Z")
    closed = ledger.snapshot()
    late = _late("evt_late", "call_late", [
        _entry("cost_late", "indirect_model", usage=_usage(model_calls=1, input_tokens=50)),
    ], seq=3)
    # The child invocation association comes from the 041 event, not a second ledger.
    late["parent_invocation_id"] = "call_compound_parent"
    assert ledger.consume_trace_event(late) is True
    reconciled = ledger.snapshot()
    assert reconciled["status"] == "closed"
    assert reconciled["balance_state"] == "closed"
    assert reconciled["stopped_by_budget"] == closed["stopped_by_budget"]
    assert reconciled["limits"]["model_calls"]["used"] == 2
    assert reconciled["limits"]["input_tokens"]["used"] == 60
    assert reconciled["revision"] == closed["revision"] + 1
    assert reconciled["entries"][-1]["trace_event_id"] == "evt_late"

    # Trace replay is idempotent and does not count late cost twice.
    assert ledger.consume_trace_event(late) is False
    assert ledger.snapshot() == reconciled
    with pytest.raises(BudgetError, match="budget_closed"):
        ledger.consume_trace_event(_finished(
            "evt_new_work", "call_new_work", [_entry("cost_new_work", "tool")], seq=4,
        ))
    with pytest.raises(BudgetError, match="budget_closed"):
        ledger.expand(
            delta={"model_calls": 5}, reason=_reason(), approval_source="tenant_policy",
            approved_by="tenant_admin", approved_at="2026-11-16T04:03:00Z",
        )
    with pytest.raises(BudgetError, match="budget_closed"):
        ledger.record_degradation(
            code="reduce_fps", parameter_changes={"fps": 1}, reason=_reason(),
            recorded_at="2026-11-16T04:03:00Z",
        )


def test_late_audit_cannot_smuggle_working_set_merge_policy() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    event = _late("evt_bad_late", "call_bad_late", [_entry("cost_bad_late", "tool")])
    event["payload"]["late_result"]["merge_policy"] = "merge_into_current"
    with pytest.raises(BudgetError, match="invalid_late_audit"):
        ledger.consume_trace_event(event)
    assert ledger.snapshot()["entries"] == []


def test_executing_may_have_no_entry_but_terminal_cost_is_never_fabricated() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    executing = {
        "schema_version": "panoptes.trace_event@1",
        "event_id": "evt_executing",
        "event_type": "executed",
        "invocation_id": "call_executing",
        "payload": {"status": "started"},
    }
    assert ledger.consume_trace_event(executing) is False
    assert ledger.snapshot()["entries"] == []
    assert ledger.snapshot()["limits"]["model_calls"]["used"] == 0

    with pytest.raises(BudgetError, match="terminal_cost_entries_required"):
        ledger.consume_trace_event(_finished("evt_empty_terminal", "call_empty_terminal", []))
    assert ledger.snapshot()["entries"] == []


def test_indirect_model_requires_parent_invocation_and_replay_is_idempotent() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    event = _finished("evt_indirect", "call_indirect", [
        _entry("cost_indirect", "indirect_model", usage=_usage(model_calls=1)),
    ])
    with pytest.raises(BudgetError, match="indirect_model_parent_required"):
        ledger.consume_trace_event(event)

    event["parent_invocation_id"] = "call_parent"
    assert ledger.consume_trace_event(event) is True
    before = ledger.snapshot()
    assert ledger.consume_trace_event(event) is False
    assert ledger.snapshot() == before
    assert before["limits"]["model_calls"]["used"] == 1


@pytest.mark.parametrize("field,value", [
    ("estimated_amount", None),
    ("currency", None),
    ("threshold_amount", None),
    ("balance_state", "unknown"),
])
def test_unknown_money_currency_threshold_or_balance_blocks_unapproved_nonessential_spend(
    field: str, value: object,
) -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    policy = _policy(**{field: value})
    decision = ledger.authorize_spend(
        policy, config_hash="cfg_demo_a", essential=False,
    )
    assert decision.allowed is False
    assert decision.requires_confirmation is True
    assert decision.reason_code == "unapproved_nonessential_spend"

    approved = ledger.authorize_spend(
        policy, config_hash="cfg_demo_a", approval=_approval(), essential=False,
    )
    assert approved.allowed is True
    assert approved.approval_matched is True


def test_spend_approval_must_match_kind_reference_and_current_config_hash() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    unknown = _policy(estimated_amount=None, currency=None, balance_state="unknown")
    stale = ledger.authorize_spend(
        unknown, config_hash="cfg_demo_b", approval=_approval(config_hash="cfg_demo_a"),
    )
    assert stale.allowed is False
    assert stale.reason_code == "approval_config_mismatch"

    wrong_kind = ledger.authorize_spend(
        unknown, config_hash="cfg_demo_a", approval=_approval(kind="tenant_policy"),
    )
    assert wrong_kind.allowed is False
    assert wrong_kind.approval_matched is False

    tenant_policy = _policy(
        estimated_amount=1.5, approval_kind="tenant_policy", balance_state="unknown",
    )
    tenant_approval = _approval(kind="tenant_policy")
    allowed = ledger.authorize_spend(
        tenant_policy, config_hash="cfg_demo_a", approval=tenant_approval,
    )
    assert allowed.allowed is True
    assert allowed.approval_matched is True


def test_known_spend_threshold_and_usage_cap_are_not_bypassed_by_approval() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits(model_calls=1))
    assert ledger.authorize_spend(_policy(), config_hash="cfg_demo_a").allowed is True
    over_threshold = ledger.authorize_spend(
        _policy(estimated_amount=1.01), config_hash="cfg_demo_a",
    )
    assert over_threshold.allowed is False
    assert over_threshold.reason_code == "spend_threshold_exceeded"

    over_cap = ledger.authorize_spend(
        _policy(), config_hash="cfg_demo_a", approval=_approval(),
        estimated_usage=_usage(model_calls=2),
    )
    assert over_cap.allowed is False
    assert over_cap.reason_code == "budget_limit_exceeded"


def test_closed_ledger_rejects_spend_even_with_matching_approval() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    ledger.close("partial", at="2026-11-16T04:02:00Z")
    decision = ledger.authorize_spend(
        _policy(estimated_amount=None), config_hash="cfg_demo_a", approval=_approval(),
    )
    assert decision.allowed is False
    assert decision.reason_code == "budget_closed"


def test_snapshot_is_a_deep_copy_and_input_event_is_not_mutated() -> None:
    ledger = BudgetLedger("inv_demo", limits=_limits())
    event = _finished("evt_copy", "call_copy", [_entry("cost_copy", "storage")])
    before = copy.deepcopy(event)
    ledger.consume_trace_event(event)
    assert event == before
    snapshot = ledger.snapshot()
    snapshot["entries"][0]["usage"]["storage_bytes"] = 999
    snapshot["limits"]["model_calls"]["used"] = 999
    assert ledger.snapshot()["entries"][0]["usage"]["storage_bytes"] == 0
    assert ledger.snapshot()["limits"]["model_calls"]["used"] == 0
