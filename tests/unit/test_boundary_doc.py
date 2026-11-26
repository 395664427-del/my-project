"""029 US4：边界说明书可溯源、幂等、四类约束覆盖（SC-004/007/008）。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts/gen_boundary_doc.py"
DOC = REPO / "docs/product/能力边界与降级说明.generated.md"
META = REPO / "var/boundary/clauses.json"

REQUIRED = {"night", "occlusion", "min_object", "resolution"}


def run(tmp_out: Path, tmp_meta: Path):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(tmp_out), "--meta", str(tmp_meta)],
        cwd=REPO, capture_output=True, text=True, check=False,
    )


def test_generator_is_idempotent_on_body(tmp_path):
    first, second = tmp_path / "a.md", tmp_path / "b.md"
    assert run(first, tmp_path / "a.json").returncode == 0
    assert run(second, tmp_path / "b.json").returncode == 0
    assert first.read_bytes() == second.read_bytes()


def test_every_clause_is_sourced(tmp_path):
    out, meta = tmp_path / "d.md", tmp_path / "d.json"
    assert run(out, meta).returncode == 0
    payload = json.loads(meta.read_text(encoding="utf-8"))
    assert payload["unsourced"] == []
    assert payload["clauses"], "至少要有条款"
    for clause in payload["clauses"]:
        assert clause["source"]["binding"] in ("constitution", "file", "validator")
        assert clause["source"]["ref"]


def test_required_constraint_categories_are_covered(tmp_path):
    out, meta = tmp_path / "d.md", tmp_path / "d.json"
    assert run(out, meta).returncode == 0
    payload = json.loads(meta.read_text(encoding="utf-8"))
    categories = {clause["category"] for clause in payload["clauses"]}
    assert REQUIRED <= categories


def test_bilingual_parity(tmp_path):
    out, meta = tmp_path / "d.md", tmp_path / "d.json"
    assert run(out, meta).returncode == 0
    payload = json.loads(meta.read_text(encoding="utf-8"))
    assert all(c["text"]["zh"] and c["text"]["en"] for c in payload["clauses"])


def test_body_has_no_timestamp(tmp_path):
    out, meta = tmp_path / "d.md", tmp_path / "d.json"
    assert run(out, meta).returncode == 0
    text = out.read_text(encoding="utf-8")
    assert "2026-" not in text and "2025-" not in text
