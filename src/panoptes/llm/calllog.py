"""逐笔模型调用台账（007）。

**为什么在客户端之外**：`window_call.run_window` 是引擎唯一的模型调用入口，
台账写在它返回前，因此无论 P5 崩溃、进程被杀还是正常结束，已经发生的调用都已在文件里。
平台随后把这份 JSONL 读入数据库，失败任务也能显示真实 token 消耗。

纪律：
- 只记录调用事实（模型、窗口、token、时延、错误），**永不写密钥**；
- 写台账失败不得中断分析（磁盘满/权限问题时只丢台账，不丢结论）；
- 并发下用同一把锁保证每行完整、序号单调。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

_LOCK = threading.Lock()
_SEQ: dict[str, int] = {}


def log_call(path: str | Path | None, record: dict) -> None:
    """追加一条台账；任何 I/O 异常都被吞掉（台账是旁证，不是分析的前置条件）。"""
    if not path:
        return
    try:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        key = str(p.resolve())
        with _LOCK:
            seq = _SEQ.get(key, 0) + 1
            _SEQ[key] = seq
            row = dict(record)
            row.setdefault("seq", seq)
            row.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S%z"))
            with p.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        return


def read_calls(path: str | Path | None) -> list[dict]:
    """从容读取平台侧要入库的记录；坏行跳过（不因一行损坏丢掉整份台账）。"""
    if not path:
        return []
    p = Path(path)
    if not p.is_file():
        return []
    out: list[dict] = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict):
            out.append(data)
    return out
