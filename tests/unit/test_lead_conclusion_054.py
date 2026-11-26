"""054 follow-up: the lead "核心结论 / Direct Answer" section must never be empty.

Real-gateway runs (2026-11-22 pre-fix AND 2026-11-23 post-fix) intermittently emitted
an empty `## 核心结论` heading followed immediately by a summary table, so the GUI's
"direct answer" lead card rendered blank even though the detail table held the answer.
This is a pre-existing synthesis-adherence gap (NOT a 054 regression). The deterministic
safety net fills an empty lead from the *verified* evidence-graph claims (never invents),
and leaves a non-empty lead untouched.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent.session.runtime import (
    SessionRuntimeAdapter,
    _ensure_lead_conclusion_text,
)

pytestmark = pytest.mark.unit


def _claim(zh: str, en: str = "", *, lifecycle: str = "active", status: str = "confirmed") -> Any:
    return SimpleNamespace(
        statement=SimpleNamespace(zh=zh, en=en or zh),
        lifecycle_state=lifecycle,
        status=status,
        claim_type="scene_attribute",
    )


def _lead_body(text: str, keyword: str) -> str:
    lines = text.split("\n")
    cap = False
    buf: list[str] = []
    for ln in lines:
        s = ln.strip()
        if s.startswith("## ") and keyword in s:
            cap = True
            continue
        if cap and s.startswith("## "):
            break
        if cap:
            buf.append(ln)
    return "\n".join(buf).strip()


def test_zh_empty_lead_is_filled_from_claims() -> None:
    text = "## 核心结论\n\n\n## 汇总表\n\n| 序号 | 秒数 |\n|---|---|\n| 1 | t=21.5–24.0s |\n"
    claims = [_claim("红色/粉色上衣：有。"), _claim("举手机拍照/录像：未观察到。")]
    out = _ensure_lead_conclusion_text(text, "zh", claims)
    body = _lead_body(out, "核心结论")
    assert len(body) >= 10, f"lead still empty: {out!r}"
    assert "红色/粉色上衣" in body
    # detail table must be preserved intact
    assert "## 汇总表" in out and "t=21.5–24.0s" in out


def test_zh_nonempty_lead_is_untouched() -> None:
    text = "## 核心结论\n\n有多名骑手斜穿机动车流，明确带外卖箱 5 例。\n\n## 汇总表\n\n| a |\n|---|\n| 1 |\n"
    out = _ensure_lead_conclusion_text(text, "zh", [_claim("红色上衣：有。")])
    assert out == text


def test_en_empty_direct_answer_is_filled() -> None:
    text = "## Direct Answer\n\n\n## Summary Table\n\n| n | s |\n|---|---|\n| 1 | 2 |\n"
    claims = [_claim("红衣：有", "Red shirt: yes."), _claim("举手机：无", "Phone raised: no.")]
    out = _ensure_lead_conclusion_text(text, "en", claims)
    body = _lead_body(out, "Direct Answer")
    assert len(body) >= 5
    assert "Red shirt" in body
    assert "## Summary Table" in out


def test_missing_lead_heading_is_prepended() -> None:
    text = "## 汇总表\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    out = _ensure_lead_conclusion_text(text, "zh", [_claim("推车大件行李：至少 4 批。")])
    assert out.index("## 核心结论") < out.index("## 汇总表")
    assert "推车大件行李" in _lead_body(out, "核心结论")


def test_no_claims_never_fabricates() -> None:
    text = "## 核心结论\n\n\n## 汇总表\n\n| a |\n|---|\n| 1 |\n"
    out = _ensure_lead_conclusion_text(text, "zh", [])
    assert out == text  # nothing truthful to add -> leave as-is


def test_withdrawn_claims_excluded() -> None:
    text = "## 核心结论\n\n\n## 汇总表\n"
    claims = [_claim("已撤回的错误命题", lifecycle="withdrawn"), _claim("有效命题：有。")]
    out = _ensure_lead_conclusion_text(text, "zh", claims)
    body = _lead_body(out, "核心结论")
    assert "已撤回的错误命题" not in body
    assert "有效命题" in body


def test_method_delegates_to_graph_claims() -> None:
    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter._evidence_graph = SimpleNamespace(  # noqa: SLF001
        claims=[_claim("站台推大件行李至少 4 批，跑动赶车至少 6 批。")],
    )
    text = "## 核心结论\n\n\n## 分时段明细\n\n| a |\n|---|\n| 1 |\n"
    out = adapter._ensure_lead_conclusion(text, "zh")  # noqa: SLF001
    assert "站台推大件行李" in _lead_body(out, "核心结论")


def test_method_safe_without_graph() -> None:
    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter._evidence_graph = None  # noqa: SLF001
    text = "## 核心结论\n\n\n## 汇总表\n"
    assert adapter._ensure_lead_conclusion(text, "zh") == text  # noqa: SLF001


# --- 回归：复核全拒（命题撤回）后 lead 不得留空（容器多视频 lead_empty 缺陷） ---

def test_empty_lead_filled_from_labelled_observation_fallback() -> None:
    text = "## 核心结论\n\n\n## 汇总表\n\n| a |\n|---|\n| 1 |\n"
    fallback = [
        "- 【本轮没有通过独立复核的结论；以下为已采集的真实观察摘录，未独立复核，不作已验证结论。】",
        "- [0.0–14.0s] 站台列车驶过，未见越线。",
    ]
    out = _ensure_lead_conclusion_text(text, "zh", [], fallback_bullets=fallback)
    body = _lead_body(out, "核心结论")
    assert len(body) >= 10, f"lead still empty: {out!r}"
    assert "未独立复核" in body
    assert "## 汇总表" in out


def test_no_claims_no_fallback_still_untouched() -> None:
    text = "## 核心结论\n\n\n## 汇总表\n"
    assert _ensure_lead_conclusion_text(text, "zh", [], fallback_bullets=[]) == text


def test_method_falls_back_to_observations_when_all_claims_withdrawn() -> None:
    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter._evidence_graph = SimpleNamespace(  # noqa: SLF001
        claims=[_claim("被撤回的命题", lifecycle="withdrawn")],
    )
    adapter._collect_observations_for_wrapup = lambda: [  # noqa: SLF001
        {"t_start": 0.0, "t_end": 14.0, "text": "站台列车驶过，未见越线。", "source_id": "v1"},
    ]
    text = "## 核心结论\n\n\n## 汇总表\n"
    out = adapter._ensure_lead_conclusion(text, "zh")  # noqa: SLF001
    body = _lead_body(out, "核心结论")
    assert len(body) >= 10
    assert "未独立复核" in body
    assert "被撤回的命题" not in body
