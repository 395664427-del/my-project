#!/usr/bin/env python3
"""导出 029 契约 schema（模型是源，schema 是产物）。

对比用：`python scripts/export_contracts.py --check`
- 生成到临时目录并与仓库内 contracts/*.schema.json 比对
- 有漂移返回非零，可直接进 CI
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CONTRACTS = REPO / "specs/029-extension-contract/contracts"


def render() -> dict[str, str]:
    sys.path.insert(0, str(REPO / "src"))
    from panoptes.packs.contract import manifest_schema
    from panoptes.capabilities.catalog import PUBLIC_FIELDS

    return {
        "pack-manifest.model.schema.json": json.dumps(
            manifest_schema(), ensure_ascii=False, indent=2) + "\n",
        "capability-catalog.whitelist.json": json.dumps(
            {"public_fields": list(PUBLIC_FIELDS)}, ensure_ascii=False, indent=2) + "\n",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="导出/校验 029 契约 schema")
    ap.add_argument("--check", action="store_true", help="只比对，不写盘")
    ap.add_argument("--out", default=str(CONTRACTS))
    args = ap.parse_args(argv)
    out = Path(args.out)
    drift = []
    for name, content in render().items():
        target = out / name
        if args.check:
            current = target.read_text(encoding="utf-8") if target.exists() else ""
            if current != content:
                drift.append(name)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        print(f"written: {target.relative_to(REPO)}")
    if args.check:
        if drift:
            print(f"契约漂移：{drift}", file=sys.stderr)
            return 1
        print("契约无漂移")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
