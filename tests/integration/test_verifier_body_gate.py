"""复核接线（033 T117 / FR-062–065 / SC-004）：结论先复核，再决定能否进正文。

这里测的是**接线行为**，不是复核模型的准确率：

- 有 judge → 进正文的结论带 `review`，不支持的标 `suspected` 且 `promotable=False`；
- 没有 judge → 如实写"未配置复核模型"，不得伪造 supported；
- 8 条结论 → 只复核 5 条，其余标"未复核-超出上限"且不进正文；
- 复核员看得到证据三元组（帧/测量有效性/原话），否则只能复核措辞。
"""

from __future__ import annotations

from typing import Any

from panoptes.agent.loop import execute as execute_mod
from panoptes.agent.loop import service as service_mod
from panoptes.agent.loop import transitions as tr
from panoptes.agent.loop import triplet
from panoptes.agent.loop.ports import NullPorts
from panoptes.agent.loop.state import InvestigationState
from panoptes.agent.roles import verifier

DURATION = 120.0


def _pointer(t0: float = 10.0, t1: float = 16.0, start: int = 100, end: int = 160) -> dict:
    return {"t_start": t0, "t_end": t1, "observation_id": "obs_1",
            "source": {"kind": "vision", "ref": "focus"},
            "frame_range": {"start": start, "end": end}}


def _claim(cid: str = "fnd_a", **overrides: Any) -> dict:
    base = dict(
        statement_zh="画面左侧一人倒地", statement_en="one person fell on the left",
        t_start=10.0, t_end=16.0, evidence=[_pointer()], claim_id=cid,
        measurement=triplet.not_applicable("本条不涉及定量测量", "no measurement here"),
        model_quotes=["画面左侧一人倒地"])
    base.update(overrides)
    return tr.build_claim(**base)


def _running_with_focus() -> InvestigationState:
    """一个带"已判读"观测的状态（`_finish` 会据此产出 conclusion）。"""
    state = InvestigationState.new(question="有没有值得看的事", lang="zh", video_id="v1",
                                   duration_s=DURATION, fps_measured=10.0
                                   ).start(first_op="catalog", coverage_ratio=1.0)
    action = {"op": "focus", "args": {"span": {"t_start": 10.0, "t_end": 16.0}, "fps": 8},
              "why": {"text": "目录提示这里有事", "lang": "zh"},
              "expect": {"text": "看到细节", "lang": "zh"}, "purpose": "explore"}
    decision = tr.decide(state, action)
    state = execute_mod.merge_observation(
        decision.state, execute_mod.execute(decision.action, decision.state, NullPorts()),
        decision.action)
    obs = state.observations[0]
    # NullPorts 的 focus 是"已看像素、未判读"；这里补成模型判读过的观测。
    payload = dict(obs.get("payload") or {})
    fields = dict(payload.get("fields") or {})
    fields.update({"interpreted": True, "summary_zh": "画面左侧一人倒地",
                   "summary_en": "one person fell on the left"})
    obs["payload"] = {**payload, "fields": fields}
    return state


class _Synthesis:
    ok = True
    text_zh = "画面左侧一人倒地，可能需要人工复核"
    text_en = "One person fell on the left; manual review may be needed"


def _judge(answer: str):
    calls: list[dict] = []

    def judge(context: dict) -> str:
        calls.append(context)
        return answer
    judge.calls = calls
    return judge


def test_supported_claim_enters_body_with_review() -> None:
    judge = _judge("supported")
    answer = service_mod._finish(_running_with_focus(), lang="zh", plan={},
                                 synthesis=_Synthesis(), judge=judge)
    claim = answer["claims"][0]
    # 复核通过 ≠ 自动晋升为事件卡：status 保持，晋升由 report/task 层决定（见 apply_reviews）。
    assert claim["status"] == "unreviewed"
    assert claim["promotable"] is True
    assert claim["review"]["verdict"] == "supported"
    assert claim["review"]["prompt_version"] == verifier.PROMPT_VERSION
    assert any("已独立复核" in item for item in answer["limitations_zh"])


