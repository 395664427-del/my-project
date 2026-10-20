"""v1 新增错误码的双语完备与形状。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.messages import ERRORS, audit, t_error  # noqa: E402

pytestmark = pytest.mark.unit

V1_CODES = (
    "idempotency_conflict", "idempotency_key_invalid", "rate_limited", "quota_exceeded",
    "storage_unavailable", "storage_object_missing", "media_token_invalid", "task_active",
    "lease_expired", "retention_expired", "worker_unavailable", "db_unavailable",
)


def test_all_v1_codes_have_both_languages():
    for code in V1_CODES:
        assert code in ERRORS, f"缺错误码 {code}"
        assert ERRORS[code]["zh"].strip() and ERRORS[code]["en"].strip()


def test_missing_translation_count_is_zero():
    report = audit()
    assert report["ok"], report["missing"]


def test_template_variables_render_in_both_languages():
    assert "5" in t_error("rate_limited", "zh", retry_after=5)
    assert "5" in t_error("rate_limited", "en", retry_after=5)
    assert "mode" in t_error("validation_failed", "zh", detail="mode")
    assert "mode" in t_error("validation_failed", "en", detail="mode")
