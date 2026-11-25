"""The vendored Agent Skill must stay in sync with its sources.

`integrations/agent-skills/panoptes-probe/` is a build artifact: if someone edits
`scripts/probe_suite/` (or the RUNBOOK) without rebuilding, cloud copies would
silently run stale code.  These tests are the drift gate.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "integrations" / "agent-skills" / "panoptes-probe"


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_probe_skill", ROOT / "scripts" / "build_probe_skill.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_skill_artifact_is_in_sync() -> None:
    builder = _builder()
    files = builder.build_map()
    assert builder.check_target(files, SKILL) == 0


def test_skill_frontmatter_is_valid() -> None:
    builder = _builder()
    meta = builder.validate_skill(SKILL / "SKILL.md")
    assert meta["name"] == "panoptes-probe"
    assert 80 <= meta["description_len"] <= 1024


def test_manifest_lists_every_file() -> None:
    manifest = json.loads((SKILL / "MANIFEST.json").read_text(encoding="utf-8"))
    files = {p.relative_to(SKILL).as_posix() for p in SKILL.rglob("*") if p.is_file()}
    files.discard("MANIFEST.json")
    assert set(manifest["files"]) == files
    assert manifest["name"] == "panoptes-probe"
    assert manifest["version"]


def test_example_suite_is_portable() -> None:
    """No historical `video_id` may leak into the cloud template."""
    sys.path.insert(0, str(ROOT / "scripts"))
    from probe_suite.suite import Suite  # noqa: PLC0415

    suite = Suite.load(SKILL / "scripts" / "probe_suite" / "suites"
                       / "example-6x2" / "suite.json")
    assert suite.name == "example-6x2"
    for case in suite.cases:
        assert not case.video_id, f"{case.id} 不应绑定本机 video_id"
        assert not case.video_ids, f"{case.id} 不应绑定本机 video_ids"
        assert case.video, f"{case.id} 需要 video 文件名供 resolve"
