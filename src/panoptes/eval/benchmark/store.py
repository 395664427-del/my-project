"""Immutable, hash-bound, append-only artifacts for offline benchmarks."""
from __future__ import annotations

import json
import os
import re
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterable, Mapping

from panoptes.eval.investigation.run import canonical_json_bytes, sha256_json

_KIND = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")


class ImmutableArtifactStore:
    """Small evaluation artifact store; it is not a production run store."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass

    def _path(self, kind: str) -> Path:
        if not _KIND.fullmatch(kind):
            raise ValueError("invalid artifact kind")
        return self.root / f"{kind}.jsonl"

    def append(self, kind: str, record: Mapping[str, Any], *, key: str) -> dict[str, Any]:
        if not key:
            raise ValueError("append key is required")
        path = self._path(kind)
        existing = self.records(kind)
        if any(str(row.get("append_key")) == key for row in existing):
            raise ValueError(f"duplicate append key: {key}")
        payload = deepcopy(dict(record))
        payload["append_key"] = key
        payload["record_sha256"] = sha256_json(payload)
        with path.open("ab") as handle:
            handle.write(canonical_json_bytes(payload) + b"\n")
            handle.flush()
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return payload

    def extend(self, kind: str, records: Iterable[Mapping[str, Any]], *, key_field: str) -> list[dict[str, Any]]:
        return [self.append(kind, record, key=str(record[key_field])) for record in records]

    def records(self, kind: str) -> list[dict[str, Any]]:
        path = self._path(kind)
        if not path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                row = json.loads(line)
                declared = row.pop("record_sha256", None)
                expected = sha256_json(row)
                if declared != expected:
                    raise ValueError(f"artifact hash mismatch at {kind}:{line_number}")
                row["record_sha256"] = declared
                rows.append(row)
        return rows

    def replay(self, kind: str) -> bytes:
        return b"".join(canonical_json_bytes(row) + b"\n" for row in self.records(kind))

    def write_json(self, name: str, value: Any, *, overwrite: bool = False) -> Path:
        if not _KIND.fullmatch(name):
            raise ValueError("invalid JSON artifact name")
        path = self.root / f"{name}.json"
        mode = "wb" if overwrite else "xb"
        with path.open(mode) as handle:
            handle.write(canonical_json_bytes(value) + b"\n")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return path


__all__ = ["ImmutableArtifactStore", "canonical_json_bytes", "sha256_json"]
