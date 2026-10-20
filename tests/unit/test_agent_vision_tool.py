"""证据帧视觉工具只在模型档案声明视觉能力时注册（FR-054）。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import agent_runtime  # noqa: E402


def _scope():
    return agent_runtime._Scope(
        db=None, settings=None, tenant_id="t", user_id="u",
        lang="zh", context={}, conversation_id="c",
    )


def _resolved(**overrides):
    values = {
        "api_key": "test-key", "base_url": "http://127.0.0.1:9/v1",
        "fast_model": "vision-model", "strong_model": "vision-model",
        "vision": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_vision_tool_is_not_registered_without_a_profile():
    tools = agent_runtime._make_tools(_scope(), "run-a", resolved=None)
    assert "inspect_evidence_frame" not in tools
    assert "get_task_status" in tools


def test_vision_tool_is_registered_when_profile_declares_vision():
    agent_runtime._configure_sdk_logging()
    tools = agent_runtime._make_tools(
        _scope(), "run-b", resolved=_resolved(), model="vision-model")
    assert "inspect_evidence_frame" in tools
    card = tools["inspect_evidence_frame"].card
    # 每次运行唯一 card id：并发/跨用户时不能互相覆盖工具表。
    assert card.id == "panoptes.run-b.inspect_evidence_frame"


def test_text_only_profile_does_not_get_the_vision_tool():
    agent_runtime._configure_sdk_logging()
    tools = agent_runtime._make_tools(
        _scope(), "run-c", resolved=_resolved(vision=False), model="text-model")
    assert "inspect_evidence_frame" not in tools
