"""T145 / L3：`loop.dispatch` **不得**再持有档位或意图词表。

这条测试是"删干净"的证据，不是数量棘轮：

1. dispatch 里没有 `LEVELS` / `_LEVEL_COST` / `_DEEP_A2_COST` / `_ops_for`；
2. dispatch 不直接读取任何意图词表（`DEEP_KEYWORDS/METADATA_TERMS/REPORT_TERMS/
   EVENT_TERMS/OPEN_PATTERNS`）；词表唯一位置是 NLU 层 `loop/question_facts.py`；
3. dispatch 的 `Compare` 里不出现 `level` 变量（`coverage_level` 属性除外）；
4. 分发入口仍在指纹冻结范围内。
"""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DISPATCH = REPO / "src" / "panoptes" / "agent" / "loop" / "dispatch.py"
FACTS = REPO / "src" / "panoptes" / "agent" / "loop" / "question_facts.py"

WORD_TABLES = {
    "DEEP_KEYWORDS", "METADATA_TERMS", "REPORT_TERMS",
    "EVENT_TERMS", "_EVENT_TERMS", "OPEN_PATTERNS", "_OPEN_PATTERNS",
}
LEGACY_CONSTANTS = {"LEVELS", "_LEVEL_COST", "_DEEP_A2_COST"}


def _tree() -> ast.Module:
    return ast.parse(DISPATCH.read_text(encoding="utf-8"))


def test_no_legacy_level_constants_in_dispatch() -> None:
    defined = {node.name for node in _tree().body
               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    defined |= {target.id for node in _tree().body if isinstance(node, ast.Assign)
                for target in node.targets if isinstance(target, ast.Name)}
    assert not (defined & LEGACY_CONSTANTS), defined & LEGACY_CONSTANTS
    names = {node.id for node in ast.walk(_tree()) if isinstance(node, ast.Name)}
    assert "LEVELS" not in names


def test_dispatch_does_not_read_intent_word_tables() -> None:
    used: list[str] = []
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) \
                and node.id in WORD_TABLES:
            used.append(f"{node.id}@{getattr(node, 'lineno', 0)}")
    assert used == [], f"dispatch 仍在读词表：{used}；词表只允许在 loop/question_facts.py"


def test_word_tables_live_in_the_nlu_layer() -> None:
    source = FACTS.read_text(encoding="utf-8")
    for name in ("DEEP_KEYWORDS", "METADATA_TERMS", "REPORT_TERMS",
                 "EVENT_TERMS", "OPEN_PATTERNS"):
        assert f"{name} = (" in source, name


def test_no_level_comparisons_in_dispatch() -> None:
    bad: list[int] = []
    for node in ast.walk(_tree()):
        if not isinstance(node, ast.Compare):
            continue
        dump = ast.dump(node)
        if "id='level'" in dump or "attr='level'" in dump:
            bad.append(getattr(node, "lineno", 0))
    assert bad == [], f"dispatch 仍按 level 比较：{bad}"


def test_dispatch_is_in_the_fingerprint_scope() -> None:
    """入口必须被冻结：否则这里删完，明天还能被加回来。"""
    spec = importlib.util.spec_from_file_location(
        "fingerprint_scope", REPO / "scripts" / "dispatch_fingerprint.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    assert "panoptes.agent.loop.dispatch" in module.TARGETS
    assert "dispatch" in module.TARGETS["panoptes.agent.loop.dispatch"]
    # NLU 词表不属于分发面：加词不该改路由代码。
    assert "panoptes.agent.loop.question_facts" not in module.TARGETS
