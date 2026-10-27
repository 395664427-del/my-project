"""pytest 全局夹具：把 tests/ 与 src/ 放进导入路径。

既有用例各自插路径；这里统一一次，新增 011 用例可以直接 `from support import ...`
与 `from fixtures.agent import ...`，避免每个文件重复样板。
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for path in (REPO / "tests", REPO / "src"):
    text = str(path)
    if text not in sys.path:
        sys.path.insert(0, text)
