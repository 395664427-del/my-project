"""外部锚点的许可红线（042 T003）。

这些断言保护的不是代码风格，而是**许可与口径**：

* L1 锚点数据不得进版本库；
* L2 产品代码不得 import 锚点模块（否则锚点的口径会渗进产品路径）；
* L3 锚点评测器不得直接依赖模型网关（锚点评测必须可离线重放）；
* L4 锚点文档必须写明许可与"不构成产品准确率声明"。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PRODUCT_PACKAGES = ("agent", "pipeline", "platform", "scenario")


def _tracked_anchor_files() -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files", "var/anchors"],
        cwd=ROOT, capture_output=True, text=True, check=False)
    return [line for line in proc.stdout.splitlines() if line.strip()]


def test_anchor_data_is_never_tracked() -> None:
    """L1：锚点数据不进仓库。"""
    assert _tracked_anchor_files() == [], (
        "锚点数据出现在版本库里：" + ", ".join(_tracked_anchor_files()))


def test_anchor_root_is_gitignored() -> None:
    """L1：锚点目录必须在 .gitignore 里（显式条目，不依赖 var/* 的副作用）。"""
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert re.search(r"^\s*var/anchors/?\s*$", ignore, re.M), (
        ".gitignore 缺少显式的 var/anchors/ 条目")


def test_product_code_does_not_import_the_anchor_module() -> None:
    """L2：产品代码不得依赖锚点模块。"""
    offenders: list[str] = []
    for package in PRODUCT_PACKAGES:
        root = ROOT / "src" / "panoptes" / package
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "eval.anchor" in text or "eval import anchor" in text:
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], "产品代码 import 了锚点模块：" + ", ".join(offenders)


def test_anchor_module_does_not_import_the_model_gateway() -> None:
    """L3：锚点评测器必须可离线重放，不得直接依赖模型网关。"""
    path = ROOT / "src" / "panoptes" / "eval" / "anchor.py"
    if not path.is_file():
        pytest.skip("锚点模块尚未实现（042 T010 起）")
    text = path.read_text(encoding="utf-8")
    assert "panoptes.llm" not in text and "from ...llm" not in text, (
        "锚点模块不得直接 import 模型网关")


def test_anchor_docs_declare_licence_and_disclaimer() -> None:
    """L4：锚点文档必须写明许可与"不构成产品准确率声明"。"""
    readme = ROOT / "eval" / "anchor" / "README.md"
    assert readme.is_file(), "缺少 eval/anchor/README.md"
    text = readme.read_text(encoding="utf-8")
    assert re.search(r"CC\s*BY", text), "README 未声明许可"
    assert "不构成产品准确率声明" in text, "README 缺少不构成产品准确率声明的口径"
    assert "不重分发" in text or "不再分发" in text, "README 缺少不重分发的口径"


def test_anchor_prompt_is_versioned_and_bilingual() -> None:
    """锚点提示词必须版本化且中英双行。"""
    prompt = ROOT / "eval" / "anchor" / "prompt_v1.md"
    assert prompt.is_file(), "缺少 eval/anchor/prompt_v1.md"
    text = prompt.read_text(encoding="utf-8")
    assert "anchor-prompt@1.0" in text, "提示词缺少版本号"
    assert "选项" in text and "OPTION" in text, "提示词缺少中英双行"
