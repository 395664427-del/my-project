"""记忆层（032）· 三张表 + 压缩 + 召回。

- `events`：结论**晋升**后的长期资产（不是模型直接写）；
- `entities`：跨镜头身份（轨迹 + 外观特征）；
- `observations`：证据，只增不改。

公理：**证据不朽，结论可弃**。因此可以放心压缩结论（删了能重推），
但证据与其来源必须原样保留——这是复核与审计的前提。
"""

from __future__ import annotations

__all__ = ["MEMORY_SCHEMA"]

MEMORY_SCHEMA = "investigation.memory@1"
