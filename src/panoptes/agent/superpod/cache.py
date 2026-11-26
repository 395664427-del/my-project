"""内容寻址缓存：worker 版本 + 输入摘要。

缓存命中的纪律（SC-020）：
- 键必须含 `worker_version + input_digest`；换版本/换输入必须重算；
- 命中要可审计：结果里带 `cache{hit,key,source_run_id}`，**不得**把命中计为新证据；
- 命中不产生模型调用与计费（复用 `llm/cache.py` 的文件格式，不新造存储）。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ...llm.cache import CacheEntry, ResultCache
from ...platform.db import now_iso


def content_key(*, worker_id: str, worker_version: str, input_digest: str) -> str:
    raw = f"{worker_id}|{worker_version}|{input_digest}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def digest_of(payload) -> str:
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ContentCache:
    def __init__(self, root: str | Path | None) -> None:
        self.root = Path(root) if root else None
        self._store = ResultCache(self.root) if self.root else None
        self.hits = 0
        self.misses = 0

    @property
    def enabled(self) -> bool:
        return self._store is not None

    def get(self, key: str) -> dict | None:
        if self._store is None:
            return None
        entry = self._store.get(key)
        if entry is None:
            self.misses += 1
            return None
        try:
            payload = json.loads(entry.text)
        except ValueError:
            self.misses += 1
            return None
        self.hits += 1
        return payload

    def put(self, key: str, *, payload: dict, worker_id: str, worker_version: str,
            run_id: str) -> None:
        if self._store is None:
            return
        body = {"payload": payload, "worker_id": worker_id, "worker_version": worker_version,
                "source_run_id": run_id, "created_at": now_iso()}
        self._store.put(CacheEntry(key=key, text=json.dumps(body, ensure_ascii=False),
                                   model=worker_id, prompt_version=worker_version))

    def audit(self) -> dict:
        entries = len(list(self.root.glob("*.json"))) if self.root else 0
        return {"enabled": self.enabled, "entries": entries,
                "hits": self.hits, "misses": self.misses}
