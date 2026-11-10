"""T102：知识注入的裁剪声明、停用回出厂与"不改分发"（033 FR-091/092/093）。

这里不测"模型读得懂吗"（无网关、也不该有），只测三件可证伪的事：

1. **声明**：`declaration()` 的五个字段与提示块一致；用了哪一版、裁了哪些、
   多少字符，回答（`note()`）与轨迹（`declaration()`）口径相同；
2. **裁剪不静默**：超单条 → `clipped_ids` + 块首标记；超总预算 → 整条丢弃 +
   `budget_dropped_ids`；二者都让 `truncated=True`；空输入 → 空声明；
3. **知识不碰分发**：本包源码不得出现 `agent.core` / `planning` / `intent_rules`
   的 import（AST 扫描；分发指纹另由 `scripts/dispatch_fingerprint.py --check` 把关）。
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

from panoptes.agent import knowledge as knowledge_pkg
from panoptes.agent.knowledge import (
    DECLARATION_FIELDS,
    KnowledgeRegistry,
    KnowledgeUnit,
    Scope,
    inject,
)

PACKAGE_DIR = Path(knowledge_pkg.__file__).parent
FORBIDDEN_MODULES = (
    "panoptes.agent.core",
    "panoptes.agent.planning",
    "panoptes.agent.intent_rules",
)


def make_unit(**overrides) -> KnowledgeUnit:
    data: dict = {
        "id": "ku-a",
        "version": "1.0.0",
        "scope": Scope(),
        "status": "active",
        "title_zh": "轨道带知识",
        "title_en": "Track band knowledge",
        "body_zh": "轨道带默认在画面中部。",
        "body_en": "Default track band is mid-frame.",
        "source": "pack:rail_intrusion",
    }
    data.update(overrides)
    return KnowledgeUnit(**data)


# ---------------------------------------------------------------------------
# 声明与版本
# ---------------------------------------------------------------------------
def test_declaration_reports_used_ids_and_versions() -> None:
    registry = KnowledgeRegistry()
    registry.upsert(make_unit(id="ku-a", version="1.0.0"))
    registry.upsert(make_unit(id="ku-b", version="2.0.0"))

    injection = inject(registry.active_units(), max_chars=4000, per_unit_chars=800)
    declaration = injection.declaration()

    assert set(declaration) == set(DECLARATION_FIELDS)
    assert declaration["used_ids"] == ["ku-b", "ku-a"], "确定性顺序：版本降序 → id 升序"
    assert declaration["versions"] == {"ku-b": "2.0.0", "ku-a": "1.0.0"}
    assert declaration["truncated"] is False
    assert declaration["dropped_ids"] == []
    assert declaration["chars"] == len(injection.text()) <= 4000
    assert "@ 2.0.0" in injection.text() and "@ 1.0.0" in injection.text()


def test_empty_input_returns_empty_declaration() -> None:
    for empty in ([], (), iter([])):
        injection = inject(empty)
        assert injection.text() == ""
        assert injection.declaration() == {
            "used_ids": [],
            "versions": {},
            "truncated": False,
            "dropped_ids": [],
            "chars": 0,
        }


def test_disabled_unit_returns_to_factory_and_is_not_silently_ignored() -> None:
    registry = KnowledgeRegistry()
    registry.upsert(make_unit())
    registry.disable("ku-a")

    assert registry.active_units() == []
    injection = inject(registry.list())
    declaration = injection.declaration()
    assert injection.text() == ""
    assert declaration["used_ids"] == []
    assert declaration["dropped_ids"] == ["ku-a"], "停用的 id 必须出现在声明里，而不是静默消失"
    assert declaration["truncated"] is False, "停用不是长度裁剪，不能混为一谈"
    assert "已停用" in injection.note("zh")
    assert "disabled" in injection.note("en")


def test_rollback_restores_previous_version_and_injection_follows() -> None:
    registry = KnowledgeRegistry()
    registry.upsert(make_unit(version="1.0.0", body_zh="第一版正文。", body_en="First body."))
    registry.upsert(make_unit(version="1.1.0", body_zh="第二版正文。", body_en="Second body."))

    before = inject(registry.active_units()).declaration()
    assert before["versions"] == {"ku-a": "1.1.0"}
    assert "第二版正文" in inject(registry.active_units()).text()

    restored = registry.rollback("ku-a")
    assert restored is not None and restored.version == "1.0.0"
    after = inject(registry.active_units()).declaration()
    assert after["versions"] == {"ku-a": "1.0.0"}
    assert "第一版正文" in inject(registry.active_units()).text()
    assert "第二版正文" not in inject(registry.active_units()).text()
    assert registry.rollback("ku-a") is None


# ---------------------------------------------------------------------------
# 裁剪声明
# ---------------------------------------------------------------------------
def test_per_unit_truncation_is_declared() -> None:
    unit = make_unit(body_zh="甲" * 50, body_en="A" * 50)
    injection = inject([unit], max_chars=4000, per_unit_chars=10)
    declaration = injection.declaration()

    assert declaration["truncated"] is True
    assert declaration["used_ids"] == ["ku-a"]
    assert declaration["dropped_ids"] == []
    assert declaration["chars"] == len(injection.text()) <= 4000
    assert injection.clipped_ids == ("ku-a",)
    assert "（已截断 / truncated）" in injection.text(), "块首必须有可见截断标记"
    assert "…" in injection.text()
    assert "单条超 10 字已裁剪" in injection.note("zh")
    assert "clipped at 10 chars" in injection.note("en")


def test_total_budget_drops_whole_units_and_declares() -> None:
    unit_a = make_unit(id="ku-a", version="1.0.0", body_zh="甲" * 40, body_en="A" * 40,
                       title_zh="标题", title_en="Title")
    unit_b = make_unit(id="ku-b", version="1.0.0", body_zh="乙" * 40, body_en="B" * 40,
                       title_zh="标题", title_en="Title")
    full = inject([unit_a, unit_b])
    assert full.declaration()["used_ids"] == ["ku-a", "ku-b"]

    tight = inject([unit_a, unit_b], max_chars=full.chars - 1)
    declaration = tight.declaration()
    assert declaration["used_ids"] == ["ku-a"], "放不下时整条丢弃，且先保留下来的应是同版本 id 更小的"
    assert declaration["dropped_ids"] == ["ku-b"]
    assert declaration["truncated"] is True
    assert declaration["chars"] <= full.chars - 1
    assert tight.budget_dropped_ids == ("ku-b",)
    assert "总量超上限未注入：ku-b" in tight.note("zh")
    assert "dropped over total budget: ku-b" in tight.note("en")


def test_zero_budget_is_declared_not_silent() -> None:
    injection = inject([make_unit()], max_chars=0)
    declaration = injection.declaration()
    assert injection.text() == ""
    assert declaration["used_ids"] == []
    assert declaration["dropped_ids"] == ["ku-a"]
    assert declaration["truncated"] is True
    assert declaration["chars"] == 0
    assert "字符 0/0" in injection.note("zh")


def test_order_is_deterministic_and_newer_version_wins_budget() -> None:
    older = make_unit(id="ku-old", version="1.0.0", body_zh="旧" * 40, body_en="O" * 40)
    newer = make_unit(id="ku-new", version="2.0.0", body_zh="新" * 40, body_en="N" * 40)

    forward = inject([older, newer])
    backward = inject([newer, older])
    assert forward.text() == backward.text(), "文本不得随传参顺序变化"
    assert forward.declaration() == backward.declaration()
    assert forward.declaration()["used_ids"] == ["ku-new", "ku-old"]

    budget_for_newer_only = len(inject([newer]).text())
    tight = inject([older, newer], max_chars=budget_for_newer_only)
    assert tight.declaration()["used_ids"] == ["ku-new"], "预算不足时保留新版本、丢旧版本"
    assert tight.declaration()["dropped_ids"] == ["ku-old"]
    assert tight.declaration()["truncated"] is True


def test_language_selects_body_and_labels() -> None:
    unit = make_unit(title_zh="中文标题", title_en="English title",
                     body_zh="中文正文。", body_en="English body.")
    zh = inject([unit], lang="zh")
    en = inject([unit], lang="en")
    assert "中文正文" in zh.text() and "English body" not in zh.text()
    assert "English body" in en.text() and "中文正文" not in en.text()
    assert "标题" in zh.text() and "title" in en.text()
    assert zh.declaration()["versions"] == en.declaration()["versions"] == {"ku-a": "1.0.0"}


def test_bilingual_note_carries_the_same_declaration() -> None:
    injection = inject([make_unit()])
    zh, en = injection.note("zh"), injection.note("en")
    assert "ku-a@1.0.0" in zh and "ku-a@1.0.0" in en
    assert "无裁剪" in zh and "not truncated" in en
    assert f"字符 {injection.chars}/4000" in zh
    assert f"chars {injection.chars}/4000" in en
    with pytest.raises(ValueError, match="lang"):
        injection.note("fr")


def test_inject_rejects_malformed_arguments() -> None:
    unit = make_unit()
    with pytest.raises(ValueError, match="lang"):
        inject([unit], lang="fr")
    with pytest.raises(ValueError, match="max_chars"):
        inject([unit], max_chars=-1)
    with pytest.raises(ValueError, match="per_unit_chars"):
        inject([unit], per_unit_chars=0)
    with pytest.raises(ValueError, match="max_chars"):
        inject([unit], max_chars=True)  # bool 是 int 子类，必须显式拒绝
    with pytest.raises(ValueError, match="KnowledgeUnit"):
        inject([unit.to_dict()])
    with pytest.raises(ValueError, match="同一 id"):
        inject([unit, make_unit(version="2.0.0")])


# ---------------------------------------------------------------------------
# 边界：知识只进提示/策略参数，不碰分发
# ---------------------------------------------------------------------------
def _module_imports(path: Path) -> list[str]:
    """列出源码里的绝对 import 目标（相对 import 解析成绝对模块名）。"""
    if path.name == "__init__.py":
        package_parts = ["panoptes", "agent", "knowledge"]
    else:
        package_parts = ["panoptes", "agent", "knowledge", path.stem]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package_parts[: len(package_parts) - node.level]
                resolved = ".".join(base + ([node.module] if node.module else []))
            else:
                resolved = node.module or ""
            found.append(resolved)
            found.extend(f"{resolved}.{alias.name}" for alias in node.names if resolved)
    return found


def test_knowledge_package_never_imports_dispatch_modules() -> None:
    sources = sorted(PACKAGE_DIR.glob("*.py"))
    assert {path.name for path in sources} >= {"__init__.py", "inject.py", "registry.py", "units.py"}

    violations: list[str] = []
    for path in sources:
        for module in _module_imports(path):
            if module in FORBIDDEN_MODULES or any(
                module.startswith(forbidden + ".") for forbidden in FORBIDDEN_MODULES
            ):
                violations.append(f"{path.name} -> {module}")
    assert violations == [], f"知识层不得 import 分发模块（宪法 X）：{violations}"


def test_inject_module_has_no_dispatch_import_by_inspection() -> None:
    inject_module = importlib.import_module("panoptes.agent.knowledge.inject")
    source = Path(inject_module.__file__).read_text(encoding="utf-8")
    for forbidden in FORBIDDEN_MODULES:
        assert forbidden not in source
    assert "panoptes.agent.core" not in source
    assert "planning" not in source
    assert "intent_rules" not in source
