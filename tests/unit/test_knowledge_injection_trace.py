"""T140 / FR-093：注入知识的版本/裁剪声明必须进回答，空输入不伪造声明。"""

from __future__ import annotations

from panoptes.agent import core
from panoptes.agent.knowledge.units import KnowledgeUnit, Scope


def _unit(body: str = "变道车辆优先观察右后方。") -> KnowledgeUnit:
    return KnowledgeUnit(
        id="km_test_001", version="1.0.0", scope=Scope(),
        status="active", title_zh="观察规则", title_en="Observation rule",
        body_zh=body, body_en=body, source="test")


def test_declaration_is_written_into_answer() -> None:
    answer: dict = {}
    decl = core._apply_knowledge({"knowledge_units": [_unit()]}, answer, "zh")
    assert decl and decl["used_ids"] == ["km_test_001"]
    assert answer["knowledge"] == decl
    assert any("注入场景知识" in item for item in answer["limitations"])


def test_empty_input_writes_nothing() -> None:
    answer: dict = {}
    assert core._apply_knowledge({}, answer, "zh") is None
    assert "knowledge" not in answer and "limitations" not in answer


def test_truncation_is_declared_not_silent() -> None:
    answer: dict = {}
    decl = core._apply_knowledge(
        {"knowledge_units": [_unit("很长的知识" * 300)]}, answer, "zh")
    assert decl["truncated"] is True
    assert answer["limitations"], "裁剪必须进 limitations"
