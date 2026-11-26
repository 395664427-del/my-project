"""策略、预算与会话窗口的确定性单测（不联网）。"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.harness.budget import BudgetExceeded, HarnessBudget  # noqa: E402
from panoptes.agent.harness.context import (ContextWindow, SessionKey,  # noqa: E402
                                            SessionStore)
from panoptes.agent.harness.policy import (PolicyContext, PolicyDenied,  # noqa: E402
                                           ToolPolicy)
from panoptes.agent.harness.registry import REGISTRY  # noqa: E402
from panoptes.agent.harness.specs import ToolSpec  # noqa: E402

CTX = PolicyContext(tenant_id="t1", user_id="u1")


def test_wrong_role_is_denied_even_if_tool_exists():
    policy = ToolPolicy()
    with pytest.raises(PolicyDenied) as exc:
        policy.check("assistant", "get_p2_evidence", CTX)
    assert exc.value.code == "tool_not_allowed"


def test_missing_tenant_or_user_is_denied():
    policy = ToolPolicy()
    with pytest.raises(PolicyDenied) as exc:
        policy.check("assistant", "get_task_status", PolicyContext("", "u1"))
    assert exc.value.code == "missing_scope"


def test_write_tool_is_denied_by_policy():
    class FakeRegistry:
        def require(self, role, name):
            assert role == "assistant"
            return ToolSpec(name=name, description="write", boundary="needs confirmation",
                            write=True)

    policy = ToolPolicy(registry=FakeRegistry())
    with pytest.raises(PolicyDenied) as exc:
        policy.check("assistant", "delete_everything", CTX)
    assert exc.value.code == "write_not_allowed"


def test_wrapper_denial_is_structured_and_recorded():
    denied: list[dict] = []
    policy = ToolPolicy(on_denied=denied.append)
    steps: list[dict] = []
    guarded = policy.wrap("assistant", "get_p2_evidence", CTX,
                          lambda: json.dumps({"leak": True}), on_step=steps.append)
    payload = json.loads(guarded())
    assert payload["error"] == "tool_not_allowed"
    assert payload["code"] == "tool_not_allowed"
    assert denied and denied[0]["tool"] == "get_p2_evidence"
    assert steps and steps[0]["status"] == "denied"


def test_wrapper_records_tool_failure_without_hiding_it():
    policy = ToolPolicy()
    steps: list[dict] = []
    guarded = policy.wrap("assistant", "list_my_videos", CTX,
                          lambda: (_ for _ in ()).throw(RuntimeError("db down")),
                          on_step=steps.append)
    payload = json.loads(guarded())
    assert payload["error"] == "tool_failed"
    assert "db down" in payload["detail"]
    assert steps[0]["status"] == "error"


def test_wrapper_preserves_signature_for_sdk_schema():
    import inspect

    def get_task_status(task_id: str = "") -> str:
        return task_id

    guarded = ToolPolicy().wrap("assistant", "get_task_status", CTX, get_task_status)
    assert list(inspect.signature(guarded).parameters) == ["task_id"]


def test_budget_stops_tool_calls_and_reports_timeout():
    budget = HarnessBudget(max_tool_calls=1, timeout_s=60)
    budget.before_tool()
    with pytest.raises(BudgetExceeded) as exc:
        budget.before_tool()
    assert exc.value.code == "tool_calls"

    slow = HarnessBudget(timeout_s=1)
    slow.started_at = time.monotonic() - 5
    with pytest.raises(BudgetExceeded) as exc:
        slow.check_deadline()
    assert exc.value.code == "timeout"


def test_usage_is_not_faked_when_sdk_does_not_report_it():
    budget = HarnessBudget()
    budget.observe_model(0, 0, available=False)
    snapped = budget.snapshot()
    assert snapped["usage_available"] is False
    assert snapped["input_tokens"] == 0
    assert snapped["model_calls"] == 1

    budget.observe_model(12, 3, available=True)
    assert budget.snapshot()["usage_available"] is True
    assert budget.input_tokens == 12


def test_session_keys_and_window_isolate_users_and_clamp_history():
    a = SessionKey("tenant", "alice", conversation_id="c1")
    b = SessionKey("tenant", "bob", conversation_id="c1")
    assert a.id != b.id
    store = SessionStore()
    store.append(a, "user", "alice secret")
    store.append(b, "user", "bob secret")
    assert store.load(a)[0]["content"] == "alice secret"
    assert store.load(b)[0]["content"] == "bob secret"

    window = ContextWindow(max_history=1, max_chars=5)
    rows = window.select([{"role": "user", "content": "old"},
                          {"role": "assistant", "content": "0123456789"}])
    assert len(rows) == 1
    assert rows[0]["content"] == "01234"


def test_registry_rejects_unknown_role():
    with pytest.raises(KeyError):
        REGISTRY.binding("nobody")


def test_self_gated_write_tool_is_allowed_but_plain_write_is_not():
    """FR-116：确认按工具。只有自带确认闸门的写工具放行，其余写工具仍被拒。"""
    class SelfGatedRegistry:
        def require(self, role, name):
            return ToolSpec(name=name, description="pipeline", boundary="user confirms",
                            write=True, self_gated=True)

    policy = ToolPolicy(registry=SelfGatedRegistry())
    assert policy.check("assistant", "run_pipeline", CTX).name == "run_pipeline"
