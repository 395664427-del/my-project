"""T109：双语文案门禁（SC-011 / FR-100）。

覆盖真实 `i18n/strings.py` 的现状，以及临时模块上的四类缺失：
缺 en、缺 zh、空白字符串、成对表缺一边；另测 allowlist 豁免。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "check_i18n.py"

_GOOD = """
STRINGS = {
    "brand.name": ("Video Arts", "Video Arts"),
    "report.title": ("报告", "Report"),
}
EVENT_TYPE_ZH = {"collision": "碰撞"}
EVENT_TYPE_EN = {"collision": "Collision"}
"""


def _load_module():
    spec = importlib.util.spec_from_file_location("check_i18n", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_all_pairs_return_zero(tmp_path) -> None:
    mod = _load_module()
    target = _write(tmp_path, "strings_ok.py", _GOOD)
    assert mod.main(["--check", "--strings", str(target)]) == 0


def test_missing_en_returns_one(tmp_path, capsys) -> None:
    mod = _load_module()
    target = _write(tmp_path, "strings_missing_en.py", 'STRINGS = {"a.b": ("中文", "")}\n')
    assert mod.main(["--check", "--strings", str(target)]) == 1
    out = capsys.readouterr().out
    assert "a.b" in out
    assert "lang=en" in out
    assert "reason=empty" in out


def test_missing_zh_returns_one(tmp_path) -> None:
    mod = _load_module()
    target = _write(
        tmp_path, "strings_missing_zh.py", 'STRINGS = {"a.b": {"zh": "   ", "en": "English"}}\n'
    )
    assert mod.main(["--check", "--strings", str(target)]) == 1


def test_whitespace_counts_as_missing(tmp_path) -> None:
    mod = _load_module()
    target = _write(tmp_path, "strings_blank.py", 'STRINGS = {"a.b": ("中文", "   ")}\n')
    assert mod.main(["--check", "--strings", str(target)]) == 1


def test_allowlist_suppresses_missing_key(tmp_path) -> None:
    mod = _load_module()
    target = _write(tmp_path, "strings_allow.py", 'STRINGS = {"a.b": ("中文", "")}\n')
    allowlist = _write(tmp_path, "allowlist.txt", "# 历史键，已知缺 en\na.b\n")
    assert mod.main(["--check", "--strings", str(target), "--allowlist", str(allowlist)]) == 0


def test_allowlist_table_key_form(tmp_path) -> None:
    mod = _load_module()
    target = _write(
        tmp_path,
        "strings_allow_table.py",
        'STRINGS = {"ok": ("中", "En")}\nEVENT_TYPE_ZH = {"legacy": "遗留"}\n',
    )
    allowlist = _write(tmp_path, "allowlist.txt", "EVENT_TYPE:legacy\n")
    assert mod.main(["--check", "--strings", str(target), "--allowlist", str(allowlist)]) == 0


def test_missing_paired_table_side_is_reported(tmp_path, capsys) -> None:
    mod = _load_module()
    target = _write(
        tmp_path,
        "strings_one_sided.py",
        'STRINGS = {"ok": ("中", "En")}\nEVENT_TYPE_ZH = {"collision": "碰撞"}\n',
    )
    assert mod.main(["--check", "--strings", str(target)]) == 1
    out = capsys.readouterr().out
    assert "table=EVENT_TYPE" in out
    assert "reason=table_missing" in out


def test_unparsable_value_is_reported(tmp_path, capsys) -> None:
    mod = _load_module()
    target = _write(tmp_path, "strings_bad_shape.py", 'STRINGS = {"a.b": "单语"}\n')
    assert mod.main(["--check", "--strings", str(target)]) == 1
    out = capsys.readouterr().out
    assert "reason=unparsable" in out


def test_real_repo_strings_are_complete(capsys) -> None:
    """验收：当前仓库真实字符串表必须全配对（缺失数 0）。"""
    mod = _load_module()
    assert mod.main(["--check"]) == 0
    out = capsys.readouterr().out
    assert "missing=0" in out
    assert "pairs_checked=" in out


def test_missing_strings_module_is_input_error(tmp_path) -> None:
    mod = _load_module()
    assert mod.main(["--check", "--strings", str(tmp_path / "nope.py")]) == 2
