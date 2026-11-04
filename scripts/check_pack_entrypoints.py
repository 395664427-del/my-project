#!/usr/bin/env python3
"""SC-005：包解析入口唯一性断言。

规则：代码库中解析包的动态导入只允许出现在 `src/panoptes/packs/loader.py`。
其它位置出现 `import_module(` 且同文件提到 pack/scenario 关键词即判为绕过入口。

退出码 0 = 唯一；1 = 发现绕过。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
#: 唯一动态导入点。`scenario/loader.py` 已改为委托 `packs.loader.load_execution`，
#: 因此白名单从 2 个收敛为 1 个（SC-005 的真实收口，不是靠放行）。
ALLOWED = {REPO / "src/panoptes/packs/loader.py"}
CALL = re.compile(r"\bimport_module\(")
KEYWORDS = ("pack", "scenario")


def main() -> int:
    offenders: list[str] = []
    for path in sorted((REPO / "src").rglob("*.py")):
        text = path.read_text(encoding="utf-8", errors="ignore")
        if not CALL.search(text):
            continue
        if path in ALLOWED:
            continue
        lowered = text.lower()
        if not any(word in lowered for word in KEYWORDS):
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if CALL.search(line):
                offenders.append(f"{path.relative_to(REPO)}:{number}")
    if offenders:
        print("发现绕过唯一入口的包解析调用点：", file=sys.stderr)
        for item in offenders:
            print(f"  {item}", file=sys.stderr)
        return 1
    print(f"SC-005 PASS：包解析入口唯一（白名单 {len(ALLOWED)} 个文件）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
