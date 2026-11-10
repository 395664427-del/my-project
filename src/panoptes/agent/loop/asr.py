"""ASR 可插拔后端（033 T031 / ASR-0，2026-11-10 用户批准）。

与 `loop/speech.py` 同一套纪律：**没后端就明确不可用**，不返回空转写冒充
"没有对白"。区别是 speech 用于检索命中，asr 用于 BUILD 阶段产出转写产物。

后端契约（同步、只读）：

    fn(path=..., lang="zh") -> dict
    # {"status": "ok",            # ok | no_speech | unavailable
    #  "segments": [{"t_start": 0.0, "t_end": 1.2, "text": "台词",
    #                "confidence": 0.9}],
    #  "method": "faster-whisper", "model": "small",
    #  "speech_detected": true}

- `status=unavailable`：后端存在但当前不可用（缺权重/依赖）→ 阶段失败；
- `status=no_speech`：确实没有对白/语音源（如默片）→ 阶段失败并声明
  "无语音源"，**不能**写成 "转写完成、0 条对白"；
- 抛异常：由阶段层转成 `asr_failed`，带异常类型。
"""

from __future__ import annotations

import importlib
import os
from typing import Any, Callable

_BACKEND: Callable[..., Any] | None = None

AsrBackend = Callable[..., dict[str, Any]]


def register_backend(fn: AsrBackend | None) -> None:
    """注册/清除进程内后端（测试与宿主集成用）。"""
    global _BACKEND
    _BACKEND = fn


def _load_from_env() -> tuple[AsrBackend | None, str]:
    raw = os.environ.get("PANOPTES_ASR_BACKEND", "").strip()
    if not raw:
        return None, "未配置 PANOPTES_ASR_BACKEND"
    module_name, _, attr = raw.partition(":")
    attr = attr or "transcribe"
    try:
        module = importlib.import_module(module_name)
        fn = getattr(module, attr)
    except (ImportError, AttributeError) as exc:
        return None, f"ASR 后端加载失败：{type(exc).__name__}"
    if not callable(fn):
        return None, "ASR 后端不是可调用对象"
    return fn, ""


def load_backend() -> tuple[AsrBackend | None, str]:
    """返回 `(backend, reason)`；reason 为空表示可用。"""
    if _BACKEND is not None:
        return _BACKEND, ""
    return _load_from_env()


__all__ = ["AsrBackend", "load_backend", "register_backend"]
