#!/usr/bin/env python3
"""模型许可审计（spec 008 T088）。

用法：
    python scripts/audit_model_licenses.py [manifest.yaml]

退出码：
    0  全部许可允许（权重缺失只警告）
    1  存在被禁许可 / 清单非法 / 绝对路径
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from panoptes.perception import manifest as manifest_mod  # noqa: E402
from panoptes.perception.types import ModelStatus  # noqa: E402


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 else None
    manifest = manifest_mod.load_manifest(path)
    if not manifest.models:
        print("✘ 清单为空或不存在")
        return 1
    problems = 0
    for entry in manifest.models:
        mark = "✔" if entry.status is ModelStatus.AVAILABLE else "⚠️"
        print(f"{mark} {entry.model_id}@{entry.version}  {entry.license}  {entry.status.value}")
        if Path(entry.path).is_absolute():
            print("  ✘ 路径不得为绝对路径")
            problems += 1
        if entry.status is ModelStatus.LICENSE_BLOCKED:
            problems += 1
            for note in entry.notes:
                print(f"  · {note}")
    print()
    print("许可审计通过" if problems == 0 else f"许可审计失败：{problems} 项")
    return 0 if problems == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
