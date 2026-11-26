"""051 T019/L4：证据驱动综合 + 诚实非独立呈现的离线机制测试。

根因（阶段1诊断，var/platform.db SC-006 实证）：
- A（主导）：同模型部署（fast==strong）下 independent 层永远 not_independent，
  而会话契约对所有 claim_type 硬编码 independent_verification_required=True →
  三层 supported 的命题仍 body_eligible=False → body_claim_missing 必降级。
- B（次要）：wrap-up 只在 text 为空时触发；资源截断时最后一条工具前导语
  （"我先用全片动线雷达…"）非空 → 成为整轮"答案"。

修复（lead 批准 A1+保守触发）：
- 单模型部署对描述类 claim_type 设 independent_verification_required=False；
  independent 层事实保持 unsupported，绝不宣称独立背书；reconcile 强制显眼双语披露；
  stop 加 independent_review_unavailable finding，状态保持 partial/partial_verified。
- 综合泛化：空文本/资源截断/无观察引用触发，从已采观察全文 digest（+重入已验证命题）
  综合，成本经 L0.2 同款 041 synthetic invocation 入账（capability 区分 synthesis）。

全部离线：真实 SQLite + 041 writer + BudgetLedger + StopPolicy + 确定性 judge 替身，
不调真实模型/网关。折叠→矛盾率的真实网关消融标 pending_real_gateway（lead 协调）；
因果未消融证实前不宣称"折叠导致矛盾"。
"""
from __future__ import annotations

import threading
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent import core, run_events
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.graph_builder import (
    build_turn_evidence_graph,
    review_turn_evidence_graph,
)
from panoptes.agent.session.invocation import ToolInvocationWrapper, observation_envelope
from panoptes.agent.session.main_loop_accounting import (
    MAIN_LOOP_CAPABILITY_ID,
    SYNTHESIS_CAPABILITY_ID,
)
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.stop import StopPolicy
from panoptes.agent.session.verify import ProducerIdentity, ReviewerIdentity
from panoptes.evidence.coverage import CoverageCube
from panoptes.llm.client import LLMClient
from panoptes.platform.db import Database

from tests.unit.session import test_stop_policy as stop_fixtures
from tests.unit.session.test_main_loop_accounting_051 import (
    _ledger,
    _tool_cost_event,
    _wrapper,
)
from tests.unit.session.test_proposition_verification_body import (
    _frame_b64_and_ref,
    _obs,
    _question_graph,
)

T = "tenant_051"
U = "user_051"
INV = "inv_051_l4"
TURN = "turn_051_l4"
TRACE = "trc_051_l4"
RUN = "run_051_l4"


# --------------------------------------------------------------------- fixtures


def _videos() -> list[dict]:
    return [{
        "id": "v_l4", "duration_s": 12.0, "codec": "h264",
        "fps": 25.0, "width": 1280, "height": 720,
    }]


def _contract(text: str, *, independent_review_available: bool):
    return core._session_contract(
        investigation_id=INV, tenant_id=T, user_id=U,
        text=text, lang="zh", profile_id="prof_l4", context={},
        videos=_videos(),
        independent_review_available=independent_review_available,
    )


def _policy_by_type(contract) -> dict[str, bool]:
    return {
        cp.claim_type: cp.independent_verification_required
        for cp in contract.evidence_policy.claim_policies
    }


def _same_model_identities() -> tuple[ProducerIdentity, ReviewerIdentity]:
    producer = ProducerIdentity(
        provider_id="p", model_id="same-model", prompt_id="session.react@1",
        context_hash="sha256:" + "a" * 64, method_id="session.react.turn",
    )
    reviewer = ReviewerIdentity(
        kind="model", reviewer_id="verifier:same-model", provider_id="p",
        model_id="same-model", prompt_id="verifier@1",
        context_hash="sha256:" + "a" * 64,
        method_id="session.content_review.multimodal",
        basis="same_model_same_context",
    )
    return producer, reviewer


