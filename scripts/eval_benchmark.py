#!/usr/bin/env python3
"""Backend-only 044 benchmark CLI; no production execution entry."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Sequence

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from panoptes.eval.benchmark.redaction import redact_text  # noqa: E402
from panoptes.eval.benchmark.runner import (  # noqa: E402
    BenchmarkPreflightError,
    ExternalExecutionError,
    run_harness_audit,
    run_quality,
    run_report_review,
    run_similarity,
    run_vlx,
)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Offline VLX benchmark and Harness audit")
    commands = root.add_subparsers(dest="command", required=True)
    for name in ("similarity", "quality", "report-review", "harness-audit"):
        command = commands.add_parser(name)
        command.add_argument("--input", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
        if name == "quality":
            command.add_argument("--source-groups", type=Path)
            command.add_argument("--bootstrap-replicates", type=int, default=10000)
        if name == "report-review":
            command.add_argument("--review-decisions", type=Path)
    external = commands.add_parser("vlx-run")
    external.add_argument("--input", type=Path, required=True)
    external.add_argument("--out", type=Path, required=True)
    external.add_argument("--case", default="normal")
    external.add_argument("--real", action="store_true")
    external.add_argument("--cost-approval", type=Path)
    return root


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "similarity":
            result = run_similarity(args.input, args.out)
        elif args.command == "quality":
            groups = json.loads(args.source_groups.read_text(encoding="utf-8")) if args.source_groups else None
            if groups is not None and not isinstance(groups, dict):
                raise ValueError("source groups must be a JSON object keyed by pair_id")
            result = run_quality(
                args.input,
                args.out,
                source_groups=groups,
                bootstrap_replicates=args.bootstrap_replicates,
            )
        elif args.command == "harness-audit":
            result = run_harness_audit(args.input, args.out)
        elif args.command == "vlx-run":
            result = run_vlx(
                args.input,
                args.out,
                real=args.real,
                case=args.case,
                cost_approval=args.cost_approval,
            )
        elif args.command == "report-review":
            result = run_report_review(
                args.input,
                args.out,
                review_decisions=args.review_decisions,
            )
        else:
            raise ValueError(f"unsupported command: {args.command}")
    except BenchmarkPreflightError as error:
        print(json.dumps({
            "status": "BLOCKED",
            "error": {"type": type(error).__name__, "code": error.code, "message": redact_text(str(error))[:400]},
            "real_model_run": False,
        }, ensure_ascii=False, sort_keys=True), file=sys.stderr)
        return 2
    except ExternalExecutionError as error:
        print(json.dumps({
            "status": "failed",
            "error": {"type": type(error).__name__, "message": redact_text(str(error))[:400]},
            "real_model_run": args.command == "vlx-run" and args.real,
        }, ensure_ascii=False, sort_keys=True), file=sys.stderr)
        return 3
    except Exception as error:  # CLI boundary: typed nonzero, sanitized diagnostic
        print(json.dumps({
            "status": "failed",
            "error": {"type": type(error).__name__, "message": redact_text(str(error))[:400]},
            "real_model_run": False,
        }, ensure_ascii=False, sort_keys=True), file=sys.stderr)
        return 1 if isinstance(error, (OSError, ValueError, TypeError, KeyError)) else 4
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False))
    return int(result.get("exit_code", 0)) if args.command == "vlx-run" else 0


if __name__ == "__main__":
    raise SystemExit(main())
