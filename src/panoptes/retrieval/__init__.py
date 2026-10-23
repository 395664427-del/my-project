"""跨模态检索子系统（004）。

P0/P1 提供：
- 事件/报告文本索引（真实产物，非样例）；
- 词法检索与能力降级声明；
- 事务性 outbox 与历史任务回填。

语义/视觉通道在真实编码器权重接入前保持 `degraded`/`unavailable`，
不得对外宣称已实现语义检索。
"""

from __future__ import annotations

__all__ = [
    "capabilities",
    "indexer",
    "models",
    "repo",
    "search",
    "service",
    "text",
]
