from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.check_benchmark_isolation import inspect_sources


def test_isolation_gate_accepts_benchmark_sources() -> None:
    result = inspect_sources()
    assert not result["forbidden_imports"], result
    assert not result["forbidden_production_entry_text"], result
    assert not result["secret_findings"], result


def test_isolation_gate_has_a_real_failing_baseline(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("import panoptes.agent.core\nTOKEN = 'aaas_FAKE_FAKE_FAKE'\n")
    result = inspect_sources([bad])
    assert result["forbidden_imports"]
    assert result["secret_findings"]


pytestmark = pytest.mark.unit