def _graph_with_obs(answer_text: str):
    b64, art = _frame_b64_and_ref()
    obs = _obs("obs_l4", t_start=0.0, t_end=6.0, text="two people pushing each other", frame_art=art)
    graph = build_turn_evidence_graph(
        investigation_id="inv_phasec", tenant_id="tenant_c", user_id="user_c",
        policy_version="043.claim-policy@1",
        question_graph=_question_graph(),
        envelopes=[observation_envelope(obs)],
        answer_text=answer_text,
    )
    cube = CoverageCube(coverage_cube_id="cc_l4", investigation_id="inv_phasec")
    cube.commit(obs, coverage_id="cov_l4", question_id="q_turn_1", partition="sampled")
    payloads = {"obs_l4": {"frames": [b64], "observation": "two people pushing each other"}}
    return graph, cube, payloads


def _ok_judge(_ctx: Any) -> dict[str, Any]:
    return {
        "aspects": {"occurrence": {"content": "supported", "reasoning": "supported"}},
        "reason": {"zh": "像素与命题一致。", "en": "Pixels match the proposition."},
    }


def _reject_judge(_ctx: Any) -> dict[str, Any]:
    return {
        "aspects": {"occurrence": {"content": "unsupported", "reasoning": "unsupported"}},
        "reason": {"zh": "像素不支持该命题。", "en": "Pixels do not support the proposition."},
    }


def _review(graph, cube, payloads, *, judge, policy):
    producer, reviewer = _same_model_identities()
    reviewed, results = review_turn_evidence_graph(
        graph, tenant_id="tenant_c", user_id="user_c",
        producer=producer, reviewer=reviewer, judge=judge,
        coverage_cube=cube, raw_payloads=payloads,
        expected_media_hashes={"v_phasec": "a" * 64},
        evidence_policy=policy,
    )
    return reviewed, results


def _session_policy(independent_required: bool) -> dict:
    return {
        "claim_policies": [{
            "claim_type": "scene_attribute",
            "independent_verification_required": independent_required,
        }],
    }


# ------------------------------------------------------- A1: contract policy


@pytest.mark.parametrize("text,ctype", [
    ("画面里有什么？", "scene_attribute"),
    ("画面里有多少人？", "unique_entity_count"),
    ("谁拿着包裹？", "holding_handover"),
    ("碰撞是什么时候发生的？", "temporal_localization"),
])
def test_single_model_contract_exempts_descriptive_types(text: str, ctype: str) -> None:
    flags = _policy_by_type(_contract(text, independent_review_available=False))
    assert flags[ctype] is False


@pytest.mark.parametrize("text,ctype", [
    ("有没有发生碰撞？", "negative"),
    ("为什么会碰撞？", "mechanism"),
])
def test_single_model_contract_keeps_strong_types_independent(text: str, ctype: str) -> None:
    flags = _policy_by_type(_contract(text, independent_review_available=False))
    assert flags[ctype] is True


def test_multi_model_deployment_policy_is_unchanged() -> None:
    for text in ("画面里有什么？", "画面里有多少人？", "有没有发生碰撞？", "为什么会碰撞？"):
        flags = _policy_by_type(_contract(text, independent_review_available=True))
        assert all(flags.values()) is True
    # Default (no deployment fact supplied) keeps the historical strict policy.
    default = core._session_contract(
        investigation_id=INV, tenant_id=T, user_id=U,
        text="画面里有多少人？", lang="zh", profile_id="prof_l4",
        context={}, videos=_videos(),
    )
    assert all(_policy_by_type(default).values()) is True


def test_independent_review_available_requires_distinct_models() -> None:
    assert core._independent_review_available(SimpleNamespace(fast_model="a", strong_model="b")) is True
    assert core._independent_review_available(SimpleNamespace(fast_model="a", strong_model="a")) is False
    assert core._independent_review_available(SimpleNamespace(fast_model="a", strong_model="")) is False
    assert core._independent_review_available(None) is False


# ------------------------------------------- A1: adjudication honesty boundaries


def test_same_model_supported_claims_enter_body_but_never_confirmed() -> None:
    graph, cube, payloads = _graph_with_obs("0.0–6.0s 两人互相推搡。")
    reviewed, results = _review(
        graph, cube, payloads, judge=_ok_judge, policy=_session_policy(False),
    )
    assert results and all(r.body_eligible for r in results)
    heads = [c for c in reviewed.claims if c.claim_id in set(reviewed.head_claim_ids)]
    assert heads
    for claim in heads:
        assert claim.body_eligible is True
        # Supported review never auto-confirms (Constitution V).
        assert claim.status == "suspected"
        assert claim.correction is not None
        reason_zh = claim.correction.reason.zh
        assert "未获得独立复核背书" in reason_zh
        assert "独立性分面复核支持" not in reason_zh
    # The independence FACT is preserved: performed + unsupported, same-model basis.
    for record in reviewed.verifications:
        ind = record.get("independent") or {}
        if ind.get("execution_status") == "performed":
            assert ind.get("verdict") == "unsupported"
            assert (ind.get("independence") or {}).get("status") == "not_independent"
            assert (ind.get("independence") or {}).get("basis") == "same_model_same_context"


