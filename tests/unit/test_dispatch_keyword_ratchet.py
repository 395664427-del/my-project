"""v3 / analyze C2：`loop.dispatch` 的意图分支与关键词表**只减不增**。

为什么需要这一条：指纹只能证明"源码变了"，不能告诉评审"变的是不是又一条
`intent == ...` 或一张新词表"。L3（T145）要求把这两类都降到 0；在完成前，
本测试把当前数量**钉死**，任何新增都会失败，并给出"应该做成工具/知识"的提示。
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DISPATCH = REPO / "src" / "panoptes" / "agent" / "loop" / "dispatch.py"

#: 2026-11-11 v3 冻结值（L3 必须降到 0；只允许变小）。
MAX_INTENT_BRANCHES = 9  # 8 处 `intent ==` + 1 处 `intent in (...)`
MAX_WORD_TABLE_USES = 5

WORD_TABLES = {
    "DEEP_KEYWORDS", "METADATA_TERMS", "REPORT_TERMS",
    "_EVENT_TERMS", "_OPEN_PATTERNS",
}


def _tree() -> ast.Module:
    return ast.parse(DISPATCH.read_text(encoding="utf-8"))


def _intent_branches(tree: ast.Module) -> list[int]:
    """`intent == "..."` / `intent != "..."` 形式的等值判断链（含 elif）。"""
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        left = node.left
        if isinstance(left, ast.Name) and left.id == "intent":
            lines.append(getattr(node, "lineno", 0))
    return sorted(lines)


def _word_table_uses(tree: ast.Module) -> list[str]:
    """直接读取词表常量（DEEP_KEYWORDS / METADATA_TERMS / ...）的位置。"""
    used: list[str] = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                and node.id in WORD_TABLES):
            used.append(f"{node.id}@{getattr(node, 'lineno', 0)}")
    return sorted(set(used))


def test_intent_branches_do_not_grow() -> None:
    found = _intent_branches(_tree())
    assert len(found) <= MAX_INTENT_BRANCHES, (
        f"dispatch.py 的 intent== 分支从 {MAX_INTENT_BRANCHES} 涨到 {len(found)}"
        f"（行 {found}）。v3 的 L3 要求降到 0：新增能力应做成工具/知识，"
        "不得按意图选择路径。")


def test_word_table_uses_do_not_grow() -> None:
    used = _word_table_uses(_tree())
    assert len(used) <= MAX_WORD_TABLE_USES, (
        f"dispatch.py 直接读取关键词表的次数从 {MAX_WORD_TABLE_USES} 涨到 {len(used)}"
        f"（{used}）。关键词只允许出现在工具描述、场景知识与提示中。")


def test_dispatch_is_in_the_fingerprint_scope() -> None:
    """入口必须被冻结：否则这里删完，明天还能被加回来。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "fingerprint_scope", REPO / "scripts" / "dispatch_fingerprint.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    assert "panoptes.agent.loop.dispatch" in module.TARGETS
    assert "dispatch" in module.TARGETS["panoptes.agent.loop.dispatch"]
