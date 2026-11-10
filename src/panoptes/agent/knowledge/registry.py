"""知识注册表：内存索引 + 可选 JSON 持久化（033 T102 / FR-091/092）。

三条纪律：

1. **默认不落盘**：`KnowledgeRegistry()` 纯内存，适合测试与"本次运行临时注入"。
   传 `path` 才持久化；**路径由调用方给**，模块 import 不碰文件系统。
2. **版本不可复用**：同一 `id` 升出新版本时旧版本进历史；同版本同内容重复
   `upsert` 幂等，同版本不同内容直接 `ValueError`（正文指纹兜底）。
3. **停用/回滚都要能回到出厂**：`disable()` 后 `active_units()` 立刻不再返回它；
   `rollback()` 回到上一版本并重新启用。历史随文件一起存，重启后仍可回滚。

文件格式（`var/knowledge_units.json` 风格，schema 带版本号）：

```json
{
  "schema": "panoptes.knowledge_units/v1",
  "units": [
    {
      "id": "ku-rail-zone", "version": "1.0.1", "scope": {...}, "status": "active",
      "title_zh": "...", "title_en": "...", "body_zh": "...", "body_en": "...",
      "source": "pack:rail_intrusion", "body_sha256": "...",
      "history": [{"id": "...", "version": "1.0.0", "...": "..."}]
    }
  ]
}
```

`history` 里的条目是**完整单元快照**（含当时的 body_sha256），所以回滚是
"恢复一份可校验的快照"，不是"猜一个旧版本号"。写入用临时文件 + `os.replace`，
避免读者看到半截 JSON。
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Mapping

from .units import (
    STATUS_ACTIVE,
    STATUS_DISABLED,
    KnowledgeUnit,
    Scope,
    order_units,
    version_key,
)

#: 持久化文件 schema（不是知识单元契约版本；契约见 contracts/knowledge-unit.json）。
PERSIST_SCHEMA = "panoptes.knowledge_units/v1"


class KnowledgeRegistry:
    """线程安全的知识索引；`path=None` 时纯内存。"""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._current: dict[str, KnowledgeUnit] = {}
        self._history: dict[str, list[KnowledgeUnit]] = {}
        if self._path is not None:
            self._load()

    # ---- 只读 ---------------------------------------------------------
    @property
    def path(self) -> Path | None:
        return self._path

    def get(self, unit_id: str) -> KnowledgeUnit | None:
        """当前生效（含 disabled）的那一版；不存在返回 None。"""
        with self._lock:
            return self._current.get(unit_id)

    def versions(self, unit_id: str) -> tuple[str, ...]:
        """该 id 的版本链（旧 → 新，含当前版本），用于审计"回到哪一版"。"""
        with self._lock:
            current = self._require(unit_id)
            return tuple(unit.version for unit in self._history.get(unit_id, ())) + (current.version,)

    def list(self, *, include_disabled: bool = True, scope: Scope | None = None) -> list[KnowledgeUnit]:
        """按注入顺序（版本降序 → id 升序）列出；可按上下文范围过滤。"""
        with self._lock:
            units = [unit for unit in self._current.values()
                     if (include_disabled or unit.active) and (scope is None or unit.matches(scope))]
            return list(order_units(units))

    def active_units(self, scope: Scope | None = None) -> list[KnowledgeUnit]:
        """`status == active` 的子集——**停用后这里必须空**（FR-092）。"""
        return self.list(include_disabled=False, scope=scope)

    # ---- 写入 ---------------------------------------------------------
    def upsert(self, unit: KnowledgeUnit | Mapping[str, Any]) -> KnowledgeUnit:
        """插入新知识或升版本。

        - 新 id：直接生效；
        - 同 id 同版本同内容：幂等返回（不重复写历史）；
        - 同 id 同版本不同内容：`ValueError`（版本号不可复用）；
        - 同 id 新版本：旧版本进历史，新版本成为当前版本；版本号必须**更大**。
        """
        unit = self._coerce(unit)
        with self._lock:
            existing = self._current.get(unit.id)
            if existing is not None:
                if existing.version == unit.version:
                    if existing.to_dict() == unit.to_dict():
                        return existing
                    raise ValueError(
                        f"知识单元 {unit.id} 的版本 {unit.version} 已存在且内容不同；"
                        "请升版本号（历史不可改写）"
                    )
                if version_key(unit.version) <= version_key(existing.version):
                    raise ValueError(
                        f"知识单元 {unit.id} 的新版本 {unit.version} 必须大于当前 {existing.version}；"
                        "要回到旧版本请用 rollback()"
                    )
                self._history.setdefault(unit.id, []).append(existing)
            self._current[unit.id] = unit
            self._save()
            return unit

    def disable(self, unit_id: str) -> KnowledgeUnit:
        """一键停用（FR-092）：不删数据、不删历史，只是不再被注入。"""
        with self._lock:
            current = self._require(unit_id)
            if current.status == STATUS_DISABLED:
                return current
            disabled = current.with_status(STATUS_DISABLED)
            self._current[unit_id] = disabled
            self._save()
            return disabled

    def rollback(self, unit_id: str) -> KnowledgeUnit | None:
        """回到上一版本并重新启用。

        - 没有历史版本：返回 `None`（调用方据此如实声明"无可回滚版本"）；
        - id 不存在：`KeyError`（这是调用错误，不是业务状态）。
        """
        with self._lock:
            self._require(unit_id)
            history = self._history.get(unit_id) or []
            if not history:
                return None
            restored = history.pop().with_status(STATUS_ACTIVE)
            self._current[unit_id] = restored
            if not history:
                self._history.pop(unit_id, None)
            self._save()
            return restored

    # ---- 内部 ---------------------------------------------------------
    @staticmethod
    def _coerce(unit: KnowledgeUnit | Mapping[str, Any]) -> KnowledgeUnit:
        if isinstance(unit, KnowledgeUnit):
            return unit
        if isinstance(unit, Mapping):
            return KnowledgeUnit.from_dict(unit)
        raise ValueError("upsert 需要 KnowledgeUnit 或 dict")

    def _require(self, unit_id: str) -> KnowledgeUnit:
        try:
            return self._current[unit_id]
        except KeyError:
            raise KeyError(f"知识单元不存在 / unknown knowledge unit: {unit_id}") from None

    def _load(self) -> None:
        path = self._path
        if path is None or not path.exists():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"知识注册表 JSON 解析失败：{path}：{exc}") from exc
        if not isinstance(payload, Mapping):
            raise ValueError(f"知识注册表必须是 JSON 对象：{path}")
        schema = payload.get("schema")
        if schema != PERSIST_SCHEMA:
            raise ValueError(f"知识注册表 schema 不支持：{schema!r}（期望 {PERSIST_SCHEMA}）")
        records = payload.get("units")
        if not isinstance(records, list):
            raise ValueError("知识注册表缺 units 列表 / missing units list")
        for record in records:
            if not isinstance(record, Mapping):
                raise ValueError("知识注册表的每个 unit 必须是对象")
            data = dict(record)
            raw_history = data.pop("history", [])
            if not isinstance(raw_history, list):
                raise ValueError("知识注册表 history 必须是列表")
            unit = KnowledgeUnit.from_dict(data)
            if unit.id in self._current:
                raise ValueError(f"知识注册表 id 重复：{unit.id}")
            history = [KnowledgeUnit.from_dict(item) for item in raw_history]
            for older in history:
                if older.id != unit.id:
                    raise ValueError(f"历史版本 id 与当前版本不一致：{older.id} != {unit.id}")
            self._current[unit.id] = unit
            if history:
                self._history[unit.id] = history

    def _save(self) -> None:
        path = self._path
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": PERSIST_SCHEMA,
            "units": [self._record(unit) for unit in (self._current[key] for key in sorted(self._current))],
        }
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    def _record(self, unit: KnowledgeUnit) -> dict[str, Any]:
        record = unit.to_dict()
        record["history"] = [older.to_dict() for older in self._history.get(unit.id, ())]
        return record


#: 常用别名（调用方更常写 `Registry()`）。
Registry = KnowledgeRegistry


__all__ = [
    "KnowledgeRegistry",
    "PERSIST_SCHEMA",
    "Registry",
]
