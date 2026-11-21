"""052 D3b（T014）：复核 judge 响应逐 aspect 容错。

单个 aspect 措辞无法归一时只影响该 aspect（如实 undecidable），不再使整次复核
作废（现状红：任一 None → 整次 None → reviewer_unavailable reopen）。
整体结构非法（非 Mapping / 无 aspects / aspect 项缺键）仍返回 None。
"""
from __future__ import annotations

from panoptes.agent.session.verify import _parse_judge_response


def test_single_unparseable_aspect_degrades_not_nukes():
    raw = {
        "aspects": {
            "formal": "supported",
            "content": "maybe-so",            # 无法归一 → 该项 undecidable
            "reasoning": {"content": "supported", "reasoning": "supported"},
        }
    }
    parsed = _parse_judge_response(raw)
    assert parsed is not None                 # 现状红：整次 None
    assert parsed["aspects"]["formal"]["content"] == "supported"
    assert parsed["aspects"]["content"] == {"content": "undecidable", "reasoning": "undecidable"}
    assert parsed["aspects"]["reasoning"]["content"] == "supported"


def test_non_string_aspect_value_degrades_to_undecidable():
    raw = {"aspects": {"formal": 3.14, "content": "unsupported"}}
    parsed = _parse_judge_response(raw)
    assert parsed is not None
    assert parsed["aspects"]["formal"]["content"] == "undecidable"
    assert parsed["aspects"]["content"]["content"] == "unsupported"


def test_structural_garbage_still_returns_none():
    assert _parse_judge_response("not json at all") is None
    assert _parse_judge_response({"no_aspects_key": 1}) is None
    assert _parse_judge_response({"aspects": [{"missing_aspect_key": 1}]}) is None


def test_list_form_mixed_aspects():
    raw = {"aspects": [
        {"aspect": "formal", "content": "supported", "reasoning": "supported"},
        {"aspect": "content", "content": "支持"},   # 扩词后归 supported
    ]}
    parsed = _parse_judge_response(raw)
    assert parsed is not None
    assert parsed["aspects"]["formal"]["content"] == "supported"
    assert parsed["aspects"]["content"]["content"] == "supported"
