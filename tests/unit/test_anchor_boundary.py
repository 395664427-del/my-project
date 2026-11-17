"""外部锚点的许可红线（042 T003 / T053）。

这些断言保护的不是代码风格，而是**许可与口径**：

* L1 锚点数据不得进版本库；
* L2 产品代码不得 import 锚点模块（否则锚点的口径会渗进产品路径）；
* L3 锚点不得直接依赖模型网关（锚点评测必须可离线重放）；
* L4 锚点文档必须写明许可与"不构成产品准确率声明"；
* L5 锚点成绩不得混入 043 的认证分母。

两个锚点源（TempCompass / MINERVA）**许可不同**，因此断言必须**按源分别**成立：
把两者混写成同一个许可，本测试必须失败。
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PRODUCT_PACKAGES = ("agent", "pipeline", "platform", "scenario")

#: 锚点工具（只做数据准备与选集，不做判分）。
ANCHOR_TOOLS = ("scripts/anchor_minerva.py",)

#: 锚点判分模块（不存在时该条跳过——实现前没有东西可断言）。
ANCHOR_SCORER = ROOT / "src" / "panoptes" / "eval" / "anchor.py"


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


def _assert_no_model_gateway(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert "panoptes.llm" not in text and "from ...llm" not in text, (
        f"{path.name} 不得直接 import 模型网关——锚点必须可离线重放")


def test_anchor_module_does_not_import_the_model_gateway() -> None:
    """L3：锚点评测器必须可离线重放，不得直接依赖模型网关。"""
    if not ANCHOR_SCORER.is_file():
        pytest.skip("锚点判分模块尚未实现（042 T010 起）")
    _assert_no_model_gateway(ANCHOR_SCORER)


def test_anchor_tools_do_not_import_the_model_gateway() -> None:
    """L3：MINERVA 侧的数据工具同样不得依赖模型网关。

    它只做"标注 → 题表 → 选集 → 视频 manifest"；一旦它能调模型，
    "锚点可离线重放"这条就废了。
    """
    checked: list[str] = []
    for relative in ANCHOR_TOOLS:
        path = ROOT / relative
        if not path.is_file():
            continue
        checked.append(relative)
        _assert_no_model_gateway(path)
    assert checked, "找不到任何锚点工具，MINERVA 侧的数据路径应至少保留 scripts/anchor_minerva.py"


def test_anchor_docs_declare_licence_and_disclaimer() -> None:
    """L4：锚点文档必须写明许可与"不构成产品准确率声明"。"""
    readme = ROOT / "eval" / "anchor" / "README.md"
    assert readme.is_file(), "缺少 eval/anchor/README.md"
    text = readme.read_text(encoding="utf-8")
    assert re.search(r"CC\s*BY", text), "README 未声明许可"
    assert "不构成产品准确率声明" in text, "README 缺少不构成产品准确率声明的口径"
    assert "不重分发" in text or "不再分发" in text, "README 缺少不重分发的口径"


def test_anchor_docs_separate_the_two_licences() -> None:
    """L4：两个锚点源的许可不同，README 必须**按源分别**声明。

    MINERVA = CC BY 4.0；TempCompass = CC BY-NC 4.0。
    只写一串、或把两串写成同一个，都视为不合规。
    """
    readme = ROOT / "eval" / "anchor" / "README.md"
    text = readme.read_text(encoding="utf-8")
    assert re.search(r"CC\s*BY(?!-NC)[- ]?4\.0", text), "README 未按源声明 MINERVA 的 CC BY 4.0"
    assert re.search(r"CC\s*BY-NC\s*4\.0", text), "README 未按源声明 TempCompass 的 CC BY-NC 4.0"
    # 两串许可必须各自挂在一个源名上，不允许只有一处孤零零的许可串。
    assert re.search(r"MINERVA[^\n]*CC\s*BY(?!-NC)", text), "CC BY 4.0 未与 MINERVA 绑定"
    assert re.search(r"TempCompass[^\n]*CC\s*BY-NC", text), "CC BY-NC 4.0 未与 TempCompass 绑定"


def test_anchor_docs_use_the_fixed_wording() -> None:
    """L4：锚点文档必须使用固定口径句，且给出中英双行。"""
    readme = ROOT / "eval" / "anchor" / "README.md"
    text = readme.read_text(encoding="utf-8")
    assert "外部锚点上的选择题准确率" in text, "README 缺少固定口径句（中文）"
    assert "multiple-choice accuracy on an external anchor" in text, "README 缺少固定口径句（英文）"
    assert re.search(r"不得[^\n]*(产品准确率|事件召回率)", text), (
        "README 必须显式禁止把锚点成绩写成产品准确率 / 事件召回率")


def test_anchor_scores_are_excluded_from_the_043_certification_denominator() -> None:
    """L5：锚点成绩不得混入 043 的认证分母（MINERVA 属外部锚点）。"""
    readme = ROOT / "eval" / "anchor" / "README.md"
    text = readme.read_text(encoding="utf-8")
    assert "SC-008" in text and "SC-009" in text, "README 未写明 043 认证分母的排除范围"
    assert "043" in text, "README 未引用 043 的认证口径"


def test_anchor_prompt_is_versioned_and_bilingual() -> None:
    """锚点提示词必须版本化且中英双行。"""
    prompt = ROOT / "eval" / "anchor" / "prompt_v1.md"
    assert prompt.is_file(), "缺少 eval/anchor/prompt_v1.md"
    text = prompt.read_text(encoding="utf-8")
    assert "anchor-prompt@1.0" in text, "提示词缺少版本号"
    assert "选项" in text and "OPTION" in text, "提示词缺少中英双行"


def test_anchor_prompt_declares_licence_and_scope() -> None:
    """锚点提示词必须自带许可、固定口径与不可重分发边界。"""
    prompt = ROOT / "eval" / "anchor" / "prompt_v1.md"
    text = prompt.read_text(encoding="utf-8")
    assert "CC BY 4.0" in text, "提示词未声明 MINERVA 的 CC BY 4.0"
    assert "CC BY-NC 4.0" in text, "提示词未声明 TempCompass 的 CC BY-NC 4.0"
    assert "外部锚点上的选择题准确率" in text, "提示词缺少固定口径句"
    assert "不重分发" in text or "不再分发" in text, "提示词缺少不可重分发的口径"
