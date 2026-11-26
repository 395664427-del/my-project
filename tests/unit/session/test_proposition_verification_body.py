"""Phase C unit tests: proposition Claim splitting, policy consistency, and body-Claim reconciliation."""
from __future__ import annotations

import base64
from datetime import UTC, datetime
import hashlib
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np

from panoptes.agent import core
from panoptes.agent.harness import HarnessRuntime
from panoptes.agent.loop import runtime as loop_runtime
from panoptes.agent.session.contracts import LocalizedText, QuestionGraph, Reason
from panoptes.agent.session.graph_builder import (
    build_turn_evidence_graph,
    review_turn_evidence_graph,
)
from panoptes.agent.session.invocation import observation_envelope
from panoptes.agent.session.review_adjudication import (
    ReviewCandidate,
    adjudicate_candidate,
    adjudicate_candidate_no_verifier,
)
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import HypothesisSet, TraceRef, WorkingSet
from panoptes.agent.session.verify import ProducerIdentity, ReviewerIdentity
from panoptes.eval.investigation.score import ScoreInput
from panoptes.evidence.coverage import CoverageCube
from panoptes.evidence.graph import (
    ArtifactRef,
    Claim,
    Citation,
    CitationFrameRef,
    CitationLocator,
    CodecTimeBase,
    EvidenceGraph,
    EvidenceRef,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ROI,
    SourceFrameLocator,
    Window,
)
from panoptes.evidence.policies import policy_for

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tests.unit.session.test_working_set import _working_set  # noqa: E402


def _frame_b64_and_ref(color: tuple[int, int, int] = (40, 80, 200)) -> tuple[str, ArtifactRef]:
    img = np.zeros((24, 24, 3), dtype=np.uint8)
    img[:, :] = color
    ok, buf = cv2.imencode(".png", img)
    assert ok
    raw = buf.tobytes()
    digest = hashlib.sha256(raw).hexdigest()
    b64 = base64.b64encode(raw).decode("ascii")
    ref = ArtifactRef(artifact_id=f"art_{digest[:12]}", kind="frame_jpeg", sha256=digest)
    return b64, ref


def _obs(
    obs_id: str,
    *,
    t_start: float,
    t_end: float,
    text: str,
    frame_art: ArtifactRef,
) -> Observation:
    t_mid = t_start + 0.5
    p_idx = max(0, int(t_mid))
    src_frame = SourceFrameLocator(
        source_id="v_phasec",
        stream_index=0,
        timebase_id="tb_phasec",
        timebase_version="legacy",
        presentation_index=p_idx,
        decode_index=p_idx,
        pts_ticks=int(t_mid * 1000),
        codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
        source_start_pts_ticks=0,
        pts_time_s=t_mid,
        normalized_t_s=t_mid,
        frame_artifact_ref=frame_art,
        decode_status="decoded",
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    )
    return loop_runtime.observation_from_frames(
        investigation_id="inv_phasec",
        tenant_id="tenant_c",
        user_id="user_c",
        observation_id=obs_id,
        tool_invocation_id=f"call_{obs_id}",
        source_id="v_phasec",
        timebase_id="tb_phasec",
        timebase_version="legacy",
        window=Window(t_start=t_start, t_end=t_end, timebase_id="tb_phasec", timebase_version="legacy"),
        roi=loop_runtime.full_frame_roi(),
        modality="visual",
        method=loop_runtime.method_for_tool("scan", {"start_s": t_start, "end_s": t_end}),
        timestamps=[t_mid],
        decoded_frame_count=1,
        model_input_frame_count=1,
        semantic_success_frame_count=1,
        source_frames=[src_frame],
        frame_artifact_refs=[frame_art],
        observation_type="visual",
        semantic_status="succeeded",
        validity="valid",
        payload_fields={"tool": "scan", "observation": text},
        content_hash="sha256:" + "a" * 64,
    )


