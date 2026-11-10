"""T089：发布文案门禁——“更快/更准”必须带消融 JSON + 数字。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "check_claims.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("check_claims", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_claim_with_ablation_reference_and_number_passes(tmp_path) -> None:
    mod = _load_module()
    doc = _write(
        tmp_path / "release.md",
        "动态规划更快：ablation-2026-11.json 中 frames 从 24 降到 16。\n",
    )
    assert mod.main(["--check", "--paths", str(doc)]) == 0


def test_claim_without_reference_fails(tmp_path, capsys) -> None:
    mod = _load_module()
    doc = _write(tmp_path / "draft.md", "新版勘查循环更快。\n")
    assert mod.main(["--check", "--paths", str(doc)]) == 1
    out = capsys.readouterr().out
    assert "VIOLATION" in out
    assert "draft.md:1" in out
    assert "更快" in out


def test_reference_without_number_fails(tmp_path) -> None:
    """文件名里的日期不算数字：必须另有实测数字。"""
    mod = _load_module()
    doc = _write(tmp_path / "draft.md", "结果更快（ablation-2026-11.json）。\n")
    assert mod.main(["--check", "--paths", str(doc)]) == 1


def test_prohibition_line_is_not_a_claim(tmp_path) -> None:
    mod = _load_module()
    doc = _write(tmp_path / "gate.md", "无消融曲线时，不得对外宣称更快/更准。\n")
    assert mod.main(["--check", "--paths", str(doc)]) == 0


def test_model_name_is_not_a_claim(tmp_path) -> None:
    mod = _load_module()
    doc = _write(tmp_path / "asr.md", "使用 faster-whisper 做词级转写。\n")
    assert mod.main(["--check", "--paths", str(doc)]) == 0


def test_url_slug_is_ignored(tmp_path) -> None:
    mod = _load_module()
    doc = _write(
        tmp_path / "links.md",
        "厂商新闻稿：https://example.com/faster-smarter-investigations 。\n",
    )
    assert mod.main(["--check", "--paths", str(doc)]) == 0


def test_allowlist_file_rule(tmp_path) -> None:
    mod = _load_module()
    doc = _write(tmp_path / "old.md", "历史版本更快。\n")
    allowlist = _write(tmp_path / "allow.txt", f"{doc.resolve()}\n")
    assert mod.main(["--check", "--paths", str(doc), "--allowlist", str(allowlist)]) == 0


def test_allowlist_line_rule(tmp_path) -> None:
    mod = _load_module()
    doc = _write(tmp_path / "old.md", "第一行正常。\n历史版本更快。\n")
    allowlist = _write(tmp_path / "allow.txt", f"{doc.resolve()}:2\n")
    assert mod.main(["--check", "--paths", str(doc), "--allowlist", str(allowlist)]) == 0


def test_allowlist_text_rule(tmp_path) -> None:
    mod = _load_module()
    doc = _write(tmp_path / "old.md", "历史版本更快。\n")
    allowlist = _write(tmp_path / "allow.txt", f"{doc.resolve()}::历史版本\n")
    assert mod.main(["--check", "--paths", str(doc), "--allowlist", str(allowlist)]) == 0


def test_vendor_files_are_skipped(tmp_path) -> None:
    mod = _load_module()
    _write(tmp_path / "web" / "vendor" / "three.js", "// faster copy approach\n")
    _write(tmp_path / "web" / "app.js", "const title = 'ok';\n")
    assert mod.main(["--check", "--paths", str(tmp_path / "web")]) == 0


def test_json_report_shape(tmp_path, capsys) -> None:
    mod = _load_module()
    doc = _write(tmp_path / "draft.md", "新版更快。\n")
    assert mod.main(["--check", "--paths", str(doc), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["violations"] == 1
    assert payload["findings"][0]["status"] == "violation"
