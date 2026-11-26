"""Fail-closed REAL_RUN prerequisites using only non-secret attestations."""
from __future__ import annotations

import hashlib
import hmac
from pathlib import Path
from typing import Any

from .common import load_json, require, sha256_file, valid_hex, valid_id
from .plan import LinkedDocuments

SNAPSHOT_SCHEMA = "043-parity-model-snapshot@1"
REQUIRED_SNAPSHOT_KEYS = {
    "schema_version",
    "model_ids",
    "gateway_fingerprint",
    "package_lock_fingerprint",
    "source_fingerprint",
}
OPTIONAL_FINGERPRINTS = ("ffmpeg_fingerprint", "weights_fingerprint")
SOURCE_FILES = (
    "scripts/run_film_build.py",
    "scripts/parity_snapshot.py",
    "scripts/run_parity_real_run.py",
    "scripts/run_unified_parity_attempt.py",
)


def compute_source_fingerprint(root: Path) -> str:
    """Hash production/runner source only; never traverse credentials, var or .env."""
    root = root.resolve()
    files: set[Path] = set()
    source_root = root / "src" / "panoptes"
    if source_root.is_dir():
        allowed_suffixes = {".py", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".txt", ".md"}
        for path in source_root.rglob("*"):
            if (path.is_file() and path.suffix in allowed_suffixes
                    and "__pycache__" not in path.parts):
                files.add(path)
    for relative in SOURCE_FILES:
        path = root / relative
        if path.is_file():
            files.add(path)
    runner_root = root / "scripts" / "parity_runner"
    if runner_root.is_dir():
        files.update(path for path in runner_root.rglob("*.py") if path.is_file())
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda item: item.relative_to(root).as_posix()):
        require(not path.is_symlink(), "SOURCE_SYMLINK_NOT_ALLOWED",
                "源码指纹范围不允许符号链接。", "Symlinks are not allowed in the source fingerprint scope.")
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        with path.open("rb") as handle:
            content = handle.read()
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def load_model_snapshot(path: Path, allowed_model_ids: dict[str, Any]) -> dict[str, Any]:
    snapshot = load_json(path)
    require(isinstance(snapshot, dict), "MODEL_SNAPSHOT_NOT_OBJECT",
            "model snapshot 必须是 object。", "The model snapshot must be an object.")
    allowed_keys = REQUIRED_SNAPSHOT_KEYS.union(OPTIONAL_FINGERPRINTS)
    require(set(snapshot).issubset(allowed_keys) and REQUIRED_SNAPSHOT_KEYS.issubset(snapshot),
            "MODEL_SNAPSHOT_SHAPE_INVALID",
            "model snapshot 字段不完整或含未许可/可能敏感字段。",
            "The model snapshot is incomplete or contains unapproved/potentially sensitive fields.")
    require(snapshot.get("schema_version") == SNAPSHOT_SCHEMA, "MODEL_SNAPSHOT_SCHEMA_MISMATCH",
            "model snapshot schema 不符。", "The model snapshot schema differs.")
    require(snapshot.get("model_ids") == allowed_model_ids, "MODEL_ID_SET_MISMATCH",
            "model snapshot 的允许模型 ID 集合不符。",
            "The model snapshot's allowed model-id set differs.")
    for key in REQUIRED_SNAPSHOT_KEYS.difference({"schema_version", "model_ids"}).union(OPTIONAL_FINGERPRINTS):
        if key in snapshot:
            require(valid_hex(snapshot.get(key)), "MODEL_SNAPSHOT_FINGERPRINT_INVALID",
                    "model snapshot fingerprint 必须是 64 位小写 SHA256。",
                    "Every model-snapshot fingerprint must be a 64-character lowercase SHA256.")
    return snapshot


