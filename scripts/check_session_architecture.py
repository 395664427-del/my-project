#!/usr/bin/env python3
"""043 T008：统一调查会话的执行架构只读门禁。

默认（无参数或 ``--check``）同时执行两类检查：

* ``legacy-no-growth``：已登记的遗留执行器、前置 Planner、静态空参数、
  清证据与权威 writer 只能减少，不能新增或改头换面；
* ``reviewed-fingerprints``：登记符号的 AST 结构指纹不得未经评审变化。

``--session-only`` 是目标态硬门：上述禁止模式的当前数量必须全部为零。
本脚本没有 ``--write``，也不会自动重写任何 baseline。原始文件 SHA256 在
``legacy-execution-baseline.json`` 中作为取证快照；门禁使用去 docstring 的
AST，因此只改文档字符串不会被误判为执行架构变化。

离线用法：
    python scripts/check_session_architecture.py
    python scripts/check_session_architecture.py --check --json
    python scripts/check_session_architecture.py --session-only
"""

from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

REPO = Path(__file__).resolve().parents[1]
CONTRACTS = REPO / "specs" / "043-unified-investigation-session" / "contracts"
ARCHITECTURE_BASELINE = CONTRACTS / "architecture-baseline.json"
LEGACY_BASELINE = CONTRACTS / "legacy-execution-baseline.json"

# 除冻结文件外，还扫描这些生产目录，防止用新文件绕过“禁止第二内核/账本”。
DEFAULT_DISCOVERY_ROOTS = (
    "src/panoptes/agent/session",
    "src/panoptes/agent/loop",
    "src/panoptes/agent/reasoning",
    "src/panoptes/agent/harness",
    "src/panoptes/evidence",
)
DEFAULT_DISCOVERY_FILES = (
    "src/panoptes/agent/core.py",
    "src/panoptes/agent/agent_runtime.py",
    "src/panoptes/agent/scene_guard.py",
    "src/panoptes/agent/planning.py",
    "src/panoptes/agent/plan_tools.py",
    "src/panoptes/agent/run_record.py",
    "src/panoptes/agent/run_events.py",
    "src/panoptes/agent/jobs/runner.py",
    "src/panoptes/models/budget.py",
    "src/panoptes/platform/agent_api.py",
)

RULE_DESCRIPTIONS = {
    "shape_execution_branch": "shape/question-shape selects an execution branch",
    "intent_execution_branch": "intent selects an execution branch",
    "generic_fallback_scan": "scene mismatch falls back to fixed scan/generic execution",
    "react_pre_planner": "a planner runs before or beside the authoritative ReAct loop",
    "planner_unit": "an independent Planner class/factory is declared",
    "fixed_prompt_tool_sequence": "a fixed tool sequence is embedded in an executable prompt",
    "static_empty_args": "a static tool plan uses empty args",
    "accept_evidence_clear": "the ReAct accept path clears formal observations/evidence ids",
    "degraded_evidence_clear": "the degraded path clears formal observations/evidence ids",
    "run_store_declaration": "an additional run/trace store type is declared",
    "run_store_writer": "an authoritative run/trace writer function is declared",
    "second_authoritative_writer": "a second authoritative Writer type is declared",
    "state_writer": "a legacy/local investigation-state writer remains authoritative",
    "cost_writer": "a legacy/local budget or cost writer remains authoritative",
    "syntax_error": "a production source file cannot be parsed",
    "missing_source": "a fingerprinted production source file is missing",
}
SESSION_ZERO_RULES = frozenset(RULE_DESCRIPTIONS)
_TOOL_SEQUENCE_NAMES = ("motion_map", "scan", "dense_frames", "zoom")
WORKING_SET_STORE_SYMBOLS = {
    "src/panoptes/agent/session/store.py": {"InvestigationSessionStore"},
}

