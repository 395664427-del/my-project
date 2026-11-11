"""T087：分发分支只减不增 + 基线指纹冻结（宪法 X / 033 P8）。

三道门禁：

1. `scripts/dispatch_fingerprint.py --check` 必须 OK，且 `combined` 等于
   `contracts/dispatch-baseline.json` 里登记的值（**单点登记：文档/测试不另抄数值**；
   本文件 `FROZEN_COMBINED` 只是镜像 baseline 的断言锚点）；
2. `core / intent_rules` 的目标函数**分支计数**（if / while / 分发调用 /
   level 比较）不得超过本文件记录的基线上限——只减不增；
3. 机制自检：往 `handle_turn` 里加一个分支 / 往词表加一个词，指纹与分支数都会变；
   新增能力只能登记在能力目录，**不得**出现在这三个分发模块的目标集合里。

"上限"是 2026-11-10 冻结值（与 baseline 的 `combined` 对应）。合法删除/迁移必须
同时重写 baseline（`--write` + change_log）并更新本文件的 `FROZEN_COMBINED` 与上限，
不能只改一边。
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

#: 冻结的分发指纹（033 T014/T087；任何变化都必须显式改 baseline + change_log）。
#: 镜像 `contracts/dispatch-baseline.json` 的 `combined`：改 baseline 必须同步这里，
#: 而改这里必须先有 change_log 记录（见模块 docstring 的三道门禁）。
FROZEN_COMBINED = "48239650f38cab5c"

#: 分发模块范围（新增模块进这里 = 扩大分发面，本身就是增长）。
EXPECTED_TARGETS: dict[str, tuple[str, ...]] = {
    "panoptes.agent.core": (
        "handle_turn", "_should_react_observe", "_open_exploration",
        "_explicit_seconds", "_scene_domain",
        "_LOOK_QUESTION_RE", "_EVENT_TERMS", "_OPEN_PATTERNS",
    ),
    "panoptes.agent.intent_rules": ("*",),
    # 2026-11-11 v3（analyze C2）：唯一执行循环的计划入口必须同样被冻结。
    "panoptes.agent.loop.dispatch": (
        "dispatch", "_ops_for", "explicit_from_wording",
        "is_metadata_question", "is_explicit_report", "_normalized_explicit",
        "LEVELS", "DEEP_KEYWORDS", "METADATA_TERMS", "REPORT_TERMS",
        "_EVENT_TERMS", "_OPEN_PATTERNS", "_LEVEL_COST", "_DEEP_A2_COST",
    ),
}

#: 每符号分支上限（2026-11-10 冻结；`structural` = if/while+分发调用+level 比较）。
SYMBOL_CEILINGS: dict[tuple[str, str], dict[str, int]] = {
    # T123 cutover：core 不再调用 select_ladder，ifs 37→36、分发调用 5→4（唯一来源是 dispatch）。
    # T125 删除旧路由：planning 整体退出分发面；core 的调用名由 `_is_explicit_report`
    # 改为 `is_explicit_report`（同一处判定，计数不变）。
    ("panoptes.agent.core", "handle_turn"): {"ifs": 36, "whiles": 0, "calls": 4, "level_cmps": 7},
    ("panoptes.agent.core", "_should_react_observe"): {"ifs": 5, "whiles": 0, "calls": 2, "level_cmps": 0},
    ("panoptes.agent.core", "_open_exploration"): {"ifs": 3, "whiles": 0, "calls": 1, "level_cmps": 0},
    ("panoptes.agent.core", "_scene_domain"): {"ifs": 1, "whiles": 0, "calls": 0, "level_cmps": 0},
    ("panoptes.agent.core", "_explicit_seconds"): {"ifs": 0, "whiles": 0, "calls": 0, "level_cmps": 0},
    ("panoptes.agent.intent_rules", "rule_classify"): {"ifs": 18, "whiles": 0, "calls": 0, "level_cmps": 0},
    ("panoptes.agent.intent_rules", "product_ui_question"): {"ifs": 1, "whiles": 0, "calls": 0, "level_cmps": 0},
    ("panoptes.agent.intent_rules", "_video_scope"): {"ifs": 3, "whiles": 0, "calls": 0, "level_cmps": 0},
    ("panoptes.agent.intent_rules", "_hits"): {"ifs": 0, "whiles": 0, "calls": 0, "level_cmps": 0},
    ("panoptes.agent.intent_rules", "_mentions_library"): {"ifs": 0, "whiles": 0, "calls": 0, "level_cmps": 0},
    # v3：入口纳入冻结。dispatch 的 19 个 if 正是 L3 要删的意图/档位分支，只减不增。
    ("panoptes.agent.loop.dispatch", "dispatch"): {"ifs": 19, "whiles": 0, "calls": 2, "level_cmps": 10},
    ("panoptes.agent.loop.dispatch", "_ops_for"): {"ifs": 5, "whiles": 0, "calls": 0, "level_cmps": 4},
    ("panoptes.agent.loop.dispatch", "explicit_from_wording"): {"ifs": 1, "whiles": 0, "calls": 0, "level_cmps": 0},
    ("panoptes.agent.loop.dispatch", "is_metadata_question"): {"ifs": 0, "whiles": 0, "calls": 0, "level_cmps": 0},
    ("panoptes.agent.loop.dispatch", "is_explicit_report"): {"ifs": 0, "whiles": 0, "calls": 0, "level_cmps": 0},
    ("panoptes.agent.loop.dispatch", "_normalized_explicit"): {"ifs": 2, "whiles": 0, "calls": 0, "level_cmps": 0},
}

#: 模块级合计上限（同一口径汇总）。
MODULE_CEILINGS: dict[str, dict[str, int]] = {
    "panoptes.agent.core": {"ifs": 46, "whiles": 0, "calls": 8, "level_cmps": 7},
    "panoptes.agent.intent_rules": {"ifs": 22, "whiles": 0, "calls": 0, "level_cmps": 0},
    "panoptes.agent.loop.dispatch": {"ifs": 27, "whiles": 0, "calls": 2, "level_cmps": 14},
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
    # 2026-11-11 v3：`loop.dispatch` **是**入口，必须进入；其余 dispatch* 模块仍禁止。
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
    # 在函数体末尾插一个 `if True: pass`（模拟"为赶需求加一条分发分支"）
    target.body.append(ast.If(test=ast.Constant(True), body=[ast.Pass()], orelse=[]))
    ast.fix_missing_locations(tree)
    mutated = ast.unparse(tree)
    assert _counts(module, target)["ifs"] == before + 1
    current = module.fingerprint_source(source, ["handle_turn"])["handle_turn"]
    changed = module.fingerprint_source(mutated, ["handle_turn"])["handle_turn"]
    assert changed != current, "新增分支必须改变分发指纹，否则门禁失效"
    assert before + 1 > SYMBOL_CEILINGS[("panoptes.agent.core", "handle_turn")]["ifs"]


def test_injected_keyword_in_word_table_changes_fingerprint() -> None:
    module = _module()
    source = _source("panoptes.agent.core")
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "_EVENT_TERMS"
                for target in node.targets):
            node.value = ast.Tuple(elts=[*node.value.elts, ast.Constant("新事件词")],
                                   ctx=ast.Load())
            break
    mutated = ast.unparse(tree)
    current = module.fingerprint_source(source, ["_EVENT_TERMS"])["_EVENT_TERMS"]
    changed = module.fingerprint_source(mutated, ["_EVENT_TERMS"])["_EVENT_TERMS"]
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
