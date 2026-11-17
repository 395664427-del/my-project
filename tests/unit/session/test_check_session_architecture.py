"""043 T008：执行架构门禁的反例与误报测试。

所有增长用例都直接给内存 AST/临时仓库注入，不调用模型，也不改生产源码或基线。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "check_session_architecture.py"
CONTRACTS = REPO / "specs" / "043-unified-investigation-session" / "contracts"


def _gate():
    spec = importlib.util.spec_from_file_location("check_session_architecture_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module  # dataclass on Python 3.13 requires registration
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def gate():
    return _gate()


def _baseline(gate, source: str, path: str = "src/panoptes/agent/core.py") -> dict:
    symbols = ["handle_turn"]
    findings = gate.scan_source(source, path)
    fingerprints = {path: gate.fingerprint_source(source, symbols)}
    return {
        "schema_version": "session-architecture-baseline@1",
        "source_scope": [path],
        "use_default_discovery": False,
        "discovery_roots": [],
        "discovery_files": [],
        "fingerprint_symbols": {path: symbols},
        "symbol_fingerprints": fingerprints,
        "combined_fingerprint": gate.combined_fingerprint(fingerprints),
        "legacy_findings": [item.as_dict() for item in findings],
    }


def _evaluate(gate, baseline: dict, source: str, *, session_only: bool = False) -> dict:
    path = baseline["source_scope"][0]
    findings = gate.scan_source(source, path)
    fingerprints = {
        path: gate.fingerprint_source(source, baseline["fingerprint_symbols"][path])}
    return gate.evaluate(findings, fingerprints, baseline, session_only=session_only)


def test_repository_baseline_is_real_and_default_gate_passes(gate) -> None:
    legacy = json.loads((CONTRACTS / "legacy-execution-baseline.json").read_text(encoding="utf-8"))
    architecture = json.loads((CONTRACTS / "architecture-baseline.json").read_text(encoding="utf-8"))
    assert legacy["git"] == {
        "commit": "bf3a179124c345a3c0ce52a37511c83660f4076e",
        "dirty": True,
        "basis": "working tree files, including pre-existing unrelated modifications and untracked files",
        "head_blob_comparison": "not used; every source sha256 below is recomputed from the working tree",
        "status_porcelain_sha256": legacy["git"]["status_porcelain_sha256"],
    }
    assert len(legacy["sources"]) == 24
    for item in legacy["sources"]:
        assert len(item["sha256"]) == 64
        assert item["symbols"], item["path"]
        assert all(symbol["disposition"] in {"retain", "migrate-revalidate", "retire"}
                   for symbol in item["symbols"].values())
    # T176: the fingerprint is compared against the **committed tree**, so an
    # unrelated session editing the working tree cannot turn this gate red.
    tree_root = gate.materialize_tree(REPO, "HEAD")
    assert tree_root is not None, "committed tree must be materializable"
    try:
        assert architecture["combined_fingerprint"] == gate.combined_fingerprint(
            gate.fingerprint_sources(
                REPO, architecture["fingerprint_symbols"], source_root=tree_root))
    finally:
        shutil.rmtree(tree_root, ignore_errors=True)
    assert gate.main([]) == 0


def test_fingerprint_ignores_concurrent_working_tree_edits(gate, tmp_path: Path) -> None:
    """T176: 提交树指纹不受工作区并发改动影响。"""
    relative = "src/panoptes/agent/core.py"
    source = "def handle_turn(run_plan):\n    return 0\n"
    target = tmp_path / relative
    target.parent.mkdir(parents=True)
    target.write_text(source, encoding="utf-8")
    symbols = {relative: ["handle_turn"]}
    baseline = {
        "schema_version": "session-architecture-baseline@1",
        "source_scope": [relative],
        "use_default_discovery": False,
        "discovery_roots": [],
        "discovery_files": [],
        "fingerprint_symbols": symbols,
        "symbol_fingerprints": {relative: gate.fingerprint_source(source, ["handle_turn"])},
        "combined_fingerprint": gate.combined_fingerprint(
            {relative: gate.fingerprint_source(source, ["handle_turn"])}),
        "legacy_findings": [],
    }
    worktree = gate.fingerprint_sources(tmp_path, symbols)
    # 被审符号的函数体变化 → 工作树指纹变化
    target.write_text(source.replace("return 0", "return 1"), encoding="utf-8")
    changed = gate.fingerprint_sources(tmp_path, symbols)
    assert changed != worktree
    # 但提交树（此处用只读副本模拟 HEAD）不受影响
    committed = tmp_path / "committed"
    (committed / relative).parent.mkdir(parents=True, exist_ok=True)
    (committed / relative).write_text(source, encoding="utf-8")
    assert gate.fingerprint_sources(tmp_path, symbols, source_root=committed) == worktree
    assert gate.evaluate([], worktree, baseline)["ok"]


def test_new_shape_branch_is_caught(gate) -> None:
    before = "def handle_turn(run_plan):\n    return 0\n"
    after = (
        "def handle_turn(run_plan):\n"
        "    if run_plan.shape == 'surprise':\n"
        "        return 99\n"
        "    return 0\n"
    )
    baseline = _baseline(gate, before)
    found = gate.scan_source(after, baseline["source_scope"][0])
    assert any(item.rule == "shape_execution_branch" for item in found)
    report = _evaluate(gate, baseline, after)
    assert not report["ok"]
    assert report["unexpected_findings"]
    assert report["fingerprint_changes"]


def test_second_planner_is_caught(gate) -> None:
    before = "def handle_turn(run_plan):\n    return 0\n"
    after = before + "\nclass SecondaryPlanner:\n    def next_action(self):\n        return {}\n"
    baseline = _baseline(gate, before)
    found = gate.scan_source(after, baseline["source_scope"][0])
    assert any(item.rule == "planner_unit" and item.symbol == "SecondaryPlanner"
               for item in found)
    assert not _evaluate(gate, baseline, after)["ok"]


def test_static_empty_args_is_caught(gate) -> None:
    before = "def handle_turn(run_plan):\n    return 0\n"
    after = (
        "def handle_turn(run_plan):\n"
        "    tool = {'name': 'scan', 'args': {}, 'why': run_plan['reason']}\n"
        "    return tool\n"
    )
    baseline = _baseline(gate, before)
    found = gate.scan_source(after, baseline["source_scope"][0])
    assert any(item.rule == "static_empty_args" for item in found)
    assert not _evaluate(gate, baseline, after)["ok"]


def test_second_authoritative_writer_is_caught(gate) -> None:
    before = "def handle_turn(run_plan):\n    return 0\n"
    after = before + "\nclass SecondaryTraceWriter:\n    def write(self, event):\n        return event\n"
    baseline = _baseline(gate, before)
    found = gate.scan_source(after, baseline["source_scope"][0])
    assert any(item.rule == "second_authoritative_writer" for item in found)
    assert not _evaluate(gate, baseline, after)["ok"]


def test_new_run_store_is_caught(gate) -> None:
    before = "def handle_turn(run_plan):\n    return 0\n"
    after = before + "\nclass AdditionalRunStore:\n    def append(self, event):\n        return event\n"
    baseline = _baseline(gate, before)
    found = gate.scan_source(after, baseline["source_scope"][0])
    assert any(item.rule == "run_store_declaration" for item in found)
    report = _evaluate(gate, baseline, after)
    assert not report["ok"]
    assert not report["fingerprint_changes"], "store 反例由禁止模式抓住，不依赖指纹符号列表"


def test_working_set_store_is_not_a_second_run_store(gate) -> None:
    source = (
        "class InvestigationSessionStore:\n"
        "    def append_snapshot(self, snapshot):\n"
        "        return snapshot\n"
        "class AdditionalRunStore:\n"
        "    def append(self, event):\n"
        "        return event\n"
    )
    found = gate.scan_source(source, "src/panoptes/agent/session/store.py")
    assert not [item for item in found if item.symbol == "InvestigationSessionStore"]
    assert [item for item in found if item.symbol == "AdditionalRunStore"]


def test_new_local_state_writer_is_caught(gate) -> None:
    before = "def handle_turn(run_plan):\n    return 0\n"
    after = before + "\ndef persist_state(state):\n    return state\n"
    baseline = _baseline(gate, before)
    found = gate.scan_source(after, baseline["source_scope"][0])
    assert any(item.rule == "state_writer" and item.symbol == "persist_state"
               for item in found)
    report = _evaluate(gate, baseline, after)
    assert not report["ok"]
    assert not _evaluate(gate, baseline, after, session_only=True)["ok"]


def test_new_local_cost_writer_is_caught(gate) -> None:
    before = "def handle_turn(run_plan):\n    return 0\n"
    after = before + "\ndef record_cost(entry):\n    return entry\n"
    baseline = _baseline(gate, before)
    found = gate.scan_source(after, baseline["source_scope"][0])
    assert any(item.rule == "cost_writer" and item.symbol == "record_cost"
               for item in found)
    report = _evaluate(gate, baseline, after)
    assert not report["ok"]
    assert not _evaluate(gate, baseline, after, session_only=True)["ok"]


def test_cost_factories_and_read_projections_are_not_writers(gate) -> None:
    source = (
        "def new_entry(role, **kwargs):\n"
        "    return {'role': role, **kwargs}\n"
        "def entry_from_llm(result):\n"
        "    return {'ok': result.ok}\n"
        "def totals(entries):\n"
        "    return {'entries': len(entries)}\n"
        "def by_capability(entries):\n"
        "    return {'entries': len(entries)}\n"
        "def build_record(cost):\n"
        "    return {'cost': cost}\n"
    )
    found = gate.scan_source(source, "src/panoptes/agent/loop/cost.py")
    assert not [item for item in found if item.rule in {"state_writer", "cost_writer"}]


def test_baseline_covers_legacy_state_and_cost_writer_symbols(gate) -> None:
    architecture = json.loads((CONTRACTS / "architecture-baseline.json").read_text(encoding="utf-8"))
    actual = {(item["rule"], item["path"], item["symbol"])
              for item in architecture["legacy_findings"]}
    required = {
        ("state_writer", "src/panoptes/agent/loop/state.py", "InvestigationState.record_cost"),
        ("state_writer", "src/panoptes/agent/loop/state.py", "InvestigationState.add_observation"),
        ("state_writer", "src/panoptes/agent/agent_runtime.py", "_note_tool_coverage"),
        ("state_writer", "src/panoptes/agent/loop/runtime.py", "note_coverage"),
        ("state_writer", "src/panoptes/agent/run_record.py", "patch"),
        ("state_writer", "src/panoptes/agent/run_record.py", "sync_task_status"),
        ("state_writer", "src/panoptes/agent/jobs/runner.py", "persist_state"),
        ("state_writer", "src/panoptes/agent/reasoning/controller.py", "ReasoningController._write_claim"),
        # 2026-11-17：旧控制器的 ReasoningController._write_memory 已随 T054 的
        # fail-closed 重写被移除（扫描不再命中），因此不再要求基线覆盖它；
        # 直接写记忆的路径已不存在，正是"旧控制器退出生产"的一部分证据。
        ("cost_writer", "src/panoptes/agent/loop/service.py", "_drain_usage"),
        ("cost_writer", "src/panoptes/agent/loop/service.py", "_record_synthesis"),
        ("cost_writer", "src/panoptes/agent/loop/state.py", "InvestigationState.record_cost"),
        ("cost_writer", "src/panoptes/agent/loop/state.py", "InvestigationState.add_observation"),
        ("cost_writer", "src/panoptes/agent/reasoning/budget.py", "BudgetLedger.record_observe"),
        ("cost_writer", "src/panoptes/agent/reasoning/budget.py", "BudgetLedger.record_round"),
        ("cost_writer", "src/panoptes/agent/harness/budget.py", "HarnessBudget.observe_model"),
        ("cost_writer", "src/panoptes/agent/reasoning/costs.py", "CostLedger.add"),
        ("cost_writer", "src/panoptes/models/budget.py", "BudgetLedger.record_call"),
        ("cost_writer", "src/panoptes/models/budget.py", "BudgetLedger.apply_next_degrade"),
    }
    assert required <= actual, sorted(required - actual)


def test_accept_and_degraded_evidence_clearing_are_caught(gate) -> None:
    source = (
        "def handle_turn(route):\n"
        "    if route == 'accept':\n"
        "        observations = []\n"
        "        evidence_ids = []\n"
        "    elif route == 'investigation_degraded':\n"
        "        observations = []\n"
        "        evidence_ids = []\n"
    )
    found = gate.scan_source(source, "src/panoptes/agent/core.py")
    assert sum(item.rule == "accept_evidence_clear" for item in found) == 2
    assert sum(item.rule == "degraded_evidence_clear" for item in found) == 2
    assert len({item.key for item in found}) == 4


def test_generic_scan_pre_planner_and_fixed_prompt_are_caught(gate) -> None:
    source = (
        "_SYSTEM = 'motion_map first, then scan, then dense_frames/zoom'\n"
        "def _evidence_plan_hint():\n"
        "    return {'task': {'mode': 'scan', 'pack': 'generic'}}\n"
        "def _plan_block():\n"
        "    return _SYSTEM\n"
        "def heuristic_plan():\n"
        "    return []\n"
    )
    rules = {item.rule for item in gate.scan_source(source, "src/panoptes/agent/plan_tools.py")}
    assert {"generic_fallback_scan", "react_pre_planner", "fixed_prompt_tool_sequence"} <= rules


def test_docstring_only_change_has_no_false_positive(gate) -> None:
    before = (
        "def handle_turn(run_plan):\n"
        "    '''old documentation; Planner shape args={} is only prose'''\n"
        "    return 0\n"
    )
    after = (
        "def handle_turn(run_plan):\n"
        "    '''new documentation: SecondaryPlanner and another run store are also prose'''\n"
        "    return 0\n"
    )
    baseline = _baseline(gate, before)
    assert hashlib.sha256(before.encode()).hexdigest() != hashlib.sha256(after.encode()).hexdigest()
    assert gate.fingerprint_source(before, ["handle_turn"]) == gate.fingerprint_source(
        after, ["handle_turn"])
    assert gate.scan_source(before, baseline["source_scope"][0]) == \
        gate.scan_source(after, baseline["source_scope"][0])
    assert _evaluate(gate, baseline, after)["ok"]


def test_non_docstring_fingerprint_drift_requires_review(gate) -> None:
    before = "def handle_turn(run_plan):\n    return 0\n"
    after = "def handle_turn(run_plan):\n    return 1\n"
    baseline = _baseline(gate, before)
    report = _evaluate(gate, baseline, after)
    assert not report["ok"]
    assert report["fingerprint_changes"]
    assert not report["unexpected_findings"]


def test_session_only_is_strict_zero_not_no_growth(gate) -> None:
    source = (
        "def handle_turn(run_plan):\n"
        "    if run_plan.shape == 'observe':\n"
        "        return 1\n"
        "    return 0\n"
    )
    baseline = _baseline(gate, source)
    assert _evaluate(gate, baseline, source)["ok"], "同一遗留现状在默认棘轮下允许"
    strict = _evaluate(gate, baseline, source, session_only=True)
    assert not strict["ok"]
    assert strict["zero_violations"]


def test_cli_uses_temp_files_and_never_rewrites_baselines(gate, tmp_path: Path, capsys) -> None:
    relative = "src/panoptes/agent/core.py"
    source = "def handle_turn(run_plan):\n    return 0\n"
    target = tmp_path / relative
    target.parent.mkdir(parents=True)
    target.write_text(source, encoding="utf-8")
    architecture = _baseline(gate, source)
    legacy = {
        "schema_version": "legacy-execution-inventory@1",
        "sources": [{"path": relative, "sha256": hashlib.sha256(source.encode()).hexdigest()}],
    }
    arch_path = tmp_path / "architecture.json"
    legacy_path = tmp_path / "legacy.json"
    arch_path.write_text(json.dumps(architecture), encoding="utf-8")
    legacy_path.write_text(json.dumps(legacy), encoding="utf-8")
    before = (arch_path.read_bytes(), legacy_path.read_bytes())
    args = ["--repo-root", str(tmp_path), "--architecture-baseline", str(arch_path),
            "--legacy-baseline", str(legacy_path)]
    assert gate.main(args) == 0
    assert (arch_path.read_bytes(), legacy_path.read_bytes()) == before
    target.write_text(source + "\nclass AnotherPlanner:\n    pass\n", encoding="utf-8")
    assert gate.main(args) == 1
    assert (arch_path.read_bytes(), legacy_path.read_bytes()) == before
    assert "baseline files were not modified" in capsys.readouterr().err


def test_missing_symbol_is_a_fingerprint_change(gate) -> None:
    baseline = _baseline(gate, "def handle_turn(run_plan):\n    return 0\n")
    report = _evaluate(gate, baseline, "def other():\n    return 0\n")
    assert not report["ok"]
    assert report["fingerprint_changes"]


def test_materialize_tree_excludes_lfs_paths_when_unfiltered_archive_fails(
    gate, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import io
    import subprocess
    import tarfile

    (tmp_path / ".gitattributes").write_text("*.mp4 filter=lfs diff=lfs -text\n", encoding="utf-8")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        data = b"def f():\n    return 1\n"
        info = tarfile.TarInfo("src/panoptes/agent/core.py")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    tar_bytes = buf.getvalue()
    seen: list[list[str]] = []

    def _fake_run(cmd, **_kwargs):
        seen.append(list(cmd))
        if ":(exclude)*.mp4" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=tar_bytes, stderr=b"")
        return subprocess.CompletedProcess(cmd, 128, stdout=b"", stderr=b"git-lfs: command not found")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    tree_root = gate.materialize_tree(tmp_path, "HEAD")
    assert tree_root is not None
    try:
        assert (tree_root / "src/panoptes/agent/core.py").is_file()
    finally:
        shutil.rmtree(tree_root, ignore_errors=True)
    assert any(":(exclude)*.mp4" in cmd for cmd in seen)


def _write_wiring_repo(gate, root: Path, *, wire_all: bool = False) -> tuple[Path, Path]:
    files = {
        "src/panoptes/platform/agent_api.py": (
            "from panoptes.agent import core\n"
            "def mount():\n"
            "    return core.handle_turn()\n"
        ),
        "src/panoptes/agent/core.py": (
            "from panoptes.agent.session.question_tools import update_question_graph\n"
            "from panoptes.agent.session.hypothesis_tools import update_hypotheses\n"
            "from panoptes.agent.session.review_adjudication import adjudicate_candidate\n"
            "from panoptes.agent.session.multisource import MultiSourceCoordinator\n"
            "from panoptes.agent.loop.runtime import observation_from_frames\n"
            "from panoptes.evidence.coverage import CoverageCube\n"
            "from panoptes.signals import gap_scan\n"
            + ("from panoptes.agent.session.entity_tools import EntityRegistry\n" if wire_all else "")
            + "def handle_turn():\n"
            "    return (update_question_graph(), update_hypotheses(), adjudicate_candidate(), "
            "MultiSourceCoordinator(), observation_from_frames(), CoverageCube().assess_negative(), "
            "gap_scan.METHOD"
            + (", EntityRegistry()" if wire_all else "")
            + ")\n"
        ),
        "src/panoptes/agent/session/question_tools.py": "def update_question_graph():\n    return 1\n",
        "src/panoptes/agent/session/hypothesis_tools.py": "def update_hypotheses():\n    return 1\n",
        "src/panoptes/agent/session/entity_tools.py": "class EntityRegistry:\n    pass\n",
        "src/panoptes/agent/session/review_adjudication.py": "def adjudicate_candidate():\n    return 1\n",
        "src/panoptes/agent/session/multisource.py": "class MultiSourceCoordinator:\n    pass\n",
        "src/panoptes/agent/loop/runtime.py": "def observation_from_frames():\n    return 1\n",
        "src/panoptes/evidence/coverage.py": "class CoverageCube:\n    def assess_negative(self):\n        return 1\n",
        "src/panoptes/signals/gap_scan.py": "METHOD = 'gap_scan.v1'\n",
    }
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    core_src = files["src/panoptes/agent/core.py"]
    arch_path = root / "arch.json"
    legacy_path = root / "legacy.json"
    arch_path.write_text(json.dumps({
        "schema_version": "session-architecture-baseline@1",
        "source_scope": ["src/panoptes/agent/core.py"],
        "use_default_discovery": False,
        "discovery_roots": [],
        "discovery_files": [],
        "fingerprint_symbols": {},
        "symbol_fingerprints": {},
        "combined_fingerprint": gate.combined_fingerprint({}),
        "legacy_findings": [],
        "enforce_wiring": True,
        "wiring_baseline": {"known_unwired_critical": [], "known_unwired_modules": []},
    }), encoding="utf-8")
    legacy_path.write_text(json.dumps({
        "schema_version": "legacy-execution-inventory@1",
        "sources": [{
            "path": "src/panoptes/agent/core.py",
            "sha256": hashlib.sha256(core_src.encode()).hexdigest(),
        }],
    }), encoding="utf-8")
    return arch_path, legacy_path


def test_t175_wiring_gate_fails_on_unwired_baseline_and_passes_when_wired(
    gate, tmp_path: Path,
) -> None:
    """T175: 公开能力无生产调用者即判红；全部接通后过门。"""
    unwired_repo = tmp_path / "unwired"
    arch, legacy = _write_wiring_repo(gate, unwired_repo, wire_all=False)
    report = gate.evaluate_production_wiring(unwired_repo, strict_wiring=True)
    assert not report["ok"]
    assert any(item["id"] == "EntityRegistry" for item in report["gaps"])
    assert gate.main([
        "--wiring-only", "--repo-root", str(unwired_repo),
        "--architecture-baseline", str(arch), "--legacy-baseline", str(legacy),
        "--tree", "WORKTREE",
    ]) == 1
    assert gate.main([
        "--check", "--repo-root", str(unwired_repo),
        "--architecture-baseline", str(arch), "--legacy-baseline", str(legacy),
        "--tree", "WORKTREE",
    ]) == 1

    wired_repo = tmp_path / "wired"
    arch_w, legacy_w = _write_wiring_repo(gate, wired_repo, wire_all=True)
    ok_report = gate.evaluate_production_wiring(wired_repo, strict_wiring=True)
    assert ok_report["ok"]
    assert ok_report["gaps"] == []
    assert gate.main([
        "--wiring-only", "--repo-root", str(wired_repo),
        "--architecture-baseline", str(arch_w), "--legacy-baseline", str(legacy_w),
        "--tree", "WORKTREE",
    ]) == 0


def test_t175_live_repo_wiring_only_exposes_only_remaining_gaps(gate) -> None:
    """实库 --wiring-only 如实暴露 EntityRegistry 等尚待接入项并给出机器可读 JSON。"""
    assert gate.main(["--wiring-only", "--tree", "WORKTREE", "--json"]) == 1
    assert gate.main(["--check", "--tree", "WORKTREE"]) == 0
