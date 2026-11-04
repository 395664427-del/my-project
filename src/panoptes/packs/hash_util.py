"""包内容哈希（029 research R4）。

`sha256( canonical_json(manifest_without_hash) + Σ(路径前缀 + 规则文件内容) )`

设计意图：只哈希 manifest 会漏掉规则数据变更（最常见的不一致来源）；
只哈希文件会漏掉声明变更；归档哈希会因 mtime/顺序而不稳定。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping


def canonical_json(value: Any) -> str:
    """键递归排序、紧凑分隔符、不转义中文——同一内容必须产出同一字符串。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(manifest: Mapping[str, Any], rule_files: Mapping[str, bytes] | None = None) -> str:
    body = {k: v for k, v in dict(manifest).items() if k != "content_hash"}
    digest = hashlib.sha256()
    digest.update(canonical_json(body).encode("utf-8"))
    for rel in sorted(rule_files or {}):
        digest.update(b"\n")
        digest.update(str(rel).encode("utf-8"))
        digest.update(b"\n")
        digest.update(rule_files[rel])
    return digest.hexdigest()


#: 视为"规则数据"的扩展名（manifest 自身与 README 不计入）。
RULE_SUFFIXES = (".yaml", ".yml", ".json", ".txt", ".csv", ".md")


def collect_rule_files(root: str | Path) -> dict[str, bytes]:
    """收集包目录内的规则数据文件（相对路径为键，按字典序稳定）。"""
    base = Path(root)
    out: dict[str, bytes] = {}
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base).as_posix()
        if rel.startswith("manifest.") or rel.startswith("."):
            continue
        if path.suffix.lower() not in RULE_SUFFIXES:
            continue
        out[rel] = path.read_bytes()
    return out
