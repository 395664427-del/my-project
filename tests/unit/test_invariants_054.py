"""054 T003 (Foundational): Non-negotiable no-token-cap invariants (FR-008)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent import agent_runtime, core
from panoptes.agent.harness.budget import HarnessBudget
from panoptes.agent.session.budget import BudgetLedger

pytestmark = pytest.mark.unit


def _fake_settings() -> SimpleNamespace:
    return SimpleNamespace(
        agent_runtime="auto",
        agent_timeout_s=40.0,
        agent_max_turn_timeout_s=1500.0,
        agent_max_tool_calls=12,
        agent_max_iterations=10,
        agent_max_evidence_calls=12,
        investigation_projection_max_tokens=40_000,
    )


def _fake_resolved() -> SimpleNamespace:
    return SimpleNamespace(
        configured=True,
        profile_id="mp_inv_054",
        base_url="https://api.example.invalid/v1",
        api_key="test-only-token",
        fast_model="vision-fast",
        strong_model="vision-fast",
        models=["vision-fast"],
        vision=True,
    )


def test_harness_budget_never_enforces_token_caps() -> None:
    budget = HarnessBudget()
    assert budget.max_input_tokens == 0
    assert budget.max_output_tokens == 0

    budget.observe_model(input_tokens=15_000_000, output_tokens=2_000_000, available=True)
    assert budget.input_tokens == 15_000_000
    assert budget.output_tokens == 2_000_000
    assert budget.can_afford(1, tokens=5_000_000) is True


@pytest.mark.parametrize("effort", ["medium", "high", "max"])
@pytest.mark.parametrize("duration_s", [31.0, 120.0, 1800.0])
def test_agent_runtime_prepare_keeps_unbounded_tokens(
    monkeypatch: pytest.MonkeyPatch,
    effort: str,
    duration_s: float,
) -> None:
    settings = _fake_settings()
    res = _fake_resolved()
    monkeypatch.setattr(agent_runtime.modelconfig, "resolve", lambda *_a, **_k: res)
    monkeypatch.setattr(agent_runtime.modelconfig, "validate_endpoint", lambda *_a, **_k: "")
    monkeypatch.setattr(agent_runtime.assistant, "pick_model", lambda *_a, **_k: "vision-fast")
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *_a, **_k: {"id": "v1", "duration_s": duration_s})

    rt = agent_runtime.PanoptesAgentRuntime(settings)
    monkeypatch.setattr(rt, "_ensure_sdk", lambda: True)

    prepared = rt._prepare(  # noqa: SLF001
        object(),
        settings,
        object(),
        tenant_id="t1",
        user_id="u1",
        profile_id="mp_inv_054",
        lang="zh",
        text="分析视频里的异常情况",
        context={
            "video_id": "v1",
            "video_ids": ["v1"],
            "video_duration_s": duration_s,
            "effort": effort,
        },
        conversation_id="conv_inv_054",
    )
    assert not any(prepared.failure), prepared.failure
    assert prepared.budget.max_input_tokens == 0
    assert prepared.budget.max_output_tokens == 0


@pytest.mark.parametrize("effort", ["medium", "high", "max"])
@pytest.mark.parametrize("duration_s", [31.0, 120.0, 1800.0])
def test_session_contract_and_ledger_keep_token_limits_none(
    effort: str,
    duration_s: float,
) -> None:
    contract = core._session_contract(  # noqa: SLF001
        investigation_id="inv_054_invariants",
        tenant_id="t1",
        user_id="u1",
        text="检查画面中出现的所有目标",
        lang="zh",
        profile_id="mp_inv_054",
        context={"effort": effort, "video_ids": ["v1"], "video_duration_s": duration_s},
        videos=[{"id": "v1", "duration_s": duration_s, "width": 1280, "height": 720}],
        current=None,
        independent_review_available=False,
    )
    assert contract.budget_limits.input_tokens is None
    assert contract.budget_limits.output_tokens is None

    ledger = BudgetLedger(
        "inv_054_invariants",
        limits={
            "model_calls": contract.budget_limits.model_calls,
            "input_tokens": contract.budget_limits.input_tokens,
            "output_tokens": contract.budget_limits.output_tokens,
            "wall_s": contract.budget_limits.wall_s,
        },
    )
    snap = ledger.snapshot()
    assert snap["limits"]["input_tokens"]["limit"] is None
    assert snap["limits"]["output_tokens"]["limit"] is None
