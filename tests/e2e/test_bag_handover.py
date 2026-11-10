"""P2 追溯 e2e（033 · T053 · **机制级合成，不是真实视频**）。

本文件用**合成**轨迹/持有关系走一遍「包的目标候选 → 交接 → 因果候选 → 截图引用 → 未看声明」：

```
用户给包的图片(模拟为 target 标签) → 对象层给出候选时段/时间线
        → HoldingLedger 持有关系 → transfer_events 交接
        → trace_answer 组装回答（≥2 条并列因果候选，single_cause_claim=False）
```

**边界（必须如实）**：不调用图像编码器/目标模板匹配、不读真实视频、不调模型/网关。
"包的图片"只用 `target="黑色背包"` 这一**占位**表示；真实图片检索属 T046 与 004 索引，
本 e2e 不覆盖。这里验证的是 P2 对象层到回答的**结构与诚实规则**，不是识别准确率。
"""

from __future__ import annotations

from panoptes.agent.loop.ledger import Holding, HoldingLedger
from panoptes.agent.loop.object_answers import (
    object_interaction_states,
    object_state_transitions,
    transfer_events,
)
from panoptes.agent.loop.trace_answer import MIN_CAUSAL_CANDIDATES, trace_answer


def _bag_timeline() -> list[dict]:
    """合成一条包的轨迹：0–20s 在 A 手里，21s 起换到 B 手里（21s 跨镜头）。"""
    return object_state_transitions([{
        "track_id": "bag_1", "entity_id": "obj_bag",
        "frames": [
            {"t": 0.0, "confidence": 0.9, "evidence": "frame:001", "shot_id": "s1"},
            {"t": 20.0, "confidence": 0.85, "evidence": "frame:120", "shot_id": "s1"},
            {"t": 21.0, "confidence": 0.8, "evidence": "frame:126", "shot_id": "s2"},
            {"t": 35.0, "confidence": 0.8, "evidence": "frame:210", "shot_id": "s2"},
        ],
    }])


def _bag_holdings() -> HoldingLedger:
    book = HoldingLedger()
    book.add_holding("obj_bag", 0.0, 20.0, holder_entity_id="ent_A",
                     evidence=["frame:001", "frame:120"], confidence=0.8)
    book.add_holding("obj_bag", 21.0, 35.0, holder_entity_id="ent_B",
                     evidence=["frame:126", "frame:210"], confidence=0.75)
    return book


def _bag_answer(**overrides) -> dict:
    book = _bag_holdings()
    params = {
        "question": "我的包被谁拿走了？",
        "target": "黑色背包",
        "timeline": _bag_timeline(),
        "handovers": transfer_events(book.holdings()),
        "unseen": [{"t_start": 35.0, "t_end": 60.0,
                    "reason_zh": "离开相机视野", "reason_en": "left the camera view"}],
    }
    params.update(overrides)
    return trace_answer(**params)


def test_bag_answer_has_spans_handover_causal_and_screenshots() -> None:
    answer = _bag_answer()
    assert answer["available"] is True
    assert answer["reason_code"] == ""
    # 候选时段：来自可见窗口 + 交接窗口 + 跨镜/离画窗口，已合并去重
    assert answer["candidate_spans"], "必须有候选时段"
    for span in answer["candidate_spans"]:
        assert span["t_end"] >= span["t_start"]
        assert span["reason_zh"] and span["reason_en"]
    # 交接事件：A → B，带 holding_id/证据/置信
    assert len(answer["handovers"]) == 1
    handover = answer["handovers"][0]
    assert handover["from"] == "ent_A" and handover["to"] == "ent_B"
    assert handover["holding_id"].startswith("hold_")
    assert handover["unknown_holder"] is False
    assert handover["confidence"] == 0.6
    # 因果候选：≥2 条并列，禁止单因硬断
    causal = answer["causal_candidates"]
    assert len(causal) >= MIN_CAUSAL_CANDIDATES
    assert answer["single_cause_claim"] is False
    assert [item["id"] for item in causal] == ["H1", "H2", "H3"]
    assert causal[0]["support"] == "supported"
    assert causal[0]["confidence"] == 0.6
    assert causal[1]["support"] in ("not_excluded", "refuted")
    assert causal[2]["support"] == "not_excluded"  # 误认永远无法排除
    for item in causal:
        assert isinstance(item["evidence"], list)
        assert isinstance(item["confidence"], float)
        assert item["claim_zh"] and item["claim_en"]
    # 截图引用：frame refs + 来源/时间
    assert answer["frame_refs"], "肯定性断言必须有证据帧"
    assert {"frame:001", "frame:120", "frame:126", "frame:210"} <= set(answer["frame_refs"])
    assert all(item["frame_ref"] in answer["frame_refs"] for item in answer["screenshots"])
    assert {item["source"] for item in answer["screenshots"]} <= {"handover", "timeline",
                                                                  "instance", "duration"}
    # H1 结论必须给到交接窗口
    assert any(span["t_start"] <= 21.0 <= span["t_end"] for span in answer["candidate_spans"])


