"""Shared, side-effect-free helpers for the 043 controlled parity runner."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "043-controlled-parity-runner@1"
HEX_256 = re.compile(r"^[0-9a-f]{64}$")
SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")


class RunnerError(ValueError):
    """A safe, machine-readable validation failure (never carries payload data)."""

    def __init__(self, code: str, message_zh: str, message_en: str) -> None:
        super().__init__(code)
        self.code = code
        self.message_zh = message_zh
        self.message_en = message_en

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "message_zh": self.message_zh,
            "message_en": self.message_en,
        }


def require(condition: bool, code: str, message_zh: str, message_en: str) -> None:
    if not condition:
        raise RunnerError(code, message_zh, message_en)


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise RunnerError(
                "DUPLICATE_JSON_KEY",
                "JSON 含重复键，无法确定唯一执行契约。",
                "JSON contains a duplicate key; the execution contract is ambiguous.",
            )
        out[key] = value
    return out


def load_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle, object_pairs_hook=_no_duplicate_keys)
    except RunnerError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RunnerError(
            "JSON_READ_FAILED",
            "执行契约 JSON 无法读取或解析。",
            "The execution-contract JSON cannot be read or parsed.",
        ) from exc


def canonical_json_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError as exc:
        raise RunnerError(
            "FILE_READ_FAILED",
            "需要校验 SHA 的文件不可读。",
            "A file required for SHA verification is unreadable.",
        ) from exc
    return digest.hexdigest()


def canonical_sha256(value: Any) -> str:
    return sha256_bytes(canonical_json_bytes(value))


def repo_relative(root: Path, value: str, code: str) -> Path:
    """Resolve a contract-owned path without allowing absolute/parent escape."""
    candidate = Path(value)
    require(
        bool(value) and not candidate.is_absolute() and ".." not in candidate.parts,
        code,
        "契约路径必须是仓库内的相对路径。",
        "A contract path must be a repository-relative path without parent traversal.",
    )
    resolved = (root / candidate).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise RunnerError(code, "契约路径越出仓库。", "A contract path escapes the repository.") from exc
    return resolved


def valid_hex(value: Any) -> bool:
    return isinstance(value, str) and bool(HEX_256.fullmatch(value))


def valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(SAFE_ID.fullmatch(value))


def lexists(path: Path) -> bool:
    return os.path.lexists(os.fspath(path))


def public_error(exc: Exception) -> dict[str, str]:
    if isinstance(exc, RunnerError):
        return exc.as_dict()
    return {
        "code": "RUNNER_INTERNAL_ERROR",
        "message_zh": "受控 runner 遇到内部错误；未发起执行。",
        "message_en": "The controlled runner hit an internal error; execution was not started.",
    }
