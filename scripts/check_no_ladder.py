"""防回退门禁（033 T155 / FR-110 / 宪法 X）：一个循环，不再有档位分支。

扫描**执行/计划代码**，禁止把 `level` 重新变成分支条件：

- `level == "A3"` / `level in ("A3", "A4")` / `getattr(x, "level")` 比较；
- `if ... "A3" ...`、`if ... "A4" ...` 这类以档位字符串为条件的判断；
- 执行模块里出现 `LEVELS`（档位枚举）定义或导入。

允许（不是分支，只是旧输出/迁移映射）：

- `legacy_label` 属性、`answer.level` 字段、`level="A0"` 这类**参数/标签**；
- `_LEGACY_BY_SHAPE` 映射表；
- 注释与文档字符串。

用法：

    python scripts/check_no_ladder.py            # 扫描默认范围
    python scripts/check_no_ladder.py --json     # 机器可读
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

#: 默认扫描范围：唯一执行循环的计划/执行面。
DEFAULT_TARGETS: tuple[str, ...] = (
    "src/panoptes/agent/core.py",
    "src/panoptes/agent/agent_runtime.py",
    "src/panoptes/agent/loop/catalogue.py",
    "src/panoptes/agent/loop/counting.py",
    "src/panoptes/agent/loop/dispatch.py",
    "src/panoptes/agent/loop/deliverables.py",
    "src/panoptes/agent/loop/pipeline_tool.py",
    "src/panoptes/agent/loop/question_facts.py",
    "src/panoptes/agent/loop/runtime.py",
)

#: 档位字面量（只允许出现在 legacy 标签/映射/参数里，不允许出现在条件里）。
LADDER_LITERALS = frozenset({"A0", "A1", "A2", "A3", "A4"})

#: 允许出现档位字面量的“标签/映射”上下文（按变量名/函数名识别）。
_LABEL_HINTS = ("legacy", "label", "title", "zh", "en", "reason", "message",
                "proposed_level", "answer", "coverage", "pseudo_plan", "plan_for",
                "executed_for_level", "reason_for_level", "issue_confirmation")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    kind: str
    detail: str

    def as_dict(self) -> dict:
        return {"path": self.path, "line": self.line, "kind": self.kind,
                "detail": self.detail}


def _is_level_node(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "level"
    if isinstance(node, ast.Attribute):
        return node.attr == "level"
    if isinstance(node, ast.Call):  # dict.get("level")
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "get" and node.args:
            arg = node.args[0]
            return isinstance(arg, ast.Constant) and str(arg.value) == "level"
    if isinstance(node, ast.Call):  # getattr(x, "level")
        func = node.func
        if isinstance(func, ast.Name) and func.id == "getattr" and len(node.args) >= 2:
            arg = node.args[1]
            return isinstance(arg, ast.Constant) and str(arg.value) == "level"
    return False


def _has_ladder_literal(node: ast.AST) -> bool:
    return any(isinstance(item, ast.Constant) and item.value in LADDER_LITERALS
               for item in ast.walk(node))


def _inside_label_call(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    """档位字面量出现在“标签/文案/映射”里（不在 if 条件里）是允许的。"""
    current = parents.get(node)
    while current is not None:
        if isinstance(current, ast.Call):
            func = current.func
            name = func.id if isinstance(func, ast.Name) else (
                func.attr if isinstance(func, ast.Attribute) else "")
            if any(hint in name.lower() for hint in _LABEL_HINTS):
                return True
        current = parents.get(current)
    return False


def scan_source(source: str, path: str = "") -> list[Finding]:
    """扫描一份源码；返回违规列表（空 = 通过）。"""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:  # 语法坏文件本身就是问题
        return [Finding(path, int(exc.lineno or 0), "syntax_error", str(exc))]
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            if any(_is_level_node(item) for item in operands):
                findings.append(Finding(
                    path, getattr(node, "lineno", 0), "level_comparison",
                    "execution code compares level: " + ast.unparse(node)[:160]))
            elif _has_ladder_literal(node) and not _inside_label_call(node, parents):
                findings.append(Finding(
                    path, getattr(node, "lineno", 0), "ladder_comparison",
                    "execution code branches on a ladder literal: "
                    + ast.unparse(node)[:160]))
        if isinstance(node, ast.If):
            if _has_ladder_literal(node.test) and not _inside_label_call(node.test, parents):
                findings.append(Finding(
                    path, getattr(node, "lineno", 0), "ladder_branch",
                    "if-condition uses a ladder literal: " + ast.unparse(node.test)[:160]))
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [alias.name for alias in node.names]
            module = getattr(node, "module", "") or ""
            if "LEVELS" in names and "dispatch" in module:
                findings.append(Finding(
                    path, getattr(node, "lineno", 0), "levels_import",
                    "imports the removed LEVELS enum from dispatch"))
    return findings


def scan_file(path: Path) -> list[Finding]:
    if not path.is_file():
        return [Finding(str(path), 0, "missing", "target file does not exist")]
    return scan_source(path.read_text(encoding="utf-8"), str(path))


def scan(targets: tuple[str, ...] = DEFAULT_TARGETS) -> list[Finding]:
    findings: list[Finding] = []
    for target in targets:
        findings.extend(scan_file(REPO / target))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="禁档位回潮：执行/计划代码不得按 level 分支")
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    parser.add_argument("--target", action="append", default=[],
                        help="覆盖默认扫描文件（相对仓库根，可多次）")
    args = parser.parse_args(argv)
    targets = tuple(args.target) if args.target else DEFAULT_TARGETS
    findings = scan(targets)
    if args.json:
        print(json.dumps({"ok": not findings, "findings": [f.as_dict() for f in findings]},
                         ensure_ascii=False, indent=2))
    else:
        if not findings:
            print(f"OK no-ladder: {len(targets)} files, 0 findings")
        for item in findings:
            print(f"{item.path}:{item.line}: {item.kind}: {item.detail}")
    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())
