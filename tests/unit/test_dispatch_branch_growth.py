"""T087 / T145：分发面只减不增 + 基线指纹冻结（宪法 X / 033 P8）。

三道门禁：

1. `scripts/dispatch_fingerprint.py --check` 必须 OK，且 `combined` 等于
   `contracts/dispatch-baseline.json` 里登记的值（**单点登记：文档/测试不另抄数值**）；
2. `core / intent_rules / loop.dispatch` 的目标函数**分支计数**（if / while / 分发调用 /
   level 比较）不得超过本文件记录的基线上限——只减不增；
3. 范围自检：新增能力只能登记在能力目录，**不得**出现在这三个分发模块的目标集合里。

**2026-11-12（T145 / L3）重新定基线**：dispatch 不再有 `LEVELS/_LEVEL_COST/_ops_for`
与四张词表；`level` 比较在 core 从 7 降到 0、在 dispatch 从 10 降到 0（剩下 1 处是
`coverage_level` 属性的误匹配）。工具选择本身必然有分支，因此 `dispatch` 的 if 上限
按重写后的 21 重新登记；这次重写同时把词表搬去 NLU（`loop/question_facts.py`），
不扩大分发面。任何后续增长仍然失败。
"""

from __future__ import annotations

import ast
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "dispatch_fingerprint.py"
BASELINE = (REPO / "specs" / "033-agent-capability-system" / "contracts"
            / "dispatch-baseline.json")

#: 冻结的分发指纹（2026-11-12 T145 重定；改 baseline 必须同步这里与 change_log）。
FROZEN_COMBINED = "748e157fe476c8c5"

#: 分发模块范围（新增模块进这里 = 扩大分发面，本身就是增长）。
EXPECTED_TARGETS: dict[str, tuple[str, ...]] = {
    "panoptes.agent.core": (
        "handle_turn", "_should_react_observe", "_open_exploration",
        "_explicit_seconds", "_scene_domain", "_LOOK_QUESTION_RE",
    ),
    "panoptes.agent.intent_rules": ("*",),
    "panoptes.agent.loop.dispatch": (
        "dispatch", "_observe_ops", "_selector_ops",
        "legacy_label_for_shape", "classify_mismatch",
        "OPS", "SPEND_OPS", "CONFIRM_CALL_THRESHOLD",
    ),
}

#: 每符号分支上限（2026-11-12 冻结；`structural` = if/while+分发调用+level 比较）。
SYMBOL_CEILINGS: dict[tuple[str, str], dict[str, int]] = {
    # T145：core 执行分支改为读工具计划；level 比较清零。
    ("panoptes.agent.core", "handle_turn"): {"ifs": 35, "whiles": 0, "calls": 4,
                                             "level_cmps": 0},
    ("panoptes.agent.core", "_should_react_observe"): {"ifs": 5, "whiles": 0,
                                                       "calls": 2, "level_cmps": 0},
    ("panoptes.agent.core", "_open_exploration"): {"ifs": 0, "whiles": 0,
                                                   "calls": 1, "level_cmps": 0},
    ("panoptes.agent.core", "_scene_domain"): {"ifs": 1, "whiles": 0, "calls": 0,
                                               "level_cmps": 0},
    ("panoptes.agent.core", "_explicit_seconds"): {"ifs": 0, "whiles": 0, "calls": 0,
                                                   "level_cmps": 0},
    ("panoptes.agent.intent_rules", "rule_classify"): {"ifs": 18, "whiles": 0,
                                                       "calls": 0, "level_cmps": 0},
    ("panoptes.agent.intent_rules", "product_ui_question"): {"ifs": 1, "whiles": 0,
                                                             "calls": 0, "level_cmps": 0},
    ("panoptes.agent.intent_rules", "_video_scope"): {"ifs": 3, "whiles": 0, "calls": 0,
                                                      "level_cmps": 0},
    ("panoptes.agent.intent_rules", "_hits"): {"ifs": 0, "whiles": 0, "calls": 0,
                                               "level_cmps": 0},
    ("panoptes.agent.intent_rules", "_mentions_library"): {"ifs": 0, "whiles": 0,
                                                           "calls": 0, "level_cmps": 0},
    # T145：工具选择替代了 intent→level；level 比较清零（1 是 coverage_level 误匹配）。
    ("panoptes.agent.loop.dispatch", "dispatch"): {"ifs": 23, "whiles": 0, "calls": 0,
                                                   "level_cmps": 1},
    ("panoptes.agent.loop.dispatch", "_observe_ops"): {"ifs": 3, "whiles": 0, "calls": 0,
                                                       "level_cmps": 0},
    ("panoptes.agent.loop.dispatch", "_selector_ops"): {"ifs": 3, "whiles": 0, "calls": 0,
                                                        "level_cmps": 0},
    ("panoptes.agent.loop.dispatch", "legacy_label_for_shape"): {"ifs": 0, "whiles": 0,
                                                                 "calls": 0, "level_cmps": 0},
    ("panoptes.agent.loop.dispatch", "classify_mismatch"): {"ifs": 7, "whiles": 0,
                                                            "calls": 0, "level_cmps": 0},
}

