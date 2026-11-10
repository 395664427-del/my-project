"""语音检索的可插拔后端（033 T038 / FR-022）。

本版本**不内置** ASR/音频索引，但语音检索不能因此变成"永远不可用"或
"空结果 = 没有相关语音"。规则只有两条：

1. 后端可插拔：实现方通过 `register_backend(fn)` 或环境变量
   `PANOPTES_SPEECH_BACKEND=module:function` 接入；
2. 没后端时返回**结构化不可用**（原因码 + 双语），不得返回 `[]` 冒充"没有"。

后端契约（同步、只读）：

    fn(*, path: str | Path | None, span: {"t_start","t_end"},
       query: str, max_hits: int) -> dict
    # 返回 {"hits": [{"t_start","t_end","text","score"}], "method": "...",
    #       "coverage": "audio_index_only" | ...}

后端抛异常由端口层翻成 `speech_backend_failed`，不打断勘查。
"""

from __future__ import annotations

import importlib
import os
from typing import Any, Callable

_BACKEND: Callable[..., Any] | None = None

#: 后端函数签名（仅作文档/类型提示）。
SpeechBackend = Callable[..., dict[str, Any]]


def register_backend(fn: SpeechBackend | None) -> None:
    """注册/清除进程内后端（测试与宿主集成用）。"""
    global _BACKEND
    _BACKEND = fn


def _load_from_env() -> tuple[SpeechBackend | None, str]:
    raw = os.environ.get("PANOPTES_SPEECH_BACKEND", "").strip()
    if not raw:
        return None, "未配置 PANOPTES_SPEECH_BACKEND"
    module_name, _, attr = raw.partition(":")
    attr = attr or "search"
    try:
        module = importlib.import_module(module_name)
        fn = getattr(module, attr)
    except (ImportError, AttributeError) as exc:
        return None, f"语音后端加载失败：{type(exc).__name__}"
    if not callable(fn):
        return None, "语音后端不是可调用对象"
    return fn, ""


def load_backend() -> tuple[SpeechBackend | None, str]:
    """返回 `(backend, reason)`；reason 为空表示可用。"""
    if _BACKEND is not None:
        return _BACKEND, ""
    return _load_from_env()


__all__ = ["SpeechBackend", "load_backend", "register_backend"]
