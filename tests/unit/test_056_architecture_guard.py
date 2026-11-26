"""056 T007：华为云就绪整改架构守卫（宪法 X / XII）。

056 的编辑面在 platform/media/llm（主架构扫描权威之外），本守卫显式补扫：
- 分发冻结符号（core.handle_turn / loop.dispatch / intent_rules）不被 056 触碰；
- 全库架构无未评审增长（count_growth=0）；
- 056 新增/编辑模块不声明第二权威 Writer/RunStore/Planner、无 *Writer/*Planner 命名；
- 归一化器（normalize.py，落地后）零模型调用（确定性 ffmpeg/cv2）。
所有断言只读，不改生产源码或基线。
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

#: 056 编辑面（主扫描权威外的 platform/media 模块）。normalize 落地后自动纳入。
_056_MODULES = [
    "src/panoptes/platform/config.py",
    "src/panoptes/platform/secrets.py",
    "src/panoptes/platform/migrations.py",
    "src/panoptes/media/probe.py",
    "src/panoptes/media/normalize.py",
]

#: 指示"第二执行权威"的禁止规则（056 不得在 platform/media 引入）。
_SECOND_AUTHORITY_RULES = {
    "planner_unit",
    "run_store_declaration",
    "run_store_writer",
    "second_authoritative_writer",
    "react_pre_planner",
}


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def gate():
    return _load("arch_guard_056", REPO / "scripts" / "check_session_architecture.py")


def test_dispatch_frozen_symbols_unchanged():
    """056 不得触碰分发冻结符号（dbc4c5f95a060fe5）。"""
    df = _load("dispatch_fp_056", REPO / "scripts" / "dispatch_fingerprint.py")
    assert df.main(["--check"]) == 0


def test_architecture_no_unreviewed_growth(gate):
    """056 接线不得新增第二 Writer/RunStore/Planner（count_growth=0）。"""
    assert gate.main(["--check", "--tree", "WORKTREE"]) == 0


def test_056_modules_no_second_authority(gate):
    """platform/media 056 编辑面不声明第二权威 Writer/RunStore/Planner。"""
    checked = 0
    for rel in _056_MODULES:
        path = REPO / rel
        if not path.exists():
            continue  # normalize 等尚未落地，落地后自动纳入
        findings = gate.scan_source(path.read_text(encoding="utf-8"), rel)
        bad = [f for f in findings if f.rule in _SECOND_AUTHORITY_RULES]
        assert not bad, f"{rel} 引入第二执行权威：{[(f.rule, f.symbol) for f in bad]}"
        checked += 1
    assert checked >= 3, "至少应扫到 config/secrets/migrations 三个已落地模块"


def test_056_naming_discipline_no_writer_planner():
    """056 新增模块不得以 *Writer/*Planner 命名类型（命名纪律，宪法 X）。"""
    for rel in _056_MODULES:
        path = REPO / rel
        if not path.exists():
            continue
        src = path.read_text(encoding="utf-8")
        hits = re.findall(r"^\s*class\s+\w*(?:Writer|Planner)\b", src, re.MULTILINE)
        assert not hits, f"{rel} 出现 Writer/Planner 命名：{hits}"


def test_normalize_zero_model_calls():
    """归一化器是确定性 ffmpeg/cv2 组件，禁模型调用（落地后生效）。"""
    normalize = REPO / "src" / "panoptes" / "media" / "normalize.py"
    if not normalize.exists():
        pytest.skip("normalize.py 尚未实现（US1 T011）")
    src = normalize.read_text(encoding="utf-8")
    for token in ("from ..llm", "from panoptes.llm", "LLMClient(", "chat_completion(", "model_gateway"):
        assert token not in src, f"归一化器必须零模型调用，发现 {token!r}"