def test_same_model_with_independence_required_still_blocks_body() -> None:
    graph, cube, payloads = _graph_with_obs("0.0–6.0s 两人互相推搡。")
    reviewed, results = _review(
        graph, cube, payloads, judge=_ok_judge, policy=_session_policy(True),
    )
    assert results
    for result in results:
        assert result.body_eligible is False
        assert any(r.code == "not_independent" for r in result.reopens)
    heads = [c for c in reviewed.claims if c.claim_id in set(reviewed.head_claim_ids)]
    assert all(c.body_eligible is False for c in heads)


def test_content_unsupported_is_rejected_even_under_non_independent_policy() -> None:
    graph, cube, payloads = _graph_with_obs("0.0–6.0s 两人互相推搡。")
    reviewed, results = _review(
        graph, cube, payloads, judge=_reject_judge, policy=_session_policy(False),
    )
    assert results
    for result in results:
        assert result.body_eligible is False
        assert result.verification.record["content"]["verdict"] == "unsupported"
        assert any(r.code.startswith("content_unsupported") for r in result.reopens)
    heads = [c for c in reviewed.claims if c.claim_id in set(reviewed.head_claim_ids)]
    assert all(c.body_eligible is False and c.status == "unreviewed" for c in heads)


def test_no_verifier_path_never_fabricates_body_eligibility() -> None:
    graph, cube, payloads = _graph_with_obs("0.0–6.0s 两人互相推搡。")
    reviewed, results = _review(
        graph, cube, payloads, judge=None, policy=_session_policy(False),
    )
    assert results
    for result in results:
        assert result.body_eligible is False
    heads = [c for c in reviewed.claims if c.claim_id in set(reviewed.head_claim_ids)]
    assert all(c.body_eligible is False for c in heads)


# ------------------------------------------------- A1: reconcile disclosure


def _verified_graph(*, independent_verdict: str) -> Any:
    """One body-eligible head claim with a full four-layer verification record."""
    graph, _cube, _payloads = _graph_with_obs("0.0–6.0s 两人互相推搡。")
    claim = graph.claims[0]
    performed = {"execution_status": "performed", "verdict": "supported"}
    independence = {
        "status": "independent" if independent_verdict == "supported" else "not_independent",
        "basis": "different_model" if independent_verdict == "supported" else "same_model_same_context",
        "context_hash": None,
    }
    record = {
        "verification_id": claim.verification_ids[0],
        "claim_id": claim.claim_id,
        "formal": dict(performed), "content": dict(performed), "reasoning": dict(performed),
        "independent": {
            "execution_status": "performed",
            "verdict": independent_verdict,
            "independence": independence,
        },
    }
    updated = claim.model_copy(update={"body_eligible": True, "status": "suspected"})
    return graph.model_copy(update={
        "claims": [updated],
        "head_claim_ids": [updated.claim_id],
        "verifications": [record],
    })


def test_reconcile_discloses_non_independent_review_prominently_and_bilingually() -> None:
    graph = _verified_graph(independent_verdict="unsupported")
    answer = {"text": {"zh": "结论：两人互相推搡。", "en": "Conclusion: two people pushing."}, "limitations": []}
    core.reconcile_verified_answer_body(answer, graph, lang="zh")
    assert answer["verified_claims"]
    assert answer["independent_endorsement"] is False
    # 053 FR-005: Business conclusion MUST come first; disclosure lives in structured metadata and footer.
    assert answer["text"]["zh"].startswith("结论：两人互相推搡。")
    assert answer["text"]["en"].startswith("Conclusion: two people pushing.")
    assert "【复核口径】" in answer["text"]["zh"]
    assert "[Review provenance]" in answer["text"]["en"]
    assert "不构成独立背书" in answer["text"]["zh"] or "未获得独立模型背书" in answer["text"]["zh"]
    assert "no independent" in answer["text"]["en"].lower()
    assert answer["review_provenance"]["independent_endorsement"] is False
    assert answer["review_provenance"]["mode"] == "self_reviewed_same_model"
    # Bilingual limitation pair (Constitution IV).
    assert any("不构成独立背书" in str(item) for item in answer["limitations"])
    assert any("not an independent endorsement" in str(item) for item in answer["limitations"])


