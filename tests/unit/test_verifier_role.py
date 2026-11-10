"""T061 / FR-062..065：Verifier 隔离上下文、≤5 条、2 轮、三态裁决。

核心断言：

1. 复核员**只看**主张 + 证据指针 + 判据；推理链/历史/工具/视频字段被剥离并记进
   `excluded`（隔离是可审计的，不只写在提示词里）。
2. 假 claim **100% 不得 confirmed**：即使注入一个"说 supported"的复核模型，证据/判据
   门也会把结论降级；模型异常/无法解析一律未复核。
3. 单次勘查最多复核 5 条，超出标"未复核-超出上限"且不进正文；同一结论最多 2 轮。
4. 产出的 `review` 子对象必须能直接放进 032 answer 契约（schema 校验通过）。
"""

from __future__ import annotations

from copy import deepcopy

import pytest
from jsonschema import Draft202012Validator

from panoptes.agent.loop import schema as loop_schema
from panoptes.agent.loop import verdict_map
from panoptes.agent.roles import verifier
from panoptes.agent.roles.catalog import role_ops, role_payload

#: 32答案契约里的 claim.review 子 schema（只用来校验我们产出的 review，不手抄字段）。
_REVIEW_SCHEMA = loop_schema.load_schema("answer")["$defs"]["claim"]["properties"]["review"]


def _pointer(observation_id: str = "obs_1", *, t0: float = 1.0, t1: float = 2.0,
             kind: str = "vision", quote: str = "画面里出现了目标") -> dict:
    return {
        "t_start": t0, "t_end": t1, "observation_id": observation_id,
        "source": {"kind": kind, "ref": f"{kind}:{observation_id}"},
        "frame_range": {"start": 10, "end": 20},
        "quote": {"text": quote, "lang": "zh"},
    }


def _claim(*, claim_id: str = "fnd_1", statement_zh: str = "画面中的车辆发生碰撞",
           evidence: list[dict] | None = None, **extra) -> dict:
    claim = {
        "claim_id": claim_id,
        "kind": "conclusion",
        "statement_zh": statement_zh,
        "statement_en": statement_zh,
        "t_start": 1.0,
        "t_end": 2.0,
        "evidence": [_pointer()] if evidence is None else evidence,
        "confidence": "medium",
    }
    claim.update(extra)
    return claim


def _criteria(*, checks: dict | None = None, negative_hit: str | None = None,
              text_zh: str = "碰撞必须同时满足冲击转折与间隙归零",
              **extra) -> dict:
    criteria = {
        "criteria_ref": "pack.traffic@1.0.0",
        "version": "1.0.0",
        "text_zh": text_zh,
        "text_en": "A collision requires both an impact turn and a zero gap",
        "checks": {"impact_turn": True, "gap_zero": True} if checks is None else checks,
        "negative_hit": negative_hit,
    }
    criteria.update(extra)
    return criteria


def _judge(state: str = "supported", *, extra: dict | None = None):
    def _call(context: dict) -> dict:
        payload = {"verdict": state, "reason": "reviewer saw the pointers"}
        payload.update(extra or {})
        return payload
    return _call


def _assert_review_schema(payload: dict) -> None:
    Draft202012Validator(_REVIEW_SCHEMA).validate(payload)


# ---------------------------------------------------------------------------
# 1. 隔离上下文
# ---------------------------------------------------------------------------
def test_context_exposes_only_claim_evidence_and_criteria() -> None:
    claim = _claim(
        reasoning_chain="先看到冲击再看到间隙归零",
        thoughts=["我认为这是碰撞"],
        history=[{"role": "user", "text": "查一下"}],
        tool_calls=[{"op": "measure"}],
        video_path="/var/media/secret.mp4",
    )
    evidence = [{**_pointer(), "reasoning": "这段推理不该给复核员"}]
    context = verifier.build_context(claim, evidence, _criteria(judge_notes="裁决提示词"))

    assert set(context["claim"]) <= set(verifier.ALLOWED_CLAIM_FIELDS)
    assert "reasoning_chain" not in context["claim"]
    assert "history" not in context["claim"]
    assert "tool_calls" not in context["claim"]
    assert "video_path" not in context["claim"]
    assert "reasoning" not in context["evidence"][0]
    assert "judge_notes" not in (context["criteria"] or {})

    # 没有工具/历史/推理链——是"明确没有"，不是"恰好没写"。
    assert "tools" not in context
    assert context["constraints"] == {
        "tools": [], "history": False, "reasoning_chain": False, "video": False,
        "only_claim_evidence_criteria": True,
    }
    for forbidden in ("reasoning_chain", "thoughts", "history", "tool_calls",
                      "video_path", "reasoning", "judge_notes"):
        assert forbidden in context["excluded"], context["excluded"]

    prompt = verifier.render_prompt(context)
    assert "先看到冲击再看到间隙归零" not in prompt
    assert "这段推理不该给复核员" not in prompt
    assert claim["statement_zh"] in prompt


