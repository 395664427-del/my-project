#!/usr/bin/env python3
"""双语完备性审计（011 FR-031/073 / T129）。

后端：枚举 `i18n.strings` 与 `platform.messages` 的全部文案，缺一即失败。
前端：统计每个含 `registerDict({...})` 的模块中 `zh`/`en` 段出现次数；只作为
提示（前端字典分散在多个模块，完整枚举需要浏览器运行时），不伪称 100% 证明。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from panoptes.i18n import strings  # noqa: E402
from panoptes.platform import messages  # noqa: E402


def frontend_summary() -> list[dict]:
    rows = []
    for path in sorted((REPO / "web/app").rglob("*.js")):
        text = path.read_text(encoding="utf-8")
        if "registerDict({" not in text:
            continue
        rows.append({
            "file": str(path.relative_to(REPO)),
            "zh_blocks": text.count("zh: {") + text.count("zh:{"),
            "en_blocks": text.count("en: {") + text.count("en:{"),
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    backend = strings.audit_coverage()
    error_messages = messages.audit()
    frontend = frontend_summary()
    payload = {
        "backend": backend,
        "platform_messages": error_messages,
        "frontend_blocks": frontend,
        "ok": backend["ok"] and error_messages["ok"],
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"backend strings: {backend['total']} missing={len(backend['missing'])}")
        print(f"platform messages: {error_messages['total']} missing={len(error_messages['missing'])}")
        for row in frontend:
            print(f"frontend {row['file']}: zh={row['zh_blocks']} en={row['en_blocks']}")
    return 0 if payload["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
