"""六段式身份提示（032）：Role / Environment / State / Workflow / Toolkit / Rules。

静态前缀必须稳定（角色 + 环境模板 + 工具箱），动态段（状态投影 / 历史 / 预算）
作为后续消息，以便启用提示词缓存。
"""

from __future__ import annotations

__all__: list[str] = []
