"""058 P0-A 拒绝链回归：把「invocation_rejected ×35 盲重试」的四环浅层 bug 钉死。

覆盖（全 mock，不联网）：
1. invocation 校验失败透传精确字段路径+规则（旧代码丢弃细节→模型无法自我修正）；
2. policy._summary 兼读 code/message（会话拒绝载荷键名），摘要不再恒空 "invocation_rejected: "；
3. policy.wrap 对**返回**（非 raise）的错误载荷如实记 ok=False（旧代码一律 ok=True）；
4. 正常载荷仍记 ok=True（不回归成功路径）。

触顶诚实降级（HarnessRuntime.run）与记账（_reply_usage）分别由架构评审 + 真实复跑
和 test_wrapup_synthesis_055.py 覆盖。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.harness.policy import PolicyContext, ToolPolicy, _summary  # noqa: E402
from panoptes.agent.harness.specs import ToolSpec  # noqa: E402
from panoptes.agent.session.invocation import (  # noqa: E402
    InvocationError, ToolDescriptor, ToolInvocationWrapper,
)

CTX = PolicyContext(tenant_id="t1", user_id="u1")


class _FakeRegistry:
    def require(self, role, name):
        return ToolSpec(name=name, description="d", boundary="b", write=False)


def _descriptor(schema: dict) -> ToolDescriptor:
    return ToolDescriptor(
        capability_id="inspect_video_window", capability_version="1",
        provider_id="p", provider_version="1", input_schema=schema,
    )


def test_invalid_arguments_carries_field_path_and_rule():
    desc = _descriptor({
        "type": "object",
        "properties": {"tool": {"type": "string"}},
        "additionalProperties": False,
    })
    with pytest.raises(InvocationError) as exc:
        ToolInvocationWrapper._validate_arguments(
            desc, {"tool": "scan", "layout": "contact_sheet", "adaptive_dedup": True})
    assert exc.value.code == "invalid_arguments"
    msg = exc.value.message["zh"]
    # 模型能看到是哪个字段/哪条规则被拒，才能自我修正而非盲重试
    assert "additionalProperties" in msg
    assert "layout" in msg or "adaptive_dedup" in msg


def test_summary_reads_code_message_for_session_rejection():
    payload = {
        "error": "invocation_rejected",
        "code": "invalid_arguments",
        "message": {"zh": "工具调用请求被拒绝。（field=(root); rule=additionalProperties）",
                    "en": "rejected (additionalProperties)"},
    }
    s = _summary(payload, "inspect_video_window")
    assert s.startswith("invocation_rejected")
    assert "invalid_arguments" in s
    assert "additionalProperties" in s
    assert not s.rstrip().endswith(":")  # 不再空摘要


def test_summary_still_reads_hint_detail_for_legacy_payloads():
    s = _summary({"error": "budget_exceeded", "hint": "额度已用完"}, "x")
    assert "budget_exceeded" in s and "额度已用完" in s


def test_wrapper_records_returned_error_payload_as_not_ok():
    policy = ToolPolicy(registry=_FakeRegistry())
    steps: list[dict] = []
    guarded = policy.wrap(
        "assistant", "inspect_video_window", CTX,
        lambda: json.dumps({"error": "invocation_rejected", "code": "invalid_arguments",
                            "message": {"zh": "x", "en": "y"}}),
        on_step=steps.append)
    out = json.loads(guarded())
    assert out["error"] == "invocation_rejected"
    assert steps[0]["ok"] is False
    assert steps[0]["status"] == "error"


def test_wrapper_records_success_payload_as_ok():
    policy = ToolPolicy(registry=_FakeRegistry())
    steps: list[dict] = []
    guarded = policy.wrap(
        "assistant", "inspect_video_window", CTX,
        lambda: json.dumps({"tool": "scan", "window": [0.0, 10.0], "frames": 12}),
        on_step=steps.append)
    guarded()
    assert steps[0]["ok"] is True
    assert steps[0]["status"] == "ok"
