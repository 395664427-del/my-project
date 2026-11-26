#!/usr/bin/env python3
"""043 T005 controlled parity plan/dry-run and fail-closed REAL_RUN entrypoint."""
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

from parity_runner.common import canonical_sha256, public_error, require  # noqa: E402
from parity_runner.plan import build_plan, load_linked_documents  # noqa: E402
from parity_runner.security import (  # noqa: E402
    blocked_real_run_result,
    validate_real_run_gate,
)


def _path(value: str | None) -> Path | None:
    if not value:
        return None
    path = Path(value)
    return (ROOT / path).resolve() if not path.is_absolute() else path.resolve()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate the current 043 runner contract; REAL_RUN remains fail-closed.")
    parser.add_argument("mode", nargs="?", default="plan", choices=("plan", "dry-run", "real-run"))
    parser.add_argument("--preflight")
    parser.add_argument("--approval")
    parser.add_argument("--run-id", default="dry-run")
    parser.add_argument("--output-root")
    parser.add_argument("--media-root", help="Synthetic media root for offline tests; prefixes contract paths.")
    parser.add_argument("--media-map", help="JSON object mapping unit_id to synthetic media path.")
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
        documents = load_linked_documents(
            ROOT,
            preflight_path=_path(args.preflight),
            approval_path=_path(args.approval),
        )
        if not real:
            plan = build_plan(
                documents,
                run_id=args.run_id,
                output_root=_path(args.output_root),
                media_root=_path(args.media_root),
                media_map_path=_path(args.media_map),
                verify_media=True,
                verify_attempt_dirs=True,
            )
            _emit(plan, args.pretty)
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
        require(args.run_id != "dry-run", "REAL_RUN_ID_REQUIRED",
                "REAL_RUN 必须提供新的 --run-id。",
                "REAL_RUN requires a fresh --run-id.")
        if args.output_root:
            template = documents.preflight["controlled_runner_contract"]["output_root"]
            default_root = (ROOT / template.split("{run_id}", 1)[0]).resolve()
            require(_path(args.output_root) == default_root,
                    "REAL_OUTPUT_ROOT_OVERRIDE_NOT_ALLOWED",
                    "REAL_RUN 不得覆盖 preflight 固定 output_root。",
                    "REAL_RUN cannot override the preflight-fixed output_root.")
        # Re-verify media and every fresh directory after all attestation gates.
        plan = build_plan(
            documents,
            run_id=args.run_id,
            output_root=_path(args.output_root),
            media_root=_path(args.media_root),
            media_map_path=_path(args.media_map),
            verify_media=True,
            verify_attempt_dirs=True,
        )
        result = blocked_real_run_result(gate)
        result["plan_sha256"] = canonical_sha256(plan)
        result["planned_attempts"] = 9
        result["real_media_or_substitute_policy"] = (
            "media-map/root are accepted only as explicitly declared offline substitutions; "
            "they never constitute real parity evidence"
        )
        _emit(result, args.pretty)
        return 4
    except Exception as exc:  # safe JSON only; no traceback, payload, header or environment dump
        _emit({
            "schema_version": "043-controlled-parity-error@1",
            "mode": "REAL_RUN" if real else "PLAN_DRY_RUN",
            "status": "REAL_RUN_REJECTED" if real else "PLAN_REJECTED",
            "started_attempts": 0,
            "model_calls_created": 0,
            "subprocesses_created": 0,
            "error": public_error(exc),
        }, args.pretty)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
