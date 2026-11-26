"""T150：截图包/报告导出必须真的注册给 agent（不是只有函数）。"""

from __future__ import annotations

from pathlib import Path

from panoptes.agent.harness.specs import ROLE_TOOLS, TOOL_SPECS

REPO = Path(__file__).resolve().parents[2]


def test_specs_are_registered() -> None:
    for name in ("report_export", "screenshot_bundle"):
        assert name in TOOL_SPECS, name
        spec = TOOL_SPECS[name]
        assert spec.description, name
        assert "never" in spec.boundary.lower(), name


def test_assistant_role_can_call_them() -> None:
    assert "report_export" in ROLE_TOOLS["assistant"]
    assert "screenshot_bundle" in ROLE_TOOLS["assistant"]


def test_runtime_decorates_and_exposes_them() -> None:
    source = (REPO / "src" / "panoptes" / "agent" / "agent_runtime.py").read_text(
        encoding="utf-8")
    assert '@tool(name="report_export"' in source
    assert '@tool(name="screenshot_bundle"' in source
    assert '"report_export": report_export' in source
    assert '"screenshot_bundle": screenshot_bundle' in source


def test_artifact_tools_module_is_read_only() -> None:
    """工具本身只读：不建任务、不入队、不写覆盖。"""
    source = (REPO / "src" / "panoptes" / "agent" / "loop"
              / "artifact_tools.py").read_text(encoding="utf-8")
    for forbidden in ("create_task", "submit", "enqueue", "write_text("):
        assert forbidden not in source.replace("manifest.write_text", ""), forbidden
