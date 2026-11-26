"""成本台账：总额=明细求和、未知金额为 null、状态三态、平衡断言。"""

from __future__ import annotations

import pytest

from panoptes.agent.superpod.costs import CostMismatch, WorkerCostEntry, WorkerCostLedger


def test_total_equals_sum_when_all_amounts_known():
    ledger = WorkerCostLedger("spr_abcdef")
    ledger.add_call(node_id="n1", worker_id="w", kind="model", calls=1, amount=0.25)
    ledger.add_call(node_id="n2", worker_id="w", kind="perception", calls=0, amount=0.0)
    summary = ledger.summary()
    assert summary["total"] == 0.25
    assert summary["amount_status"] == "exact"
    assert summary["unavailable_count"] == 0
    ledger.assert_balanced()


def test_unknown_amount_is_null_not_zero():
    ledger = WorkerCostLedger("spr_abcdef")
    ledger.add_call(node_id="n1", worker_id="w", kind="model", calls=1, amount=None)
    summary = ledger.summary()
    assert summary["total"] is None
    assert summary["amount_status"] == "unavailable"
    assert summary["unavailable_count"] == 1
    entry = ledger.entries[0].as_dict()
    assert entry["amount"] is None


def test_entry_rejects_inconsistent_status():
    with pytest.raises(ValueError):
        WorkerCostEntry(entry_id="e", run_id="spr_abcdef", node_id="n", worker_id="w",
                        kind="model", amount=None, amount_status="exact")
    with pytest.raises(ValueError):
        WorkerCostEntry(entry_id="e", run_id="spr_abcdef", node_id="n", worker_id="w",
                        kind="model", amount=0.5, amount_status="unavailable")


def test_balance_assertion_catches_manual_tampering():
    ledger = WorkerCostLedger("spr_abcdef")
    ledger.add_call(node_id="n1", worker_id="w", kind="model", amount=0.5)
    ledger.entries.append(ledger.entries[0])  # 人为制造不一致：明细多一条，total 未变
    with pytest.raises(CostMismatch):
        ledger.assert_balanced()


def test_by_kind_and_text():
    ledger = WorkerCostLedger("spr_abcdef")
    ledger.add_call(node_id="n1", worker_id="vision", kind="model", calls=1, amount=0.2)
    ledger.add_call(node_id="n2", worker_id="perception", kind="perception", calls=0, amount=0.0)
    summary = ledger.summary()
    assert summary["by_kind"]["model"]["calls"] == 1
    assert summary["by_kind"]["perception"]["amount"] == 0.0
