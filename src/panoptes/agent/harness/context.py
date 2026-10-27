"""会话与上下文窗口（FR-046）。

平台有两条不同的"会话"：
- 对话助手：上下文来自 DB 的消息历史，每次请求重新读取；进程内不缓存用户内容。
- 引擎阶段决策：一次运行一个 session，不跨任务复用。

本模块只提供**确定性的窗口与隔离键**：`SessionKey` 把 tenant/user/conversation/task
编进同一个键，`ContextWindow` 负责条数与字符上限。跨用户串话因此不是"靠模型自觉"，
而是键不同、历史根本取不到。
"""

from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_MAX_HISTORY = 8
DEFAULT_MAX_CHARS = 6000


@dataclass(frozen=True)
class SessionKey:
    tenant_id: str
    user_id: str
    conversation_id: str = ""
    task_id: str = ""

    def __post_init__(self) -> None:
        if not str(self.tenant_id or "").strip() or not str(self.user_id or "").strip():
            raise ValueError("SessionKey requires tenant_id and user_id")

    @property
    def scope(self) -> str:
        return f"{self.tenant_id}:{self.user_id}"

    @property
    def id(self) -> str:
        suffix = self.conversation_id or self.task_id or "run"
        return f"{self.scope}:{suffix}"


@dataclass
class ContextWindow:
    """历史消息的条数与字符预算；保留最近的消息。"""

    max_history: int = DEFAULT_MAX_HISTORY
    max_chars: int = DEFAULT_MAX_CHARS

    def select(self, history: list[dict] | None) -> list[dict]:
        rows = list(history or [])[-max(1, self.max_history):]
        kept: list[dict] = []
        used = 0
        for msg in reversed(rows):
            text = str(msg.get("content") or "")
            remaining = self.max_chars - used
            if remaining <= 0:
                break
            if len(text) > remaining:
                text = text[:remaining]
            kept.append({**msg, "content": text})
            used += len(text)
        kept.reverse()
        return kept

    def render(self, history: list[dict] | None, lang: str = "zh") -> str:
        rows = self.select(history)
        if not rows:
            return "(none)" if lang == "en" else "（无）"
        lines = []
        for msg in rows:
            if lang == "en":
                role = "User" if msg.get("role") == "user" else "Assistant"
            else:
                role = "用户" if msg.get("role") == "user" else "助手"
            lines.append(f"{role}: {str(msg.get('content') or '')}")
        return "\n".join(lines)


@dataclass
class SessionStore:
    """进程内会话存储；键包含租户/用户，天然隔离。

    API 进程的对话历史仍以 DB 为准，这里只用于引擎阶段决策的短生命周期 session。
    """

    max_sessions: int = 200
    _sessions: dict[str, list[dict]] = field(default_factory=dict)

    def load(self, key: SessionKey) -> list[dict]:
        return list(self._sessions.get(key.id, ()))

    def append(self, key: SessionKey, role: str, content: str) -> None:
        rows = self._sessions.setdefault(key.id, [])
        rows.append({"role": role, "content": content})
        if len(self._sessions) > self.max_sessions:
            oldest = next(iter(self._sessions))
            if oldest != key.id:
                self._sessions.pop(oldest, None)

    def reset(self, key: SessionKey) -> None:
        self._sessions.pop(key.id, None)
