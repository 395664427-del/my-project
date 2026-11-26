#!/usr/bin/env python3
"""Construct the direct unified runtime call; never run fallback/ReAct by default."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent
if os.fspath(SCRIPTS) not in sys.path:
    sys.path.insert(0, os.fspath(SCRIPTS))
ROOT = SCRIPTS.parent

from parity_runner.common import public_error  # noqa: E402
from parity_runner.plan import load_linked_documents  # noqa: E402
from parity_runner.security import blocked_real_run_result, validate_real_run_gate  # noqa: E402
from parity_runner.unified import build_unified_invocation  # noqa: E402


def _path(value: str | None) -> Path | None:
    if not value:
        return None
    path = Path(value)
    return (ROOT / path).resolve() if not path.is_absolute() else path.resolve()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="043 unified direct-run argument shell (fail closed).")
    parser.add_argument("mode", nargs="?", default="plan", choices=("plan", "dry-run", "real-run"))
    parser.add_argument("--preflight")
    parser.add_argument("--approval")
    parser.add_argument("--approve-real-run", action="store_true")
    parser.add_argument("--approval-sha256")
    parser.add_argument("--model-snapshot")
    parser.add_argument("--gateway-fingerprint")
    parser.add_argument("--ffmpeg-fingerprint")
    parser.add_argument("--weights-fingerprint")
    parser.add_argument("--tenant-id")
    parser.add_argument("--user-id")
    parser.add_argument("--profile-id")
    parser.add_argument("--video-id")
    parser.add_argument("--pretty", action="store_true")
    return parser


def _emit(payload: dict[str, Any], pretty: bool) -> None:
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     indent=2 if pretty else None, separators=None if pretty else (",", ":")))


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    real = args.mode == "real-run"
    try:
        documents = load_linked_documents(ROOT, _path(args.preflight), _path(args.approval))
        unit = next(item for item in documents.preflight["units"]
                    if item["unit_id"] == "unified_dialogue")
        invocation = build_unified_invocation(
            unit,
            tenant_id=args.tenant_id or "",
            user_id=args.user_id or "",
            profile_id=args.profile_id or "",
            video_id=args.video_id or "",
            conversation_id=unit["attempt_ids"][0],
        )
        if not real:
            _emit({
                "schema_version": "043-unified-parity-invocation@1",
                "status": "UNIFIED_ARGUMENTS_VALID_NO_REACT",
                "may_run_now": False,
                "invocation": invocation.sanitized(),
                "react_started": False,
                "model_calls_created": 0,
            }, args.pretty)
            return 0
        gate = validate_real_run_gate(
            documents,
            approve_real_run=args.approve_real_run,
            approval_sha256=args.approval_sha256,
            model_snapshot_path=_path(args.model_snapshot),
            actual_gateway_fingerprint=args.gateway_fingerprint,
            actual_ffmpeg_fingerprint=args.ffmpeg_fingerprint,
            actual_weights_fingerprint=args.weights_fingerprint,
            tenant_id=args.tenant_id,
            user_id=args.user_id,
            profile_id=args.profile_id,
            video_id=args.video_id,
        )
        result = blocked_real_run_result(gate)
        result["invocation"] = invocation.sanitized()
        result["react_started"] = False
        _emit(result, args.pretty)
        return 4
    except Exception as exc:
        _emit({
            "schema_version": "043-unified-parity-error@1",
            "status": "REAL_RUN_REJECTED" if real else "UNIFIED_ARGUMENTS_REJECTED",
            "react_started": False,
            "model_calls_created": 0,
            "error": public_error(exc),
        }, args.pretty)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
