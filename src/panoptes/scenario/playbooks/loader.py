"""Playbook 加载：内置 IR 与包内 `playbook.yaml`（030 FR-039 / FR-043）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .schema import PackFlow

BUILTIN_DIR = Path(__file__).resolve().parent / "builtin"


class PlaybookError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise PlaybookError("playbook_unreadable", f"{path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise PlaybookError("playbook_invalid", f"{path}: 顶层必须是对象")
    return raw


def _validate(raw: dict[str, Any], *, source: str) -> PackFlow:
    try:
        return PackFlow.model_validate(raw)
    except Exception as exc:  # pydantic ValidationError
        raise PlaybookError("playbook_invalid", f"{source}: {str(exc)[:800]}") from exc


def load_builtin(pack_id: str) -> PackFlow:
    """按 pack_id 加载内置 Playbook（文件名 = `<pack_id>.yaml`）。"""
    key = str(pack_id or "").strip()
    if not key or "/" in key or "\\" in key or ".." in key:
        raise PlaybookError("playbook_invalid", f"非法 pack_id：{pack_id!r}")
    path = BUILTIN_DIR / f"{key}.yaml"
    if not path.is_file():
        raise PlaybookError("playbook_not_found", f"内置 Playbook 不存在：{key}")
    flow = _validate(_load_yaml(path), source=str(path))
    if flow.pack_id != key:
        raise PlaybookError(
            "playbook_pack_mismatch",
            f"{path}: pack_id={flow.pack_id!r} 与文件名 {key!r} 不一致",
        )
    return flow


def list_builtin() -> list[str]:
    if not BUILTIN_DIR.is_dir():
        return []
    return sorted(path.stem for path in BUILTIN_DIR.glob("*.yaml"))


def load_from_pack(pack_dir: str | Path, ref: str = "playbook.yaml") -> PackFlow:
    """从已安装包目录加载 `playbook.yaml`；`ref` 必须是包内相对路径。"""
    base = Path(pack_dir).resolve()
    raw_ref = str(ref or "").strip()
    if not raw_ref or raw_ref.startswith(("/", "\\")) or ".." in Path(raw_ref).parts:
        raise PlaybookError("playbook_path_invalid", f"非法 playbook_ref：{ref!r}")
    target = (base / raw_ref).resolve()
    if not target.is_relative_to(base):
        raise PlaybookError("playbook_path_invalid", f"playbook_ref 逃逸包目录：{ref!r}")
    if not target.is_file():
        raise PlaybookError("playbook_not_found", f"包内 Playbook 不存在：{ref!r}")
    return _validate(_load_yaml(target), source=str(target))


def semantic_hash(flow: PackFlow) -> str:
    return flow.semantic_hash()


__all__ = [
    "BUILTIN_DIR",
    "PlaybookError",
    "list_builtin",
    "load_builtin",
    "load_from_pack",
    "semantic_hash",
]