#: 模块级合计上限（同一口径汇总）。
MODULE_CEILINGS: dict[str, dict[str, int]] = {
    "panoptes.agent.core": {"ifs": 41, "whiles": 0, "calls": 7, "level_cmps": 0},
    "panoptes.agent.intent_rules": {"ifs": 22, "whiles": 0, "calls": 0, "level_cmps": 0},
    "panoptes.agent.loop.dispatch": {"ifs": 36, "whiles": 0, "calls": 0, "level_cmps": 1},
}


def _module():
    spec = importlib.util.spec_from_file_location("dispatch_fingerprint_t087", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _source(module_name: str) -> str:
    path = REPO / "src"
    for part in module_name.split("."):
        path = path / part
    return path.with_suffix(".py").read_text(encoding="utf-8")


def _target_nodes(module_name: str, names: tuple[str, ...]) -> dict[str, ast.AST]:
    tree = ast.parse(_source(module_name))
    found: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if names == ("*",) or node.name in names:
                found[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and names != ("*",):
            targets = []
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        targets.append(target.id)
                    elif isinstance(target, (ast.Tuple, ast.List)):
                        targets.extend(elt.id for elt in target.elts
                                       if isinstance(elt, ast.Name))
            elif isinstance(node.target, ast.Name):
                targets.append(node.target.id)
            for name in targets:
                if name in names:
                    found[name] = node
    return found


def _counts(module, node: ast.AST) -> dict[str, int]:
    """与指纹脚本同口径的结构计数。"""
    return {
        "ifs": sum(1 for item in ast.walk(node) if isinstance(item, ast.If)),
        "whiles": sum(1 for item in ast.walk(node) if isinstance(item, ast.While)),
        "calls": sum(1 for item in ast.walk(node)
                     if isinstance(item, ast.Call) and module._call_name(item) in module.DISPATCH_CALLS),
        "level_cmps": sum(1 for item in ast.walk(node)
                          if isinstance(item, ast.Compare) and "level" in ast.dump(item)),
    }


# -- 基线 / 指纹 -------------------------------------------------------

def test_fingerprint_command_is_ok_and_frozen() -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), "--check"],
                          cwd=REPO, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "OK dispatch baseline" in proc.stdout
    module = _module()
    assert module.fingerprint()["combined"] == FROZEN_COMBINED
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    assert baseline["combined"] == FROZEN_COMBINED
    assert baseline["change_log"], "基线变化必须写 change_log"
    assert baseline["how_to_update"].find("--write") >= 0


def test_each_dispatch_symbol_matches_baseline_file() -> None:
    module = _module()
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    current = module.fingerprint()
    for target_module, names in EXPECTED_TARGETS.items():
        assert target_module in current["modules"], target_module
        current_symbols = current["modules"][target_module]
        baseline_symbols = baseline["modules"][target_module]
        if names == ("*",):
            assert set(current_symbols) == set(baseline_symbols), target_module
        else:
            assert set(names) <= set(current_symbols), (target_module, names)
        assert current_symbols == baseline_symbols, target_module