# Symbol-specific rules avoid treating pure factories/read projections as writers.
# Generic verb rules below still catch a newly introduced local writer in a new file.
STATE_WRITER_SYMBOLS = {
    "src/panoptes/agent/core.py": {"_finish_run", "_remember_evidence_unit"},
    "src/panoptes/agent/agent_runtime.py": {"_note_tool_coverage"},
    "src/panoptes/agent/planning.py": {
        "persist_plan", "issue_confirmation", "confirm_plan", "save_replan"},
    "src/panoptes/agent/loop/runtime.py": {"note_coverage"},
    "src/panoptes/agent/loop/state.py": {
        "InvestigationState.evolve", "InvestigationState.record_cost",
        "InvestigationState.add_observation", "InvestigationState.add_step",
        "InvestigationState.transition", "InvestigationState.start"},
    "src/panoptes/agent/loop/store.py": {"save"},
    "src/panoptes/agent/run_record.py": {"write", "patch", "sync_task_status"},
    "src/panoptes/agent/reasoning/controller.py": {
        "ReasoningController._write_claim", "ReasoningController._write_memory",
        "ReasoningController._persist_observations"},
    "src/panoptes/agent/jobs/runner.py": {"create_job", "persist_state", "_finish", "_write"},
    "src/panoptes/platform/agent_api.py": {
        "_record_flow_run", "_finish_chat_investigation",
        "mount_agent_api.confirm_agent_plan"},
}
COST_WRITER_SYMBOLS = {
    "src/panoptes/agent/loop/state.py": {
        "_charge", "InvestigationState.record_cost", "InvestigationState.add_observation"},
    "src/panoptes/agent/loop/service.py": {"_drain_usage", "_record_synthesis"},
    "src/panoptes/agent/loop/planner.py": {"Planner._record"},
    "src/panoptes/agent/loop/store.py": {"save"},
    "src/panoptes/agent/harness/budget.py": {
        "HarnessBudget.observe_model", "HarnessBudget.before_tool",
        "HarnessBudget.begin_iteration"},
    "src/panoptes/agent/harness/runlog.py": {"DbRunLog.finish", "JsonlRunLog.finish"},
    "src/panoptes/agent/run_record.py": {"write", "patch"},
    "src/panoptes/agent/reasoning/budget.py": {
        "BudgetLedger.record_observe", "BudgetLedger.record_round"},
    "src/panoptes/agent/reasoning/costs.py": {"ModelCallRecord.finish", "CostLedger.add"},
    "src/panoptes/models/budget.py": {
        "BudgetLedger.record_call", "BudgetLedger.apply_next_degrade",
        "BudgetLedger.record_payload_downgrade", "BudgetLedger.mark_skipped"},
    "src/panoptes/agent/jobs/runner.py": {"persist_state"},
}
GENERIC_STATE_WRITER_NAMES = frozenset({
    "persist_state", "save_state", "write_state", "patch_state",
    "write_working_set", "persist_working_set",
})
GENERIC_COST_WRITER_NAMES = frozenset({
    "record_cost", "append_cost", "charge_budget",
    "record_call", "record_observe", "observe_model",
})
DOMAIN_TERMS = frozenset({
    "traffic", "road_traffic", "rail_transit", "indoor_public", "water_level",
    "collision", "road_debris", "wrong_way", "flow_stats", "zone_intrusion",
    "rail_intrusion", "train", "film",
})

PRODUCTION_ENTRY_MODULES: tuple[str, ...] = (
    "panoptes.platform.agent_api",
    "panoptes.agent.core",
)

# 043 T175: critical public capabilities that MUST remain reachable from
# platform/agent_api.py or agent/core.py in production code.
REQUIRED_PRODUCTION_CAPABILITIES: tuple[dict[str, str], ...] = (
    {
        "id": "update_question_graph",
        "module": "panoptes.agent.session.question_tools",
        "path": "src/panoptes/agent/session/question_tools.py",
        "match_kind": "name",
        "symbol": "update_question_graph",
    },
    {
        "id": "update_hypotheses",
        "module": "panoptes.agent.session.hypothesis_tools",
        "path": "src/panoptes/agent/session/hypothesis_tools.py",
        "match_kind": "name",
        "symbol": "update_hypotheses",
    },
    {
        "id": "EntityRegistry",
        "module": "panoptes.agent.session.entity_tools",
        "path": "src/panoptes/agent/session/entity_tools.py",
        "match_kind": "name",
        "symbol": "EntityRegistry",
    },
    {
        "id": "adjudicate_candidate",
        "module": "panoptes.agent.session.review_adjudication",
        "path": "src/panoptes/agent/session/review_adjudication.py",
        "match_kind": "name",
        "symbol": "adjudicate_candidate",
    },
    {
        "id": "MultiSourceCoordinator",
        "module": "panoptes.agent.session.multisource",
        "path": "src/panoptes/agent/session/multisource.py",
        "match_kind": "name",
        "symbol": "MultiSourceCoordinator",
    },
    {
        "id": "observation_from_frames",
        "module": "panoptes.agent.loop.runtime",
        "path": "src/panoptes/agent/loop/runtime.py",
        "match_kind": "name",
        "symbol": "observation_from_frames",
    },
    {
        "id": "CoverageCube.assess_negative",
        "module": "panoptes.evidence.coverage",
        "path": "src/panoptes/evidence/coverage.py",
        "match_kind": "name",
        "symbol": "assess_negative",
    },
    {
        "id": "gap_scan.v1",
        "module": "panoptes.signals.gap_scan",
        "path": "src/panoptes/signals/gap_scan.py",
        "match_kind": "symbol_or_import",
        "symbol": "gap_scan",
    },
)

WIRING_DISCOVERY_ROOTS: tuple[str, ...] = (
    "src/panoptes/agent/session",
    "src/panoptes/evidence",
)


def _module_name_for_source(repo_root: Path, file_path: Path) -> tuple[str, bool] | None:
    src_root = repo_root / "src"
    try:
        rel = file_path.relative_to(src_root).with_suffix("")
    except ValueError:
        return None
    parts = list(rel.parts)
    if not parts:
        return None
    is_pkg = parts[-1] == "__init__"
    if is_pkg:
        parts = parts[:-1]
    if not parts:
        return None
    return ".".join(parts), is_pkg