def test_unsupported_claim_is_marked_and_not_promotable() -> None:
    judge = _judge("unsupported")
    answer = service_mod._finish(_running_with_focus(), lang="zh", plan={},
                                 synthesis=_Synthesis(), judge=judge)
    claim = answer["claims"][0]
    assert claim["status"] == "unreviewed"
    assert claim["promotable"] is False
    assert claim["promotion_blockers"] == ["review_unsupported"]
    assert claim["review"]["verdict"] == "unsupported"


def test_body_listing_honours_promotable_flag() -> None:
    """用户可见正文只取 promotable 的结论（不支持/超限一律不进）。"""
    supported = service_mod._finish(_running_with_focus(), lang="zh", plan={},
                                    synthesis=_Synthesis(), judge=_judge("supported"))
    assert len(tr.body_claims(supported)) == 1
    unsupported = service_mod._finish(_running_with_focus(), lang="zh", plan={},
                                      synthesis=_Synthesis(), judge=_judge("unsupported"))
    assert tr.body_claims(unsupported) == []
    undecidable = service_mod._finish(_running_with_focus(), lang="zh", plan={},
                                      synthesis=_Synthesis(), judge=_judge("undecidable"))
    assert tr.body_claims(undecidable) == []


def test_no_judge_is_declared_honestly() -> None:
    answer = service_mod._finish(_running_with_focus(), lang="zh", plan={},
                                 synthesis=_Synthesis(), judge=None)
    claim = answer["claims"][0]
    assert claim["status"] == "unreviewed"
    assert "review" not in claim
    assert any("未配置复核模型" in item for item in answer["limitations_zh"])
    assert any("no reviewer model" in item.lower() for item in answer["limitations_en"])


def test_only_five_claims_are_reviewed_and_the_rest_blocked() -> None:
    claims = [_claim(f"fnd_{index}") for index in range(8)]
    judge = _judge("supported")
    result = verifier.review_claims(claims, [_pointer()], judge=judge,
                                    criteria=verifier.criteria_for_claim,
                                    max_claims=verifier.MAX_CLAIMS)
    updated, unreviewed = verifier.apply_reviews(claims, result)
    assert result["counts"]["reviewed"] == 5
    assert result["counts"]["over_limit"] == 3
    assert len(unreviewed) == 3
    promotable = [item for item in updated if item.get("promotable") is True]
    assert len(promotable) == 5
    blocked = [item for item in updated if item.get("promotable") is False]
    assert len(blocked) == 3
    assert all(item["promotion_blockers"] == ["status_not_confirmed"] for item in blocked)
    assert verifier.claims_in_body(result) == [f"fnd_{index}" for index in range(5)]


def test_verifier_prompt_includes_evidence_triplet() -> None:
    claim = _claim()
    context = verifier.build_context(claim, [_pointer()])
    assert "frames" in context["claim"]
    assert "measurement" in context["claim"]
    assert "model_quotes" in context["claim"]
    prompt = verifier.render_prompt(context, lang="zh")
    assert "证据三元组" in prompt
    assert "validity=not_applicable" in prompt
    assert "画面左侧一人倒地" in prompt


def test_invalid_measurement_is_flagged_to_reviewer() -> None:
    claim = _claim(measurement={"value": 0.0, "unit": "px", "method": "gap_scan.v1",
                                "validity": "invalid", "reason_zh": "框重叠无法区分",
                                "reason_en": "box overlap cannot distinguish"})
    prompt = verifier.render_prompt(verifier.build_context(claim, [_pointer()]), lang="zh")
    assert "validity=invalid" in prompt
    assert "不得判 supported" in prompt


def test_build_judge_returns_none_without_model_profile() -> None:
    from panoptes.agent.loop import verifier_judge

    assert verifier_judge.build_judge(None) is None
    assert verifier_judge.cost_entries(None) == []