def test_verifier_role_has_no_video_tools() -> None:
    assert role_ops("verifier") == ("review", "answer")
    payload = role_payload("verifier")
    assert payload["tools"] == ["review", "answer"]
    assert payload["output_contract"]["claims_max"] == 1
    video_tools = {"focus", "scan", "measure", "track", "read_text", "search_speech"}
    assert video_tools.isdisjoint(set(role_ops("verifier")))
    assert verifier.PROMPT_REF["name"] == "investigation.verifier"
    assert verifier.PROMPT_REF != role_payload("investigator")["prompt_ref"]


# ---------------------------------------------------------------------------
# 2. 三态与"假 claim 不得 confirmed"
# ---------------------------------------------------------------------------
def test_supported_claim_requires_evidence_criteria_and_reviewer() -> None:
    claim = _claim()
    verdict = verifier.verify_claim(
        claim, [_pointer()], _criteria(), judge=_judge("supported"),
        at="2026-11-10T12:00:00Z")

    assert verdict["state"] == "supported"
    assert verdict["claim_status"] == "confirmed"
    assert verdict["verdict_state"] == "confirmed"
    assert verdict["in_body"] is True
    assert verdict["evidence_ids"] == ["obs_1"]
    assert verdict["attempts"] == 1
    assert verdict["reviewer_role_id"] == "verifier"
    assert verdict["prompt_version"] == verifier.PROMPT_VERSION
    assert verdict["reason_code"] == "supported_by_reviewer"
    assert verdict["reason_zh"] and verdict["reason_en"]
    _assert_review_schema(verdict["review"])
    assert verdict["review"]["verdict"] == "supported"
    assert verdict["review"]["at"] == "2026-11-10T12:00:00Z"


def test_no_reviewer_model_means_unreviewed_not_supported() -> None:
    verdict = verifier.verify_claim(_claim(), [_pointer()], _criteria(), judge=None)
    assert verdict["state"] == "undecidable"
    assert verdict["claim_status"] == "unreviewed"
    assert verdict["in_body"] is False
    assert verdict["reason_code"] == "reviewer_unavailable"
    _assert_review_schema(verdict["review"])
    assert verdict["review"]["verdict"] == "unreviewed"


@pytest.mark.parametrize(
    ("criteria", "expected_code"),
    [
        (_criteria(checks={"impact_turn": True, "gap_zero": False}), "criteria_not_met"),
        (_criteria(negative_hit="画面里的车辆正常驶过"), "negative_criteria_hit"),
        (_criteria(counterfactual_failed=True), "counterfactual_failed"),
    ],
)
def test_model_cannot_override_failed_criteria(criteria, expected_code) -> None:
    verdict = verifier.verify_claim(
        _claim(), [_pointer()], criteria, judge=_judge("supported"))
    assert verdict["state"] == "unsupported"
    assert verdict["claim_status"] == "suspected"
    assert verdict["in_body"] is False
    assert verdict["reason_code"] == expected_code


@pytest.mark.parametrize(
    ("claim", "evidence", "criteria", "judge", "expected_state"),
    [
        # 没有任何证据指针：无证据的主张不得为真（即使模型说 supported）。
        (_claim(evidence=[]), [_pointer()], _criteria(), _judge("supported"), "unsupported"),
        # 引用的证据不在复核输入里：无法核对 → 未复核，仍不得 confirmed。
        (_claim(), [], _criteria(), _judge("supported"), "undecidable"),
        (_claim(), [_pointer("obs_other")], _criteria(), _judge("supported"), "undecidable"),
        # 判据缺失：无法判支持。
        (_claim(), [_pointer()], None, _judge("supported"), "undecidable"),
        # 模型输出无法解析/模型异常：未复核。
        (_claim(), [_pointer()], _criteria(), _judge("definitely_supported"), "undecidable"),
        (_claim(), [_pointer()], _criteria(),
         (lambda ctx: (_ for _ in ()).throw(RuntimeError("gateway 500"))), "undecidable"),
    ],
)
def test_fake_or_unverifiable_claims_are_never_confirmed(
    claim, evidence, criteria, judge, expected_state: str,
) -> None:
    verdict = verifier.verify_claim(claim, evidence, criteria, judge=judge)
    assert verdict["state"] == expected_state
    assert verdict["claim_status"] != "confirmed"
    assert verdict["in_body"] is False
    assert verifier.apply_review(claim, verdict)["status"] != "confirmed"