def _question_graph(status: str = "investigating") -> QuestionGraph:
    now = datetime.now(UTC)
    return QuestionGraph.model_validate({
        "question_graph_id": "qg_phasec",
        "investigation_id": "inv_phasec",
        "revision": 1,
        "as_of": now,
        "root_question_ids": ["q_turn_1"],
        "status": "open",
        "questions": [{
            "question_id": "q_turn_1",
            "parent_id": None,
            "requirement": "required",
            "status": status,
            "text": {"zh": "视频不同时间段发生了什么？", "en": "What happens across video windows?"},
            "acceptance_criteria": [{
                "criterion_id": "crit_1",
                "kind": "evidence",
                "description": {"zh": "需要证据", "en": "Need evidence"},
                "evidence_policy_ref": "043.claim-policy@1",
            }],
            "required_evidence": {
                "claim_types": ["scene_attribute"],
                "observation_kinds": ["visual"],
                "measurement_requirement": "not_applicable",
                "measurement_not_applicable_reason": {
                    "code": "descriptive_observation_sufficient",
                    "text": {"zh": "无需测量", "en": "No measurement required"},
                    "evidence_ids": [],
                },
                "min_independent_sources": 1,
            },
        }],
    })


def test_multi_sentence_reply_splits_into_scoped_proposition_claims_and_filters_meta() -> None:
    _, art1 = _frame_b64_and_ref((20, 40, 220))
    _, art2 = _frame_b64_and_ref((240, 240, 240))
    obs1 = _obs("obs_w1", t_start=0.0, t_end=4.0, text="red sedan enters lane", frame_art=art1)
    obs2 = _obs("obs_w2", t_start=10.0, t_end=14.0, text="white bicycle crosses street", frame_art=art2)
    answer_text = (
        "1. 在 1.5s 时有一辆红色轿车进入车道。\n"
        "2. 在 11.5s 时有一辆白色自行车穿过道路。\n"
        "未看/取证失败区间：14.0–30.0s；这些区间不能当作“没有”。"
    )
    graph = build_turn_evidence_graph(
        investigation_id="inv_phasec",
        tenant_id="tenant_c",
        user_id="user_c",
        policy_version="043.claim-policy@1",
        question_graph=_question_graph(),
        envelopes=[observation_envelope(obs1), observation_envelope(obs2)],
        answer_text=answer_text,
    )
    assert len(graph.claims) == 2
    assert len(graph.citations) == 2
    assert len(graph.verifications) == 2
    assert graph.claims[0].claim_id.endswith("_p0")
    assert graph.claims[1].claim_id.endswith("_p1")
    # Decimals inside 1.5s / 11.5s stay intact while propositions scope strictly to matching windows.
    assert "1.5s" in graph.claims[0].statement.zh
    assert "11.5s" in graph.claims[1].statement.zh
    assert graph.claims[0].evidence_ids == ["obs_w1"]
    assert graph.claims[1].evidence_ids == ["obs_w2"]
    assert [ref.id for ref in graph.citations[0].evidence_refs] == ["obs_w1"]
    assert [ref.id for ref in graph.citations[1].evidence_refs] == ["obs_w2"]
    assert graph.claims[0].evidence_policy.policy_ref == "043.claim-policy.scene_attribute@1"


