"""029 FR-010 / research R8：版本兼容判定。"""

from __future__ import annotations

import pytest

from panoptes.packs.compatibility import check, parse_spec, parse_version


def test_compatible():
    assert check(">=0.1.0", "0.1.0")["status"] == "compatible"


def test_incompatible_reports_both_versions():
    result = check(">=0.2.0", "0.1.0")
    assert result["status"] == "incompatible"
    assert "0.2.0" in result["reason_zh"] and "0.1.0" in result["reason_zh"]


def test_undeclared():
    assert check("", "0.1.0")["status"] == "undeclared"


def test_upper_bound_is_exclusive():
    assert check(">=0.1.0,<0.2.0", "0.2.0")["status"] == "incompatible"
    assert check(">=0.1.0,<0.2.0", "0.1.9")["status"] == "compatible"


def test_invalid_expression_is_rejected():
    with pytest.raises(ValueError):
        parse_spec("~=1.0")


def test_version_must_be_three_parts():
    assert parse_version("1.2.3") == (1, 2, 3)
    with pytest.raises(ValueError):
        parse_version("1.2")
