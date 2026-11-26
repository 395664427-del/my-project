"""原语薄适配层（032）· 十二个观看动作。

每个模块只做三件事：取参 → 调端口（或既有 `eyes` / `perception`）→ 组载荷。
**不得在这里复制 `eyes.py` 或 `perception/` 的实现**——那会制造第二套真相
（本仓库已经因两套测量实现产生过公开矛盾，见 032 planning 的 C6 发现）。

可用子集由角色决定；未注册的原语返回 `tool_not_allowed`，不静默降级。
"""

from __future__ import annotations

__all__ = ["PRIMITIVES"]

#: FR-016 的封闭枚举；新增原语必须同时改契约与 schema，不允许"临时工具"。
#: 名字与 `contracts/action.schema.json` 的 `op` 枚举**逐字一致**（scan /
#: search_speech / review 用的是既有代码的叫法）。改这里必须同步改 schema。
PRIMITIVES = (
    "catalog", "skim", "scan", "focus", "track", "measure",
    "read_text", "search_speech", "revisit", "ascend", "review", "answer", "trace",
)
