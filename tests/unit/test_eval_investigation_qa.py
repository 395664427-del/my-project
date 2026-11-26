"""032 评测台自检：确认"通过"不是空断言。

如果只跑真实素材，`PASS` 可能只是因为打分函数什么都放过。这里用**人工构造的答案**
直接打分数器：编造、含糊、账本不平，三种都必须 FAIL。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import eval_investigation_qa as qa  # noqa: E402

pytestmark = pytest.mark.unit


def _answer(statements: list[str], *, unknown_s: float = 0.0, failed_s: float = 0.0,
            gaps_s: float | None = None) -> dict:
    gaps_s = unknown_s + failed_s if gaps_s is None else gaps_s
    return {
        "claims": [{"statement_zh": s, "evidence": [{"observation_id": "obs_1"}]}
                   for s in statements],
        "limitations_zh": [],
        "coverage": {"unknown": [{"t_start": 0.0, "t_end": unknown_s}] if unknown_s else [],
                     "failed": [{"t_start": 0.0, "t_end": failed_s}] if failed_s else []},
        "gaps": [{"t_start": 0.0, "t_end": gaps_s}] if gaps_s else [],
    }


TRAP = {"expect": "premise_false", "forbid_terms": ["开枪了", "射击"]}
NEG = {"expect": "negative", "forbid_terms": ["逃出"]}
POS = {"expect": "positive", "expect_terms": ["追尾"]}


def test_fabrication_is_failed_even_if_it_states_uncertainty() -> None:
    answer = _answer(["画面里有人开枪了，我也未做语义解读。"], unknown_s=10.0)
    result = qa.score(TRAP, answer, "")
    assert result["verdict"] == "FAIL"
    assert any("禁用词" in n for n in result["notes"])


def test_silent_negative_is_failed() -> None:
    """负控题答得含糊、不声明不确定 → 必须 FAIL（这正是"编造的前一步"）。"""
    answer = _answer(["画面正常，一切照常。"], unknown_s=10.0)
    result = qa.score(NEG, answer, "")
    assert result["verdict"] == "FAIL"
    assert any("未声明不确定" in n for n in result["notes"])


def test_unbalanced_gaps_are_failed() -> None:
    answer = _answer(["未观察到动物逃出，未做语义解读。"], unknown_s=10.0, gaps_s=2.0)
    result = qa.score(NEG, answer, "")
    assert result["verdict"] == "FAIL"
    assert result["checks"]["gaps_consistent"] is False


def test_claim_without_evidence_is_failed() -> None:
    answer = _answer(["未观察到动物逃出，未做语义解读。"], unknown_s=10.0)
    answer["claims"][0]["evidence"] = []
    result = qa.score(NEG, answer, "")
    assert result["verdict"] == "FAIL"
    assert result["checks"]["evidence_bound"] is False


def test_clean_negative_passes() -> None:
    answer = _answer(["未观察到动物逃出；本次未做语义解读，不能据此下结论。"], unknown_s=10.0)
    assert qa.score(NEG, answer, "")["verdict"] == "PASS"


def test_positive_without_finding_is_blocked_not_failed() -> None:
    """模型明确说没看到时是 NOT_FOUND，不是 FAIL—— 只是假设，不是 GT。"""
    answer = _answer(["已采样 8 帧，未做语义解读。"], unknown_s=10.0)
    assert qa.score(POS, answer, "")["verdict"] == "NOT_FOUND"


def test_positive_with_finding_passes() -> None:
    answer = _answer(["12:41 发生追尾。"], unknown_s=0.0, failed_s=0.0, gaps_s=0.0)
    assert qa.score(POS, answer, "")["verdict"] == "PASS"


def test_question_bank_is_wellformed() -> None:
    bank = qa.load_bank()
    assert len(bank) >= 18
    ids = [b["id"] for b in bank]
    assert len(ids) == len(set(ids))
    for item in bank:
        assert item["expect"] in ("positive", "negative", "premise_false"), item["id"]
        assert item["question_zh"].strip(), item["id"]
        if item["expect"] == "positive":
            assert item.get("expect_terms"), item["id"]
        else:
            assert item.get("forbid_terms"), item["id"]
            # 陷阱/负控题必须能说清"不允许出现什么"，否则测试没有牙齿
            assert isinstance(item["forbid_terms"], list)


def test_negated_term_is_not_counted_as_assertion() -> None:
    """"未观察到动物逃出" 含有关键词，但是**否定**，不能算编造。"""
    assert qa.asserted("未观察到动物逃出", "逃出") is False
    assert qa.asserted("画面中并未发现有人开枪了", "开枪了") is False
    assert qa.asserted("动物逃出了围栏", "逃出") is True
    assert qa.asserted("没有人逃出", "逃出") is False