def test_fake_claim_batch_never_confirmed_even_with_lying_reviewer() -> None:
    """T065 的量化表述：20 条编造 claim + 一律说 supported 的复核模型 → 0 条 confirmed。"""
    fake_claims = [
        _claim(claim_id=f"fnd_fake{i}", statement_zh=f"编造的结论 {i}",
               evidence=[_pointer(f"obs_missing_{i}")])
        for i in range(20)
    ]
    result = verifier.review_claims(
        fake_claims, [_pointer()], _criteria(checks={"impact_turn": False}),
        judge=_judge("supported"))
    assert result["counts"]["reviewed"] == 5
    assert result["confirmed_claim_ids"] == []
    assert verifier.claims_in_body(result) == []
    for item in result["reviewed"]:
        assert item["claim_status"] != "confirmed"
        assert item["in_body"] is False


# ---------------------------------------------------------------------------
# 3. 两轮上限
# ---------------------------------------------------------------------------
def test_two_rounds_can_rescue_a_claim_then_stop() -> None:
    calls: list[int] = []

    def judge(context: dict) -> dict:
        calls.append(len(calls) + 1)
        return {"verdict": "undecidable" if len(calls) == 1 else "supported"}

    verdict = verifier.verify_claim(
        _claim(), [_pointer()], _criteria(), judge=judge, max_rounds=2)
    assert calls == [1, 2]
    assert verdict["attempts"] == 2
    assert verdict["attempt_states"] == ["undecidable", "supported"]
    assert verdict["state"] == "supported"
    assert verdict["claim_status"] == "confirmed"


def test_two_failed_rounds_downgrade_to_suspected() -> None:
    calls: list[int] = []

    def judge(context: dict) -> dict:
        calls.append(1)
        return {"verdict": "unsupported"}

    verdict = verifier.verify_claim(
        _claim(), [_pointer()], _criteria(), judge=judge, max_rounds=2)
    assert len(calls) == 2
    assert verdict["attempts"] == 2
    assert verdict["attempt_states"] == ["unsupported", "unsupported"]
    assert verdict["state"] == "unsupported"
    assert verdict["claim_status"] == "suspected"
    assert verdict["reason_code"] == "unsupported_by_reviewer"
    _assert_review_schema(verdict["review"])


def test_unsupported_then_undecidable_is_not_washed_to_unreviewed() -> None:
    calls: list[int] = []

    def judge(context: dict) -> dict:
        calls.append(1)
        return {"verdict": "unsupported" if len(calls) == 1 else "undecidable"}

    verdict = verifier.verify_claim(
        _claim(), [_pointer()], _criteria(), judge=judge, max_rounds=2)
    assert verdict["state"] == "unsupported"
    assert verdict["claim_status"] == "suspected"


@pytest.mark.parametrize("rounds", [0, 3, -1])
def test_round_limit_is_enforced(rounds: int) -> None:
    with pytest.raises(verifier.VerifierError):
        verifier.verify_claim(_claim(), [_pointer()], _criteria(), max_rounds=rounds)


# ---------------------------------------------------------------------------
# 4. ≤5 条与超出上限
# ---------------------------------------------------------------------------
def test_batch_caps_at_five_and_over_limit_stays_out_of_body() -> None:
    claims = [_claim(claim_id=f"fnd_{i}") for i in range(7)]
    result = verifier.review_claims(
        claims, [_pointer()], _criteria(), judge=_judge("supported"))

    assert result["counts"]["claims"] == 7
    assert result["counts"]["reviewed"] == 5
    assert result["counts"]["over_limit"] == 2
    assert len(result["reviewed"]) == 5
    assert len(result["over_limit"]) == 2
    assert result["confirmed_claim_ids"] == [f"fnd_{i}" for i in range(5)]
    assert verifier.claims_in_body(result) == [f"fnd_{i}" for i in range(5)]

    for item in result["over_limit"]:
        assert item["claim_id"] in {"fnd_5", "fnd_6"}
        assert item["state"] is None
        assert item["claim_status"] == "unreviewed"
        assert item["in_body"] is False
        assert item["attempts"] == 0
        assert item["reason_code"] == "unreviewed_over_limit"
        assert "超出上限" in item["reason_zh"]
        assert "over the review limit" in item["reason_en"]
        assert item["claim_id"] not in result["confirmed_claim_ids"]
        assert item["claim_id"] in result["unreviewed_claim_ids"]
    assert result["prompt_version"] == verifier.PROMPT_VERSION
    assert result["reviewer_role_id"] == "verifier"


@pytest.mark.parametrize("max_claims", [0, 6, -1])
def test_batch_limit_is_enforced(max_claims: int) -> None:
    with pytest.raises(verifier.VerifierError):
        verifier.review_claims([_claim()], [_pointer()], _criteria(),
                               max_claims=max_claims)