def test_partial_proposition_rejection_keeps_question_open_and_isolates_failed_body_claim(tmp_path) -> None:
    b64_1, art1 = _frame_b64_and_ref((20, 40, 220))
    b64_2, art2 = _frame_b64_and_ref((240, 240, 240))
    obs1 = _obs("obs_w1", t_start=0.0, t_end=4.0, text="red sedan enters lane", frame_art=art1)
    obs2 = _obs("obs_w2", t_start=10.0, t_end=14.0, text="empty sidewalk without ambulance", frame_art=art2)
    qg = _question_graph(status="investigating")
    cube = CoverageCube(coverage_cube_id="cc_phasec", investigation_id="inv_phasec")
    cube.commit(obs1, coverage_id="cov_w1", question_id="q_turn_1", partition="sampled")
    cube.commit(obs2, coverage_id="cov_w2", question_id="q_turn_1", partition="sampled")

    graph = build_turn_evidence_graph(
        investigation_id="inv_phasec",
        tenant_id="tenant_c",
        user_id="user_c",
        policy_version="043.claim-policy@1",
        question_graph=qg,
        envelopes=[observation_envelope(obs1), observation_envelope(obs2)],
        answer_text="在 0.0-4.0s 出现红色轿车。在 10.0-14.0s 出现白色救护车。",
    )
    assert len(graph.claims) == 2

    def _judge(req: dict[str, Any]) -> dict[str, Any]:
        stmt = str(req.get("claim", {}).get("statement", {}).get("zh") or "")
        verdict = "supported" if "红色轿车" in stmt else "unsupported"
        return {
            "aspects": {"occurrence": {"content": verdict, "reasoning": verdict}},
            "reason": {"zh": "核对画面结论", "en": "Checked visual frames"},
        }

    reviewed, adjudications = review_turn_evidence_graph(
        graph,
        tenant_id="tenant_c",
        user_id="user_c",
        producer=ProducerIdentity(
            provider_id="p",
            model_id="model-fast",
            prompt_id="a@1",
            context_hash="sha256:" + "a" * 64,
            method_id="react",
        ),
        reviewer=ReviewerIdentity(
            kind="model",
            reviewer_id="verifier:model-strong",
            provider_id="p",
            model_id="model-strong",
            prompt_id="v@1",
            context_hash="sha256:" + "c" * 64,
            method_id="mm",
            basis="different_model",
        ),
        judge=_judge,
        coverage_cube=cube,
        raw_payloads={
            "obs_w1": {"frames": [b64_1], "observation": "red sedan"},
            "obs_w2": {"frames": [b64_2], "observation": "empty sidewalk"},
        },
    )
    assert reviewed is not None and len(adjudications) == 2
    assert adjudications[0].body_eligible is True
    assert adjudications[1].body_eligible is False

    # Aggregate subquestion closing MUST keep q_turn_1 open if ANY proposition failed!
    base_ws = _working_set()
    ws = base_ws.model_copy(update={
        "investigation_id": "inv_phasec",
        "tenant_id": "tenant_c",
        "user_id": "user_c",
        "question_graph": qg,
        "hypothesis_set": HypothesisSet(
            hypothesis_set_id="hs_phasec",
            investigation_id="inv_phasec",
            revision=1,
            as_of=datetime.now(UTC),
            status="settled",
            hypotheses=(),
        ),
    })
    from panoptes.agent.session.budget import BudgetLedger

    fake_wrapper = SimpleNamespace(
        db=None,
        tenant_id="tenant_c",
        user_id="user_c",
        trace_id="trc_phasec",
        run_id="run_phasec",
        turn_id="turn_phasec",
        investigation_id="inv_phasec",
        tools={},
        ledger=BudgetLedger("inv_phasec", budget_ledger_id="bl_phasec", limits={}),
        revision_provider=lambda: 1,
    )
    adapter = SessionRuntimeAdapter(
        HarnessRuntime(SimpleNamespace(
            agent_runtime="openjiuwen",
            agent_concurrency=1,
            agent_verify_ssl=False,
        )),
        invocations=fake_wrapper,
        working_set=ws,
    )
    adapter._satisfy_questions_from_review(adjudications)
    assert adapter.working_set.question_graph.questions[0].status == "investigating"
    assert "question_graph" not in adapter._runtime_updates

    # Reply body reconciliation MUST exclude the failed proposition from verified body text.
    answer = {
        "text": {
            "zh": "在 0.0-4.0s 出现红色轿车。在 10.0-14.0s 出现白色救护车。",
            "en": "A red sedan appears in 0.0-4.0s. A white ambulance appears in 10.0-14.0s.",
        },
        "limitations": [],
    }
    core.reconcile_verified_answer_body(answer, reviewed, lang="zh")
    assert answer["body_reconciled"] is True
    assert len(answer["verified_claims"]) == 1
    assert len(answer["unverified_claims"]) == 1
    assert "红色轿车" in answer["verified_claims"][0]["statement"]["zh"]
    assert "白色救护车" in answer["unverified_claims"][0]["statement"]["zh"]
    verified_section, blocked_marker, blocked_section = answer["text"]["zh"].partition(
        "【未通过独立复核／待补证项（不作已验证结论）】"
    )
    assert blocked_marker
    assert "红色轿车" in verified_section
    assert "白色救护车" not in verified_section
    assert "白色救护车" in blocked_section


