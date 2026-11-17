#!/usr/bin/env python3
"""Derive and validate the 043 tasks.md completion status line.

T176 makes the ``**Status**:`` line of ``tasks.md`` the **single source of
truth** for completion.  ``spec.md`` and ``validation.md`` reference it instead
of keeping their own copy, so a feature can no longer publish several
different "N/M completed" numbers (043 shipped 139/169 and 133/36 at the same
time).

This script owns that line:

* ``--check``  — verify the committed line matches the real checkbox state;
  exit 1 on any drift (wrong total, wrong done/open counts, malformed line).
* ``--write``  — rewrite only the count fragment of the line, preserving the
  surrounding prose so hand-written context is never destroyed.
* ``--json``   — machine-readable report for CI.

It never invents a number: every count comes from the ``- [X]`` / ``- [ ]``
markers in the same file.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "specs" / "043-unified-investigation-session"
TASKS = FEATURE / "tasks.md"

#: One task line: ``- [ ] T123 ...`` / ``- [X] T123 ...``.
TASK_RE = re.compile(r"^- \[(?P<mark>[ Xx])\] (?P<id>T\d{3})\b", re.M)
#: The count fragment inside the ``**Status**:`` paragraph.
COUNT_RE = re.compile(
    r"共\s*\*\*(?P<total>\d+)\*\*\s*项任务，"
    r"当前\s*\*\*(?P<done>\d+)\s*项完成、(?P<open>\d+)\s*项未完成\*\*"
)
#: The paragraph that owns the status line.
STATUS_RE = re.compile(r"^\*\*Status\*\*:.*?(?=\n\n|\n#|\Z)", re.M | re.S)


class StatusError(ValueError):
    """Raised when the status line is missing or malformed."""


def parse_tasks(text: str) -> dict[str, Any]:
    """Count task markers and detect duplicate task ids."""
    marks = list(TASK_RE.finditer(text))
    ids = [match.group("id") for match in marks]
    duplicates = sorted({tid for tid in ids if ids.count(tid) > 1})
    done = sum(1 for match in marks if match.group("mark") in "Xx")
    return {
        "total": len(marks),
        "done": done,
        "open": len(marks) - done,
        "duplicates": duplicates,
    }


def format_count(counts: dict[str, Any]) -> str:
    """Render the canonical count fragment."""
    return (f"共 **{counts['total']}** 项任务，"
            f"当前 **{counts['done']} 项完成、{counts['open']} 项未完成**")


def declared_counts(text: str) -> dict[str, int] | None:
    """Return the counts currently written in the status line, if present."""
    match = COUNT_RE.search(text)
    if match is None:
        return None
    return {
        "total": int(match.group("total")),
        "done": int(match.group("done")),
        "open": int(match.group("open")),
    }


def build(text: str) -> dict[str, Any]:
    """Compare the real checkbox state with the declared status line."""
    counts = parse_tasks(text)
    declared = declared_counts(text)
    errors: list[str] = []
    if declared is None:
        errors.append("status_line_missing")
    else:
        for key in ("total", "done", "open"):
            if declared[key] != counts[key]:
                errors.append(f"{key}_drift:{declared[key]}!={counts[key]}")
    if counts["duplicates"]:
        errors.append("duplicate_task_ids:" + ",".join(counts["duplicates"]))
    status_paragraph = STATUS_RE.search(text)
    if status_paragraph is None:
        errors.append("status_paragraph_missing")
    return {
        "ok": not errors,
        "errors": errors,
        "actual": counts,
        "declared": declared,
        "status_line": (status_paragraph.group(0) if status_paragraph else ""),
    }


def rewrite(text: str) -> str:
    """Return ``text`` with only the count fragment of the status line updated."""
    counts = parse_tasks(text)
    replacement = format_count(counts)
    if COUNT_RE.search(text) is None:
        raise StatusError("status_line_missing")
    return COUNT_RE.sub(lambda _m: replacement, text, count=1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, default=TASKS,
                        help="tasks.md to inspect")
    parser.add_argument("--check", action="store_true",
                        help="fail when the status line does not match the checkboxes")
    parser.add_argument("--write", action="store_true",
                        help="rewrite the status line from the checkbox state")
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    args = parser.parse_args(argv)

    path = args.tasks.resolve()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"session-status: cannot read {path}: {exc}", file=sys.stderr)
        return 2

    report = build(text)
    if args.write:
        try:
            updated = rewrite(text)
        except StatusError as exc:
            print(f"session-status: {exc}", file=sys.stderr)
            return 2
        if updated != text:
            path.write_text(updated, encoding="utf-8")
            report = build(updated)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    elif report["ok"]:
        actual = report["actual"]
        print(f"OK session-status: {actual['done']}/{actual['total']} tasks complete")
    else:
        print("session-status: status line drifted from the task checkboxes", file=sys.stderr)
        for item in report["errors"]:
            print(f"  {item}", file=sys.stderr)
    return 0 if (report["ok"] or not args.check) else 1


if __name__ == "__main__":
    raise SystemExit(main())
