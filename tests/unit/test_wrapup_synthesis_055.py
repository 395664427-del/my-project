"""055 修复轮回归：截断子勘查证据驱动综合兜底（项1）+ 逐源覆盖（项3）+ 失败 token 记账（项4b）。

全部用 monkeypatch mock，不依赖真实网关：
(a) helper 给定观察 + mock LLM 返回结论先行文本；
(b) 空观察返回 ""；
(c) LLM 失败返回 ""（不抛）；
(d) runtime.run 截断 + 有观察 → ok=True 合成；
(e) 截断 + 无观察 → ok=False 保持；
(f) 多视频 Reply.per_source_coverage 含各源、单视频形状不变；
(usage) 失败 Reply 携带非零 usage（harness result.usage 有值时）。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from panoptes.agent import agent_runtime, wrapup_synthesis  # noqa: E402
from panoptes.agent.loop import runtime as loop_runtime  # noqa: E402
from panoptes.llm import client as llm_client  # noqa: E402


# ---- fixtures -------------------------------------------------------------

def _ext_obs(oid="obs_aaaaaaaaaaaaaaaaaaaa", tool="zoom", t0=10.0, t1=14.0,
             text="Two people standing on the platform.", source_id="v1"):
    """已提取形态（synthesize_from_observations 的入参）。"""
    return {"observation_id": oid, "tool": tool, "t_start": t0, "t_end": t1,
            "text": text, "source_id": source_id}


def _ser_obs(oid="obs_aaaaaaaaaaaaaaaaaaaa", tool="zoom", t0=10.0, t1=14.0,
             text="Two people standing on the platform.", source_id="v1",
             status="succeeded", otype="visual"):
    """序列化覆盖立方体 source_observations 条目（observations_from_coverage_state 入参）。"""
    return {"observation_id": oid, "observation_type": otype, "semantic_status": status,
            "source_id": source_id, "window": {"t_start": t0, "t_end": t1},
            "payload": {"fields": {"tool": tool, "observation": text}}}


def _cube_state(*obs):
    return {"source_observations": {o["observation_id"]: o for o in obs}}


class _FakeLLM:
    """mock LLMClient：call_text 返回结论先行文本（无真实网关）。"""

    def __init__(self, gateway, cfg, capabilities=None):
        self.gateway = gateway
        self.cfg = cfg

    def call_text(self, messages, *, model, max_tokens=900, timeout=None,
                  disable_thinking=True, temperature=0.4):
        return SimpleNamespace(
            ok=True, text="## 核心结论\n\n- 站台有人停留 t=10.0–14.0s。",
            input_tokens=50, output_tokens=30, error="", latency_s=0.1)


class _FailLLM:
    """mock LLMClient：call_text 抛错（验证综合失败诚实返回 ""）。"""

    def __init__(self, gateway, cfg, capabilities=None):
        pass

    def call_text(self, *args, **kwargs):
        raise RuntimeError("gateway down")


def _result(*, ok, reason="", error="", usage=None, text=""):
    return SimpleNamespace(
        ok=ok, text=text, reason=reason, error=error,
        tool_trace=[{"tool": "zoom", "ok": True}], usage=usage or {},
        latency_ms=1234, engine_path="openjiuwen.ReActAgent")


def _make_runtime(monkeypatch, *, video_ids, coverage, cube_state, result):
    settings = SimpleNamespace(agent_runtime="auto", agent_concurrency=2)
    rt = agent_runtime.PanoptesAgentRuntime(settings)
    scope = agent_runtime._Scope(  # noqa: SLF001
        db=None, settings=settings, tenant_id="t1", user_id="u1", lang="zh",
        context={"video_ids": list(video_ids),
                 "video_id": video_ids[0] if video_ids else ""},
        conversation_id="c1")
    scope.coverage = dict(coverage)
    scope.coverage_cube = SimpleNamespace()
    prepared = agent_runtime._Prepared(  # noqa: SLF001
        scope=scope,
        resolved=SimpleNamespace(base_url="https://gw.example.com/v1", api_key="k",
                                 source="user", profile_id="p1"),
        model="m", tools={}, system_prompt="sys", budget=SimpleNamespace(),
        run_id="run_test")
    monkeypatch.setattr(rt, "_prepare", lambda *a, **k: prepared)
    monkeypatch.setattr(rt.harness, "run", lambda req: result)
    monkeypatch.setattr(loop_runtime, "coverage_cube_state", lambda cube: cube_state)
    return rt, settings


def _run(rt, settings, video_ids):
    return rt.run(None, settings, None, tenant_id="t1", user_id="u1", profile_id="p1",
                  lang="zh", text="这个区域有没有异常", context={"video_ids": list(video_ids)})


# ---- (a) helper 合成结论先行文本 ------------------------------------------

def test_synthesize_returns_conclusion_first_text(monkeypatch):
    monkeypatch.setattr(llm_client, "LLMClient", _FakeLLM)
    out = wrapup_synthesis.synthesize_from_observations(
        [_ext_obs()], query="区域有没有异常", lang="zh", reason="budget_exceeded",
        base_url="https://gw.example.com/v1", api_key="k", model="m")
    assert out.startswith("## 核心结论")
    assert "t=10.0–14.0s" in out


def test_synthesize_accounts_cost_via_callback(monkeypatch):
    monkeypatch.setattr(llm_client, "LLMClient", _FakeLLM)
    seen = []
    out = wrapup_synthesis.synthesize_from_observations(
        [_ext_obs()], query="q", lang="en", reason="timeout",
        base_url="https://gw.example.com/v1", api_key="k", model="m",
        cost_cb=lambda res: seen.append((res.input_tokens, res.output_tokens)))
    assert out
    assert seen == [(50, 30)]


# ---- (b) 空观察返回 "" ----------------------------------------------------

def test_synthesize_empty_observations_returns_empty():
    assert wrapup_synthesis.synthesize_from_observations(
        [], query="q", lang="zh", reason="budget_exceeded",
        base_url="https://gw.example.com/v1", api_key="k", model="m") == ""


def test_synthesize_no_gateway_returns_empty():
    assert wrapup_synthesis.synthesize_from_observations(
        [_ext_obs()], query="q", lang="zh", reason="budget_exceeded",
        base_url="", api_key="", model="m") == ""


# ---- (c) LLM 失败返回 ""（不抛） ------------------------------------------

def test_synthesize_llm_failure_returns_empty(monkeypatch):
    monkeypatch.setattr(llm_client, "LLMClient", _FailLLM)
    out = wrapup_synthesis.synthesize_from_observations(
        [_ext_obs()], query="q", lang="zh", reason="budget_exceeded",
        base_url="https://gw.example.com/v1", api_key="k", model="m")
    assert out == ""


# ---- 提取：只取真实成功视觉观察 -------------------------------------------

def test_extraction_keeps_only_succeeded_visual_with_text():
    state = _cube_state(
        _ser_obs(oid="obs_aaaaaaaaaaaaaaaaaaaa", text="real visual"),
        _ser_obs(oid="obs_bbbbbbbbbbbbbbbbbbbb", status="failed", text="excluded"),
        _ser_obs(oid="obs_cccccccccccccccccccc", otype="detection", text=""),
    )
    obs = wrapup_synthesis.observations_from_coverage_state(state)
    assert [o["observation_id"] for o in obs] == ["obs_aaaaaaaaaaaaaaaaaaaa"]


# ---- (d) run 截断 + 有观察 → ok=True 合成 ---------------------------------

def test_run_truncation_with_observations_synthesizes(monkeypatch):
    monkeypatch.setattr(llm_client, "LLMClient", _FakeLLM)
    cov = {"v1": loop_runtime.empty_coverage(1800.0)}
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1"], coverage=cov,
        cube_state=_cube_state(_ser_obs()),
        result=_result(ok=False, reason="budget_exceeded", error="budget_exceeded:tool_calls",
                       usage={"input_tokens": 1000, "output_tokens": 200}))
    reply = _run(rt, settings, ["v1"])
    assert reply.ok is True
    assert reply.text.startswith("## 核心结论")
    # 主循环 1000/200 + 综合 50/30 一并记账。
    assert reply.input_tokens == 1050
    assert reply.output_tokens == 230


def test_run_iteration_cap_phrasing_triggers_synthesis(monkeypatch):
    monkeypatch.setattr(llm_client, "LLMClient", _FakeLLM)
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1"], coverage={"v1": loop_runtime.empty_coverage(1800.0)},
        cube_state=_cube_state(_ser_obs()),
        result=_result(ok=False, reason="failed",
                       error="Max iterations reached without completion"))
    reply = _run(rt, settings, ["v1"])
    assert reply.ok is True
    assert "核心结论" in reply.text


# ---- (e) 截断 + 无观察 → ok=False 保持 ------------------------------------

def test_run_truncation_without_observations_stays_failed(monkeypatch):
    monkeypatch.setattr(llm_client, "LLMClient", _FakeLLM)
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1"], coverage={"v1": loop_runtime.empty_coverage(1800.0)},
        cube_state=_cube_state(),  # 无观察
        result=_result(ok=False, reason="budget_exceeded", error="budget_exceeded:tool_calls"))
    reply = _run(rt, settings, ["v1"])
    assert reply.ok is False
    assert reply.reason == "budget_exceeded"


def test_run_non_truncation_failure_not_synthesized(monkeypatch):
    monkeypatch.setattr(llm_client, "LLMClient", _FakeLLM)
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1"], coverage={"v1": loop_runtime.empty_coverage(1800.0)},
        cube_state=_cube_state(_ser_obs()),
        result=_result(ok=False, reason="no_model", error="no_model"))
    reply = _run(rt, settings, ["v1"])
    assert reply.ok is False
    assert reply.reason == "no_model"


def test_run_synthesis_failure_stays_failed(monkeypatch):
    monkeypatch.setattr(llm_client, "LLMClient", _FailLLM)
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1"], coverage={"v1": loop_runtime.empty_coverage(1800.0)},
        cube_state=_cube_state(_ser_obs()),
        result=_result(ok=False, reason="timeout", error="timeout"))
    reply = _run(rt, settings, ["v1"])
    assert reply.ok is False
    assert reply.reason == "timeout"


# ---- (f) 多视频逐源覆盖 / 单视频形状不变 ----------------------------------

def test_multi_video_reply_carries_per_source_coverage(monkeypatch):
    cov1 = loop_runtime.empty_coverage(1800.0)
    cov2 = loop_runtime.empty_coverage(1800.0)
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1", "v2"], coverage={"v1": cov1, "v2": cov2},
        cube_state=_cube_state(),
        result=_result(ok=True, text="区域结论"))
    reply = _run(rt, settings, ["v1", "v2"])
    assert reply.ok is True
    psc = getattr(reply, "per_source_coverage", {})
    assert set(psc) == {"v1", "v2"}
    assert psc["v1"] == cov1
    assert psc["v2"] == cov2


def test_single_video_reply_shape_unchanged(monkeypatch):
    cov1 = loop_runtime.empty_coverage(1800.0)
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1"], coverage={"v1": cov1},
        cube_state=_cube_state(),
        result=_result(ok=True, text="单路结论"))
    reply = _run(rt, settings, ["v1"])
    assert reply.ok is True
    # 单视频不挂 per_source_coverage（形状与改动前完全一致）。
    assert getattr(reply, "per_source_coverage", {}) == {}
    assert reply.coverage == cov1


def test_multi_video_failure_reply_also_carries_per_source(monkeypatch):
    cov1 = loop_runtime.empty_coverage(1800.0)
    cov2 = loop_runtime.empty_coverage(1800.0)
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1", "v2"], coverage={"v1": cov1, "v2": cov2},
        cube_state=_cube_state(),
        result=_result(ok=False, reason="budget_exceeded", error="budget_exceeded"))
    reply = _run(rt, settings, ["v1", "v2"])
    assert reply.ok is False
    assert set(getattr(reply, "per_source_coverage", {})) == {"v1", "v2"}


# ---- (usage / 项4b) 失败 Reply 携带非零 token -----------------------------

def test_failure_reply_carries_usage_from_result(monkeypatch):
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1"], coverage={"v1": loop_runtime.empty_coverage(1800.0)},
        cube_state=_cube_state(),
        result=_result(ok=False, reason="budget_exceeded", error="budget_exceeded:tool_calls",
                       usage={"input_tokens": 4321, "output_tokens": 876}))
    reply = _run(rt, settings, ["v1"])
    assert reply.ok is False
    assert reply.input_tokens == 4321
    assert reply.output_tokens == 876


def test_failure_reply_usage_fallback_to_cost_entries(monkeypatch):
    rt, settings = _make_runtime(
        monkeypatch, video_ids=["v1"], coverage={"v1": loop_runtime.empty_coverage(1800.0)},
        cube_state=_cube_state(),
        result=_result(ok=False, reason="timeout", error="timeout", usage={}))
    # result.usage 为空时回退聚合 scope 内真实逐调用成本。
    # _prepare 被 mock 返回固定 prepared，直接往其 scope 注入成本条目。
    prepared = rt._prepare()
    prepared.scope.cost_entries.append(
        agent_runtime.cost_entry(kind="direct_model", capability_id="test.vlm",
                                 model_calls=1, input_tokens=700, output_tokens=90))
    reply = _run(rt, settings, ["v1"])
    assert reply.ok is False
    assert reply.input_tokens == 700
    assert reply.output_tokens == 90