def test_branch_counts_only_decrease() -> None:
    module = _module()
    for (module_name, symbol), ceilings in SYMBOL_CEILINGS.items():
        nodes = _target_nodes(module_name, (symbol,))
        assert symbol in nodes, f"{module_name}:{symbol} 不见了（分发符号被删/改名）"
        counts = _counts(module, nodes[symbol])
        for key, ceiling in ceilings.items():
            assert counts[key] <= ceiling, (
                f"{module_name}:{symbol} 的 {key} 从 {ceiling} 涨到 {counts[key]}"
                "——分发分支只减不增；新增能力必须注册在能力目录，不得进这三个模块")
    for module_name, ceilings in MODULE_CEILINGS.items():
        total = {"ifs": 0, "whiles": 0, "calls": 0, "level_cmps": 0}
        nodes = _target_nodes(module_name, EXPECTED_TARGETS[module_name])
        for node in nodes.values():
            for key, value in _counts(module, node).items():
                total[key] += value
        for key, ceiling in ceilings.items():
            assert total[key] <= ceiling, (module_name, key, ceiling, total[key])


def test_dispatch_scope_has_not_expanded() -> None:
    module = _module()
    assert set(module.TARGETS) == set(EXPECTED_TARGETS)
    assert module.TARGETS == {name: list(names) for name, names in EXPECTED_TARGETS.items()}
    # 能力模块不得进分发指纹目标（否则"加东西不改分发"会被自己绕开）。
    allowed_entry = "panoptes.agent.loop.dispatch"
    assert allowed_entry in module.TARGETS
    assert not any(
        name != allowed_entry and ("dispatch" in name or "multisource" in name
                                   or "camera_topology" in name)
        for name in module.TARGETS)


# -- 机制自检：增长必须被抓到 -------------------------------------------

def test_injected_branch_in_handle_turn_changes_fingerprint_and_count() -> None:
    module = _module()
    source = _source("panoptes.agent.core")
    tree = ast.parse(source)
    target = next(node for node in tree.body
                  if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                  and node.name == "handle_turn")
    before = _counts(module, target)["ifs"]
    target.body.append(ast.If(test=ast.Constant(True), body=[ast.Pass()], orelse=[]))
    ast.fix_missing_locations(tree)
    mutated = ast.unparse(tree)
    assert _counts(module, target)["ifs"] == before + 1
    current = module.fingerprint_source(source, ["handle_turn"])["handle_turn"]
    changed = module.fingerprint_source(mutated, ["handle_turn"])["handle_turn"]
    assert changed != current, "新增分支必须改变分发指纹，否则门禁失效"
    assert before + 1 > SYMBOL_CEILINGS[("panoptes.agent.core", "handle_turn")]["ifs"]


def test_injected_branch_in_dispatch_changes_fingerprint() -> None:
    module = _module()
    source = _source("panoptes.agent.loop.dispatch")
    tree = ast.parse(source)
    target = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "dispatch")
    target.body.append(ast.If(test=ast.Constant(True), body=[ast.Pass()], orelse=[]))
    ast.fix_missing_locations(tree)
    mutated = ast.unparse(tree)
    current = module.fingerprint_source(source, ["dispatch"])["dispatch"]
    changed = module.fingerprint_source(mutated, ["dispatch"])["dispatch"]
    assert changed != current


def test_docstring_only_change_keeps_fingerprint() -> None:
    module = _module()
    source = _source("panoptes.agent.core")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "handle_turn":
            node.body.insert(0, ast.Expr(value=ast.Constant("只改文档字符串")))
            break
    mutated = ast.unparse(tree)
    assert (module.fingerprint_source(mutated, ["handle_turn"])["handle_turn"]
            == module.fingerprint_source(source, ["handle_turn"])["handle_turn"])
