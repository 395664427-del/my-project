#!/usr/bin/env python3
"""分发模块指纹（033 T014 / 宪法 X）。

**为什么**："不要写死"是口号，拦不住半年后有人为了赶需求加一条
`if "车牌" in text`。本脚本把分发模块的**结构**（函数体 AST + 模块级词表）
归一化后哈希；`--check` 与 `specs/033-*/contracts/dispatch-baseline.json`
比对，任何新增分支/词表都会让指纹变化，从而在 CI 里失败。

更新流程（必须显式）：
1. 确认改动属于"删除/迁移分发规则"而不是新增；
2. `python scripts/dispatch_fingerprint.py --write`；
3. 在 PR 里贴出 `git diff` 的 baseline 变化与理由。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
BASELINE = REPO / "specs" / "033-agent-capability-system" / "contracts" / "dispatch-baseline.json"

#: 分发模块的范围（与 033 spec §"分发模块到底指哪些代码"一致）。
#: 2026-11-11 T125：`panoptes.agent.planning` 已退场（旧档位路由与词表删除），
#: 它不再参与任何路由判断，因此也不该继续占用分发面的门禁。
#: `"*"` 表示"该模块全部模块级赋值与函数"（用于词表文件）。
TARGETS: dict[str, list[str]] = {
    "panoptes.agent.core": [
        "handle_turn", "_should_react_observe", "_open_exploration",
        "_explicit_seconds", "_scene_domain",
        "_LOOK_QUESTION_RE",
    ],
    "panoptes.agent.intent_rules": ["*"],
    # 2026-11-11 v3（analyze C2）：`loop.dispatch` 是唯一执行循环的计划入口，
    # 必须和 core 一样被冻结；否则“新增能力不改循环”无法判定。
    # 2026-11-12 v3 / T145：词表与 level 已删除；冻结的是"工具计划选择"本身。
    "panoptes.agent.loop.dispatch": [
        "dispatch", "_observe_ops", "_selector_ops",
        "legacy_label_for_shape", "classify_mismatch",
        "OPS", "SPEND_OPS", "CONFIRM_CALL_THRESHOLD",
    ],
}


def _module_path(module: str) -> Path:
    return SRC.joinpath(*module.split(".")).with_suffix(".py")


def _strip_docstring(node: ast.AST) -> ast.AST:
    body = getattr(node, "body", None)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        node.body = body[1:]
    return node


DISPATCH_CALLS = {
    "_should_react_observe", "_open_exploration", "_explicit_seconds",
    "_scene_domain", "is_metadata_question", "is_explicit_report",
}


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _dispatch_structure(fn: ast.AST) -> str:
    """只保留"分发相关结构"：分支条件 + 分发调用 + level 比较。

    整函数 AST 会把无关改动（例如给 citation 加一个字段）也算作分发漂移，
    让门禁变成噪声；这里只盯**决定路径的东西**。
    """
    parts: list[str] = []
    for node in ast.walk(fn):
        if isinstance(node, ast.If):
            parts.append("IF:" + ast.dump(node.test, annotate_fields=True,
                                          include_attributes=False))
        elif isinstance(node, ast.While):
            parts.append("WHILE:" + ast.dump(node.test, annotate_fields=True,
                                             include_attributes=False))
        elif isinstance(node, ast.Call) and _call_name(node) in DISPATCH_CALLS:
            parts.append("CALL:" + _call_name(node))
        elif isinstance(node, ast.Compare):
            dumped = ast.dump(node, annotate_fields=True, include_attributes=False)
            if "level" in dumped:
                parts.append("CMP:" + dumped)
    return "\n".join(parts)


def _dump(node: ast.AST) -> str:
    node = _strip_docstring(node)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return _dispatch_structure(node)
    return ast.dump(node, annotate_fields=True, include_attributes=False)


def fingerprint_source(source: str, targets: list[str]) -> dict[str, str]:
    """对一段源码按符号列表做归一化指纹；`*` 展开为该模块全部顶层定义。"""
    tree = ast.parse(source)
    found: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            names: list[str] = []
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        names.append(tgt.id)
                    elif isinstance(tgt, (ast.Tuple, ast.List)):
                        names.extend(e.id for e in tgt.elts if isinstance(e, ast.Name))
            elif isinstance(node.target, ast.Name):
                names.append(node.target.id)
            for name in names:
                found[name] = node
    selected: dict[str, ast.AST] = {}
    if "*" in targets:
        selected = dict(found)
    else:
        for name in targets:
            if name in found:
                selected[name] = found[name]
            else:  # 符号被删/改名同样是分发变化
                selected[name] = ast.Constant(value="<missing>")
    return {name: hashlib.sha256(_dump(node).encode("utf-8")).hexdigest()[:16]
            for name, node in sorted(selected.items())}


def fingerprint() -> dict:
    symbols: dict[str, str] = {}
    per_module: dict[str, dict[str, str]] = {}
    for module, targets in TARGETS.items():
        path = _module_path(module)
        if not path.is_file():
            raise SystemExit(f"分发模块缺失：{path}")
        hashes = fingerprint_source(path.read_text(encoding="utf-8"), targets)
        per_module[module] = hashes
        for name, digest in hashes.items():
            symbols[f"{module}:{name}"] = digest
    combined = hashlib.sha256(
        json.dumps(symbols, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:16]
    return {
        "version": 1,
        "algo": "ast-normalized-sha256-16",
        "modules": per_module,
        "combined": combined,
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "how_to_update": "仅在删除/迁移分发规则时：python scripts/dispatch_fingerprint.py --write",
    }


def check() -> int:
    if not BASELINE.is_file():
        print(f"缺少基线：{BASELINE}（先 --write 并提交）", file=sys.stderr)
        return 2
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    current = fingerprint()
    if baseline.get("combined") == current["combined"]:
        print(f"OK dispatch baseline {current['combined']}")
        return 0
    old = baseline.get("modules") or {}
    new = current["modules"]
    print("分发模块指纹变化（宪法 X：新增能力不得改分发）", file=sys.stderr)
    for module in sorted(set(old) | set(new)):
        old_syms, new_syms = old.get(module, {}), new.get(module, {})
        for name in sorted(set(old_syms) | set(new_syms)):
            if old_syms.get(name) != new_syms.get(name):
                print(f"  {module}:{name} {old_syms.get(name)} -> {new_syms.get(name)}",
                      file=sys.stderr)
    print(f"combined {baseline.get('combined')} -> {current['combined']}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="与基线比对（CI）")
    group.add_argument("--write", action="store_true", help="重写基线（需理由）")
    args = parser.parse_args(argv)
    data = fingerprint()
    if args.write:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        # 保留人工维护的 change_log / how_to_update：--write 只重算指纹，不该抹掉
        # 「为什么改」的证据（此前会整文件覆盖，导致每次都要手工补回）。
        metadata: dict[str, object] = {}
        if BASELINE.is_file():
            try:
                old = json.loads(BASELINE.read_text(encoding="utf-8"))
            except ValueError:
                old = {}
            for key in ("how_to_update", "change_log"):
                if old.get(key):
                    metadata[key] = old[key]
        BASELINE.write_text(json.dumps({**data, **metadata}, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
        print(f"wrote {BASELINE} combined={data['combined']}")
        return 0
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
