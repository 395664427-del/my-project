"""043 T023 bilingual Session errors and safe envelopes."""
from __future__ import annotations

import pytest

from panoptes.agent.session.errors import (
    CostApprovalRequired,
    RevisionConflict,
    SessionError,
    SessionNotFound,
    TraceUpstreamUnavailable,
)
from panoptes.i18n.strings import STRINGS, audit_coverage


def test_session_status_delivery_and_provider_strings_are_bilingual() -> None:
    prefixes = ("session.status.", "session.delivery.", "session.provider.", "session.error.")
    keys = [key for key in STRINGS if key.startswith(prefixes)]
    assert len(keys) >= 40
    for key in keys:
        zh, en = STRINGS[key]
        assert zh.strip() and en.strip(), key
    assert audit_coverage()["ok"] is True


def test_not_found_is_identical_for_missing_and_unauthorized_shapes() -> None:
    first = SessionNotFound().to_envelope(request_id="req_1")
    second = SessionNotFound().to_envelope(request_id="req_1")
    assert first == second
    error = first["error"]
    assert error["code"] == "not_found"
    assert "其它用户" in error["detail_zh"]
    assert "another user" in error["detail_en"]
    assert error["request_id"] == "req_1"


def test_error_http_statuses_and_revision_details() -> None:
    assert CostApprovalRequired().status == 422
    assert TraceUpstreamUnavailable().status == 503
    conflict = RevisionConflict(expected=7, actual=8)
    envelope = conflict.to_envelope(lang="en")
    assert conflict.status == 409
    assert envelope["error"]["expected_revision"] == 7
    assert envelope["error"]["actual_revision"] == 8
    assert "newer revision" in envelope["error"]["message"]


def test_unknown_code_is_safe_and_does_not_echo_input() -> None:
    error = SessionError("custom_safe_code")
    assert error.status == 422
    assert error.message("zh") == "custom_safe_code"
    with pytest.raises(ValueError, match="invalid_session_error_code"):
        SessionError("bad code with spaces")


def test_details_fail_closed_on_secret_or_untrusted_fields() -> None:
    with pytest.raises(ValueError, match="unsafe_session_error_details"):
        SessionError("capability_gap", details={"authorization": "synthetic-not-a-real-secret"})
    with pytest.raises(ValueError, match="unsafe_session_error_details"):
        SessionError("capability_gap", details={"raw_prompt": "synthetic text"})


def test_safe_details_are_whitelisted_and_bilingual() -> None:
    error = SessionError(
        "capability_gap",
        details={
            "question_ids": ["q_process"],
            "capability_gaps": [{"capability_id": "video.interaction.measure", "reason_code": "provider_missing"}],
            "alternatives": [{"capability_id": "video.observe", "description": {"zh": "先观察", "en": "Observe first"}}],
        },
    )
    envelope = error.to_envelope(lang="en")
    assert envelope["error"]["question_ids"] == ["q_process"]
    assert envelope["error"]["capability_gaps"][0]["reason_code"] == "provider_missing"
    assert envelope["error"]["detail_zh"] and envelope["error"]["detail_en"]
