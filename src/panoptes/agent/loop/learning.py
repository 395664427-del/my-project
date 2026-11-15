"""学习闭环三队列（033 P7 · T078–T081 · FR-069..073）。

三个队列：**负记忆**（"这里不是目标"）、**冲突样本**（两次结论矛盾）、
**判据建议**（某场景阈值/判据需要改）。四条纪律：

1. **只产候选，不自动生效**：新 case 一律 `pending_review`；没有 approve 不得被检索/注入使用。
2. **缺出处不落库**：`run_id`、`investigation_id`、`evidence_ids`、`version` 缺一即拒绝。
3. **启停/回滚留痕**：每次状态变化追加版本，`rollback_pointer` 指回上一版；停用即回出厂
   判据（`active()` 不再返回它，也不删除历史）。
4. **不改历史 Claim**：本模块只读 claim 引用；任何操作都不改写既有结论对象。

本模块是库层（in-memory append-only store）；落库/人审 UI 是后续任务。
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Any, Iterable, Mapping

KINDS: tuple[str, ...] = ("negative_memory", "conflict", "criterion_suggestion")

#: 总开关的关闭取值（与能力目录同口径：拼错的值不会被当成关闭）。
_DISABLED_VALUES = frozenset({"0", "false", "off"})


def enabled(settings: Any = None) -> bool:
    """学习闭环是否启用（T120 / FR-069）。

    优先级：`settings.learning_off` > 环境变量 `PANOPTES_LEARNING_OFF`；
    未设置 = 启用。关闭后不注入负记忆/摘要，行为回到出厂状态（但历史不删除）。
    """
    raw = getattr(settings, "learning_off", None) if settings is not None else None
    if raw is None:
        raw = os.environ.get("PANOPTES_LEARNING_OFF")
    if raw is None:
        return True
    if isinstance(raw, bool):  # settings.learning_off=True 表示“关闭”
        return not raw
    return str(raw).strip().lower() not in _DISABLED_VALUES


def active_cases(store: "LearningStore", kind: str = "") -> list[dict[str, Any]]:
    """启用时返回 active case；关闭时返回空（调用方据此不注入记忆）。"""
    return store.active(kind) if enabled() else []
STATUSES: tuple[str, ...] = ("pending_review", "approved", "disabled")
REQUIRED_PROVENANCE = ("run_id", "investigation_id", "evidence_ids", "version")


class LearningError(ValueError):
    """学习 case 非法输入/非法状态迁移。"""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _require_provenance(source: Mapping[str, Any]) -> dict[str, Any]:
    missing = []
    for field in REQUIRED_PROVENANCE:
        value = source.get(field)
        if field == "evidence_ids":
            if not isinstance(value, list) or not value:
                missing.append(field)
        elif not str(value or "").strip():
            missing.append(field)
    if missing:
        raise LearningError("缺出处不落库：" + ",".join(missing))
    return {field: source[field] for field in REQUIRED_PROVENANCE}


def propose(kind: str, *, payload: Mapping[str, Any], provenance: Mapping[str, Any],
            scope: Mapping[str, Any], reason_zh: str, reason_en: str,
            claims: Iterable[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """候选 case：只登记，不生效。"""
    if kind not in KINDS:
        raise LearningError(f"未知队列：{kind}")
    if not str(reason_zh).strip() or not str(reason_en).strip():
        raise LearningError("候选必须给双语理由")
    source = _require_provenance(provenance)
    return {
        "case_id": f"case_{uuid.uuid4().hex[:12]}",
        "kind": kind,
        "status": "pending_review",
        "payload": dict(payload or {}),
        "scope": dict(scope or {}),
        "reason_zh": str(reason_zh)[:300],
        "reason_en": str(reason_en)[:300],
        "provenance": source,
        "claim_ids": [str(item.get("claim_id") or "") for item in claims
                      if str(item.get("claim_id") or "")],
        "version": 1,
        "rollback_pointer": "",
        "created_at": _now(),
        "history": [],
    }


class LearningStore:
    """append-only 的内存队列：状态变化追加版本，历史 case 不被改写。"""

    def __init__(self) -> None:
        self._cases: dict[str, dict[str, Any]] = {}

    def add(self, case: Mapping[str, Any]) -> dict[str, Any]:
        cid = str(case.get("case_id") or "")
        if not cid:
            raise LearningError("case_id 不能为空")
        if cid in self._cases:
            raise LearningError(f"case 已存在：{cid}")
        row = dict(case)
        row.setdefault("status", "pending_review")
        row.setdefault("history", [])
        self._cases[cid] = row
        return dict(row)

    def get(self, case_id: str) -> dict[str, Any]:
        row = self._cases.get(str(case_id))
        if row is None:
            raise LearningError(f"case 不存在：{case_id}")
        return dict(row)

    def _transition(self, case_id: str, *, status: str, actor: str,
                    note: str) -> dict[str, Any]:
        if status not in STATUSES:
            raise LearningError(f"未知状态：{status}")
        row = self._cases.get(str(case_id))
        if row is None:
            raise LearningError(f"case 不存在：{case_id}")
        if not str(actor).strip():
            raise LearningError("人审必须记录 actor")
        previous = dict(row)
        history = list(row.get("history") or [])
        history.append({"version": int(row.get("version") or 1),
                        "status": row.get("status"), "at": _now(),
                        "actor": str(actor), "note": str(note)[:300]})
        row["status"] = status
        row["version"] = int(row.get("version") or 1) + 1
        row["history"] = history
        row["updated_at"] = _now()
        row["reviewer"] = str(actor)
        row["rollback_pointer"] = f"{case_id}@v{previous.get('version')}"
        return dict(row)

    def approve(self, case_id: str, *, reviewer: str, note: str = "") -> dict[str, Any]:
        return self._transition(case_id, status="approved", actor=reviewer, note=note)

    def disable(self, case_id: str, *, reviewer: str, note: str = "") -> dict[str, Any]:
        """停用即回出厂判据：不再出现在 active，但历史版本保留。"""
        return self._transition(case_id, status="disabled", actor=reviewer,
                                note=note or "停用：回出厂判据")

    def rollback(self, case_id: str, *, reviewer: str, note: str = "") -> dict[str, Any]:
        row = self.get(case_id)
        pointer = str(row.get("rollback_pointer") or "")
        if not pointer:
            raise LearningError("没有可回滚的版本")
        return self._transition(case_id, status="pending_review", actor=reviewer,
                                note=note or f"回滚到 {pointer}，需重新审批")

    def active(self, kind: str = "") -> list[dict[str, Any]]:
        rows = [dict(item) for item in self._cases.values()
                if item.get("status") == "approved"]
        if kind:
            if kind not in KINDS:
                raise LearningError(f"未知队列：{kind}")
            rows = [item for item in rows if item.get("kind") == kind]
        return sorted(rows, key=lambda item: str(item.get("case_id")))

    def all(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._cases.values()]


__all__ = ["KINDS", "LearningError", "LearningStore", "REQUIRED_PROVENANCE",
           "STATUSES", "propose"]
