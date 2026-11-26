"""检索子系统的错误类型。

API 层只负责把 `code/status` 映射成统一错误形状；检索实现不导入 FastAPI，
这样 worker/CLI 也能复用同一套门面（004 plan §3 的边界）。
"""

from __future__ import annotations


class RetrievalError(Exception):
    """可预期的检索失败：参数、能力、越权、索引未就绪。"""

    def __init__(self, code: str, status: int = 400, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.status = status
        self.detail = detail
