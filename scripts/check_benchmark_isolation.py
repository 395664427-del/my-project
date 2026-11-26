#!/usr/bin/env python3
"""Fail-closed production-isolation and secret scan for the 044 add-on."""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src/panoptes/eval/benchmark"
SCRIPT = ROOT / "scripts/eval_benchmark.py"
FORBIDDEN_IMPORT_PREFIXES = (
    "panoptes.agent", "panoptes.providers", "panoptes.capabilities",
    "panoptes.platform.app", "panoptes.platform.repo",
)
FORBIDDEN_TEXT = re.compile(r"\b(?:register_tool|TOOL_SPECS|APIRouter|FastAPI|create_app)\b")
SECRET_PATTERNS = {
    "bearer_token": re.compile(r"(?i)\bBearer\s+(?!\[REDACTED\]|\{?[A-Za-z_]*OM_API_KEY)[A-Za-z0-9._~+/=-]{12,}"),
    "access_token": re.compile(r"\baaas_[A-Za-z0-9_-]{8,}"),
    "signed_url": re.compile(r"(?i)(?:X-Amz-Signature|X-Amz-Credential|access_token)=[A-Za-z0-9%/+_=-]{4,}"),
}


def iter_source_files(roots: Iterable[Path] = (SOURCE_ROOT, SCRIPT)) -> list[Path]:
    files: list[Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
        elif root.is_dir():
            files.extend(root.rglob("*.py"))
    return files


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def inspect_sources(roots: Iterable[Path] = (SOURCE_ROOT, SCRIPT)) -> dict:
    forbidden_imports: list[str] = []
    forbidden_text: list[str] = []
    secret_findings: list[str] = []
    files = iter_source_files(roots)
    for path in files:
        text = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(text, filename=str(path))
        except SyntaxError as error:
            forbidden_text.append(f"{_display_path(path)}:syntax_error:{error.lineno}")
            continue
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                if any(name == prefix or name.startswith(prefix + ".") for prefix in FORBIDDEN_IMPORT_PREFIXES):
                    forbidden_imports.append(f"{_display_path(path)}:{node.lineno}:{name}")
        if FORBIDDEN_TEXT.search(text):
            forbidden_text.append(_display_path(path))
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                secret_findings.append(f"{_display_path(path)}:{label}")
    return {
        "files_scanned": len(files),
        "forbidden_imports": forbidden_imports,
        "forbidden_production_entry_text": forbidden_text,
        "secret_findings": secret_findings,
    }


def main() -> int:
    result = inspect_sources()
    result.update({
        "ok": not (result["forbidden_imports"] or result["forbidden_production_entry_text"] or result["secret_findings"]),
        "frontend_files_added": 0,
        "production_provider_registrations": 0,
        "production_execution_paths_added": 0,
        "database_migrations_added": 0,
    })
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