def test_reconcile_does_not_disclose_when_independently_supported() -> None:
    graph = _verified_graph(independent_verdict="supported")
    answer = {"text": {"zh": "结论：两人互相推搡。", "en": "Conclusion: two people pushing."}, "limitations": []}
    core.reconcile_verified_answer_body(answer, graph, lang="zh")
    assert answer["verified_claims"]
    assert answer["text"]["zh"] == "结论：两人互相推搡。"
    assert "independent_endorsement" not in answer
    assert answer["limitations"] == []


def test_reconcile_disclosure_survives_early_return_paths() -> None:
    # All claims verified (no unverified list) still attaches footer disclosure and provenance,
    # while preserving the business headline at the very top.
    graph = _verified_graph(independent_verdict="unsupported")
    answer = {"text": {"zh": "## 核心结论\n两人互相推搡。", "en": "## Conclusion\nPushing."}, "limitations": []}
    core.reconcile_verified_answer_body(answer, graph, lang="zh")
    assert answer["unverified_claims"] == []
    assert answer["text"]["zh"].startswith("## 核心结论\n两人互相推搡。")
    assert answer["text"]["en"].startswith("## Conclusion\nPushing.")
    assert "【复核口径】" in answer["text"]["zh"]
    assert "[Review provenance]" in answer["text"]["en"]
    assert answer["review_provenance"]["independent_endorsement"] is False


# --------------------------------------------- A1: stop finding honesty gate


def _independent_verification(verdict: str) -> list[dict]:
    rows = stop_fixtures._verification()
    layer = stop_fixtures._layer(performed=True, verdict=verdict)
    layer["independence"] = {
        "status": "independent" if verdict == "supported" else "not_independent",
        "basis": "different_model" if verdict == "supported" else "same_model_same_context",
        "context_hash": None,
    }
    rows[0]["independent"] = layer
    return rows


def test_stop_non_independent_review_is_partial_never_answered() -> None:
    inputs = stop_fixtures._inputs()
    inputs["evidence_graph"] = stop_fixtures._evidence_graph(
        verifications=_independent_verification("unsupported"),
    )
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert decision.answered is False
    assert "independent_review_unavailable" in decision.reason_codes
    assert "body_claim_missing" not in decision.reason_codes
    # Not a claim rejection: no reopen is demanded for a deployment fact.
    assert decision.reopen_question_ids == ()
    reason = next(r for r in decision.reasons if r.code == "independent_review_unavailable")
    assert reason.text.zh and reason.text.en


def test_stop_independent_supported_still_answers() -> None:
    inputs = stop_fixtures._inputs()
    inputs["evidence_graph"] = stop_fixtures._evidence_graph(
        verifications=_independent_verification("supported"),
    )
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "answered"
    assert "independent_review_unavailable" not in decision.reason_codes


def test_stop_not_performed_independence_keeps_legacy_behavior() -> None:
    # Existing fixtures (independent not_performed) must not gain the new finding.
    decision = StopPolicy().evaluate(**stop_fixtures._inputs())
    assert decision.status == "answered"
    assert "independent_review_unavailable" not in decision.reason_codes


def test_stop_partial_verified_granularity_with_non_independent_review() -> None:
    inputs = stop_fixtures._inputs()
    graph = stop_fixtures._evidence_graph(verifications=_independent_verification("unsupported"))
    inputs["evidence_graph"] = stop_fixtures._add_proposition(graph, "clm_2", unsupported_layer="content")
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial_verified"
    assert decision.verified_claim_ids == ("clm_1",)
    assert "independent_review_unavailable" in decision.reason_codes
    assert "verification_rejected" in decision.reason_codes


# ------------------------------------------------- B: synthesis trigger matrix