def validate_real_run_gate(documents: LinkedDocuments, *, approve_real_run: bool,
                           approval_sha256: str | None, model_snapshot_path: Path | None,
                           actual_gateway_fingerprint: str | None,
                           tenant_id: str | None, user_id: str | None,
                           profile_id: str | None, video_id: str | None,
                           actual_ffmpeg_fingerprint: str | None = None,
                           actual_weights_fingerprint: str | None = None) -> dict[str, Any]:
    """Reject before any attempt directory, subprocess, DB, credential or model access."""
    require(approve_real_run is True, "EXPLICIT_REAL_RUN_APPROVAL_REQUIRED",
            "缺少显式 --approve-real-run，拒绝 REAL_RUN。",
            "REAL_RUN is denied without explicit --approve-real-run.")
    require(
        isinstance(approval_sha256, str) and valid_hex(approval_sha256)
        and hmac.compare_digest(approval_sha256, documents.approval_sha256),
        "APPROVAL_SHA_MISMATCH",
        "--approval-sha256 必须与当前 approval 文件精确一致。",
        "--approval-sha256 must exactly match the current approval file.",
    )
    require(model_snapshot_path is not None, "MODEL_SNAPSHOT_REQUIRED",
            "缺少非秘密 --model-snapshot。", "A non-secret --model-snapshot is required.")
    snapshot = load_model_snapshot(
        model_snapshot_path,
        documents.preflight["conditional_total_budget"]["allowed_model_ids"],
    )
    require(
        isinstance(actual_gateway_fingerprint, str) and valid_hex(actual_gateway_fingerprint)
        and hmac.compare_digest(actual_gateway_fingerprint, snapshot["gateway_fingerprint"]),
        "GATEWAY_FINGERPRINT_MISMATCH",
        "当前非秘密 gateway fingerprint 不符。",
        "The current non-secret gateway fingerprint differs.",
    )
    actual_package = sha256_file(documents.root / "uv.lock")
    require(hmac.compare_digest(actual_package, snapshot["package_lock_fingerprint"]),
            "PACKAGE_LOCK_FINGERPRINT_MISMATCH",
            "uv.lock package fingerprint 不符。",
            "The uv.lock package fingerprint differs.")
    actual_source = compute_source_fingerprint(documents.root)
    require(hmac.compare_digest(actual_source, snapshot["source_fingerprint"]),
            "SOURCE_FINGERPRINT_MISMATCH",
            "当前 dirty-tree 执行源码指纹不符。",
            "The current dirty-tree execution-source fingerprint differs.")
    for name, actual in (
        ("ffmpeg", actual_ffmpeg_fingerprint),
        ("weights", actual_weights_fingerprint),
    ):
        key = f"{name}_fingerprint"
        if key in snapshot:
            require(isinstance(actual, str) and valid_hex(actual)
                    and hmac.compare_digest(actual, snapshot[key]),
                    f"{name.upper()}_FINGERPRINT_MISMATCH",
                    f"{name} fingerprint 不符。", f"The {name} fingerprint differs.")
    ids = {
        "tenant_id": tenant_id,
        "user_id": user_id,
        "profile_id": profile_id,
        "video_id": video_id,
    }
    for name, value in ids.items():
        require(valid_id(value), "UNIFIED_ID_REQUIRED",
                f"unified 需要有效 {name}。", f"Unified requires a valid {name}.")
    return {
        "approval_sha256_verified": True,
        "model_ids_verified": True,
        "gateway_fingerprint_verified": True,
        "package_lock_fingerprint_verified": True,
        "source_fingerprint_verified": True,
        "source_scope": "src/panoptes plus frozen parity entrypoints; no var/credentials",
        "ffmpeg_fingerprint_verified": "ffmpeg_fingerprint" in snapshot,
        "weights_fingerprint_verified": "weights_fingerprint" in snapshot,
        "unified_ids_present": True,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "profile_id": profile_id,
        "video_id": video_id,
        "model_snapshot_sha256": sha256_file(model_snapshot_path),
    }


def blocked_real_run_result(gate: dict[str, Any] | None = None) -> dict[str, Any]:
    from .readiness import enforcement_blockers, offline_mechanisms

    return {
        "schema_version": "043-controlled-parity-real-run@1",
        "mode": "REAL_RUN",
        "status": "REAL_RUN_BLOCKED_NOT_FULLY_ENFORCED",
        "may_run_now": False,
        "started_attempts": 0,
        "model_calls_created": 0,
        "subprocesses_created": 0,
        "gate": gate or {},
        "enforcement_blockers": enforcement_blockers(),
        "offline_mechanisms": offline_mechanisms(),
        "message_zh": "受控基础已可离线验证，但全部执行限制尚未封口；未启动任何 attempt。",
        "message_en": "The controlled foundation is offline-testable, but full execution enforcement is incomplete; no attempt was started.",
    }