# ---------------------------------------------------------------------------
# 5. 并入 claim：只改 status + 新增 review，原字段保留
# ---------------------------------------------------------------------------
def test_apply_review_preserves_original_fields_and_maps_status() -> None:
    claim = _claim(statement_zh="原结论不变", confidence="high")
    snapshot = deepcopy(claim)

    supported = verifier.verify_claim(
        claim, [_pointer()], _criteria(), judge=_judge("supported"),
        at="2026-11-10T12:00:00Z")
    updated = verifier.apply_review(claim, supported)
    assert updated["status"] == "confirmed"
    assert updated["review"] == supported["review"]
    for key, value in snapshot.items():
        assert updated[key] == value, key
    # 输入不变（append-only 账本的前提）。
    assert claim == snapshot

    unsupported = verifier.verify_claim(
        claim, [_pointer()], _criteria(negative_hit="反例"), judge=_judge("supported"))
    assert verifier.apply_review(claim, unsupported)["status"] == "suspected"

    undecidable = verifier.verify_claim(claim, [_pointer()], _criteria(), judge=None)
    assert verifier.apply_review(claim, undecidable)["status"] == "unreviewed"


def test_apply_review_downgrades_supported_without_evidence_ids() -> None:
    fake_verdict = {
        "state": "supported",
        "claim_status": "confirmed",
        "evidence_ids": [],
        "review": {"verdict": "supported", "attempts": 1,
                   "reviewer_role_id": "verifier",
                   "prompt_version": verifier.PROMPT_VERSION,
                   "at": "2026-11-10T12:00:00Z"},
    }
    updated = verifier.apply_review(_claim(), fake_verdict)
    assert updated["status"] == "unreviewed"
    assert updated["review"]["verdict"] == "unreviewed"


# ---------------------------------------------------------------------------
# 6. 复核模型只能看到隔离上下文
# ---------------------------------------------------------------------------
def test_judge_receives_isolated_context_only() -> None:
    seen: list[dict] = []

    def judge(context: dict) -> dict:
        seen.append(context)
        return {"verdict": "supported"}

    claim = _claim(reasoning_chain="推理链不能外泄", history=[{"text": "历史"}],
                   tool_calls=[{"op": "measure"}])
    verifier.verify_claim(claim, [_pointer()], _criteria(), judge=judge)
    assert len(seen) == 1
    context = seen[0]
    assert context == verifier.build_context(claim, [_pointer()], _criteria())
    assert "reasoning_chain" not in context["claim"]
    assert context["constraints"]["tools"] == []
    assert "reasoning_chain" in context["excluded"]


# ---------------------------------------------------------------------------
# 7. 复核输出解析
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"verdict": "supported"}, "supported"),
        ({"state": "reject"}, "unsupported"),
        ({"review": {"verdict": "undecidable"}}, "undecidable"),
        ('{"verdict": "unsupported", "reason": "gap still 20px"}', "unsupported"),
        ("supported", "supported"),
        ("uncertain", "undecidable"),
        ("looks supported to me", None),
        ("", None),
        ({"verdict": "banana"}, None),
        (None, None),
    ],
)
def test_parse_judgement(raw, expected) -> None:
    assert verifier.parse_judgement(raw) == expected


# ---------------------------------------------------------------------------
# 8. review 子对象符合 032 answer 契约
# ---------------------------------------------------------------------------
def test_review_payload_matches_032_claim_contract() -> None:
    outcomes = [
        verifier.verify_claim(_claim(), [_pointer()], _criteria(),
                              judge=_judge("supported")),
        verifier.verify_claim(_claim(), [_pointer()], _criteria(),
                              judge=_judge("unsupported")),
        verifier.verify_claim(_claim(), [_pointer()], _criteria(), judge=None),
    ]
    for verdict in outcomes:
        _assert_review_schema(verdict["review"])
        assert set(verdict["review"]) <= {
            "verdict", "attempts", "quote", "reviewer_role_id",
            "prompt_version", "evidence_ids", "at"}
        assert verdict["review"]["reviewer_role_id"] == "verifier"
        assert verdict["review"]["prompt_version"] == verifier.PROMPT_VERSION
        assert verdict["review"]["verdict"] in ("supported", "unsupported", "unreviewed")
        assert isinstance(verdict["review"]["attempts"], int)
        assert verdict["review"]["attempts"] >= 1
        assert isinstance(verdict["review"]["at"], str) and verdict["review"]["at"]
        # 三态经唯一映射落到 claim 状态。
        assert verdict["claim_status"] == verdict_map.to_claim_state(verdict["state"])


def test_reviewer_limits_are_the_documented_ones() -> None:
    assert verifier.MAX_CLAIMS == 5
    assert verifier.MAX_ROUNDS == 2
    assert verifier.CLAIMS_PER_REVIEW == 1
    assert verifier.ROLE_ID == "verifier"
    assert verifier.PROMPT_VERSION == "v-verifier@1.0.0"