def _synthesis_adapter() -> SessionRuntimeAdapter:
    adapter = object.__new__(SessionRuntimeAdapter)
    adapter._runtime_updates = {}
    adapter._state_lock = threading.Lock()
    adapter._c0_observations = {
        "obs_l4_a": {
            "observation_id": "obs_l4_a", "tool": "dense_frames",
            "window": {"t_start": 0.0, "t_end": 6.0},
            "observation": "0–6s 两人互相推搡，随后散开。",
        },
        "obs_l4_b": {
            "observation_id": "obs_l4_b", "tool": "zoom",
            "window": {"t_start": 8.0, "t_end": 10.0},
            "observation": "8–10s 一人倒地，另一人站立。",
        },
    }
    adapter._prior_evidence_graph = None
    adapter._current_reentry = 0
    ws = SimpleNamespace(coverage_cube={}, revision=1, question_graph=None)
    adapter.observations = SimpleNamespace(
        projection=lambda: {"invocations": {}}, working_set=ws,
    )
    return adapter


@pytest.mark.parametrize("result,expected", [
    (SimpleNamespace(ok=True, text="", reason="", error=""), "incomplete"),
    (SimpleNamespace(ok=False, text="我先用全片动线雷达摸底。", reason="timeout", error=""), "timeout"),
    (SimpleNamespace(ok=False, text="收到，补做放大核实。", reason="budget_exceeded", error=""), "budget_exceeded"),
    (SimpleNamespace(ok=False, text="preamble", reason="", error="BudgetExceeded: iterations"), "BudgetExceeded: iterations"),
    (SimpleNamespace(ok=True, text="结论：0.0–6.0s 两人推搡。", reason="", error=""), ""),
    (SimpleNamespace(ok=True, text="画面一切正常，没有异常。", reason="", error=""), "answer_lacks_observation_citations"),
])
def test_synthesis_trigger_matrix(result: SimpleNamespace, expected: str) -> None:
    adapter = _synthesis_adapter()
    assert adapter._synthesis_trigger_reason(result) == expected


def test_synthesis_trigger_requires_real_observations() -> None:
    adapter = _synthesis_adapter()
    adapter._c0_observations = {}
    assert adapter._synthesis_trigger_reason(SimpleNamespace(ok=True, text="", reason="", error="")) == ""


def test_full_synthesis_ablation_switch_forces_cited_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    adapter = _synthesis_adapter()
    cited = SimpleNamespace(ok=True, text="结论：0.0–6.0s 两人推搡。", reason="", error="")
    assert adapter._synthesis_trigger_reason(cited) == ""
    monkeypatch.setenv("PANOPTES_051_L4_FULL_SYNTHESIS", "1")
    assert adapter._synthesis_trigger_reason(cited) == "ablation_full_synthesis"


# ------------------------------------- B: synthesis content + cost accounting


def _cost_adapter(tmp_path: Path) -> tuple[SessionRuntimeAdapter, BudgetLedger, Database]:
    from panoptes.agent.session.budget import DIMENSIONS

    db = Database(tmp_path / "l4_synthesis.db")
    ledger = BudgetLedger(
        INV, budget_ledger_id="bl_051_l4",
        limits={dimension: 100_000.0 for dimension in DIMENSIONS},
        as_of="2026-11-20T09:00:00Z",
    )
    wrapper = ToolInvocationWrapper(
        db, tenant_id=T, user_id=U, trace_id=TRACE, run_id=RUN, turn_id=TURN,
        investigation_id=INV, tools=(), config_hash="cfg_l4", ledger=ledger,
    )
    ledger.consume_trace_event(_tool_cost_event("evt_tool_l4", "call_tool_l4"))
    adapter = _synthesis_adapter()
    adapter.invocations = wrapper
    adapter.observations = SimpleNamespace(
        projection=lambda: {"invocations": {}}, ledger=ledger,
        working_set=adapter.observations.working_set, writer=None,
    )
    return adapter, ledger, db


def _resolved() -> SimpleNamespace:
    return SimpleNamespace(
        base_url="https://gateway.invalid/v1", api_key="test-key-not-real",
        profile_id="prof_l4", configured=True,
        fast_model="same-model", strong_model="same-model",
    )


def _fake_reply(text: str, *, ok: bool = True, tokens: tuple[int, int] | None = (1200, 340)) -> SimpleNamespace:
    return SimpleNamespace(
        ok=ok, text=text, error="" if ok else "gateway_error",
        input_tokens=tokens[0] if tokens else None,
        output_tokens=tokens[1] if tokens else None,
        latency_s=2.5,
    )


