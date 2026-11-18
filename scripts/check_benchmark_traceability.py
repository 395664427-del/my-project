#!/usr/bin/env python3
"""Generate and check 044 FR/SC → task traceability without quality claims."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "specs/044-benchmark-vlx-harness"


def requirement_tasks(tasks_text: str) -> tuple[dict[str, list[str]], list[str]]:
    requirements: dict[str, list[str]] = {}
    errors: list[str] = []
    seen_ids: set[str] = set()
    for line_number, line in enumerate(tasks_text.splitlines(), start=1):
        match = re.match(r"- \[[ Xx]\] (T\d{3})\b(.*)", line)
        if not match:
            continue
        task_id, body = match.groups()
        if task_id in seen_ids:
            errors.append(f"duplicate task {task_id} at line {line_number}")
        seen_ids.add(task_id)
        for kind in ("FR", "SC"):
            for start, end in re.findall(rf"{kind}-(\d{{3}})(?:[–-]{kind}-?(\d{{3}}))?", body):
                first = int(start)
                last = int(end) if end else first
                if last < first:
                    errors.append(f"reversed range {kind}-{start}–{end} in {task_id}")
                    continue
                for number in range(first, last + 1):
                    requirements.setdefault(f"{kind}-{number:03}", []).append(task_id)
        if "全部 FR/SC" in body:
            for kind, maximum in (("FR", 36), ("SC", 12)):
                for number in range(1, maximum + 1):
                    requirements.setdefault(f"{kind}-{number:03}", []).append(task_id)
    return requirements, errors


def build_traceability() -> tuple[dict, list[str]]:
    spec = (FEATURE / "spec.md").read_text(encoding="utf-8")
    tasks = (FEATURE / "tasks.md").read_text(encoding="utf-8")
    requirements, errors = requirement_tasks(tasks)
    expected = {f"FR-{number:03}" for number in range(1, 37)} | {f"SC-{number:03}" for number in range(1, 13)}
    for requirement_id in sorted(expected - set(requirements)):
        errors.append(f"uncovered requirement: {requirement_id}")
    for requirement_id in sorted(set(requirements) - expected):
        errors.append(f"unknown requirement reference: {requirement_id}")
    declared_fr = set(re.findall(r"\*\*FR-(\d{3})\*\*", spec))
    declared_sc = set(re.findall(r"\*\*SC-(\d{3})\*\*", spec))
    if len(declared_fr) != 36:
        errors.append(f"expected 36 FR declarations, got {len(declared_fr)}")
    if len(declared_sc) != 12:
        errors.append(f"expected 12 SC declarations, got {len(declared_sc)}")
    rows = [
        {"requirement_id": requirement_id, "task_ids": requirements[requirement_id]}
        for requirement_id in sorted(expected)
    ]
    return {
        "schema_version": "044-traceability@1",
        "feature": "044-benchmark-vlx-harness",
        "requirement_count": len(rows),
        "requirements": rows,
        "real_external_run": {"task_id": "T044", "status": "BLOCKED"},
    }, errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    document, errors = build_traceability()
    if args.write and not errors:
        (FEATURE / "traceability.json").write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": not errors, "errors": errors, "requirement_count": document["requirement_count"]}, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
