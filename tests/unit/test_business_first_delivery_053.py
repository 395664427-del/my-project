"""053 T010 (US2): Business-first answer delivery, honest self-review & coverage calibration."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent import core
from panoptes.agent.loop import runtime as loop_runtime
from panoptes.agent.session.contracts import LocalizedText
from panoptes.agent.session.stop import Reason, StopDecision
from panoptes.platform import agent_api
from tests.unit.session.test_evidence_synthesis_051 import _verified_graph

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_unseen_preserves_sampled_spans_adjacent_to_small_unknown_tail() -> None:
    cov = loop_runtime.empty_coverage(162.0)
    cov = loop_runtime.note_coverage(cov, tool="zoom", start_s=0.0, end_s=12.0, frames=24, fps=2.0)
    cov = loop_runtime.note_coverage(cov, tool="scan", start_s=12.0, end_s=161.06, frames=150, fps=1.0)
    spans = loop_runtime.unseen(cov)
    assert spans == [
        {"t_start": 12.0, "t_end": 161.06, "kind": "not_fine"},
        {"t_start": 161.06, "t_end": 162.0, "kind": "unknown"},
    ]


def test_annotate_answer_stop_status_distinguishes_self_reviewed_vs_real_degradation() -> None:
    cov = loop_runtime.empty_coverage(162.0)
    cov = loop_runtime.note_coverage(cov, tool="zoom", start_s=0.0, end_s=12.0, frames=24, fps=2.0)
    cov = loop_runtime.note_coverage(cov, tool="scan", start_s=12.0, end_s=161.06, frames=150, fps=1.0)

    # Case A: Single-model self-reviewed clean completion (no failed coverage, <=2s tail)
    ans_clean = {
        "text": {"zh": "视频 114.0-124.0s 未发生肢体接触。", "en": "No contact occurred at 114.0-124.0s."},
        "verified_claims": [{"claim_id": "c1"}],
        "unverified_claims": [],
        "evidence_coverage": {
            "watched_frames": 174,
            "observed_windows": [{"t_start": 0.0, "t_end": 12.0}],
            "coverage_map": cov,
            "unseen": loop_runtime.unseen(cov),
            "sufficient": False,
        },
    }
    dec_clean = StopDecision(
        status="partial",
        stop_reason="goal_closed_low_gain",
        reasons=(
            Reason(
                code="independent_review_unavailable",
                text=LocalizedText(zh="单模型同源复核", en="Single-model self-review"),
            ),
        ),
        verified_claim_ids=("c1",),
    )
    core._annotate_answer_stop_status(  # noqa: SLF001
        ans_clean,
        stop_status="partial",
        session_result=SimpleNamespace(stop_decision=dec_clean),
    )
    assert ans_clean["self_reviewed_only"] is True
    assert ans_clean["execution_degraded"] is False
    assert ans_clean["evidence_coverage"]["sufficient"] is True
    assert ans_clean["evidence_status"] == "sufficient"

    # Case B: Real operational degradation (budget limit reached + large unknown gap)
    cov_gap = loop_runtime.empty_coverage(162.0)
    cov_gap = loop_runtime.note_coverage(cov_gap, tool="scan", start_s=0.0, end_s=100.0, frames=100, fps=1.0)
    ans_deg = {
        "text": {"zh": "已检查前 100s。", "en": "Checked first 100s."},
        "verified_claims": [],
        "unverified_claims": [],
        "evidence_coverage": {
            "watched_frames": 100,
            "observed_windows": [{"t_start": 0.0, "t_end": 100.0}],
            "coverage_map": cov_gap,
            "unseen": loop_runtime.unseen(cov_gap),
            "sufficient": False,
        },
    }
    dec_deg = StopDecision(
        status="partial",
        stop_reason="goal_closed_low_gain",
        reasons=(
            Reason(
                code="budget_limit_reached",
                text=LocalizedText(zh="预算触顶", en="Budget limit reached"),
            ),
        ),
    )
    core._annotate_answer_stop_status(  # noqa: SLF001
        ans_deg,
        stop_status="partial",
        session_result=SimpleNamespace(stop_decision=dec_deg),
    )
    assert ans_deg["self_reviewed_only"] is False
    assert ans_deg["execution_degraded"] is True
    assert ans_deg["evidence_coverage"]["sufficient"] is False
    assert ans_deg["evidence_status"] == "insufficient"

    # Case C: partial_verified with rejected proposition must remain degraded
    ans_pv = {
        "text": {"zh": "部分验证", "en": "Partially verified"},
        "verified_claims": [{"claim_id": "c1"}],
        "unverified_claims": [{"claim_id": "c2"}],
        "evidence_coverage": {
            "watched_frames": 174,
            "coverage_map": cov,
            "unseen": loop_runtime.unseen(cov),
            "sufficient": False,
        },
    }
    dec_pv = StopDecision(
        status="partial_verified",
        stop_reason="goal_closed_low_gain",
        reasons=(
            Reason(
                code="verification_rejected",
                text=LocalizedText(zh="存在未通过命题", en="Rejected claim present"),
            ),
        ),
        verified_claim_ids=("c1",),
    )
    core._annotate_answer_stop_status(  # noqa: SLF001
        ans_pv,
        stop_status="partial_verified",
        session_result=SimpleNamespace(stop_decision=dec_pv),
    )
    assert ans_pv["self_reviewed_only"] is False
    assert ans_pv["execution_degraded"] is True
    # Visual timeline IS complete & non-truncated, so don't mislabel partial_verified as "Insufficient evidence"
    assert ans_pv["evidence_coverage"]["sufficient"] is True
    assert ans_pv["evidence_status"] == "sufficient"

    # Case D: partial_verified accompanied by budget exhaustion keeps insufficient evidence_status
    ans_pv_trunc = {
        "text": {"zh": "部分验证（受预算截断）", "en": "Partially verified (budget truncated)"},
        "verified_claims": [{"claim_id": "c1"}],
        "unverified_claims": [{"claim_id": "c2"}],
        "evidence_coverage": {
            "watched_frames": 174,
            "coverage_map": cov,
            "unseen": loop_runtime.unseen(cov),
            "sufficient": False,
        },
    }
    dec_pv_trunc = StopDecision(
        status="partial_verified",
        stop_reason="budget_exhausted",
        reasons=(
            Reason(
                code="budget_limit_reached",
                text=LocalizedText(zh="预算触顶", en="Budget limit reached"),
            ),
        ),
        verified_claim_ids=("c1",),
    )
    core._annotate_answer_stop_status(  # noqa: SLF001
        ans_pv_trunc,
        stop_status="partial_verified",
        session_result=SimpleNamespace(stop_decision=dec_pv_trunc),
    )
    assert ans_pv_trunc["execution_degraded"] is True
    assert ans_pv_trunc["evidence_coverage"]["sufficient"] is False
    assert ans_pv_trunc["evidence_status"] == "insufficient"


def test_reconcile_verified_answer_body_puts_business_conclusion_first() -> None:
    graph = _verified_graph(independent_verdict="unsupported")
    zh_body = "## 一、冲突研判结论\n\n两人仅在 114.0–124.0s 对峙，未见肢体冲突。"
    en_body = "## Assessment\n\nTwo individuals stood facing each other at 114.0-124.0s with no physical contact."
    answer = {"text": {"zh": zh_body, "en": en_body}, "limitations": []}
    core.reconcile_verified_answer_body(answer, graph, lang="zh")

    assert answer["text"]["zh"].startswith("## 一、冲突研判结论")
    assert answer["text"]["en"].startswith("## Assessment")
    assert answer["text"]["zh"].index("114.0–124.0s") < answer["text"]["zh"].index("【复核口径】")
    assert answer["text"]["en"].index("114.0-124.0s") < answer["text"]["en"].index("[Review provenance]")
    assert answer["review_provenance"]["independent_endorsement"] is False
    assert answer["independent_endorsement"] is False


def test_build_chat_payload_preserves_completed_execution_status_for_self_reviewed_only() -> None:
    payload_clean, _, _, _ = agent_api._build_chat_payload(  # noqa: SLF001
        {
            "status": "degraded",
            "answer": {
                "text": {"zh": "结论", "en": "Conclusion"},
                "execution_degraded": False,
                "self_reviewed_only": True,
            },
            "ladder": {"level": "A2"},
            "degradations": [],
        },
        requested_mode="auto",
        execution_status="completed",
    )
    assert payload_clean["execution_status"] == "completed"

    payload_deg, _, _, _ = agent_api._build_chat_payload(  # noqa: SLF001
        {
            "status": "degraded",
            "answer": {
                "text": {"zh": "部分完成", "en": "Partial"},
                "execution_degraded": True,
                "self_reviewed_only": False,
            },
            "ladder": {"level": "A2"},
            "degradations": [{"code": "timeout"}],
        },
        requested_mode="auto",
        execution_status="completed",
    )
    assert payload_deg["execution_status"] == "degraded"


def test_cards_js_and_chat_js_render_self_reviewed_badge_and_total_steps() -> None:
    cards_js = (REPO_ROOT / "web" / "app" / "cards.js").read_text(encoding="utf-8")
    assert '"card.selfReviewed": "单模型自审"' in cards_js
    assert '"card.selfReviewed": "Self-reviewed"' in cards_js
    assert "full.execution_degraded === false" in cards_js
    assert "full.evidence_status" in cards_js

    chat_js = (REPO_ROOT / "web" / "app" / "views" / "chat.js").read_text(encoding="utf-8")
    assert "tool_trace_total" in chat_js


def test_positive_scuffle_claims_in_whether_question_not_trapped_as_negative() -> None:
    from panoptes.agent.session import graph_builder

    q_violence = (
        "This is a 2 minute 42 second mall corridor security clip - can you tell me whether "
        "anyone is being assaulted or fighting, when it happens, and what exactly happens "
        "between the people involved?"
    )
    inferred = core._infer_session_claim_types(q_violence, video_count=1)  # noqa: SLF001
    assert inferred[0] == "temporal_localization"

    # When a prompt asks only "Is there any violence?", negative remains in contract,
    # AND single-model descriptive fallback policies exist for positive findings.
    contract = core._session_contract(  # noqa: SLF001
        investigation_id="inv_pos_053",
        tenant_id="t1",
        user_id="u1",
        text="Is there any violence in this clip?",
        lang="en",
        profile_id="prof_1",
        context={},
        videos=[{"id": "v1", "duration_s": 162.0}],
        independent_review_available=False,
    )
    by_type = {
        str(p.claim_type): bool(p.independent_verification_required)
        for p in contract.evidence_policy.claim_policies
    }
    assert by_type["negative"] is True
    assert by_type["temporal_localization"] is False
    assert by_type["scene_attribute"] is False

    assert graph_builder._refine_proposition_claim_type(  # noqa: SLF001
        "negative", "**~42.0–48.8 s** — a scuffle on the right-hand side of frame."
    ) == "temporal_localization"
    assert graph_builder._refine_proposition_claim_type(  # noqa: SLF001
        "negative", "**Yes — this is not a quiet corridor clip.** Multiple altercations occurred."
    ) == "scene_attribute"
    assert graph_builder._refine_proposition_claim_type(  # noqa: SLF001
        "negative", "No physical assault or fighting occurred in the clip."
    ) == "negative"
    assert graph_builder._refine_proposition_claim_type(  # noqa: SLF001
        "negative", "全片未发现人员打斗或碰撞。"
    ) == "negative"

