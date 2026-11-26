"""结果缓存：断点续跑、免重复计费（设计文档 §8「结果缓存」）。

**缓存键 = 视频 hash + 窗区间 + fps + 宽度 + 提示词版本 + 模型 + 网关身份**——
任一要素变化都必须重新调用，否则"换了提示词却复用旧结论"会让回归对比表失真。

**为什么还要网关身份**（多用户平台踩出来的问题）：模型名不是全局唯一的身份——
两个用户可以都写 `glm-5.3-flash`，一个指向火山方舟、另一个指向智谱。只看模型名的话，
B 的任务会命中 A 的网关产出的缓存，而运行记录把结论记在 B 的模型名下——
**归因错了且看不出来**。这里用 base_url 的短哈希标识网关（**绝不含密钥**）。

命中缓存**不得**产生模型调用与计费（SC-011）；命中数记入 `BudgetLedger.cached_windows`。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path


def cache_key(
    *,
    video_hash: str,
    t_start: float,
    t_end: float,
    fps: float,
    width: int,
    prompt_version: str,
    model: str = "",
    gateway: str = "",
) -> str:
    """生成缓存键。

    注意 `model` 也纳入键：换模型必须重算（宪法 Principle VI 的回归纪律要求
    "模型变更 → 出对比表"，若复用旧模型结果就无从对比）。
    """
    raw = "|".join(
        [
            video_hash,
            f"{t_start:.3f}",
            f"{t_end:.3f}",
            f"{float(fps):.3f}",
            str(int(width)),
            prompt_version,
            model,
            gateway,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


@dataclass
class CacheEntry:
    key: str
    text: str
    model: str
    prompt_version: str
    input_tokens: int = 0
    output_tokens: int = 0
    truncated: bool = False
    latency_s: float = 0.0


class ResultCache:
    """文件系统缓存（一个键一个 JSON 文件）。"""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def get(self, key: str) -> CacheEntry | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return CacheEntry(
            key=key,
            text=data.get("text", ""),
            model=data.get("model", ""),
            prompt_version=data.get("prompt_version", ""),
            input_tokens=int(data.get("input_tokens") or 0),
            output_tokens=int(data.get("output_tokens") or 0),
            truncated=bool(data.get("truncated")),
            latency_s=float(data.get("latency_s") or 0.0),
        )

    def put(self, entry: CacheEntry) -> None:
        payload = {
            "text": entry.text,
            "model": entry.model,
            "prompt_version": entry.prompt_version,
            "input_tokens": entry.input_tokens,
            "output_tokens": entry.output_tokens,
            "truncated": entry.truncated,
            "latency_s": entry.latency_s,
        }
        tmp = self._path(entry.key).with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._path(entry.key))

    def stats(self) -> dict:
        files = list(self.root.glob("*.json"))
        return {"entries": len(files)}