def test_rich_markdown_single_model_reconcile_isolates_only_substantive_rejection() -> None:
    """When verified_claims is empty under single-model review, keep rich markdown body once
    and isolate only substantive formal/content/reasoning rejections instead of duplicating
    every unreviewed sentence or broken bold wrapper below the body.
    """
    _, art = _frame_b64_and_ref((30, 30, 30))
    obs = _obs("obs_md", t_start=0.0, t_end=12.0, text="black suv and gray suv collide", frame_art=art)
    rich_zh = (
        "## 一、核心结论\n\n"
        "- **结论**：视频记录到一起两车碰撞事故。\n"
        "- **两车来向**：黑色SUV横向变道撞上直行灰色SUV。\n\n"
        "## 二、时间线\n\n"
        "| 时段 | 状态 |\n|---|---|\n| 0–8s | 接近 |\n\n"
        "时间线补充：两车碰撞后停驻在斑马线区域。"
    )
    graph = build_turn_evidence_graph(
        investigation_id="inv_phasec",
        tenant_id="tenant_c",
        user_id="user_c",
        policy_version="043.claim-policy@1",
        question_graph=_question_graph(),
        envelopes=[observation_envelope(obs)],
        answer_text=rich_zh,
    )
    claims = list(graph.claims)
    assert len(claims) >= 2
    verifs: list[dict[str, Any]] = []
    updated_claims: list[Claim] = []
    for idx, claim in enumerate(claims):
        vid = f"ver_md_{idx}"
        content_verdict = "unsupported" if idx == 1 else "supported"
        verifs.append({
            "verification_id": vid,
            "claim_id": claim.claim_id,
            "layers": {
                "formal": {"execution_status": "performed", "verdict": "supported"},
                "content": {"execution_status": "performed", "verdict": content_verdict},
                "reasoning": {"execution_status": "performed", "verdict": "supported"},
                "independent": {"execution_status": "skipped", "verdict": "not_independent"},
            },
        })
        reason_zh = "部分观察方向不一致" if idx == 1 else "同模型不构成独立证据"
        updated_claims.append(claim.model_copy(update={
            "status": "unreviewed",
            "body_eligible": False,
            "verification_ids": [vid],
            "correction": {
                "reason": {"zh": reason_zh, "en": reason_zh},
                "corrected_by": "verifier",
                "corrected_at": datetime.now(UTC).isoformat(),
            },
        }))
    patched = graph.model_copy(update={"claims": updated_claims, "verifications": verifs})
    answer = {"text": {"zh": rich_zh, "en": rich_zh}, "limitations": []}
    core.reconcile_verified_answer_body(answer, patched, lang="zh")
    verified_section, marker, blocked_section = answer["text"]["zh"].partition(
        "【未通过独立复核／待补证项（不作已验证结论）】"
    )
    assert marker
    assert "## 二、时间线" in verified_section
    assert "部分观察方向不一致" in blocked_section
    assert "时间线" not in blocked_section
    assert "视频记录到一起两车碰撞事故" not in blocked_section


def test_rich_markdown_single_model_same_model_only_does_not_duplicate_body() -> None:
    """When all propositions pass formal/content/reasoning and only lack independent-model
    review under single-model config, rich markdown body must not be duplicated verbatim.
    """
    _, art = _frame_b64_and_ref((30, 30, 30))
    obs = _obs("obs_md2", t_start=0.0, t_end=12.0, text="black suv and gray suv collide", frame_art=art)
    rich_zh = (
        "## 一、核心结论\n\n"
        "- **结论**：视频记录到一起两车碰撞事故。\n\n"
        "## 二、时间线\n\n"
        "| 时段 | 状态 |\n|---|---|\n| 0–8s | 接近 |\n\n"
        "时间线补充：两车碰撞后停驻在斑马线区域。"
    )
    graph = build_turn_evidence_graph(
        investigation_id="inv_phasec",
        tenant_id="tenant_c",
        user_id="user_c",
        policy_version="043.claim-policy@1",
        question_graph=_question_graph(),
        envelopes=[observation_envelope(obs)],
        answer_text=rich_zh,
    )
    claims = list(graph.claims)
    verifs: list[dict[str, Any]] = []
    updated_claims: list[Claim] = []
    for idx, claim in enumerate(claims):
        vid = f"ver_sm_{idx}"
        verifs.append({
            "verification_id": vid,
            "claim_id": claim.claim_id,
            "layers": {
                "formal": {"execution_status": "performed", "verdict": "supported"},
                "content": {"execution_status": "performed", "verdict": "supported"},
                "reasoning": {"execution_status": "performed", "verdict": "supported"},
                "independent": {"execution_status": "performed", "verdict": "not_independent"},
            },
        })
        updated_claims.append(claim.model_copy(update={
            "status": "unreviewed",
            "body_eligible": False,
            "verification_ids": [vid],
        }))
    patched = graph.model_copy(update={"claims": updated_claims, "verifications": verifs})
    answer = {"text": {"zh": rich_zh, "en": rich_zh}, "limitations": []}
    core.reconcile_verified_answer_body(answer, patched, lang="zh")
    assert answer["text"]["zh"] == rich_zh
    assert "未通过独立复核" not in answer["text"]["zh"]
    assert answer["limitations"]


