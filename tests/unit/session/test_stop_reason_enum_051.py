"""051 L2.2/T017: expose legal stop_reason enum + bilingual guidance to the model.

Morning-run audit (050/validation.md §5): the model proposed ``stop_reason="answered"``
(illegal — "answered" is a StopPolicy OUTCOME, not a stop reason) twice and omitted a
Chinese reason once. The propose_stop tool previously accepted a free-form stop_reason
string with no enum, so the model had no machine-readable list of legal reasons. These
offline mechanism tests pin the legal enum + bilingual description; they do NOT claim the
real model will always comply (that needs the SC-006 real-gateway regression).
"""

from __future__ import annotations

import pytest

from panoptes.agent.session.runtime import _STOP_TOOL_SPEC, SessionRuntimeAdapter
from panoptes.agent.session.stop import ANSWER_STOP_REASONS, StopPolicy

pytestmark = pytest.mark.unit

_LEGAL_STOP_REASONS = {"goal_closed_low_gain", "user_requested_stop", "capability_blocked"}


def _stop_tool_schema() -> dict:
    # _make_stop_tool only references module globals during construction; the invoke
    # closure captures self but is not executed, so a bare instance suffices.
    adapter = object.__new__(SessionRuntimeAdapter)
    tool = adapter._make_stop_tool()
    return tool.card.input_params


def test_stop_tool_schema_enumerates_legal_stop_reasons() -> None:
    schema = _stop_tool_schema()
    stop_reason = schema["properties"]["stop_reason"]
    assert set(stop_reason["enum"]) == _LEGAL_STOP_REASONS
    # "answered" is a StopPolicy outcome, never a model-proposable stop reason.
    assert "answered" not in stop_reason["enum"]
    assert "partial" not in stop_reason["enum"]
    # The legal answer-stop reasons remain a subset of what StopPolicy accepts.
    assert ANSWER_STOP_REASONS <= _LEGAL_STOP_REASONS


def test_stop_tool_description_is_bilingual_and_guides_legal_reasons() -> None:
    desc = _STOP_TOOL_SPEC.description
    for reason in _LEGAL_STOP_REASONS:
        assert reason in desc
    # Bilingual (Constitution IV): both Chinese and English guidance present.
    assert "stop_reason 只能是" in desc
    assert "stop_reason MUST be one of" in desc
    # Explicitly tells the model "answered" is an outcome, not a stop_reason.
    assert "'answered' is a StopPolicy OUTCOME" in desc
    assert "'answered' 是 StopPolicy 的裁决结果" in desc


def test_stop_policy_still_rejects_answered_as_stop_reason() -> None:
    # Even if a model bypasses the schema enum, StopPolicy honestly rejects illegal
    # stop reasons (Constitution V: a model self-declaration is not a gate).
    decision = StopPolicy().evaluate(
        question_graph=None,
        evidence_graph=None,
        hypothesis_set=None,
        delivery_state=None,
        budget_ledger=None,
        stop_reason="answered",
    )
    assert "illegal_stop_reason" in decision.reason_codes
    assert decision.status != "answered"
    assert decision.answered is False
