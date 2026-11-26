"""043 T182：真实网关暴露的三个 P0 工具契约缺陷的回归测试。

这三个缺陷**只有真实模型会触发**，fixture 式的假 ReAct 永远测不到：

1. ``estimated_budget_left`` 模型报的是自然语言里的整数（"还剩 24 次"），
   而工具 schema 要求 object → **每一次**工具调用被 schema 拒绝。
2. ``coverage_intent`` 模型报的是自由文本（"scope": "conversation binding"），
   而 041 契约要求 `{question_id, partition, window, roi, modality, ...}` →
   **每一次**工具调用的 041 事件写不进去 → 调用被拒。
3. ``coverage_intent.question_id`` 模型不会重复会话已经知道的身份 → 严格
   "覆盖意图必须指向同一个子问题"检查 → **每一次**工具调用被拒。

三个缺陷的共同后果：Agent 一个画面都看不到，答案只剩"未看/未细看区间"。
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from panoptes.agent.session.invocation import (
    normalize_model_estimate,
    _usage,
)

pytestmark = pytest.mark.unit

#: 真实网关实测的模型原样输出（2026-11-17，MINERVA 锚点冒烟）。
REAL_MODEL_ENVELOPE: dict[str, Any] = {
    "arguments": {"tool": "scan", "start_s": 0.0, "end_s": 4.0, "video_id": "v_1"},
    "question_id": "q_fastbreak_team_001",
    "hypothesis_id": None,
    "parent_invocation_id": None,
    "why": {"zh": "需要确认比赛队伍", "en": "need the teams"},
    "expected_evidence_gain": {"zh": "确认队徽", "en": "confirm the crest"},
    "gap_kind": "entity",
    "estimated_usage": {"calls": 1},
    "estimated_budget_left": 24,
    "coverage_intent": {"scope": "conversation binding"},
    "idempotency_key": "ctx-fastbreak-001",
    "money": None,
    "spend_policy": None,
    "essential": True,
}


def test_budget_estimates_accept_natural_model_forms() -> None:
    """缺陷 1：模型报整数/非维度键，必须被归一而不是拒绝。"""
    usage = normalize_model_estimate(REAL_MODEL_ENVELOPE["estimated_usage"])
    budget = normalize_model_estimate(REAL_MODEL_ENVELOPE["estimated_budget_left"])
    assert usage == {"model_calls": 1}
    assert budget == {"model_calls": 24}
    # 归一后的形状必须能被规范账本校验器接受。
    assert _usage(usage)["model_calls"] == 1
    assert _usage(budget)["model_calls"] == 24


def test_unknown_estimate_keys_are_dropped_not_guessed() -> None:
    """模型估算不是事实：认不出的键一律丢弃，不塞进账本。"""
    normalized = normalize_model_estimate({
        "calls": 2, "tokens": 30, "made_up": 5, "model_calls": 1, "negative": -3,
    })
    assert normalized == {"model_calls": 1, "input_tokens": 30}


def test_coverage_intent_is_derived_not_taken_from_the_model() -> None:
    """缺陷 2/3：覆盖意图由工具与窗口推导，模型不必重复会话已知的身份。"""
    from panoptes.agent.session.runtime import SessionRuntimeAdapter

    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter.observations = _working_set("q_turn_1")
    intent = adapter._coverage_intent(
        _descriptor("inspect_video_window"), REAL_MODEL_ENVELOPE, "q_turn_1")
    assert intent["question_id"] == "q_turn_1"
    assert intent["partition"] in {"inspected", "sampled", "measured", "indexed"}
    assert intent["window"]["t_start"] == 0.0
    assert intent["window"]["t_end"] == 4.0
    assert intent["modality"] in {"visual", "audio", "ocr", "asr", "metadata"}
    # 模型给的自由文本不得原样进入（041 是封闭 schema）。
    assert "scope" not in intent


def test_question_identity_is_owned_by_the_session() -> None:
    """046 T012: 省略/空 question_id 自动绑定主问题；显式未知 ID 明确报错并指明合法 ID。"""
    from panoptes.agent.session.invocation import InvocationError
    from panoptes.agent.session.runtime import SessionRuntimeAdapter

    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter.observations = _working_set("q_turn_1")
    # 省略或空字符串 → 自动绑定会话活动必需子问题。
    omitted = copy.deepcopy(REAL_MODEL_ENVELOPE)
    omitted.pop("question_id", None)
    assert adapter._question_id(omitted) == "q_turn_1"
    empty = copy.deepcopy(REAL_MODEL_ENVELOPE)
    empty["question_id"] = ""
    assert adapter._question_id(empty) == "q_turn_1"
    # 模型显式传入不在活图里的 question_id → 抛出 InvocationError 并指明合法 ID。
    with pytest.raises(InvocationError, match="unknown_question_id") as exc_info:
        adapter._question_id(REAL_MODEL_ENVELOPE)
    assert "q_turn_1" in str(exc_info.value)
    # 模型命中活图 → 采纳模型的（它可能指向自己开的子问题）。
    envelope = copy.deepcopy(REAL_MODEL_ENVELOPE)
    envelope["question_id"] = "q_turn_1"
    assert adapter._question_id(envelope) == "q_turn_1"


def _working_set(question_id: str):
    from types import SimpleNamespace

    question = SimpleNamespace(question_id=question_id, requirement="required")
    graph = SimpleNamespace(questions=[question])
    # The adapter reads the session working set through its observation hook.
    return SimpleNamespace(working_set=SimpleNamespace(question_graph=graph))


def _descriptor(capability_id: str):
    from types import SimpleNamespace

    return SimpleNamespace(capability_id=capability_id, input_schema={})
