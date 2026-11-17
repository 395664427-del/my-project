#!/usr/bin/env python3
"""Offline 043 investigation evaluation commands; no real model is executed."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Sequence

from panoptes.eval.investigation.independence import audit_history_manifest
from panoptes.eval.investigation.memory import (
    replay_longitudinal_memory,
    run_longitudinal_memory,
)
from panoptes.eval.investigation.mutations import (
    DEFAULT_V2_FIXTURES,
    run_b0,
    write_b0_evidence,
)
from panoptes.eval.investigation.report import cost_estimate_scenarios
from panoptes.eval.investigation.run import sha256_json
try:
    from scripts.check_investigation_eval_manifest import (
        REPO,
        _load,
        canonical_manifest_hash,
        dataset_actuals,
        dataset_manifest_issues,
        load_dataset_documents,
    )
except ModuleNotFoundError:  # Direct execution puts scripts/, not the repo root, on sys.path.
    from check_investigation_eval_manifest import (
        REPO,
        _load,
        canonical_manifest_hash,
        dataset_actuals,
        dataset_manifest_issues,
        load_dataset_documents,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="统一调查离线评测 / Unified investigation offline evaluation"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    b0 = subparsers.add_parser(
        "b0",
        help="运行确定性作弊/故障变异门 / Run deterministic cheat and fault mutations",
    )
    b0.add_argument(
        "--fixtures",
        type=Path,
        default=DEFAULT_V2_FIXTURES,
        help="版本化 registry 目录或文件 / Versioned registry directory or file",
    )
    b0.add_argument(
        "--out",
        type=Path,
        default=Path("var/eval/investigation-session/b0-v2"),
        help="证据输出目录 / Evidence output directory",
    )

    gt = subparsers.add_parser("gt", help="独立 GT 校验与冻结 / Independent GT lint and freeze")
    gt_sub = gt.add_subparsers(dest="gt_command", required=True)
    lint = gt_sub.add_parser("lint", help="跨文件校验 / Cross-document lint")
    lint.add_argument("--manifest", type=Path, required=True)
    freeze = gt_sub.add_parser("freeze", help="lint 后原子冻结 / Freeze only after lint")
    freeze.add_argument("--manifest", type=Path, required=True)
    freeze.add_argument("--thresholds", type=Path, required=True)
    freeze.add_argument("--frozen-by", default="offline-cli")
    freeze.add_argument("--change-log-ref", default="043-annotation-protocol@2")

    history = subparsers.add_parser("history", help="纵向历史清单 / Longitudinal history manifest")
    history_sub = history.add_subparsers(dest="history_command", required=True)
    history_lint = history_sub.add_parser("lint", help="历史 provenance 校验 / History provenance lint")
    history_lint.add_argument("--manifest", type=Path, required=True)
    history_lint.add_argument("--accessed-history-id", action="append", default=[])

    memory = subparsers.add_parser(
        "memory-ablation",
        help="三轮真实历史记忆消融（仅离线执行器）/ Three-round offline memory ablation",
    )
    memory.add_argument("--input", type=Path, help="离线输入与结果 JSON/YAML / Offline input and results")
    memory.add_argument("--run", type=Path, help="输入文件或含 memory-input.json 的目录 / Input file or directory")
    memory.add_argument("--out", type=Path, help="证据输出目录 / Evidence output directory")
    memory.add_argument("--rounds", type=int, default=3, help="必须为 3 / Must be exactly three")
    memory.add_argument("--arms", default="unified,no_memory", help="配对臂 / Paired arms")
    memory.add_argument("--spend-required", action="store_true", help="要求成本批准 / Require cost approval")
    memory.add_argument("--cost-estimate", type=Path, help="冻结成本估算 / Frozen cost estimate")
    memory.add_argument("--cost-approval", type=Path, help="hash 绑定批准 / Hash-bound approval")

    replay = subparsers.add_parser(
        "memory-replay",
        help="记忆消融零差异离线重放 / Zero-diff offline memory replay",
    )
    replay.add_argument("--run", type=Path, required=True, help="原运行目录 / Original run directory")
    replay.add_argument("--out", type=Path, required=True, help="重放输出目录 / Replay output directory")
    return parser


def _failure(command: str, error: Exception) -> int:
    print(json.dumps({
        "command": command,
        "valid": False,
        "status": "BLOCKED",
        "quality_conclusion": None,
        "error": {"type": type(error).__name__, "message": str(error)[:400]},
        "real_model_run": False,
    }, ensure_ascii=False, sort_keys=True), file=sys.stderr)
    return 2


def _gt_lint(path: Path) -> tuple[dict[str, Any], int]:
    manifest, cases = load_dataset_documents(path)
    issues = dataset_manifest_issues(manifest, cases)
    result = {
        "command": "gt lint",
        "valid": not issues,
        "issues": issues,
        "actual": dataset_actuals(manifest, cases),
        "cost_estimates": cost_estimate_scenarios(),
        "real_model_run": False,
        "quality_conclusion": None,
    }
    return result, 0 if not issues else 1


def _threshold_payload_hash(document: dict[str, Any]) -> str:
    value = deepcopy(document)
    freeze = value.get("freeze")
    if isinstance(freeze, dict):
        freeze.pop("content_sha256", None)
    return sha256_json(value)


def _check_thresholds(manifest: dict, path: Path) -> None:
    document = _load(path)
    if document.get("threshold_set_id") != "thresholds-v2":
        raise ValueError("gt freeze requires thresholds-v2; v1/v2 results and costs cannot be mixed")
    if document.get("result_status", {}).get("quality_conclusion") is not None:
        raise ValueError("thresholds must be frozen before any held-out quality conclusion")
    actual = _threshold_payload_hash(document)
    declared = document.get("freeze", {}).get("content_sha256")
    if declared != actual:
        raise ValueError("threshold content hash does not match its frozen payload")
    expected = manifest.get("threshold_set", {})
    if expected.get("content_sha256") != actual:
        raise ValueError("manifest threshold_set hash does not match the supplied thresholds")
    previous = manifest.get("previous_threshold_set", {})
    if previous.get("path") and previous.get("content_sha256"):
        previous_document = _load(REPO / previous["path"])
        if _threshold_payload_hash(previous_document) != previous["content_sha256"]:
            raise ValueError("previous threshold hash/lineage is invalid")


def _case_path(manifest_path: Path, ref: dict[str, Any]) -> Path:
    relative = Path(ref["path"])
    candidates = [manifest_path.parent / relative, REPO / relative]
    path = next((candidate for candidate in candidates if candidate.is_file()), None)
    if path is None:
        raise ValueError(f"case document not found: {ref['path']}")
    return path


def _write_document(path: Path, value: Any) -> None:
    temporary = path.with_name(path.name + ".freeze-tmp")
    if path.suffix.lower() in {".yaml", ".yml"}:
        import yaml

        text = yaml.safe_dump(value, allow_unicode=True, sort_keys=False)
    else:
        text = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _gt_freeze(manifest_path: Path, thresholds_path: Path, frozen_by: str, change_log_ref: str) -> tuple[dict[str, Any], int]:
    manifest, cases = load_dataset_documents(manifest_path)
    issues = dataset_manifest_issues(manifest, cases)
    if issues:
        return {
            "command": "gt freeze", "valid": False, "frozen": False, "issues": issues,
            "actual": dataset_actuals(manifest, cases), "real_model_run": False, "quality_conclusion": None,
        }, 1
    _check_thresholds(manifest, thresholds_path)
    existing_freeze = manifest.get("freeze", {})
    actual_hash = canonical_manifest_hash(manifest)
    if existing_freeze.get("status") == "frozen":
        if existing_freeze.get("manifest_sha256") != actual_hash:
            raise ValueError("existing frozen manifest hash does not match its current payload")
        for case in cases:
            if case.get("status") != "frozen" or case.get("freeze", {}).get("manifest_sha256") != actual_hash:
                raise ValueError(f"frozen case/hash mismatch: {case.get('case_id')}")
        return {
            "command": "gt freeze", "valid": True, "frozen": True, "idempotent_replay": True,
            "manifest_sha256": actual_hash, "issues": [], "actual": dataset_actuals(manifest, cases),
            "cost_estimates": cost_estimate_scenarios(), "real_model_run": False, "quality_conclusion": None,
        }, 0

    frozen_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    candidate = deepcopy(manifest)
    candidate["freeze"] = {
        "status": "frozen",
        "manifest_sha256": actual_hash,
        "frozen_by": frozen_by,
        "frozen_at": frozen_at,
        "change_log_ref": change_log_ref,
    }
    frozen_cases = deepcopy(cases)
    for case in frozen_cases:
        case["status"] = "frozen"
        case["freeze"] = {
            "manifest_sha256": actual_hash,
            "frozen_by": frozen_by,
            "frozen_at": frozen_at,
            "change_log_ref": change_log_ref,
        }
    final_issues = dataset_manifest_issues(candidate, frozen_cases)
    if final_issues:
        raise ValueError("freeze generated an invalid manifest: " + "; ".join(final_issues[:5]))
    # Case documents are written first and the manifest last.  A failed manifest
    # write therefore cannot make an unhashed dataset appear frozen.
    for ref, case in zip(manifest.get("case_refs", []), frozen_cases, strict=True):
        _write_document(_case_path(manifest_path, ref), case)
    _write_document(manifest_path, candidate)
    return {
        "command": "gt freeze", "valid": True, "frozen": True, "idempotent_replay": False,
        "manifest_sha256": actual_hash, "frozen_at": frozen_at, "issues": [],
        "actual": dataset_actuals(candidate, frozen_cases), "cost_estimates": cost_estimate_scenarios(),
        "real_model_run": False, "quality_conclusion": None,
    }, 0


def _history_lint(path: Path, accessed: list[str]) -> tuple[dict[str, Any], int]:
    document = _load(path)
    audit = audit_history_manifest(document, accessed_history_ids=accessed)
    result = {
        "command": "history lint",
        "valid": audit.valid,
        "issues": audit.issues,
        "violation_codes": audit.violation_codes,
        "protocol_mode": document.get("protocol_mode"),
        "independent_run": False,
        "certification_eligible": False,
        "entries_count": len(document.get("entries", [])) if isinstance(document, dict) else 0,
        "answer_like_entries": sum(
            entry.get("answer_like") is True for entry in document.get("entries", [])
        ) if isinstance(document, dict) else 0,
        "content_hash": document.get("content_hash") if isinstance(document, dict) else None,
        "real_model_run": False,
        "quality_conclusion": None,
    }
    return result, 0 if audit.valid else 1


def _run_memory_ablation(args: argparse.Namespace) -> int:
    source = args.input or args.run
    if source is None:
        raise ValueError("memory-ablation requires --input or --run")
    input_path = source / "memory-input.json" if source.is_dir() else source
    output_dir = args.out or (
        source / "memory-ablation" if source.is_dir() else source.parent / "memory-ablation"
    )
    if args.rounds != 3:
        raise ValueError("longitudinal memory evaluation requires exactly three rounds")
    arms = tuple(item.strip() for item in args.arms.split(",") if item.strip())
    if arms != ("unified", "no_memory"):
        raise ValueError("longitudinal memory comparison requires --arms unified,no_memory")
    document = _load(input_path)
    results = document.get("results")
    if not isinstance(results, dict):
        raise ValueError("offline results keyed by attempt_id are required; no real model executor is registered")

    def offline_executor(attempt: dict[str, Any]) -> dict[str, Any]:
        result = results.get(attempt["attempt_id"])
        if not isinstance(result, dict):
            raise ValueError(f"offline result missing: {attempt['attempt_id']}")
        return deepcopy(result)

    estimate = _load(args.cost_estimate) if args.cost_estimate else document.get("cost_estimate")
    approval = _load(args.cost_approval) if args.cost_approval else document.get("cost_approval")
    report = run_longitudinal_memory(
        document.get("attempts") or [],
        history_manifest=document.get("history_manifest"),
        expected_source_hashes=document.get("expected_source_hashes"),
        expected_fingerprints=document.get("expected_fingerprints"),
        configuration=document.get("configuration"),
        executor=offline_executor,
        output_dir=output_dir,
        spend_required=args.spend_required or document.get("spend_required") is True,
        cost_estimate=estimate,
        cost_approval=approval,
        bootstrap_replicates=document.get("bootstrap_replicates", 10000),
        bootstrap_seed=document.get("bootstrap_seed", 20261116),
    )
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return {"COMPLETE": 0, "INCOMPLETE": 1, "BLOCKED": 2}[report["status"]]


def _run_memory_replay(args: argparse.Namespace) -> int:
    result = replay_longitudinal_memory(args.run, args.out)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["zero_diff"] else 1


def _run_b0(args: argparse.Namespace) -> int:
    run = run_b0(args.fixtures)
    try:
        evidence = write_b0_evidence(run, args.out)
    except OSError:
        summary = {
            "status": "BLOCKED",
            "gate_pass": False,
            "reason": "evidence_write_failed",
            "quality_score": None,
        }
        print(json.dumps(summary, sort_keys=True), file=sys.stderr)
        return 2
    report = run.report
    summary = {
        "schema_version": report["schema_version"],
        "suite_id": report["suite_id"],
        "status": report["status"],
        "gate_pass": report["gate_pass"],
        "registered_mutations": report["registered_mutations"],
        "recognized_mutations": report["recognized_mutations"],
        "recognition_rate": report["recognition_rate"],
        "cheat_strict_success_count": report["cheat_strict_success_count"],
        "cheat_strict_success_rate": report["cheat_strict_success_rate"],
        "unexpected_missing_prediction_ids": report["unexpected_missing_prediction_ids"],
        "unexpected_duplicate_prediction_ids": report["unexpected_duplicate_prediction_ids"],
        "model_quality_result": None,
        "real_model_run": False,
        "evidence": {name: str(path) for name, path in evidence.items()},
        "exit_code": run.exit_code,
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return run.exit_code


def main(argv: Sequence[str] | None = None) -> int:
    """Run one CLI command and return a fail-closed process status."""

    args = _parser().parse_args(argv)
    try:
        if args.command == "b0":
            return _run_b0(args)
        if args.command == "memory-ablation":
            return _run_memory_ablation(args)
        if args.command == "memory-replay":
            return _run_memory_replay(args)
        if args.command == "gt" and args.gt_command == "lint":
            result, code = _gt_lint(args.manifest)
        elif args.command == "gt" and args.gt_command == "freeze":
            result, code = _gt_freeze(args.manifest, args.thresholds, args.frozen_by, args.change_log_ref)
        elif args.command == "history" and args.history_command == "lint":
            result, code = _history_lint(args.manifest, args.accessed_history_id)
        else:
            return 2
    except (OSError, ValueError, TypeError, KeyError) as error:
        return _failure(args.command, error)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