def _resolve_import_module(cur_mod: str, is_pkg: bool, level: int, module: str | None) -> str:
    if level == 0:
        return module or ""
    parts = cur_mod.split(".")
    base = parts if is_pkg else parts[:-1]
    if level > 1:
        trim = level - 1
        base = base[:-trim] if trim < len(base) else []
    if module:
        return ".".join([*base, module]) if base else module
    return ".".join(base)


def _build_production_graph(repo_root: Path) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Build AST import + external-reference reachability graph across ``src/``."""
    src_root = repo_root / "src"
    mod_meta: dict[str, dict[str, Any]] = {}
    if not src_root.is_dir():
        return {}, set()
    py_files = sorted(src_root.rglob("*.py"))
    for path in py_files:
        info = _module_name_for_source(repo_root, path)
        if info is None:
            continue
        mod, is_pkg = info
        mod_meta[mod] = {
            "path": str(path.relative_to(repo_root)).replace("\\", "/"),
            "is_pkg": is_pkg,
            "imports": set(),
            "names": set(),
            "literals": set(),
            "public_symbols": [],
        }
    for mod, meta in mod_meta.items():
        path = repo_root / meta["path"]
        try:
            tree = normalized_tree(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for top in tree.body:
            if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if not top.name.startswith("_"):
                    meta["public_symbols"].append(top.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                target = _resolve_import_module(mod, meta["is_pkg"], node.level, node.module)
                if target in mod_meta:
                    meta["imports"].add(target)
                for alias in node.names:
                    meta["names"].add(alias.name)
                    sub = f"{target}.{alias.name}" if target else alias.name
                    if sub in mod_meta:
                        meta["imports"].add(sub)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in mod_meta:
                        meta["imports"].add(alias.name)
            elif isinstance(node, ast.Name):
                meta["names"].add(node.id)
            elif isinstance(node, ast.Attribute):
                meta["names"].add(node.attr)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                meta["literals"].add(node.value)

    reachable: set[str] = {root for root in PRODUCTION_ENTRY_MODULES if root in mod_meta}
    queue = sorted(reachable)
    while queue:
        cur = queue.pop(0)
        for nxt in sorted(mod_meta[cur]["imports"]):
            if nxt not in reachable:
                reachable.add(nxt)
                queue.append(nxt)
    return mod_meta, reachable


def evaluate_production_wiring(
    repo_root: Path,
    baseline: dict[str, Any] | None = None,
    *,
    strict_wiring: bool = False,
) -> dict[str, Any]:
    """043 T175: assert public session/evidence capabilities have live production callers."""
    mod_meta, reachable = _build_production_graph(repo_root)
    roots_present = [root for root in PRODUCTION_ENTRY_MODULES if root in mod_meta]
    base_cfg = (baseline or {}).get("wiring_baseline") or {}
    known_critical = set(str(x) for x in (base_cfg.get("known_unwired_critical") or ()))
    known_modules = set(str(x) for x in (base_cfg.get("known_unwired_modules") or ()))

    critical_rows: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    for spec in REQUIRED_PRODUCTION_CAPABILITIES:
        cid = spec["id"]
        mod = spec["module"]
        symbol = spec["symbol"]
        mod_ok = mod in reachable
        ext_mods = [m for m in reachable if m != mod]
        if spec["match_kind"] == "literal":
            caller_mods = sorted(
                mod_meta[m]["path"] for m in ext_mods if symbol in mod_meta[m]["literals"]
            )
        elif spec["match_kind"] == "symbol_or_import":
            caller_mods = sorted(
                mod_meta[m]["path"]
                for m in ext_mods
                if mod in mod_meta[m]["imports"] or symbol in mod_meta[m]["names"]
            )
        else:
            caller_mods = sorted(
                mod_meta[m]["path"] for m in ext_mods if symbol in mod_meta[m]["names"]
            )
        wired = bool(mod_ok and caller_mods)
        row = {
            "id": cid,
            "module": mod,
            "path": spec["path"],
            "symbol": symbol,
            "wired": wired,
            "module_reachable": mod_ok,
            "caller_count": len(caller_mods),
            "callers": caller_mods[:8],
        }
        critical_rows.append(row)
        if not wired:
            gaps.append({
                "kind": "critical_capability",
                "id": cid,
                "path": spec["path"],
                "symbol": symbol,
                "reason": "no_production_caller",
                "known_baseline_gap": cid in known_critical,
            })

    module_rows: list[dict[str, Any]] = []
    for rel_root in WIRING_DISCOVERY_ROOTS:
        root_dir = repo_root / rel_root
        if not root_dir.is_dir():
            continue
        for file_path in sorted(root_dir.rglob("*.py")):
            if file_path.name == "__init__.py":
                continue
            info = _module_name_for_source(repo_root, file_path)
            if info is None:
                continue
            mod, _ = info
            meta = mod_meta.get(mod)
            if not meta or not meta["public_symbols"]:
                continue
            in_reach = mod in reachable
            rel_path = meta["path"]
            importers = sorted(
                mod_meta[m]["path"]
                for m in reachable
                if m != mod and mod in mod_meta[m]["imports"]
            )
            wired = bool(in_reach and importers)
            module_rows.append({
                "module": mod,
                "path": rel_path,
                "public_symbols": list(meta["public_symbols"][:20]),
                "wired": wired,
                "caller_count": len(importers),
                "callers": importers[:6],
            })
            if not wired:
                gaps.append({
                    "kind": "public_module",
                    "id": mod,
                    "path": rel_path,
                    "symbol": ",".join(meta["public_symbols"][:5]),
                    "reason": "unreachable_from_agent_api_or_core",
                    "known_baseline_gap": mod in known_modules,
                })

    unbaselined_gaps = [item for item in gaps if not item["known_baseline_gap"]]
    baseline_present = bool((baseline or {}).get("enforce_wiring", False))
    enforced = strict_wiring or baseline_present
    ok = (len(gaps) == 0) if strict_wiring else (len(unbaselined_gaps) == 0 if enforced else True)
    return {
        "ok": ok and bool(roots_present),
        "mode": "wiring-only-zero" if strict_wiring else ("wiring-no-growth" if enforced else "wiring-advisory"),
        "roots_present": roots_present,
        "critical_capabilities": critical_rows,
        "module_coverage": module_rows,
        "gaps": gaps,
        "unbaselined_gaps": unbaselined_gaps,
        "wired_critical_count": sum(1 for row in critical_rows if row["wired"]),
        "total_critical_count": len(critical_rows),
        "wired_module_count": sum(1 for row in module_rows if row["wired"]),
        "total_module_count": len(module_rows),
    }


def domain_boundary_findings(repo_root: Path, paths: Iterable[str]) -> list[Finding]:
    """Detect pack/domain words used as executable branches in generic code."""
    findings: list[Finding] = []
    for relative in sorted(set(paths) | {"src/panoptes/agent/eyes_tools.py"}):
        path = repo_root / relative
        if not path.is_file():
            continue
        source = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.If, ast.IfExp)):
                text = ast.get_source_segment(source, node.test) or ""
                for term in sorted(DOMAIN_TERMS):
                    if re.search(rf"\b{re.escape(term)}\b", text):
                        symbol = f"{relative}|{term}|{node.lineno}"
                        findings.append(Finding(
                            "domain_execution_branch", relative, node.lineno,
                            term, symbol, "domain/pack-specific branch must live in scenario packs",
                        ))
            elif isinstance(node, ast.Dict):
                for key in node.keys:
                    if isinstance(key, ast.Constant) and key.value in DOMAIN_TERMS:
                        symbol = f"{relative}|{key.value}|{node.lineno}"
                        findings.append(Finding(
                            "domain_manifest_in_core", relative, node.lineno,
                            str(key.value), symbol, "domain manifest belongs in scenario packs",
                        ))
    return sorted(findings, key=lambda item: (item.rule, item.path, item.line, item.key))


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    line: int
    symbol: str
    key: str
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "path": self.path,
            "line": self.line,
            "symbol": self.symbol,
            "key": self.key,
            "detail": self.detail,
        }


def _docstring(node: ast.AST) -> bool:
    body = getattr(node, "body", None)
    return bool(
        isinstance(body, list)
        and body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    )


def normalized_tree(source: str) -> ast.Module:
    """Parse and remove module/class/function docstrings, without touching prompts."""
    tree = ast.parse(source)
    tree = copy.deepcopy(tree)
    for node in ast.walk(tree):
        if _docstring(node):
            node.body = node.body[1:]  # type: ignore[attr-defined]
    return tree


def _parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    result: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            result[child] = parent
    return result


def _qualname(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> str:
    names: list[str] = []
    current: ast.AST | None = node
    while current is not None:
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(current.name)
        current = parents.get(current)
    return ".".join(reversed(names))


def _digest(node: ast.AST) -> str:
    dumped = ast.dump(node, annotate_fields=True, include_attributes=False)
    return hashlib.sha256(dumped.encode("utf-8")).hexdigest()[:16]


def _dict_has(node: ast.Dict, key: str, value: str) -> bool:
    for item_key, item_value in zip(node.keys, node.values, strict=False):
        if not (isinstance(item_key, ast.Constant) and item_key.value == key):
            continue
        if isinstance(item_value, ast.Constant) and item_value.value == value:
            return True
    return False


def _is_static_empty_args(node: ast.Dict) -> bool:
    for item_key, item_value in zip(node.keys, node.values, strict=False):
        if (isinstance(item_key, ast.Constant) and item_key.value == "args"
                and isinstance(item_value, ast.Dict) and not item_value.keys):
            return True
    return False


def _shape_test(node: ast.If, parents: dict[ast.AST, ast.AST]) -> bool:
    owner = _qualname(node, parents)
    for item in ast.walk(node.test):
        if isinstance(item, ast.Attribute) and item.attr == "shape":
            return True
        # `shape` is also a geometry variable. Only the static dispatcher's local
        # variable has execution-plan semantics; elsewhere require `.shape`/get("shape").
        if isinstance(item, ast.Name) and item.id == "shape" and owner == "dispatch":
            return True
        if (isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute)
                and item.func.attr == "get" and item.args
                and isinstance(item.args[0], ast.Constant)
                and item.args[0].value == "shape"
                and isinstance(item.func.value, ast.Name)
                and item.func.value.id in {"run_plan", "plan"}):
            return True
    return False


def _intent_test(node: ast.If) -> bool:
    comparisons = [item for item in ast.walk(node.test) if isinstance(item, ast.Compare)]
    for comparison in comparisons:
        operands = [comparison.left, *comparison.comparators]
        for operand in operands:
            if isinstance(operand, ast.Name) and operand.id == "intent":
                return True
            if isinstance(operand, ast.Attribute) and operand.attr == "intent":
                return True
    return False


def _route_name(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> str:
    current = parents.get(node)
    while current is not None:
        if isinstance(current, ast.If):
            text = ast.unparse(current.test)
            if "route" in text and "investigation_degraded" in text:
                return "investigation_degraded"
            if "route" in text and "accept" in text:
                return "accept"
        current = parents.get(current)
    return ""


def _assigned_name(node: ast.Assign | ast.AnnAssign) -> str:
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    names = [target.id for target in targets if isinstance(target, ast.Name)]
    return names[0] if len(names) == 1 else ""


def scan_source(source: str, path: str = "memory.py") -> list[Finding]:
    """Scan one source string; comments and docstrings never create findings."""
    path = path.replace("\\", "/")
    try:
        tree = normalized_tree(source)
    except SyntaxError as exc:
        key = f"{path}|syntax|{exc.lineno or 0}|{exc.msg}"
        return [Finding("syntax_error", path, int(exc.lineno or 0), "", key, exc.msg)]
    parents = _parents(tree)
    findings: list[Finding] = []

    def add(rule: str, node: ast.AST, *, symbol: str = "", detail: str = "") -> None:
        line = int(getattr(node, "lineno", 0) or 0)
        owner = symbol or _qualname(node, parents)
        key = f"{rule}|{path}|{owner}|{type(node).__name__}|{_digest(node)}"
        findings.append(Finding(rule, path, line, owner, key,
                                detail or RULE_DESCRIPTIONS[rule]))

    for node in ast.walk(tree):
        if isinstance(node, ast.If):
            if _shape_test(node, parents):
                add("shape_execution_branch", node)
            if _intent_test(node):
                add("intent_execution_branch", node)
        elif isinstance(node, ast.Dict):
            if _dict_has(node, "mode", "scan") and _dict_has(node, "pack", "generic"):
                add("generic_fallback_scan", node)
            if _is_static_empty_args(node):
                add("static_empty_args", node)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            present = sum(name in node.value for name in _TOOL_SEQUENCE_NAMES)
            owner = _qualname(node, parents)
            lower = node.value.lower()
            ordered = ("first, then" in lower or "order:" in lower
                       or "顺序是" in node.value or ("先 " in node.value and "再 " in node.value))
            if present >= 3 and ordered and (owner.endswith("_system_prompt") or not owner):
                add("fixed_prompt_tool_sequence", node,
                    detail="fixed prompt names an ordered sequence of at least three evidence tools")
        elif isinstance(node, ast.ClassDef):
            if node.name == "Planner" or node.name.endswith("Planner"):
                add("planner_unit", node, symbol=node.name)
            is_working_set_store = node.name in WORKING_SET_STORE_SYMBOLS.get(path, set())
            if not is_working_set_store and (
                node.name in {"DbRunLog", "JsonlRunLog"}
                or node.name.endswith("RunStore")
                or (node.name.endswith("Store")
                    and any(word in node.name for word in ("Run", "Trace", "Investigation")))
            ):
                add("run_store_declaration", node, symbol=node.name)
            if node.name.endswith("Writer"):
                add("second_authoritative_writer", node, symbol=node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = _qualname(node, parents)
            if node.name in GENERIC_STATE_WRITER_NAMES or owner in STATE_WRITER_SYMBOLS.get(path, set()):
                add("state_writer", node, symbol=owner)
            if node.name in GENERIC_COST_WRITER_NAMES or owner in COST_WRITER_SYMBOLS.get(path, set()):
                add("cost_writer", node, symbol=owner)
            if node.name in {"_evidence_plan_hint", "_plan_block", "_call_plan_tools",
                             "heuristic_plan"}:
                add("react_pre_planner", node, symbol=owner)
            if node.name == "build_planner":
                add("planner_unit", node, symbol=owner)
            basename = path.rsplit("/", 1)[-1]
            # These are the legacy module-level authoritative persistence entry points.
            # Class methods are covered by their containing RunLog/Writer declaration.
            if "." not in owner and (
                (basename == "run_record.py" and node.name == "write")
                or (basename == "run_events.py" and node.name == "append")
                or (basename == "store.py" and node.name == "save")
            ):
                add("run_store_writer", node, symbol=owner)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            name = _assigned_name(node)
            if name not in {"observations", "evidence_ids"}:
                continue
            value = node.value
            if not (isinstance(value, ast.List) and not value.elts):
                continue
            route = _route_name(node, parents)
            if route == "accept":
                add("accept_evidence_clear", node, detail=f"{name}=[] on ReAct accept route")
            elif route == "investigation_degraded":
                add("degraded_evidence_clear", node,
                    detail=f"{name}=[] on investigation-degraded route")
    return sorted(findings, key=lambda item: (item.rule, item.path, item.line, item.key))


def source_paths(repo_root: Path, baseline: dict[str, Any]) -> list[str]:
    paths = set(baseline.get("source_scope") or [])
    use_defaults = bool(baseline.get("use_default_discovery", True))
    if use_defaults:
        paths.update(DEFAULT_DISCOVERY_FILES)
    paths.update(baseline.get("discovery_files") or [])
    roots = baseline.get("discovery_roots")
    if roots is None and use_defaults:
        roots = DEFAULT_DISCOVERY_ROOTS
    roots = tuple(roots or ())
    for relative in roots:
        root = repo_root / relative
        if root.is_dir():
            paths.update(str(path.relative_to(repo_root)).replace("\\", "/")
                         for path in root.rglob("*.py") if path.is_file())
    return sorted(paths)


def scan_repository(repo_root: Path, baseline: dict[str, Any]) -> tuple[list[Finding], list[str]]:
    findings: list[Finding] = []
    paths = source_paths(repo_root, baseline)
    for relative in paths:
        path = repo_root / relative
        if not path.is_file():
            key = f"{relative}|missing"
            findings.append(Finding("missing_source", relative, 0, "", key,
                                    "required production source is missing"))
            continue
        findings.extend(scan_source(path.read_text(encoding="utf-8"), relative))
    return sorted(findings, key=lambda item: (item.rule, item.path, item.line, item.key)), paths


def iter_symbols(tree: ast.Module) -> dict[str, ast.AST]:
    """Return module symbols and class methods with stable qualified names."""
    found: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found[node.name] = node
            if isinstance(node, ast.ClassDef):
                for child in node.body:
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        found[f"{node.name}.{child.name}"] = child
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    found[target.id] = node
                elif isinstance(target, (ast.Tuple, ast.List)):
                    for element in target.elts:
                        if isinstance(element, ast.Name):
                            found[element.id] = node
    return found


def fingerprint_source(source: str, symbols: Iterable[str] | None = None) -> dict[str, str]:
    tree = normalized_tree(source)
    found = iter_symbols(tree)
    selected = sorted(found) if symbols is None else sorted(set(symbols))
    result: dict[str, str] = {}
    for name in selected:
        node = found.get(name)
        dumped = ("<missing>" if node is None else
                  ast.dump(node, annotate_fields=True, include_attributes=False))
        result[name] = hashlib.sha256(dumped.encode("utf-8")).hexdigest()
    return result


def fingerprint_sources(repo_root: Path, symbols_by_path: dict[str, list[str]],
                       *, source_root: Path | None = None) -> dict[str, dict[str, str]]:
    """Fingerprint the reviewed symbols.

    ``source_root`` selects where the files are read from.  T176 requires the
    architecture fingerprint to be computed against the **committed tree**, so
    that an unrelated session editing the working tree cannot turn this gate
    red.  The forbidden-pattern scan below still runs on the working tree,
    because in-progress code must not be able to introduce a banned pattern.
    """
    base = source_root or repo_root
    result: dict[str, dict[str, str]] = {}
    for relative, symbols in sorted(symbols_by_path.items()):
        path = base / relative
        if not path.is_file():
            result[relative] = {name: hashlib.sha256(b"<missing-file>").hexdigest()
                                for name in symbols}
            continue
        result[relative] = fingerprint_source(path.read_text(encoding="utf-8"), symbols)
    return result


def _lfs_exclude_pathspecs(repo_root: Path) -> list[str]:
    attributes = repo_root / ".gitattributes"
    if not attributes.is_file():
        return []
    excludes: list[str] = []
    for raw in attributes.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        if any(token == "filter=lfs" for token in parts[1:]):
            excludes.append(f":(exclude){parts[0]}")
    return list(dict.fromkeys(excludes))


def _git_archive_tar(
    repo_root: Path, ref: str, pathspecs: Iterable[str] | None = None,
) -> bytes | None:
    cmd = ["git", "-C", str(repo_root), "archive", "--format=tar", ref]
    specs = [str(item) for item in (pathspecs or ()) if str(item)]
    if specs:
        cmd.extend(["--", *specs])
    try:
        proc = subprocess.run(cmd, capture_output=True, check=False)
    except OSError:
        return None
    return proc.stdout if proc.returncode == 0 else None


def materialize_tree(
    repo_root: Path, ref: str, paths: Iterable[str] | None = None,
) -> Path | None:
    """Materialize a committed tree into a temporary directory.

    When ``paths`` is provided only those committed source files are extracted.
    If an unfiltered ``git archive`` fails (for example when ``git-lfs`` is not
    installed on this host), LFS patterns from ``.gitattributes`` are excluded
    rather than falling back to the mutable working tree.  Returns ``None``
    when git is unavailable, the ref does not exist, or extraction fails.
    """
    if not ref or ref.upper() == "WORKTREE":
        return None
    requested = sorted({str(item) for item in (paths or ()) if str(item)})
    payload = None
    if requested:
        payload = _git_archive_tar(repo_root, ref, requested)
    else:
        payload = _git_archive_tar(repo_root, ref)
        if payload is None:
            excludes = _lfs_exclude_pathspecs(repo_root)
            if excludes:
                payload = _git_archive_tar(repo_root, ref, excludes)
        if payload is None:
            payload = _git_archive_tar(repo_root, ref, ["*.py", "*.json"])
    if payload is None:
        return None
    target = Path(tempfile.mkdtemp(prefix="session-tree-"))
    try:
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as archive:
            for member in archive.getmembers():
                name = member.name.replace("\\", "/")
                if name.startswith("/") or ".." in Path(name).parts:
                    continue
                if not member.isfile():
                    continue
                destination = target / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                if source is None:
                    continue
                with destination.open("wb") as handle:
                    shutil.copyfileobj(source, handle)
    except (OSError, tarfile.TarError):
        shutil.rmtree(target, ignore_errors=True)
        return None
    return target


def combined_fingerprint(fingerprints: dict[str, dict[str, str]]) -> str:
    raw = json.dumps(fingerprints, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compare_fingerprints(expected: dict[str, dict[str, str]],
                         current: dict[str, dict[str, str]]) -> list[dict[str, str]]:
    changes: list[dict[str, str]] = []
    for path in sorted(set(expected) | set(current)):
        old_symbols = expected.get(path, {})
        new_symbols = current.get(path, {})
        for symbol in sorted(set(old_symbols) | set(new_symbols)):
            old = old_symbols.get(symbol, "<absent>")
            new = new_symbols.get(symbol, "<absent>")
            if old != new:
                changes.append({"path": path, "symbol": symbol, "before": old, "after": new})
    return changes


def evaluate(findings: list[Finding], fingerprints: dict[str, dict[str, str]],
             baseline: dict[str, Any], *, session_only: bool = False) -> dict[str, Any]:
    """Pure policy evaluation, shared by CLI and in-memory unit tests."""
    current_counts = Counter(item.rule for item in findings if item.rule in SESSION_ZERO_RULES)
    expected_findings = baseline.get("legacy_findings") or []
    expected_keys = {str(item.get("key")) for item in expected_findings}
    unexpected = [item.as_dict() for item in findings
                  if item.rule in SESSION_ZERO_RULES and item.key not in expected_keys]
    baseline_counts = Counter(str(item.get("rule")) for item in expected_findings)
    growth: list[dict[str, Any]] = []
    for rule in sorted(set(current_counts) | set(baseline_counts)):
        if current_counts[rule] > baseline_counts[rule]:
            growth.append({"rule": rule, "baseline": baseline_counts[rule],
                           "current": current_counts[rule]})
    changes = compare_fingerprints(baseline.get("symbol_fingerprints") or {}, fingerprints)
    zero_violations = [item.as_dict() for item in findings if item.rule in SESSION_ZERO_RULES]
    if session_only:
        ok = not zero_violations
    else:
        ok = not unexpected and not growth and not changes
    return {
        "ok": ok,
        "mode": "session-only-zero" if session_only else "legacy-no-growth+reviewed-fingerprints",
        "current_counts": dict(sorted(current_counts.items())),
        "baseline_counts": dict(sorted(baseline_counts.items())),
        "unexpected_findings": unexpected,
        "count_growth": growth,
        "fingerprint_changes": changes,
        "zero_violations": zero_violations,
        "combined_fingerprint": combined_fingerprint(fingerprints),
        "expected_combined_fingerprint": baseline.get("combined_fingerprint", ""),
        "policy": {
            "fingerprint_compared": not session_only,
            "baseline_mutation": "forbidden; review and edit JSON explicitly",
            "raw_sha256_compared": False,
        },
    }


def evaluate_repository(repo_root: Path, baseline: dict[str, Any], *,
                        session_only: bool = False,
                        wiring_only: bool = False,
                        fingerprint_root: Path | None = None) -> dict[str, Any]:
    findings, scanned = scan_repository(repo_root, baseline)
    fingerprints = fingerprint_sources(
        repo_root, baseline.get("fingerprint_symbols") or {},
        source_root=fingerprint_root)
    report = evaluate(findings, fingerprints, baseline, session_only=session_only)
    domain_findings = domain_boundary_findings(repo_root, scanned)
    wiring_report = evaluate_production_wiring(
        repo_root, baseline, strict_wiring=wiring_only)
    report["scanned_files"] = len(scanned)
    report["scanned_findings"] = [item.as_dict() for item in findings]
    report["domain_boundary_findings"] = [item.as_dict() for item in domain_findings]
    report["wiring"] = wiring_report
    if wiring_only:
        report["mode"] = "wiring-only-zero"
        report["ok"] = bool(wiring_report["ok"] and not domain_findings)
    else:
        report["ok"] = bool(report["ok"] and not domain_findings and wiring_report["ok"])
    return report


def _load(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot load baseline {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"baseline must be a JSON object: {path}")
    return value


def validate_baselines(legacy: dict[str, Any], architecture: dict[str, Any]) -> None:
    if legacy.get("schema_version") != "legacy-execution-inventory@1":
        raise ValueError("unsupported legacy inventory schema")
    if architecture.get("schema_version") != "session-architecture-baseline@1":
        raise ValueError("unsupported architecture baseline schema")
    sources = legacy.get("sources") or []
    if not sources:
        raise ValueError("legacy inventory has no sources")
    for source in sources:
        digest = str(source.get("sha256") or "")
        if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise ValueError(f"invalid source sha256: {source.get('path')}")
    scope = set(architecture.get("source_scope") or [])
    if not scope:
        raise ValueError("architecture baseline has an empty source scope")
    legacy_paths = {str(item.get("path")) for item in sources}
    if not scope <= legacy_paths:
        raise ValueError("architecture source scope is not covered by legacy source hashes")
    if not isinstance(architecture.get("fingerprint_symbols"), dict):
        raise ValueError("architecture baseline has no fingerprint symbols")
    if not isinstance(architecture.get("legacy_findings"), list):
        raise ValueError("architecture baseline has no legacy finding inventory")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true",
                      help="default: legacy no-growth plus unreviewed AST fingerprint drift and wiring check")
    mode.add_argument("--session-only", action="store_true",
                      help="strict target gate: every forbidden pattern must be zero")
    mode.add_argument("--wiring-only", action="store_true",
                      help="T175 strict gate: every tracked session/evidence public capability must have a live production caller")
    parser.add_argument("--json", action="store_true", help="emit the full machine-readable report")
    parser.add_argument("--repo-root", type=Path, default=REPO,
                        help="repository root (used by isolated offline tests)")
    parser.add_argument("--architecture-baseline", type=Path, default=None,
                        help="explicit architecture baseline; never rewritten")
    parser.add_argument("--legacy-baseline", type=Path, default=None,
                        help="explicit legacy inventory; never rewritten")
    parser.add_argument("--tree", default="HEAD",
                        help="git ref whose committed tree the fingerprint is computed "
                             "against (T176: concurrent working-tree edits must not "
                             "turn this gate red). Use WORKTREE to opt out.")
    args = parser.parse_args(argv)
    repo_root = args.repo_root.resolve()
    architecture_path = args.architecture_baseline or (
        repo_root / "specs" / "043-unified-investigation-session" / "contracts"
        / "architecture-baseline.json")
    legacy_path = args.legacy_baseline or (
        repo_root / "specs" / "043-unified-investigation-session" / "contracts"
        / "legacy-execution-baseline.json")
    try:
        architecture = _load(architecture_path)
        legacy = _load(legacy_path)
        validate_baselines(legacy, architecture)
        tree_root = materialize_tree(
            repo_root,
            args.tree,
            paths=list((architecture.get("fingerprint_symbols") or {}).keys()),
        )
        try:
            report = evaluate_repository(
                repo_root, architecture,
                session_only=bool(args.session_only),
                wiring_only=bool(args.wiring_only),
                fingerprint_root=tree_root)
        finally:
            if tree_root is not None:
                shutil.rmtree(tree_root, ignore_errors=True)
        report["fingerprint_tree"] = (
            args.tree.upper() if tree_root is not None else "WORKTREE_FALLBACK")
        report["fingerprint_tree_note"] = (
            "fingerprint computed from the committed tree; forbidden-pattern scan "
            "still runs on the working tree"
            if tree_root is not None else
            "committed tree unavailable; fingerprint fell back to the working tree")
    except (OSError, ValueError) as exc:
        print(f"session-architecture: configuration error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    elif report["ok"]:
        wiring = report.get("wiring") or {}
        print(
            f"OK session-architecture {report['mode']}: "
            f"{report['scanned_files']} files, "
            f"wiring {wiring.get('wired_critical_count', 0)}/{wiring.get('total_critical_count', 0)} critical, "
            "no unreviewed growth"
        )
    else:
        print(f"session-architecture: {report['mode']} failed", file=sys.stderr)
        for item in report["count_growth"]:
            print(f"  growth {item['rule']}: {item['baseline']} -> {item['current']}",
                  file=sys.stderr)
        for item in report["unexpected_findings"][:30]:
            print(f"  new {item['rule']} {item['path']}:{item['line']} {item['symbol']}",
                  file=sys.stderr)
        for item in report["fingerprint_changes"][:30]:
            print(f"  fingerprint {item['path']}:{item['symbol']} "
                  f"{item['before']} -> {item['after']}", file=sys.stderr)
        wiring = report.get("wiring") or {}
        gap_items = wiring.get("gaps") or [] if args.wiring_only else wiring.get("unbaselined_gaps") or []
        for item in gap_items[:30]:
            print(f"  wiring_gap {item['kind']} {item['id']} ({item['path']}): {item['reason']}",
                  file=sys.stderr)
        if args.session_only:
            for item in report["zero_violations"][:30]:
                print(f"  forbidden {item['rule']} {item['path']}:{item['line']} "
                      f"{item['symbol']}", file=sys.stderr)
        print("  baseline files were not modified; review the change and baseline explicitly",
              file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