def test_verification_policy_consistency_across_core_builder_and_adjudication() -> None:
    videos = [{
        "id": "v_pol",
        "duration_s": 12.0,
        "codec": "h264",
        "fps": 25.0,
        "width": 1280,
        "height": 720,
    }]
    contract = core._session_contract(
        investigation_id="inv_pol",
        tenant_id="tenant_p",
        user_id="user_p",
        text="画面里谁拿着包裹？",
        lang="zh",
        profile_id="prof_1",
        context={},
        videos=videos,
    )
    qg = core._session_graph(contract)
    assert contract.evidence_policy.policy_id == "043.claim-policy@1"
    cp = contract.evidence_policy.claim_policies[0]
    assert cp.claim_type == "holding_handover"
    assert cp.policy_ref == "043.claim-policy.holding_handover@1"
    assert cp.independent_verification_required is True
    assert tuple(qg.questions[0].required_evidence.claim_types) == ("holding_handover",)

    # Default scene_attribute aligns cleanly across contract, question, and policies.py
    contract2 = core._session_contract(
        investigation_id="inv_pol2",
        tenant_id="tenant_p",
        user_id="user_p",
        text="走廊里有什么灯？",
        lang="zh",
        profile_id="prof_1",
        context={},
        videos=videos,
    )
    qg2 = core._session_graph(contract2)
    assert contract2.evidence_policy.claim_policies[0].policy_ref == "043.claim-policy.scene_attribute@1"
    assert contract2.evidence_policy.claim_policies[0].independent_verification_required is True
    assert tuple(qg2.questions[0].required_evidence.claim_types) == ("scene_attribute",)

    # adjudicate_candidate & adjudicate_candidate_no_verifier MUST respect explicit independent_required=False
    # while defaulting to independent_required=True when unspecified.
    b64, art = _frame_b64_and_ref()
    obs = _obs("obs_pol", t_start=0.0, t_end=3.0, text="corridor light on", frame_art=art)
    graph = build_turn_evidence_graph(
        investigation_id="inv_phasec",
        tenant_id="tenant_c",
        user_id="user_c",
        policy_version="043.claim-policy@1",
        question_graph=_question_graph(status="investigating"),
        envelopes=[observation_envelope(obs)],
        answer_text="走廊照明灯开启。",
    )
    claim = graph.claims[0]
    citation = graph.citations[0]
    from panoptes.agent.session.graph_builder import _TurnScopedEvidenceResolver

    cube = CoverageCube(coverage_cube_id="cc_pol", investigation_id="inv_phasec")
    cube.commit(obs, coverage_id="cov_pol", question_id="q_turn_1", partition="sampled")
    resolver = _TurnScopedEvidenceResolver(
        tenant_id="tenant_c",
        user_id="user_c",
        graph=graph,
        coverage_cube=cube,
        raw_payloads={"obs_pol": {"frames": [b64], "observation": "corridor light on"}},
    )
    same_prod = ProducerIdentity(
        provider_id="p", model_id="same-model", prompt_id="a@1",
        context_hash="sha256:" + "a" * 64, method_id="react",
    )
    same_rev = ReviewerIdentity(
        kind="model", reviewer_id="verifier:same-model", provider_id="p", model_id="same-model",
        prompt_id="a@1", context_hash="sha256:" + "a" * 64, method_id="react", basis="same_model_same_context",
    )
    score = ScoreInput(
        case_answerability="answerable", expected_resolution="answer",
        run_status="completed", answer_correctness="correct", final_decision="answered",
        semantic_correct=True, evidence_accessible=None, evidence_supports_claim=None,
        trace_valid=True, reasoning_valid=True, required_subgoals_closed=False,
        delivery_complete=True, scope_overclaim=False, independent_run=False,
    )
    cand = ReviewCandidate(claim=claim, score=score, strict_success_candidate=True)

    def ok_judge(_req: Any) -> dict[str, Any]:
        return {
            "aspects": {"occurrence": {"content": "supported", "reasoning": "supported"}},
            "reason": {"zh": "ok", "en": "ok"},
        }
    blocked_default = adjudicate_candidate(
        cand, tenant_id="tenant_c", user_id="user_c",
        evidence_resolver=resolver, citation_resolver=resolver, citations=[citation],
        expected_media_hashes={"v_phasec": "a" * 64}, producer=same_prod, reviewer=same_rev,
        judge=ok_judge, checked_at=datetime.now(UTC),
    )
    assert blocked_default.body_eligible is False
    assert any(r.code == "not_independent" for r in blocked_default.reopens)

    allowed_override = adjudicate_candidate(
        cand, tenant_id="tenant_c", user_id="user_c",
        evidence_resolver=resolver, citation_resolver=resolver, citations=[citation],
        expected_media_hashes={"v_phasec": "a" * 64}, producer=same_prod, reviewer=same_rev,
        judge=ok_judge, checked_at=datetime.now(UTC), independent_required=False,
    )
    assert allowed_override.body_eligible is True
    assert allowed_override.reopens == ()

    no_ver = adjudicate_candidate_no_verifier(
        cand, tenant_id="tenant_c", user_id="user_c",
        evidence_resolver=resolver, citation_resolver=resolver, citations=[citation],
        expected_media_hashes={"v_phasec": "a" * 64}, producer=same_prod, reviewer=same_rev,
        checked_at=datetime.now(UTC), independent_required=False,
    )
    assert not any(r.code == "not_independent" for r in no_ver.reopens)


