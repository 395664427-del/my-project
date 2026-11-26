"""评测配置指纹（FR-037）：数据版本 + 模型 + 参数，可复现、可归因。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..perception import manifest as manifest_mod


def data_sha256(path: str | Path | None) -> str:
    if not path:
        return ""
    p = Path(path)
    if not p.exists():
        return ""
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build(
    *,
    manifest_path: str | Path | None,
    gt_path: str | Path | None,
    perception_cfg: dict | None = None,
    prompt_versions: list[str] | None = None,
) -> dict:
    model_refs = []
    try:
        m = manifest_mod.load_manifest(manifest_path)
        model_refs = manifest_mod.manifest_summary(m)
    except Exception:
        model_refs = []
    return {
        "manifest_sha256": data_sha256(manifest_path),
        "gt_sha256": data_sha256(gt_path),
        "model_refs": model_refs,
        "perception": perception_cfg or {},
        "prompt_versions": list(prompt_versions or []),
    }


def digest(fingerprint: dict) -> str:
    payload = json.dumps(fingerprint, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]
