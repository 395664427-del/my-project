"""043 T152 full FR/SC/task/evidence traceability checks."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "session_traceability_043", ROOT / "scripts/check_session_traceability.py")
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def test_traceability_has_91_fr_27_sc_169_tasks_and_no_orphans() -> None:
    matrix = MODULE.build_matrix()
    result = MODULE.validate(matrix)
    assert result["ok"] is True, result["errors"]
    assert result["fr_count"] == 91
    assert result["sc_count"] == 27
    assert result["task_count"] == 169
    assert result["blocked"] >= 1
    assert result["external_pending"] >= 1


def test_traceability_rejects_unowned_requirement_and_missing_test() -> None:
    matrix = MODULE.build_matrix()
    matrix["requirements"][0]["tasks"] = []
    result = MODULE.validate(matrix)
    assert result["ok"] is False
    assert any(item.startswith("unowned_requirement:") for item in result["errors"])

    matrix = MODULE.build_matrix()
    matrix["tasks"][0]["test_files"] = ["tests/does_not_exist.py"]
    result = MODULE.validate(matrix)
    assert result["ok"] is False
    assert any(item.startswith("missing_test_file:") for item in result["errors"])
