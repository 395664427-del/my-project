#!/usr/bin/env python3
"""Generate and validate 043 FR/SC/task/test/external-gate traceability."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FEATURE = ROOT / "specs/043-unified-investigation-session"
TASK_RE = re.compile(r"^- \[(?P<mark>[ Xx])\] (?P<id>T\d{3})\b(?P<text>.*)$", re.M)
REQ_RE = re.compile(r"^- \*\*(?P<id>(?:FR|SC)-\d{3})\*\*:\s*(?P<text>.+)$", re.M)
REF_RE = re.compile(r"\b(?:FR|SC)-\d{3}\b")
TEST_PATH_RE = re.compile(r"`(?P<path>tests/[^`]+)`")
EXTERNAL_TASKS = {
    "T005", "T039", "T040", "T041", "T042", "T044", "T064", "T103", "T115", "T119",
    "T135", "T136", "T137", "T158", "T159", "T160", "T161", "T162", "T163",
    "T164", "T165",
}
BLOCKED_TASKS = {"T005", "T039", "T040", "T041", "T042", "T044", "T064", "T115", "T119", "T135", "T136", "T137", "T158", "T159", "T160"}
GROUP_TESTS = {
    "foundation": ["tests/integration/test_session_foundation.py", "tests/integration/test_session_service.py"],
    "evaluation": ["tests/unit/test_eval_session_schema.py", "tests/falsification/test_investigation_b0.py", "tests/integration/test_eval_baseline_guards.py"],
    "loop": ["tests/integration/test_session_single_loop.py", "tests/integration/test_session_stop_reopen.py"],
    "evidence": ["tests/unit/session/test_coverage_truth.py", "tests/contract/session/test_temporal_action_contracts.py"],
    "reuse": ["tests/unit/session/test_reuse.py", "tests/unit/session/test_inherit_working_set.py"],
    "verification": ["tests/unit/session/test_verification.py", "tests/contract/test_investigation_session_api.py"],
    "long": ["tests/unit/session/test_long_video_catalog.py", "tests/integration/test_session_multisource.py", "tests/unit/session/test_audio_transcription.py"],
    "extension": ["tests/unit/session/test_knowledge_pack.py", "tests/unit/session/test_provider_manifest.py", "tests/unit/session/test_provider_security.py"],
    "polish": ["tests/integration/test_session_foundation.py", "tests/contract/test_investigation_session_api.py"],
    "wiring": [
        "tests/integration/test_session_single_loop.py",
        "tests/integration/test_session_object_questions.py",
        "tests/unit/session/test_verification.py",
        "tests/unit/session/test_coverage_truth.py",
        "tests/falsification/test_investigation_b0.py",
        "tests/unit/session/test_reuse.py",
        "tests/unit/session/test_capability_registry.py",
        "tests/unit/session/test_check_session_architecture.py",
    ],
}

#: tasks.md 状态行声明的任务总数（"共 **N** 项任务"）。由 T176 规定为唯一权威：
#: 状态行必须由脚本生成，追溯检查以它为准，不得在脚本里另写一个硬编码数字。
#: 正则来自 check_session_status.py，两个门禁共用同一份定义。
def _status_module():
    import importlib.util

    path = ROOT / "scripts" / "check_session_status.py"
    spec = importlib.util.spec_from_file_location("check_session_status_shared", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


DECLARED_TASK_COUNT_RE = _status_module().COUNT_RE


def _group(task_id: str) -> str:
    number = int(task_id[1:])
    if number <= 24:
        return "foundation"
    if number <= 44:
        return "evaluation"
    if number <= 64:
        return "loop"
    if number <= 86 or number in {166, 167, 168, 169}:
        return "evidence"
    if number <= 103:
        return "reuse"
    if number <= 115:
        return "verification"
    if number <= 137:
        return "long"
    if number <= 151:
        return "extension"
    if number <= 165:
        return "polish"
    if number <= 176:
        return "wiring"
    return "polish"


def parse() -> tuple[dict[str, Any], dict[str, Any]]:
    tasks_text = (FEATURE / "tasks.md").read_text(encoding="utf-8")
    tasks: dict[str, Any] = {}
    for match in TASK_RE.finditer(tasks_text):
        task_id = match["id"]
        text = match["text"]
        refs = sorted(set(REF_RE.findall(text)))
        declared = TEST_PATH_RE.findall(text)
        paths = list(dict.fromkeys(declared or GROUP_TESTS[_group(task_id)]))
        tasks[task_id] = {
            "task_id": task_id,
            "checked": match["mark"] == "X",
            "text": text,
            "requirements": refs,
            "test_files": paths,
            "evidence_status": (
                "blocked" if task_id in BLOCKED_TASKS else
                "external_pending" if task_id in EXTERNAL_TASKS else
                "mechanism_tested"
            ),
        }
    spec_text = (FEATURE / "spec.md").read_text(encoding="utf-8")
    requirements: dict[str, Any] = {}
    for match in REQ_RE.finditer(spec_text):
        req_id = match["id"]
        requirements[req_id] = {
            "requirement_id": req_id,
            "kind": req_id.split("-")[0],
            "text": match["text"],
            "tasks": [],
            "test_files": [],
            "evidence_status": "external_pending",
        }
    for task in tasks.values():
        for req_id in task["requirements"]:
            if req_id not in requirements:
                raise ValueError(f"{task['task_id']} references unknown {req_id}")
            requirements[req_id]["tasks"].append(task["task_id"])
            requirements[req_id]["test_files"].extend(task["test_files"])
    for req in requirements.values():
        req["test_files"] = list(dict.fromkeys(req["test_files"]))
        statuses = {tasks[task_id]["evidence_status"] for task_id in req["tasks"]}
        req["evidence_status"] = (
            "mechanism_tested" if statuses and statuses <= {"mechanism_tested"} else
            "blocked" if "blocked" in statuses else "external_pending"
        )
    return tasks, requirements


def build_matrix() -> dict[str, Any]:
    tasks, requirements = parse()
    return {
        "schema_version": "043-traceability@1",
        "real_model_run": False,
        "real_gt_complete": False,
        "requirements": [requirements[key] for key in sorted(requirements)],
        "tasks": [tasks[key] for key in sorted(tasks)],
        "external_gates": [
            {"task_id": task_id, "status": tasks[task_id]["evidence_status"]}
            for task_id in sorted(EXTERNAL_TASKS)
        ],
    }


def validate(matrix: dict[str, Any], *, require_files: bool = True) -> dict[str, Any]:
    errors: list[str] = []
    requirements = matrix["requirements"]
    tasks = matrix["tasks"]
    for kind, expected in (("FR", 91), ("SC", 27)):
        actual = len([item for item in requirements if item["kind"] == kind])
        if actual != expected:
            errors.append(f"{kind}_count:{actual}!={expected}")
    for req in requirements:
        if not req["tasks"]:
            errors.append(f"unowned_requirement:{req['requirement_id']}")
    for task in tasks:
        if not task["requirements"] and task["task_id"] not in {"T152", "T153", "T154", "T155", "T156", "T157", "T163", "T164", "T165"}:
            errors.append(f"unmapped_task:{task['task_id']}")
        if require_files and task["evidence_status"] == "mechanism_tested":
            for relative in task["test_files"]:
                if not (ROOT / relative).exists():
                    errors.append(f"missing_test_file:{task['task_id']}:{relative}")
    task_ids = {item["task_id"] for item in tasks}
    declared = DECLARED_TASK_COUNT_RE.search(
        (FEATURE / "tasks.md").read_text(encoding="utf-8"))
    if declared is None:
        errors.append("declared_task_count:missing")
    elif len(task_ids) != int(declared.group(1)):
        errors.append(f"task_count:{len(task_ids)}!={declared.group(1)}")
    return {
        "ok": not errors,
        "errors": errors,
        "fr_count": len([item for item in requirements if item["kind"] == "FR"]),
        "sc_count": len([item for item in requirements if item["kind"] == "SC"]),
        "task_count": len(task_ids),
        "external_pending": len([item for item in tasks if item["evidence_status"] == "external_pending"]),
        "blocked": len([item for item in tasks if item["evidence_status"] == "blocked"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--output", default=str(FEATURE / "traceability.json"))
    args = parser.parse_args()
    matrix = build_matrix()
    result = validate(matrix)
    if args.write:
        Path(args.output).write_text(json.dumps(matrix, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] or not args.check else 1


if __name__ == "__main__":
    raise SystemExit(main())