def test_bag_unseen_declaration_is_explicit() -> None:
    answer = _bag_answer()
    assert answer["unseen_declared"] is True
    assert answer["unseen"] == [{"t_start": 35.0, "t_end": 60.0,
                                 "reason_zh": "离开相机视野",
                                 "reason_en": "left the camera view"}]
    assert "未看/未覆盖" in answer["wording_zh"]
    assert "no negative claim" in answer["wording_en"]
    assert "unseen_undeclared" not in {item["code"] for item in answer["limitations"]}
    # 没声明未看区间时要主动说"不能宣称覆盖全片"，不能沉默
    silent = _bag_answer(unseen=None)
    assert silent["unseen_declared"] is False
    codes = {item["code"] for item in silent["limitations"]}
    assert "unseen_undeclared" in codes
    assert "不能宣称覆盖全片" in silent["wording_zh"]
    assert "cannot claim full coverage" in silent["wording_en"]


def test_unknown_holder_never_asserts_identity() -> None:
    book = HoldingLedger()
    book.add_holding("obj_bag", 0.0, 20.0, holder_entity_id="ent_A",
                     evidence=["frame:001", "frame:120"], confidence=0.8)
    # 时间重叠 → 看不清持有者（对象层出 unknown_holder + 候选）
    book.add_holding("obj_bag", 19.0, 35.0, holder_entity_id="ent_B",
                     evidence=["frame:118", "frame:210"], confidence=0.75)
    events = transfer_events(book.holdings())
    assert events and events[0]["unknown_holder"] is True
    answer = trace_answer(question="谁拿走了包？", target="黑色背包",
                          handovers=events, timeline=_bag_timeline(),
                          unseen=[{"t_start": 35.0, "t_end": 60.0}])
    honest = answer["causal_candidates"][0]
    assert honest["id"] == "H1"
    assert honest["support"] == "not_excluded"  # 身份不明就不能写"有证据支持"
    assert "看不清持有者" in honest["claim_zh"] and "某持有者" in honest["claim_zh"]
    assert "holder unclear" in honest["claim_en"]
    # 候选 id 只出现在"看不清"的说明里，不是"被 ent_B 带走"的硬断
    assert "被 ent_B 带走" not in honest["claim_zh"]
    assert honest["missing_evidence_zh"]
    assert answer["single_cause_claim"] is False


def test_bag_answer_bilingual_and_empty_inputs_do_not_fabricate() -> None:
    zh = _bag_answer(lang="zh")
    en = _bag_answer(lang="en")
    assert zh["lang"] == "zh" and en["lang"] == "en"
    assert zh["wording"] == zh["wording_zh"] and en["wording"] == en["wording_en"]
    assert "未看/未覆盖" in zh["wording_zh"] and "unseen/uncovered" in en["wording_en"]
    empty = trace_answer()
    assert empty["available"] is False
    assert empty["reason_code"] == "no_object_evidence"
    assert empty["causal_candidates"] == []  # 没有证据就不编因果
    assert empty["single_cause_claim"] is False
    assert "不等于没有发生" in empty["wording_zh"]
    assert "not evidence of absence" in empty["wording_en"]


def test_trace_answer_accepts_interaction_state_rows() -> None:
    """交互六态（FR-035/036）也能直接进 T052：接触/持有/离开都进候选时段。"""
    interactions = object_interaction_states(
        "obj_bag",
        contacts=[{"t": 20.0, "evidence": ["frame:120"],
                   "measurement": {"value": 0.0, "unit": "px",
                                   "method": "gap_scan.v1", "validity": "valid"}}],
        holdings=[{"t": 21.0, "evidence": ["frame:126"],
                   "holder_entity_id": "ent_B", "holding_id": "hold_x"}],
        left={"t": 35.0, "evidence": ["frame:210"]},
    )
    answer = trace_answer(
        question="包被谁拿走了？", target="黑色背包", timeline=interactions,
        handovers=transfer_events(_bag_holdings().holdings()),
        unseen=[{"t_start": 35.0, "t_end": 60.0,
                 "reason_zh": "离开相机视野", "reason_en": "left the camera view"}],
    )
    assert answer["available"] is True
    reasons = " ".join(span["reason_zh"] for span in answer["candidate_spans"])
    assert "接触事件附近" in reasons and "持有事件附近" in reasons
    assert "离开事件附近" in reasons
    assert {"frame:120", "frame:126", "frame:210"} <= set(answer["frame_refs"])
    assert len(answer["causal_candidates"]) >= MIN_CAUSAL_CANDIDATES
    assert answer["single_cause_claim"] is False


def test_candidate_spans_are_limited() -> None:
    answer = _bag_answer(max_candidates=2)
    assert len(answer["candidate_spans"]) == 2
    assert answer["candidate_spans_truncated"] is True
    full = _bag_answer(max_candidates=50)
    assert full["candidate_spans_truncated"] is False