def test_reconcile_deduplicates_identical_unverified_statements() -> None:
    from types import SimpleNamespace
    from panoptes.agent.core import reconcile_verified_answer_body

    claims = [
        SimpleNamespace(
            claim_id=f"clm_dup_{i}",
            question_ids=[f"q_turn_{i}"],
            statement=SimpleNamespace(zh="同一句待补证描述", en="Same unverified sentence"),
            status="unreviewed",
            lifecycle_state="active",
            body_eligible=False,
            evidence_ids=["obs_1"],
            citation_ids=[],
            verification_ids=["ver_1"],
            correction=None,
        )
        for i in range(3)
    ]
    graph = SimpleNamespace(
        claims=claims,
        head_claim_ids=[c.claim_id for c in claims],
        verifications=[{
            "verification_id": "ver_1",
            "formal": {"execution_status": "performed", "verdict": "unsupported"},
        }],
    )
    ans = {"text": {"zh": "## 核心结论\n测试", "en": "## Conclusion\nTest"}}
    reconcile_verified_answer_body(ans, graph, lang="zh")
    assert ans["text"]["zh"].count("同一句待补证描述") == 1
    assert ans["text"]["en"].count("Same unverified sentence") == 1


def test_split_sentences_preserves_numbered_bold_items() -> None:
    from panoptes.agent.session.graph_builder import _split_sentences

    clauses = _split_sentences("**1. 是否发生交通事故：是。** 11.5s 发生碰撞。\n**2. 两车来向：** 黑车从右侧来。")
    assert not any(c.strip() in {"**1.", "**2.", "**"} for c in clauses), clauses
    assert any("1. 是否发生交通事故：是。" in c for c in clauses), clauses


def test_decompose_propositions_skips_hr_and_never_glues_tail_sections() -> None:
    from panoptes.agent.session.graph_builder import _decompose_propositions, _split_sentences

    long_md = (
        "## 一、核心结论\n"
        "第一句 1.0s。\n第二句 3.0s。\n第三句 5.0s。\n第四句 7.0s。\n"
        "第五句 9.0s。\n第六句 11.5s 发生碰撞。\n---\n## 二、详细证据\n"
        "第七句 13.0s。\n第八句 15.0s。\n第九句 17.0s。"
    )
    clauses = _split_sentences(long_md)
    assert "---" not in clauses
    props = _decompose_propositions(long_md, [])
    assert len(props) <= 6
    assert all("---" not in prop and "第九句" not in prop for prop, _, _ in props), props
