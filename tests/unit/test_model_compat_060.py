"""060：模型参数兼容与诚实收尾的离线机制测试（零网络、零真实模型）。

定位证据（2026-11-25 用户实测，specs/060-model-compat-honest-wrapup/spec.md §5）：
1. kimi-k3 系拒绝 temperature=0.2（400 invalid_parameter_error），SDK 主循环无兼容
   重试 → 整轮秒失败（run_2745ab514fd54960 / run_1517a54c1a810d9f / run_a9fb95e7c3791342）。
2. MiniMax-M3.1-Flash 强制 adaptive thinking（网关 2013），推理吃光输出预算后
   「仅思考无正文」残尾被洗成 ok=True 的观察与终答（run_b5252c26e94c0870，
   综合 output_tokens=8192 恰撞上限）。
3. 失败轮收尾综合从会话级存储收集上一轮观察冒充本轮答案（对话 c_9dda20ac5a83e61f）。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent.harness.budget import HarnessBudget
from panoptes.agent.harness.policy import PolicyContext
from panoptes.agent.harness.runtime import HarnessRequest, HarnessRuntime
from panoptes.agent.session.runtime import (
    _apply_failed_turn_notice,
    _failed_turn_answer_text,
)
from panoptes.config import RunConfig
from panoptes.llm.client import LLMClient
from panoptes.llm.credentials import Gateway

from tests.unit.session.test_evidence_synthesis_051 import (
    _cost_adapter,
    _fake_reply,
    _resolved,
)
from tests.unit.test_llm_client import (
    OK_REPLY,
    THINKING_400,
    FakeResponse,
    FakeSession,
    make_client,
)

KIMI_TEMPERATURE_400 = FakeResponse(
    400,
    text='{"error":{"message":"Parameter \'temperature\'=0.2 is not supported for kimi-k3 model.",'
         '"type":"invalid_request_error","code":"invalid_parameter_error"}}',
)
MINIMAX_THINKING_400 = FakeResponse(
    400,
    text='{"error":{"type":"bad_request_error","message":"invalid params, model '
         '"MiniMax-M3.1-Flash" requires adaptive thinking; thinking.type=\\"disabled\\" '
         '(including reasoning.effort=none) is not allowed (2013)"}}',
)
THINKING_ONLY_REPLY = FakeResponse(
    200,
    {
        "choices": [{
            "message": {"content": "", "reasoning_content": "Subject C partially visible seated person " * 8},
            "finish_reason": "length",
        }],
        "usage": {"prompt_tokens": 2726, "completion_tokens": 8192},
    },
)


# --------------------------------------------------------------------- US2 client


def test_thinking_only_response_is_a_failure_not_evidence() -> None:
    client, _session = make_client([THINKING_ONLY_REPLY])
    res = client.call_text([{"role": "user", "content": "q"}], model="MiniMax-M3.1-Flash",
                           max_tokens=8192)
    assert res.ok is False, "推理残尾不得洗成成功（宪法 V/XII）"
    assert "thinking_only_no_content" in res.error
    assert res.text.startswith("[仅思考无正文]"), "诊断前缀保留（translate_api 按前缀拒绝）"
    assert res.truncated is True


def test_thinking_only_without_length_finish_also_fails() -> None:
    reply = FakeResponse(200, {
        "choices": [{"message": {"content": "", "reasoning_content": "only thinking"},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    })
    client, _ = make_client([reply])
    res = client.call_text([{"role": "user", "content": "q"}], model="m")
    assert res.ok is False and "thinking_only_no_content" in res.error


def test_thinking_required_model_gets_output_budget_floor_on_probe_retry() -> None:
    client, session = make_client([MINIMAX_THINKING_400, OK_REPLY])
    res = client.call_vision(["AAAA"], "描述", model="MiniMax-M3.1-Flash", max_tokens=1850)
    assert res.ok
    assert session.bodies[0]["max_tokens"] == 1850
    assert session.bodies[1]["max_tokens"] >= 4096, "探测重试当次即给推理+正文预算地板"
    assert "thinking" not in session.bodies[1]


def test_thinking_required_model_keeps_floor_on_later_calls() -> None:
    client, session = make_client([MINIMAX_THINKING_400, OK_REPLY, OK_REPLY])
    client.call_vision(["AAAA"], "第一窗", model="MiniMax-M3.1-Flash", max_tokens=1850)
    session.bodies.clear()
    res = client.call_vision(["AAAA"], "第二窗", model="MiniMax-M3.1-Flash", max_tokens=1850)
    assert res.ok
    assert len(session.bodies) == 1, "已学会的模型不再白试一次 thinking 探测"
    assert session.bodies[0]["max_tokens"] >= 4096


def test_normal_model_budget_is_unchanged() -> None:
    client, session = make_client([OK_REPLY])
    res = client.call_vision(["AAAA"], "描述", model="deepseek-v4.1-flash", max_tokens=1850)
    assert res.ok
    assert session.bodies[0]["max_tokens"] == 1850, "非恒思考模型预算不变"


def test_synthesis_rejects_thinking_only_and_falls_back() -> None:
    """综合调用拿到 thinking-only 时必须走兜底，不得采纳残尾为终答。"""
    client, _ = make_client([THINKING_ONLY_REPLY, THINKING_ONLY_REPLY])
    res = client.call_text([{"role": "user", "content": "q"}], model="MiniMax-M3.1-Flash")
    assert not (res.ok and str(res.text or "").strip()), "051 综合采纳条件必须被拦截"


# --------------------------------------------------------------------- US1 harness


def _harness() -> HarnessRuntime:
    return HarnessRuntime(SimpleNamespace(agent_runtime="auto", agent_concurrency=1))


def test_minimax_prior_never_disables_thinking() -> None:
    rt = _harness()
    tools = {"inspect_video_window": object()}
    assert rt._should_disable_main_loop_thinking("MiniMax-M3.1-Flash", tools) is False
    assert rt._should_disable_main_loop_thinking("minimax-m3.1-flash", tools) is False
    # kimi-k3 对 thinking=disabled 挂起连接（容器实测），同列先验
    assert rt._should_disable_main_loop_thinking("dashscope/kimi-k3.1-pro", tools) is False
    assert rt._should_disable_main_loop_thinking("glm-5.3-flash", tools) is False
    assert rt._should_disable_main_loop_thinking("deepseek-v4.1-flash", tools) is True


def test_temperature_error_recognition_and_learning() -> None:
    rt = _harness()
    exc = RuntimeError("FrameworkError: [181001] model call failed … Parameter 'temperature'=0.2 "
                       "is not supported for kimi-k3 model.")
    assert rt._mentions_temperature_error(exc) is True
    assert rt._mentions_thinking_error(exc) is False
    assert rt._main_loop_temperature("dashscope/kimi-k3.1-pro") == 0.2
    rt._temperature_unsupported.add("dashscope/kimi-k3.1-pro")
    assert rt._main_loop_temperature("dashscope/kimi-k3.1-pro") is None
    assert rt._main_loop_temperature("deepseek-v4.1-flash") == 0.2


def test_sampling_config_assigns_none_explicitly_for_learned_models() -> None:
    """060 第二/三轮实测：跳过赋值会落回 SDK 默认 0.95/0.1 逐个被拒——必须显式 None。"""
    rt = _harness()
    cfg = SimpleNamespace(model_config_obj=SimpleNamespace())
    rt._configure_model_sampling(cfg, "dashscope/kimi-k3.1-pro", {})
    assert cfg.model_config_obj.temperature == 0.2
    rt._temperature_unsupported.add("dashscope/kimi-k3.1-pro")
    rt._configure_model_sampling(cfg, "dashscope/kimi-k3.1-pro", {})
    assert cfg.model_config_obj.temperature is None, "显式 None 才能让 SDK 省略参数"
    assert cfg.model_config_obj.top_p is None, "kimi-k3 也拒 top_p，学会后一并省略"
    # MiniMax 先验：带取证工具也不关思考
    cfg2 = SimpleNamespace(model_config_obj=SimpleNamespace())
    rt._configure_model_sampling(cfg2, "MiniMax-M3.1-Flash", {"inspect_video_window": object()})
    assert not hasattr(cfg2.model_config_obj, "extra_body")
    # 普通模型带取证工具：关思考照旧
    cfg3 = SimpleNamespace(model_config_obj=SimpleNamespace())
    rt._configure_model_sampling(cfg3, "deepseek-v4.1-flash", {"inspect_video_window": object()})
    assert cfg3.model_config_obj.extra_body == {"thinking": {"type": "disabled"}}
    # model_config_obj 为 None 时不抛错
    rt._configure_model_sampling(SimpleNamespace(model_config_obj=None), "m", {})


def test_top_p_error_recognition() -> None:
    rt = _harness()
    exc = RuntimeError("Error code: 400 - Parameter 'top_p'=0.1 is not supported for kimi-k3 model.")
    assert rt._mentions_top_p_error(exc) is True
    assert rt._mentions_temperature_error(exc) is False


def test_run_chains_sampling_then_thinking_compat_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """采样被拒 → 学习重发 → thinking 被拒 → 再学习重发 → 成功（至多 2 次兼容重试）。"""
    rt = _harness()
    monkeypatch.setattr(rt, "ensure_sdk", lambda: True)
    monkeypatch.setattr(rt, "ensure_runner", lambda: None)
    monkeypatch.setattr(rt, "_build_agent", lambda req, run_id, trace: (SimpleNamespace(), {}, []))

    def fake_attach(_agent, usage_sink: dict):
        usage_sink["available"] = True
        return None, None

    monkeypatch.setattr(rt, "_attach_usage_callback", fake_attach)
    monkeypatch.setattr(rt, "_run_coro", lambda *_args: None)
    calls = {"n": 0}

    def fake_submit(coro, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("400 Parameter 'temperature'=0.2 is not supported for kimi-k3 model.")
        if calls["n"] == 2:
            raise RuntimeError("400 thinking.type=disabled is not allowed for this model")
        return {"output": "看台第一排 44.0–45.5s 有一名穿粉色上衣的观众。", "result_type": "success"}

    monkeypatch.setattr(rt._loop, "submit", fake_submit)  # noqa: SLF001
    req = HarnessRequest(
        role="assistant", query="q", system_prompt="sys", tools={},
        policy_context=PolicyContext(tenant_id="t1", user_id="u1"),
        model="dashscope/kimi-k3.1-pro", resolved=SimpleNamespace(),
        budget=HarnessBudget(timeout_s=30.0), run_id="run_060_chain",
    )
    res = rt.run(req)
    assert res.ok is True
    assert calls["n"] == 3
    assert "dashscope/kimi-k3.1-pro" in rt._temperature_unsupported
    assert "dashscope/kimi-k3.1-pro" in rt._thinking_unsupported


def test_run_retries_without_temperature_after_first_call_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rt = _harness()
    monkeypatch.setattr(rt, "ensure_sdk", lambda: True)
    monkeypatch.setattr(rt, "ensure_runner", lambda: None)
    builds: list[str] = []

    def fake_build(req, run_id, trace):
        builds.append(req.model)
        return SimpleNamespace(), {}, []

    monkeypatch.setattr(rt, "_build_agent", fake_build)

    def fake_attach(_agent, usage_sink: dict):
        usage_sink["available"] = True
        return None, None

    monkeypatch.setattr(rt, "_attach_usage_callback", fake_attach)
    monkeypatch.setattr(rt, "_run_coro", lambda *_args: None)

    calls = {"n": 0}

    def fake_submit(coro, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("openAI API async invoke error: Error code: 400 - "
                               "Parameter 'temperature'=0.2 is not supported for kimi-k3 model.")
        return {"output": "看台第一排 44.0–45.5s 有一名穿粉色上衣的观众。", "result_type": "success"}

    monkeypatch.setattr(rt._loop, "submit", fake_submit)  # noqa: SLF001

    req = HarnessRequest(
        role="assistant", query="第一排有没有穿粉色衣服的？", system_prompt="sys",
        tools={}, policy_context=PolicyContext(tenant_id="t1", user_id="u1"),
        model="dashscope/kimi-k3.1-pro", resolved=SimpleNamespace(),
        budget=HarnessBudget(timeout_s=30.0), run_id="run_060_temp_retry",
    )
    res = rt.run(req)
    assert res.ok is True, "温度兼容重试后应成功，而不是整轮秒失败"
    assert calls["n"] == 2 and len(builds) == 2
    assert "dashscope/kimi-k3.1-pro" in rt._temperature_unsupported
    assert rt._main_loop_temperature("dashscope/kimi-k3.1-pro") is None


def test_run_does_not_retry_temperature_after_real_model_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """已有成功模型调用后不得静默改参数重跑（宪法 V/XII）。"""
    rt = _harness()
    monkeypatch.setattr(rt, "ensure_sdk", lambda: True)
    monkeypatch.setattr(rt, "ensure_runner", lambda: None)
    monkeypatch.setattr(rt, "_build_agent", lambda req, run_id, trace: (SimpleNamespace(), {}, []))

    def fake_attach(_agent, usage_sink: dict):
        usage_sink["available"] = True
        usage_sink["model_calls"] = 3
        return None, None

    monkeypatch.setattr(rt, "_attach_usage_callback", fake_attach)
    monkeypatch.setattr(rt, "_run_coro", lambda *_args: None)
    monkeypatch.setattr(
        rt._loop, "submit",  # noqa: SLF001
        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("temperature is not supported")),
    )
    req = HarnessRequest(
        role="assistant", query="q", system_prompt="sys", tools={},
        policy_context=PolicyContext(tenant_id="t1", user_id="u1"),
        model="dashscope/kimi-k3.1-pro", resolved=SimpleNamespace(),
        budget=HarnessBudget(timeout_s=30.0), run_id="run_060_no_retry",
    )
    res = rt.run(req)
    assert res.ok is False and res.reason == "failed"
    assert "dashscope/kimi-k3.1-pro" not in rt._temperature_unsupported


# --------------------------------------------------------------------- US3 session


def test_failed_turn_fallback_declares_failure_and_labels_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, _ledger, _db = _cost_adapter(tmp_path)
    adapter._last_harness_result = None  # 本轮零新观察
    monkeypatch.setattr(
        LLMClient, "call_text",
        lambda self, messages, **kwargs: _fake_reply("", ok=False),
    )
    text = adapter._synthesize_partial_wrapup(
        query="整个比赛期间有没有人在看台上上下楼梯？", reason="failed",
        model="same-model", resolved=_resolved(), lang="zh",
        turn_failed=True,
        error_detail="HTTP 400：Parameter 'temperature'=0.2 is not supported for kimi-k3 model.",
    )
    assert text.startswith("## 核心结论"), "失败 lead 先行，_ensure_lead_conclusion 不再填旧命题"
    assert "本轮取证未完成" in text
    assert "整个比赛期间有没有人在看台上上下楼梯？" in text, "必须点名当前问题"
    assert "没有回答当前问题" in text
    assert "temperature" in text, "网关原话摘录供诊断"
    assert "先前轮次" in text and "不构成本轮问题的答案" in text
    assert "两人互相推搡" in text, "历史观察仍可追溯"


def test_failed_turn_fallback_english_mirror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, _ledger, _db = _cost_adapter(tmp_path)
    adapter._last_harness_result = None
    monkeypatch.setattr(
        LLMClient, "call_text",
        lambda self, messages, **kwargs: _fake_reply("", ok=False),
    )
    text = adapter._synthesize_partial_wrapup(
        query="anyone on the stairs?", reason="failed",
        model="same-model", resolved=_resolved(), lang="en",
        turn_failed=True, error_detail="HTTP 400 temperature",
    )
    assert text.startswith("## Direct Answer")
    assert "did NOT complete" in text and "anyone on the stairs?" in text
    assert "HISTORICAL" in text and "PRIOR" in text
    assert "do NOT answer the current question" in text


def test_failed_turn_with_new_observations_keeps_partial_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """预算触顶但本轮已取证：清单是本轮真实证据，保持既有部分交付口径。"""
    adapter, _ledger, _db = _cost_adapter(tmp_path)
    adapter._last_harness_result = SimpleNamespace(
        tool_trace=[{"tool": "zoom", "ok": True,
                     "summary": "[12.0–14.0s] 看台第一排有一名穿粉色上衣的观众静坐。"}],
        rail_events=[],
    )
    monkeypatch.setattr(
        LLMClient, "call_text",
        lambda self, messages, **kwargs: _fake_reply("", ok=False),
    )
    text = adapter._synthesize_partial_wrapup(
        query="q", reason="budget_exceeded:wall", model="same-model",
        resolved=_resolved(), lang="zh", turn_failed=True, error_detail="budget",
    )
    assert "证据驱动取证结果" in text
    assert "历史观察：来自本会话先前轮次" not in text


def test_successful_turn_fallback_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter, _ledger, _db = _cost_adapter(tmp_path)
    adapter._last_harness_result = None
    monkeypatch.setattr(
        LLMClient, "call_text",
        lambda self, messages, **kwargs: _fake_reply("", ok=False),
    )
    text = adapter._synthesize_partial_wrapup(
        query="q", reason="answer_lacks_observation_citations", model="same-model",
        resolved=_resolved(), lang="zh",
    )
    assert "证据驱动取证结果" in text and "自动综合暂不可用" in text
    assert "本轮取证未完成" not in text


@dataclass
class _Result:
    ok: bool
    text: str = ""
    reason: str = ""
    error: str = ""


def test_failed_turn_notice_replaces_empty_answer() -> None:
    res = _Result(ok=False, reason="failed",
                  error="FrameworkError: [181001] … temperature … kimi-k3")
    out = _apply_failed_turn_notice(res, query="回答我啊", lang="zh", synthesis_reason="")
    assert out.text.startswith("## 核心结论")
    assert "回答我啊" in out.text and "本轮取证未完成" in out.text


def test_failed_turn_notice_never_touches_success_or_synthesized_turns() -> None:
    ok = _Result(ok=True, text="真实答案")
    assert _apply_failed_turn_notice(ok, query="q", lang="zh", synthesis_reason="") is ok
    failed_with_synth = _Result(ok=False, text="兜底清单")
    assert _apply_failed_turn_notice(
        failed_with_synth, query="q", lang="zh", synthesis_reason="failed") is failed_with_synth


def test_failed_turn_text_bounds_query_and_error() -> None:
    text = _failed_turn_answer_text(
        query="问" * 500, reason="failed", error_detail="E" * 500, lang="zh",
    )
    assert "问" * 121 not in text
    assert "E" * 201 not in text
    assert "…" in text
