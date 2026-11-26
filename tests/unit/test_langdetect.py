"""用户指令 → 报告语言的判定。"""

from __future__ import annotations

import pytest

from panoptes.i18n.langdetect import detect_language, report_language


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("检查有没有车辆逆行", "zh"),
        ("看看有没有交通事故或者抛洒物", "zh"),
        ("Look for a wrong-way vehicle", "en"),
        ("Analyze this clip for road debris", "en"),
        ("检查 highway 上的逆行车辆", "zh"),
        ("Check the 高速 camera for wrong-way driving", "en"),
        ("", None),
        ("2026-10-21 12:30", None),
    ],
)
def test_detect_language(text: str, expected: str | None):
    assert detect_language(text) == expected


def test_report_language_prefers_instruction_then_falls_back():
    assert report_language("检查逆行", fallback="en") == "zh"
    assert report_language("Look for wrong-way driving", fallback="zh") == "en"
    assert report_language("", fallback="en") == "en"
    assert report_language("12345", fallback="zh") == "zh"
