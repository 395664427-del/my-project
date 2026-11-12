"""T157：场景 skill 的加载/校验/按需注入（FR-090/091/093/115）。

skill 是**声明式**的：只能引用已注册工具，只注入提示，不改变分发与工具权限。
"""

from __future__ import annotations

import json
from pathlib import Path

from panoptes.agent import skills


def _write_skill(root: Path, name: str = "demo", *, manifest=None, body: str = "步骤说明"):
    directory = root / name
    directory.mkdir(parents=True)
    data = {
        "name": name,
        "version": "1.0.0",
        "title": {"zh": "演示技能", "en": "Demo skill"},
        "when_to_use": {"zh": ["演示"], "en": ["demo"]},
        "tools": ["scan"],
        "steps": [
            {"id": "s1", "zh": "先扫一遍", "en": "scan first", "tool": "scan"},
            {"id": "s2", "zh": "再回答", "en": "then answer", "tool": ""},
        ],
        "deliverables": ["answer"],
    }
    if manifest:
        data.update(manifest)
    (directory / "manifest.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    if body is not None:
        (directory / "SKILL.md").write_text(body, encoding="utf-8")
    return directory


def test_builtin_sports_skill_loads_and_matches() -> None:
    loaded, errors = skills.load_skills(known_tools=skills.known_tool_names())
    assert errors == []
    names = [skill.name for skill in loaded]
    assert "sports_count" in names
    skill = next(item for item in loaded if item.name == "sports_count")
    assert skill.version == "1.0.0"
    assert skill.report_template == "report_template.md"
    assert skill.matches("这段网球视频里各自击打了几次？")
    assert not skill.matches("这个路口有没有发生碰撞？")


def test_prompt_section_is_progressive_and_versioned() -> None:
    section = skills.prompt_section("这段网球视频里击打了几次？")
    assert section["used"] == ["sports_count@1.0.0"]
    assert "sports_count@1.0.0" in section["text"]
    assert "本轮命中的 skill" in section["text"]
    assert "交付物" in section["text"]
    # 没命中时仍列出可用 skill（一句话），但不展开正文。
    other = skills.prompt_section("这个路口有没有事故？")
    assert other["used"] == []
    assert "sports_count@1.0.0" in other["text"]
    assert "本轮命中的 skill" not in other["text"]


def test_render_block_caps_body_and_declares_truncation(tmp_path) -> None:
    directory = _write_skill(tmp_path, body="很长的正文" * 400)
    skill, error = skills.load_skill(directory, known_tools=skills.known_tool_names())
    assert error is None and skill is not None
    block = skills.render_block(skill, max_chars=120)
    assert block["truncated"] is True
    assert "已裁剪" in block["text"]
    assert block["ref"] == "demo@1.0.0"


def test_skill_cannot_declare_an_unregistered_tool(tmp_path) -> None:
    directory = _write_skill(tmp_path, manifest={"tools": ["scan", "warp_drive"]})
    loaded, errors = skills.load_skills(tmp_path, known_tools=skills.known_tool_names())
    assert loaded == [] and len(errors) == 1
    assert errors[0]["reason"] == "manifest_invalid"
    assert "warp_drive" in errors[0]["detail"]


def test_skill_rejects_bad_version_and_bad_name(tmp_path) -> None:
    bad_version = _write_skill(tmp_path, "bad_version", manifest={"version": "v1"})
    _, error = skills.load_skill(bad_version, known_tools=skills.known_tool_names())
    assert error and error["reason"] == "manifest_invalid"
    bad_name = _write_skill(tmp_path, "Bad Name")
    _, error = skills.load_skill(bad_name, known_tools=skills.known_tool_names())
    assert error and error["reason"] == "name_invalid"


def test_missing_body_and_template_are_reported(tmp_path) -> None:
    no_body = _write_skill(tmp_path, "no_body", body=None)
    _, error = skills.load_skill(no_body, known_tools=skills.known_tool_names())
    assert error and error["reason"] == "body_missing"
    no_template = _write_skill(tmp_path, "no_template",
                               manifest={"report_template": "missing.md"})
    _, error = skills.load_skill(no_template, known_tools=skills.known_tool_names())
    assert error and error["reason"] == "template_missing"


def test_steps_must_reference_declared_tools(tmp_path) -> None:
    directory = _write_skill(tmp_path, "bad_step", manifest={
        "steps": [{"id": "s", "zh": "用没声明的工具", "en": "undeclared", "tool": "focus"}]})
    _, error = skills.load_skill(directory, known_tools=skills.known_tool_names())
    assert error and "未在 tools 中声明" in error["detail"]


def test_catalog_surfaces_errors_instead_of_hiding_them(tmp_path) -> None:
    _write_skill(tmp_path, "good")
    _write_skill(tmp_path, "bad", manifest={"tools": ["nope"]})
    got = skills.catalog(tmp_path)
    assert [item["name"] for item in got["skills"]] == ["good"]
    assert got["count"] == 1
    assert got["errors"] and got["errors"][0]["name"] == "bad"


def test_default_root_is_the_repo_skills_directory() -> None:
    root = skills.default_root()
    assert root.name == "skills"
    assert (root / "sports_count" / "manifest.json").is_file()
