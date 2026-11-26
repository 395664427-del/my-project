"""030 FR-045（T005）：领域数据层不得依赖 `agent/`。

静态扫描，不 import 被测模块本身——避免"测试通过是因为依赖真的能导入"。
扫描对象：
- `src/panoptes/scenario/playbooks/`（IR / 加载 / 语义哈希）
- `src/panoptes/capabilities/nodes.py`（节点注册表）

判定把相对导入还原成绝对模块名，因此 `from ....agent import x` 也会被抓到。
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
PLAYBOOKS_DIR = SRC / "panoptes" / "scenario" / "playbooks"
NODES_FILE = SRC / "panoptes" / "capabilities" / "nodes.py"
FORBIDDEN = "panoptes.agent"


def _module_name(path: Path) -> str:
    """文件 → 点分模块名（包内 `__init__.py` 归到包名）。"""
    rel = path.relative_to(SRC)
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _absolute_imports(module: str, tree: ast.AST) -> set[str]:
    """从一个文件的 AST 还原出它 import 的绝对模块名集合。"""
    package_parts = module.split(".")[:-1]  # 文件所在包
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = node.module or ""
            else:
                climb = node.level - 1
                if climb > len(package_parts):
                    continue
                base_parts = package_parts[: len(package_parts) - climb]
                if node.module:
                    base_parts = [*base_parts, *node.module.split(".")]
                base = ".".join(base_parts)
            if not base:
                continue
            found.add(base)
            # `from . import agent` / `from .. import agent`：名字本身是子模块。
            if node.module is None:
                for alias in node.names:
                    found.add(f"{base}.{alias.name}")
    return found


def _imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return _absolute_imports(_module_name(path), tree)


def _violations(paths: list[Path]) -> dict[str, set[str]]:
    bad: dict[str, set[str]] = {}
    for path in paths:
        hits = {
            name
            for name in _imports_of(path)
            if name == FORBIDDEN or name.startswith(f"{FORBIDDEN}.")
        }
        if hits:
            bad[str(path.relative_to(ROOT))] = hits
    return bad


def _playbook_files() -> list[Path]:
    files = sorted(PLAYBOOKS_DIR.rglob("*.py"))
    assert files, f"没有扫描到任何文件：{PLAYBOOKS_DIR}"
    return files


def test_scenario_playbooks_do_not_import_agent():
    files = _playbook_files()
    # 目录里确实有 IR/加载/内置包三类文件；少于 3 个说明测试写歪了。
    assert len(files) >= 3
    assert _violations(files) == {}


def test_capabilities_nodes_does_not_import_agent():
    assert NODES_FILE.is_file()
    assert _violations([NODES_FILE]) == {}


def test_import_scanner_catches_relative_agent_import(tmp_path):
    """自检：扫描器不是恒真——真的 agent 依赖必须被抓到。"""
    sample = tmp_path / "sample.py"
    sample.write_text(
        "from ...agent.core import handle_turn\n"
        "import panoptes.agent.assistant\n"
        "from . import schema\n",
        encoding="utf-8",
    )
    tree = ast.parse(sample.read_text(encoding="utf-8"))
    found = _absolute_imports("panoptes.scenario.playbooks.sample", tree)
    assert "panoptes.agent.core" in found
    assert "panoptes.agent.assistant" in found
    # 包内相对导入不应被误判为 agent。
    assert not any(name.startswith(FORBIDDEN) for name in found - {
        "panoptes.agent.core", "panoptes.agent.assistant"})


def test_import_scanner_handles_from_dot_import_agent(tmp_path):
    """`from ... import agent` 这类子模块导入也要还原成绝对名。"""
    sample = tmp_path / "sample2.py"
    sample.write_text("from ... import agent\n", encoding="utf-8")
    tree = ast.parse(sample.read_text(encoding="utf-8"))
    found = _absolute_imports("panoptes.scenario.playbooks.loader", tree)
    # level=3 从包 panoptes.scenario.playbooks 回到 panoptes，因此这是
    # 被禁止的 panoptes.agent；还原必须准确，不能多回退一层。
    assert "panoptes.agent" in found
