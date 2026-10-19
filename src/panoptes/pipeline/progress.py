"""阶段进度落点（JSONL，逐行 `{"stage","state","ts","note"}`）。

**为什么需要它**：003 平台要显示"这次分析现在跑到哪个阶段"。阶段边界只有引擎知道，
让平台去猜（数缓存文件、看目录大小）等于把推断当事实展示——那是宪法 Principle V 禁止的形态。
文件是进程内外都能读的最小公共语言（平台把引擎跑在子进程里）。

**为什么失败不抛**：进度是辅助信息，不是产物；磁盘满或权限问题不该把一次分析搞挂。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from ..config import RunConfig


def emit(cfg: RunConfig, stage: str, state: str, note: str = "", **extra) -> None:
    """向 `cfg.progress_path` 追加一行；未配置进度文件时什么也不做。"""
    path = getattr(cfg, "progress_path", None)
    if not path:
        return
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(
                {"stage": stage, "state": state, "ts": time.time(), "note": note, **extra},
                ensure_ascii=False,
            ) + "\n")
    except OSError:
        return
