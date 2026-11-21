"""052 D3a（T006）：复核三态归一扩词。

judge 输出 verified/confirmed/yes/支持等常见措辞不再解析失败；
partially supported/部分支持 映射 undecidable（三态无 partial 档，宁不确定，宪法 V）；
未识别词仍返回 None（不猜测）。
"""
from __future__ import annotations

import pytest

from panoptes.agent.roles.verifier import parse_judgement


@pytest.mark.parametrize("raw,expected", [
    # ---- 扩充词（现状红）----
    ("verified", "supported"),
    ("Verified", "supported"),
    ("CONFIRMED", "supported"),
    ("yes", "supported"),
    ("支持", "supported"),
    ("partially supported", "undecidable"),
    ("部分支持", "undecidable"),
    ("无法判定", "undecidable"),
    ("不能判定", "undecidable"),
    ("不支持", "unsupported"),
    # ---- 既有英文词族零回归 ----
    ("supported", "supported"),
    ("support", "supported"),
    ("unsupported", "unsupported"),
    ("unsupport", "unsupported"),
    ("rejected", "unsupported"),
    ("reject", "unsupported"),
    ("refuted", "unsupported"),
    ("undecidable", "undecidable"),
    ("unreviewed", "undecidable"),
    ("insufficient", "undecidable"),
    ("uncertain", "undecidable"),
    ("unknown", "undecidable"),
])
def test_alias_mapping(raw: str, expected: str) -> None:
    assert parse_judgement(raw) == expected


@pytest.mark.parametrize("raw", ["maybe", "支持它", "确认与否待定", "sort of"])
def test_unknown_words_stay_none(raw: str) -> None:
    """完全未识别的措辞保持 None → 调用方落 undecidable（不猜测）。"""
    assert parse_judgement(raw) is None


def test_mapping_payload_still_unwrapped() -> None:
    assert parse_judgement({"verdict": "confirmed"}) == "supported"
    assert parse_judgement({"state": "部分支持"}) == "undecidable"
