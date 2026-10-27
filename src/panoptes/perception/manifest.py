"""模型清单加载（spec 008）。

清单是**模型资产的唯一入口**：路径、哈希、许可、类别表都在这里声明。
三条纪律：

1. 权重不进仓库；清单只记录相对 `var/models/` 的路径与 sha256；
2. 许可白名单先行：AGPL / GPL / CC-BY-NC 直接 `license_blocked`，不允许"先用后补"；
3. 加载失败必须返回明确状态与原因，不得静默退回"没检出"。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import yaml

from .types import ModelEntry, ModelManifest, ModelStatus

#: 允许进入生产的许可（SPDX）。YOLO11/26 的 AGPL、Depth Anything Base/Large 的
#: CC-BY-NC 都不在此列——这是 spec 008 的硬边界，不是建议。
ALLOWED_LICENSES: frozenset[str] = frozenset(
    {
        "Apache-2.0",
        "MIT",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "MPL-2.0",
    }
)

_BLOCKED_MARKERS = ("AGPL", "GPL-3", "GPL-2", "CC-BY-NC", "NONCOMMERCIAL", "PROPRIETARY")


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def resolve_asset(path: str) -> Path:
    """把清单里的相对路径解析到 `var/`（容器里由 `PANOPTES_VAR_DIR` 映射）。"""
    p = Path(path)
    if p.is_absolute():
        return p
    var_dir = os.environ.get("PANOPTES_VAR_DIR", "").strip()
    if var_dir and p.parts and p.parts[0] == "var":
        return Path(var_dir).joinpath(*p.parts[1:])
    return repo_root() / p


def default_manifest_path() -> Path:
    return resolve_asset("var/models/manifest.yaml")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def license_allowed(license_id: str) -> bool:
    text = (license_id or "").strip()
    upper = text.upper()
    if any(marker in upper for marker in _BLOCKED_MARKERS):
        return False
    return text in ALLOWED_LICENSES


def load_manifest(path: str | Path | None = None) -> ModelManifest:
    """读取清单并做 hash/许可检查；文件不存在时返回空清单（不是异常）。"""
    p = Path(path) if path else default_manifest_path()
    if not p.exists():
        return ModelManifest(models=[])
    text = p.read_text(encoding="utf-8")
    data = yaml.safe_load(text) if p.suffix.lower() in (".yaml", ".yml") else json.loads(text)
    if not isinstance(data, dict):
        return ModelManifest(models=[])
    manifest = ModelManifest.model_validate(data)
    for entry in manifest.models:
        _resolve_entry(entry)
    return manifest


def _resolve_entry(entry: ModelEntry) -> None:
    """把 status 从声明值推进到实测值（available/missing/hash_mismatch/...）。"""
    entry.notes = list(entry.notes)
    if not license_allowed(entry.license):
        entry.status = ModelStatus.LICENSE_BLOCKED
        entry.notes.append(
            f"许可 {entry.license!r} 不在允许清单 {sorted(ALLOWED_LICENSES)}；"
            f"该模型不得进入生产链路"
        )
        return
    asset = resolve_asset(entry.path)
    if not asset.exists():
        entry.status = ModelStatus.MISSING
        # 只写相对路径，绝不把绝对路径写进日志/报告
        entry.notes.append(f"权重缺失：{entry.path}")
        return
    if entry.sha256:
        actual = sha256_of(asset)
        if actual != entry.sha256:
            entry.status = ModelStatus.HASH_MISMATCH
            entry.notes.append(
                f"权重哈希不符：清单 {entry.sha256[:12]}… / 实际 {actual[:12]}…"
            )
            return
    entry.status = ModelStatus.AVAILABLE


def find_available(manifest: ModelManifest, task: str = "detection") -> ModelEntry | None:
    for entry in manifest.models:
        if entry.task == task and entry.status is ModelStatus.AVAILABLE:
            return entry
    return None


def manifest_summary(manifest: ModelManifest) -> list[dict]:
    """给 doctor/run_log 的摘要：只写 model_id/version/sha256/license/status。"""
    return [
        {
            "model_id": e.model_id,
            "version": e.version,
            "task": e.task,
            "sha256": e.sha256,
            "license": e.license,
            "status": e.status.value,
            "notes": e.notes,
        }
        for e in manifest.models
    ]
