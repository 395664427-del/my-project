"""052 T027/T028（排队批）：重入墙钟缩放 + 过渡短句不成为答案。

T027：未显式传参时重入预算随合同墙钟缩放（max(370, wall_s×0.85)）；显式传参严格优先。
T028（防回归钉子，051 L4 已实现触发器）：过渡话术无时间锚 → 必触发证据重综合，
绝不把"收到，马上放大核实。"类短句当最终答案交付。
"""
from __future__ import annotations

import inspect
from types import SimpleNamespace

from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.service import InvestigationSession


# ---- T027：重入墙钟缩放 ----

def test_reentry_wall_scales_with_contract_when_not_explicit():
    from panoptes.agent.session.service import _effective_reentry_wall_s
    assert _effective_reentry_wall_s(None, 1800.0) == 1530.0   # max(370, 1800*0.85)
    assert _effective_reentry_wall_s(None, 300.0) == 370.0     # 合同小 → 地板 370
    assert _effective_reentry_wall_s(None, None) == 370.0      # 合同缺墙钟 → 地板


def test_explicit_reentry_wall_takes_strict_priority():
    from panoptes.agent.session.service import _effective_reentry_wall_s
    assert _effective_reentry_wall_s(10.0, 1800.0) == 10.0     # 单测注入小超时优先


def test_service_signature_defaults_to_none():
    params = inspect.signature(InvestigationSession.__init__).parameters
    assert params["reentry_wall_budget_s"].default is None     # 现状红：370.0


# ---- T028：过渡短句兜底（触发器钉子）----

def _fake_runtime_with_observations(n_obs: int):
    fake = SimpleNamespace(
        _FULL_SYNTHESIS_ENV="PANOPTES_051_L4_FULL_SYNTHESIS",
        _collect_observations_for_wrapup=lambda: [
            {"t_start": float(i), "t_end": float(i) + 2, "tool": "dense_frames",
             "observation_id": f"obs_{i}", "text": f"t={i}.0s 窗口内观察到两名人员发生肢体接触"}
            for i in range(n_obs)
        ],
    )
    return fake


def test_transitional_ack_never_becomes_final_answer():
    fake = _fake_runtime_with_observations(2)
    result = SimpleNamespace(
        text="收到，补做关键区域的原生像素放大核实。", ok=True, reason="", error="")
    reason = SessionRuntimeAdapter._synthesis_trigger_reason(fake, result)
    assert reason == "answer_lacks_observation_citations"      # 无时间锚 → 必重综合


def test_cited_answer_not_resynthesized():
    fake = _fake_runtime_with_observations(2)
    result = SimpleNamespace(
        text="17.5s 处两车接触，24.0s 处分离。", ok=True, reason="", error="")
    assert SessionRuntimeAdapter._synthesis_trigger_reason(fake, result) == ""
