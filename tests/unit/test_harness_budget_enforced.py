"""T013：预算必须在**工具执行前**拦截，而不是事后记账。

历史缺陷：`HarnessBudget.before_tool()` 只在 A2 单次观察里手工调用，
ReAct 运行时每次工具调用都不扣减，`max_tool_calls` 形同虚设。
"""

from __future__ import annotations

import json

import pytest

from panoptes.agent.harness.budget import HarnessBudget
from panoptes.agent.harness.policy import PolicyContext, ToolPolicy

CTX = PolicyContext(tenant_id="t1", user_id="u1")


def _echo() -> str:
    return json.dumps({"ok": True})


def test_tool_calls_beyond_budget_are_denied() -> None:
    budget = HarnessBudget(max_tool_calls=2, timeout_s=60)
    policy = ToolPolicy(budget=budget)
    guarded = policy.wrap("assistant", "get_task_status", CTX, _echo)

    assert json.loads(guarded()) == {"ok": True}
    assert json.loads(guarded()) == {"ok": True}
    payload = json.loads(guarded())
    assert payload["error"] == "budget_exceeded"
    assert payload["code"] == "budget_exceeded:tool_calls"
    assert budget.tool_calls == 3  # 计数如实反映尝试次数


def test_budget_denial_is_recorded_as_a_step() -> None:
    budget = HarnessBudget(max_tool_calls=1, timeout_s=60)
    steps: list[dict] = []
    guarded = ToolPolicy(budget=budget).wrap(
        "assistant", "list_my_videos", CTX, _echo, on_step=steps.append)
    guarded()
    guarded()
    assert steps[-1]["status"] == "denied"
    assert steps[-1]["summary"] == "budget_exceeded:tool_calls"


def test_no_budget_means_no_interference() -> None:
    guarded = ToolPolicy().wrap("assistant", "get_task_status", CTX, _echo)
    assert json.loads(guarded()) == {"ok": True}


def test_react_model_retry_and_output_limits_are_explicit() -> None:
    react = pytest.importorskip("openjiuwen.core.single_agent.agents.react_agent")
    from panoptes.agent.harness.runtime import HarnessRuntime

    config = react.ReActAgentConfig().configure_model_client(
        provider="OpenAI", api_key="synthetic-not-a-secret",
        api_base="https://example.invalid/v1", model_name="synthetic-model",
    )
    HarnessRuntime._configure_model_limits(config)

    # OpenAI SDK iterates range(max_retries + 1): initial request + two retries.
    assert config.model_client_config.max_retries == 2
    assert config.model_config_obj.max_tokens == 2000


def test_react_model_limits_fail_closed_on_incomplete_config() -> None:
    react = pytest.importorskip("openjiuwen.core.single_agent.agents.react_agent")
    from panoptes.agent.harness.runtime import HarnessRuntime

    with pytest.raises(ValueError, match="complete client/request config"):
        HarnessRuntime._configure_model_limits(react.ReActAgentConfig())


def test_deadline_is_checked_before_execution() -> None:
    import time

    budget = HarnessBudget(max_tool_calls=10, timeout_s=1)
    budget.started_at = time.monotonic() - 5
    guarded = ToolPolicy(budget=budget).wrap("assistant", "get_task_status", CTX, _echo)
    payload = json.loads(guarded())
    assert payload["code"] == "budget_exceeded:timeout"
