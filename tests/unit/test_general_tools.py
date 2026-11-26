"""通用工具插件：时间、计算、SSRF 收口、能力清单、工具装配。"""

from __future__ import annotations

import dataclasses

from panoptes.agent import general_tools
from panoptes.agent.agent_runtime import _Scope, _make_tools
from panoptes.agent.assistant import Reply
from panoptes.platform import conversations
from panoptes.platform.config import PlatformSettings


def test_current_time_payload_has_weekday_and_timezone():
    out = general_tools.current_time_payload("Asia/Shanghai")
    assert out["weekday_zh"].startswith("星期")
    assert out["weekday_en"]
    assert out["date"] and out["time"]
    assert out["utc_offset"] == "+0800"
    assert out["timezone"] == "Asia/Shanghai"


def test_current_time_rejects_invalid_timezone():
    out = general_tools.current_time_payload("Mars/Olympus")
    assert out["error"] == "invalid_timezone"
    assert "Asia/Shanghai" in out["hint"]


def test_calculate_supports_arithmetic_and_math_functions():
    assert general_tools.calculate_payload("1 + 2 * 3")["result"] == 7
    assert general_tools.calculate_payload("sqrt(144) + 2**10")["result"] == 1036.0
    assert general_tools.calculate_payload("round(pi, 3)")["result"] == 3.142


def test_calculate_rejects_code_and_huge_exponents():
    for expr in (
        "__import__('os').system('id')",
        "(1).__class__",
        "'abc' * 3",
        "9**99999",
        "1/0",
    ):
        out = general_tools.calculate_payload(expr)
        assert out.get("error"), expr


def test_public_url_guard_blocks_local_private_and_metadata():
    for url in (
        "http://127.0.0.1/",
        "http://localhost:8000/",
        "http://10.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "http://user:pass@example.com/",
        "http://example.com:8080/",
    ):
        assert general_tools.public_url_error(url), url


def test_public_url_guard_allows_public_literal(monkeypatch):
    monkeypatch.setattr(
        general_tools.socket, "getaddrinfo",
        lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))],
    )
    assert general_tools.public_url_error("https://example.com/path") == ""


def test_fetch_rejects_localhost_without_network():
    out = general_tools.fetch_public_url("http://127.0.0.1/")
    assert out["error"] == "blocked_url"


def test_capabilities_lists_general_tools_and_no_write():
    out = general_tools.capabilities_payload(
        "assistant",
        {"get_current_time", "calculate", "web_search", "web_fetch", "get_task_status"},
    )
    names = {item["name"] for item in out["tools"]}
    assert {"get_current_time", "calculate", "web_search", "web_fetch"} <= names
    assert all(item["write"] is False for item in out["tools"])
    assert out["notes"]


def test_make_tools_includes_general_tools_and_respects_switches():
    settings = PlatformSettings()
    scope = _Scope(
        db=None, settings=settings, tenant_id="t", user_id="u",
        lang="en", context={}, conversation_id="c",
    )
    tools = _make_tools(scope, "run-general", resolved=None, model="")
    for name in ("get_current_time", "calculate", "web_search", "web_fetch",
                 "list_my_capabilities", "get_task_status"):
        assert name in tools

    off = dataclasses.replace(settings, agent_web_search=False, agent_web_fetch=False)
    scope_off = _Scope(
        db=None, settings=off, tenant_id="t", user_id="u",
        lang="en", context={}, conversation_id="c",
    )
    tools_off = _make_tools(scope_off, "run-off", resolved=None, model="")
    assert "web_search" not in tools_off
    assert "web_fetch" not in tools_off
    assert "get_current_time" in tools_off



def _fake_chat_reply(text: str = "agent answer") -> Reply:
    return Reply(
        ok=True, text=text, model="fake-model", engine="openjiuwen.ReActAgent",
        tool_trace=[{"tool": "web_search"}],
    )


def test_no_task_general_search_goes_to_agent_not_progress_shortcut():
    calls = []

    def chat(**kw):
        calls.append(kw)
        return _fake_chat_reply("3 external results")

    out = conversations.reply_without_task(
        None, PlatformSettings(), "搜索一下 2026 年 AI 视频异常分析的最新进展",
        "t", {}, "en", conversation_id="", current_message_id="",
        chat=chat, user_id="u",
    )
    assert calls, "general search must reach the agent"
    assert out[0]["text"] == "3 external results"
    # “最新进展”不是任务进度，不应弹上传卡
    assert not (out[0].get("payload") or {}).get("cards")


def test_no_task_progress_question_goes_to_agent():
    calls = []

    def chat(**kw):
        calls.append(kw)
        return _fake_chat_reply("You have no tasks yet.")

    out = conversations.reply_without_task(
        None, PlatformSettings(), "任务进度怎么样", "t", {}, "en",
        conversation_id="", current_message_id="", chat=chat, user_id="u",
    )
    assert calls
    assert "no tasks" in out[0]["text"]
