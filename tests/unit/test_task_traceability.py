"""T138：任务追溯产物可生成且有稳定结构（未映射 FR 仍需编辑映射，见 traceability.json）。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "specs/033-agent-capability-system/traceability.json"


def _module():
    spec = importlib.util.spec_from_file_location(
        "gen_task_traceability", REPO / "scripts/gen_task_traceability.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_generated_file_is_consistent_with_tasks_and_spec() -> None:
    module = _module()
    data = module.parse((REPO / "specs/033-agent-capability-system/tasks.md").read_text(encoding="utf-8"),
                        (REPO / "specs/033-agent-capability-system/spec.md").read_text(encoding="utf-8"))
    assert data["schema_version"] == "traceability/1"
    assert data["summary"]["tasks"] >= 150
    assert data["summary"]["checked"] >= 140
    assert data["summary"]["fr"] >= 110 and data["summary"]["sc"] >= 30
    assert isinstance(data["unmapped_fr"], list) and isinstance(data["unmapped_sc"], list)
    for task in data["tasks"]:
        assert task["id"].startswith("T")
        assert isinstance(task["checked"], bool)


def test_checked_out_file_matches_current_source() -> None:
    module = _module()
    current = module.parse(
        (REPO / "specs/033-agent-capability-system/tasks.md").read_text(encoding="utf-8"),
        (REPO / "specs/033-agent-capability-system/spec.md").read_text(encoding="utf-8"))
    saved = json.loads(OUT.read_text(encoding="utf-8"))
    assert saved["summary"] == current["summary"]