def test_synthesis_reads_observation_digest_and_accounts_cost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, ledger, db = _cost_adapter(tmp_path)
    captured: dict[str, Any] = {}

    def fake_call_text(self, messages, **kwargs):
        captured["messages"] = messages
        return _fake_reply("核心结论：0.0–6.0s 两人互相推搡；8.0–10.0s 一人倒地。")

    monkeypatch.setattr(LLMClient, "call_text", fake_call_text)
    text = adapter._synthesize_partial_wrapup(
        query="有没有暴力行为？", reason="timeout", model="same-model",
        resolved=_resolved(), lang="zh",
    )
    assert text.startswith("核心结论")
    # The synthesis input is the collected observation full-text digest, not folded pointers.
    user_msg = captured["messages"][1]["content"]
    assert "两人互相推搡" in user_msg and "一人倒地" in user_msg
    assert "0.0–6.0s" in user_msg and "8.0–10.0s" in user_msg
    assert "每条事实命题必须标注其依据的具体观察窗口" in captured["messages"][0]["content"]
    # Cost entered the SOLE 041 ledger through a synthetic synthesis invocation.
    events = run_events.read_trace(db, T, U, TRACE)
    synthesis_events = [e for e in events if str(e["invocation_id"]).startswith("call_synthesis_")]
    assert [e["event_type"] for e in synthesis_events] == ["planned", "executed", "finished"]
    finished = synthesis_events[-1]
    entry = finished["payload"]["actual_cost"]["entries"][0]
    assert entry["kind"] == "direct_model"
    assert entry["capability_id"] == SYNTHESIS_CAPABILITY_ID
    assert entry["capability_id"] != MAIN_LOOP_CAPABILITY_ID
    assert entry["usage"]["input_tokens"] == 1200
    assert entry["usage"]["output_tokens"] == 340
    assert entry["usage"]["unknown_dimensions"] == []
    snap = ledger.snapshot()
    assert snap["limits"]["model_calls"]["used"] == 2 + 1  # tool 2 + synthesis 1
    assert snap["balance_state"] in {"within_limit", "near_limit"}
    update = adapter._runtime_updates.get("budget_ledger")
    assert update is not None and update["limits"]["model_calls"]["used"] == 3


def test_synthesis_unavailable_tokens_emit_nothing_honestly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, ledger, db = _cost_adapter(tmp_path)
    before = ledger.snapshot()
    monkeypatch.setattr(
        LLMClient, "call_text",
        lambda self, messages, **kwargs: _fake_reply("结论文本。", tokens=None),
    )
    text = adapter._synthesize_partial_wrapup(
        query="q", reason="timeout", model="same-model", resolved=_resolved(), lang="zh",
    )
    assert text == "结论文本。"
    # No fabricated zeros, no unknown poisoning: ledger and trace untouched.
    assert ledger.snapshot()["entries"] == before["entries"]
    assert "budget_ledger" not in adapter._runtime_updates
    assert run_events.read_trace(db, T, U, TRACE) == []


def test_synthesis_failure_falls_back_to_observation_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, ledger, db = _cost_adapter(tmp_path)
    monkeypatch.setattr(
        LLMClient, "call_text",
        lambda self, messages, **kwargs: _fake_reply("", ok=False),
    )
    text = adapter._synthesize_partial_wrapup(
        query="q", reason="timeout", model="same-model", resolved=_resolved(), lang="zh",
    )
    assert "证据驱动取证结果" in text
    assert "两人互相推搡" in text and "一人倒地" in text
    assert text.index("0.0–6.0s") < text.index("8.0–10.0s")
    assert run_events.read_trace(db, T, U, TRACE) == []


def test_synthesis_includes_prior_verified_claims_on_reentry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _ledger_obj, _db = _cost_adapter(tmp_path)
    prior = _verified_graph(independent_verdict="unsupported")
    adapter._prior_evidence_graph = prior
    captured: dict[str, Any] = {}

    def fake_call_text(self, messages, **kwargs):
        captured["messages"] = messages
        return _fake_reply("综合结论。")

    monkeypatch.setattr(LLMClient, "call_text", fake_call_text)
    adapter._synthesize_partial_wrapup(
        query="q", reason="answer_lacks_observation_citations", model="same-model",
        resolved=_resolved(), lang="zh",
    )
    user_msg = captured["messages"][1]["content"]
    assert "上一轮已验证命题" in user_msg
    head = prior.claims[0]
    assert head.statement.zh in user_msg


