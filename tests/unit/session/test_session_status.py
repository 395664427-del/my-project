"""043 T176：tasks.md 状态行是完成状态的唯一权威。

这些测试只读仓库与临时文件，不修改生产源码或规格。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "check_session_status.py"
TASKS = ROOT / "specs" / "043-unified-investigation-session" / "tasks.md"

SAMPLE = """# Tasks

**Status**: 共 **3** 项任务，当前 **1 项完成、2 项未完成**（示例）。

- [X] T001 已完成
- [ ] T002 未完成
- [ ] T003 未完成
"""


def _module():
    spec = importlib.util.spec_from_file_location("check_session_status_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def status():
    return _module()


def test_counts_come_from_the_checkbox_markers(status) -> None:
    counts = status.parse_tasks(SAMPLE)
    assert counts == {"total": 3, "done": 1, "open": 2, "duplicates": []}


def test_duplicate_task_ids_are_reported(status) -> None:
    broken = SAMPLE.replace("- [ ] T003 未完成", "- [ ] T002 未完成")
    report = status.build(broken)
    assert not report["ok"]
    assert any(item.startswith("duplicate_task_ids:") for item in report["errors"])


def test_drift_between_line_and_checkboxes_is_detected(status) -> None:
    drifted = SAMPLE.replace("**3** 项任务", "**99** 项任务")
    report = status.build(drifted)
    assert not report["ok"]
    assert "total_drift:99!=3" in report["errors"]
    assert "done_drift:1!=1" not in report["errors"]


def test_missing_status_line_is_detected(status) -> None:
    report = status.build("# Tasks\n\n- [X] T001 已完成\n")
    assert not report["ok"]
    assert "status_line_missing" in report["errors"]


def test_rewrite_updates_only_the_count_fragment(status) -> None:
    drifted = SAMPLE.replace("**1 项完成、2 项未完成**", "**0 项完成、3 项未完成**")
    fixed = status.rewrite(drifted)
    assert "共 **3** 项任务，当前 **1 项完成、2 项未完成**（示例）。" in fixed
    assert status.build(fixed)["ok"]
    # 尾部手写上下文必须保留
    assert "（示例）。" in fixed


def test_repository_status_line_matches_its_checkboxes(status) -> None:
    text = TASKS.read_text(encoding="utf-8")
    report = status.build(text)
    assert report["ok"], report["errors"]
    assert report["actual"]["total"] == report["declared"]["total"]
    assert report["actual"]["done"] == report["declared"]["done"]
    assert report["actual"]["open"] == report["declared"]["open"]


def test_repository_status_line_is_not_handwritten_drift(status) -> None:
    """同一特性不得再出现多个官方完成数字：spec/validation 只能引用本行。"""
    text = TASKS.read_text(encoding="utf-8")
    assert status.declared_counts(text) is not None
    spec_text = (TASKS.parent / "spec.md").read_text(encoding="utf-8")
    validation_text = (TASKS.parent / "validation.md").read_text(encoding="utf-8")
    for name, body in (("spec.md", spec_text), ("validation.md", validation_text)):
        assert not status.COUNT_RE.search(body), (
            f"{name} 不得内嵌完成计数，必须引用 tasks.md 状态行")