def test_synthesis_english_prompt_parity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    adapter, _ledger_obj, _db = _cost_adapter(tmp_path)
    captured: dict[str, Any] = {}

    def fake_call_text(self, messages, **kwargs):
        captured["messages"] = messages
        return _fake_reply("Conclusion.")

    monkeypatch.setattr(LLMClient, "call_text", fake_call_text)
    adapter._synthesize_partial_wrapup(
        query="q", reason="timeout", model="same-model", resolved=_resolved(), lang="en",
    )
    sys_msg = captured["messages"][0]["content"]
    assert "EVERY factual proposition MUST cite" in sys_msg
    assert "synthesis trigger" in sys_msg


# ------------------------------- offline ablation fixture (pending_real_gateway)


def test_ablation_fulltext_citations_bind_propositions_to_matching_observations() -> None:
    """Offline mechanism arm of the fold→contradiction ablation.

    Full-text synthesis cites exact windows → each proposition binds to the matching
    observation subset.  A folded-pointer style generic summary (no anchors) falls back
    to binding every observation, which is exactly the ambiguity the real-gateway
    ablation must measure (rejected-proposition counts).  pending_real_gateway: the
    causal claim 'folding causes contradictions' is NOT established by this fixture.
    """
    b64, art = _frame_b64_and_ref()
    obs_a = _obs("obs_ab_a", t_start=0.0, t_end=4.0, text="black suv crosses the lane", frame_art=art)
    obs_b = _obs("obs_ab_b", t_start=8.0, t_end=12.0, text="pedestrian stands near the rail", frame_art=art)
    envelopes = [observation_envelope(obs_a), observation_envelope(obs_b)]

    fulltext_answer = "0.0–4.0s 黑色SUV横向变道。8.0–12.0s 行人站在护栏旁。"
    graph_full = build_turn_evidence_graph(
        investigation_id=INV, tenant_id=T, user_id=U,
        policy_version="043.claim-policy@1", question_graph=_question_graph(),
        envelopes=envelopes, answer_text=fulltext_answer,
    )
    scoped = [
        set(claim.evidence_ids) for claim in graph_full.claims
    ]
    assert {"obs_ab_a"} in scoped and {"obs_ab_b"} in scoped

    folded_answer = "综合来看画面里有车辆移动和行人活动，整体秩序正常。"
    graph_folded = build_turn_evidence_graph(
        investigation_id=INV, tenant_id=T, user_id=U,
        policy_version="043.claim-policy@1", question_graph=_question_graph(),
        envelopes=envelopes, answer_text=folded_answer,
    )
    for claim in graph_folded.claims:
        # No anchor → fallback binds ALL supporting observations (ambiguous binding).
        assert set(claim.evidence_ids) == {"obs_ab_a", "obs_ab_b"}


def test_main_loop_accounting_defaults_are_byte_identical(tmp_path: Path) -> None:
    # The synthesis parameterization must not alter main-loop records (replay safety).
    from panoptes.agent.session.main_loop_accounting import emit_main_loop_cost_event
    from tests.unit.session import test_main_loop_accounting_051 as ml

    db = Database(tmp_path / "l4_mainloop_default.db")
    ledger = _ledger()
    wrapper = _wrapper(db, ledger)
    finished = emit_main_loop_cost_event(
        invocations=wrapper, ledger=ledger, working_set_revision=1,
        question_id="q_root", reentry=0,
        usage={"usage_available": True, "model_calls": 5, "input_tokens": 1200, "output_tokens": 340},
        latency_ms=331_000, model_profile_id="prof_l4", prompt_version="session.react@1",
        main_loop_run_id=RUN,
    )
    assert finished is not None
    assert finished["invocation_id"].startswith("call_mainloop_")
    entry = finished["payload"]["actual_cost"]["entries"][0]
    assert entry["capability_id"] == MAIN_LOOP_CAPABILITY_ID
    assert finished["payload"]["result"]["accounting"] == "main_loop_model"
    events = run_events.read_trace(db, ml.T, ml.U, ml.TRACE)
    planned = events[0]
    assert planned["idempotency_key"].startswith("session.main_loop.")
