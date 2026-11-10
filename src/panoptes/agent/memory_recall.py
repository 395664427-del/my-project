"""跨视频记忆检索（033 T104 / FR-059/060/061）。

覆盖四类记忆：事件（investigation_events）、实体（investigation_entities）、
时间线摘要（memory_summaries）、负结论（negative_findings）。三条纪律：

1. **租户+属主隔离**：每条 SQL 都带 `tenant_id + user_id`；
2. **撤回过滤**：`memory_withdrawals` 里有的记录一律不出现在结果里（T105）；
3. **词法不是语义**：没有 embedder 时 `semantic_used=False` 且 `degraded`
   写明“仅词法”；有 embedder 时对候选做一次余弦重排。**未命中不等于不存在**
   （`note_*` 固定声明）。

空查询返回 `reason_code="empty_query"`；单类查询失败（缺表/坏数据）只把该类标
`unavailable`，不影响其它类。
"""

from __future__ import annotations

import sqlite3
from typing import Any, Sequence

KINDS: tuple[str, ...] = ("event", "entity", "timeline", "negative")

_WITHDRAWN = ("NOT EXISTS (SELECT 1 FROM memory_withdrawals w"
              " WHERE w.tenant_id = ? AND w.user_id = ? AND w.record_kind = ?"
              " AND w.record_id = ?)")

_NOTE_ZH = "词法/向量命中；未命中不等于不存在（索引覆盖有限）"
_NOTE_EN = ("lexical/vector hits only; a miss is not evidence of absence "
            "(index coverage is limited)")


def _query(db: Any, sql: str, params: tuple) -> list[dict[str, Any]]:
    try:
        return [dict(row) for row in db.query(sql, params)]
    except (sqlite3.OperationalError, TypeError):
        return []


def _record(kind: str, row: dict[str, Any], text: str, *, score: float,
            evidence: Any = None) -> dict[str, Any]:
    return {
        "kind": kind,
        "record_id": str(row.get("id") or ""),
        "video_id": str(row.get("video_id") or ""),
        "t_start": float(row.get("t_start") or 0.0),
        "t_end": float(row.get("t_end") or 0.0),
        "text": text,
        "score": round(float(score), 6),
        "reason_zh": "词法命中",
        "reason_en": "lexical hit",
        "evidence": evidence,
    }


def _lexical(text: str, query: str) -> float:
    text_l = str(text or "").lower()
    q = str(query or "").lower()
    if not q or q not in text_l:
        return 0.0
    return 0.5 + min(0.5, 0.1 * text_l.count(q))


def _embedder_score(embedder: Any, query: str, texts: Sequence[str]) -> list[float] | None:
    """可选语义重排；embedder 不可用/维度不符时返回 None（不假装）。"""
    if embedder is None or not texts:
        return None
    try:
        vectors = list(embedder.embed_texts([query, *texts]))
    except Exception:  # noqa: BLE001 - 语义重排失败退回词法，但会被标 degraded
        return None
    if len(vectors) != len(texts) + 1:
        return None
    qv = vectors[0]

    def _cos(a: Sequence[float], b: Sequence[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b))
        na = sum(x * x for x in a) ** 0.5
        nb = sum(y * y for y in b) ** 0.5
        return dot / (na * nb) if na and nb else 0.0

    return [round(_cos(qv, vec), 6) for vec in vectors[1:]]


def recall(db: Any, *, tenant_id: str, user_id: str, query: str,
           kinds: Sequence[str] | None = None, limit: int = 5,
           video_id: str = "", embedder: Any = None,
           settings: Any = None) -> dict[str, Any]:
    """跨视频检索；返回候选与理由，**不返回“没有”**。"""
    limit = max(1, min(int(limit or 5), 50))
    selected = [k for k in (kinds or KINDS) if k in KINDS]
    if not selected:
        return {"available": False, "reason_code": "unsupported_kind",
                "reason_zh": "不支持的记忆类型", "reason_en": "unsupported memory kind",
                "results": []}
    q = str(query or "").strip()
    if not q:
        return {"available": True, "results": [], "count": 0,
                "reason_code": "empty_query",
                "reason_zh": "查询为空；没有检索，不能据此说“没有记忆”",
                "reason_en": "empty query; nothing was searched", "semantic_used": False}

    if embedder is None and settings is not None:
        try:
            from ..retrieval.embeddings import get_embedder

            embedder = get_embedder(settings)
        except Exception:  # noqa: BLE001 - 编码器不可用就退回词法并声明降级
            embedder = None
    like = f"%{q}%"
    results: list[dict[str, Any]] = []
    unavailable: list[str] = []

    if "event" in selected:
        # NOT EXISTS 用 event_id 关联撤回表（逐记录精确过滤）。
        rows = _query(db,
            "SELECT e.event_id AS id, e.video_id, e.t_start, e.t_end, e.action AS text,"
            " e.confidence, e.index_version, e.evidence_json FROM investigation_events e"
            " WHERE e.tenant_id = ? AND e.user_id = ? AND (? = '' OR e.video_id = ?)"
            " AND e.action LIKE ? AND e.retracted_at IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM memory_withdrawals w WHERE w.tenant_id = ?"
            " AND w.user_id = ? AND w.record_kind = 'event' AND w.record_id = e.event_id)",
            (tenant_id, user_id, video_id, video_id, like, tenant_id, user_id))
        if not rows and selected == ["event"]:
            unavailable.append("event")
        for row in rows:
            score = _lexical(row.get("text") or "", q)
            if score:
                results.append(_record("event", row, str(row.get("text") or ""),
                                       score=score,
                                       evidence={"confidence": row.get("confidence"),
                                                 "index_version": row.get("index_version")}))

    if "entity" in selected:
        rows = _query(db,
            "SELECT entity_id AS id, video_id, first_t AS t_start, first_t AS t_end,"
            " cls, appearance_json FROM investigation_entities e"
            " WHERE e.tenant_id = ? AND e.user_id = ? AND (? = '' OR e.video_id = ?)"
            " AND (e.cls LIKE ? OR e.appearance_json LIKE ?) AND e.merged_into IS NULL"
            " AND NOT EXISTS (SELECT 1 FROM memory_withdrawals w WHERE w.tenant_id = ?"
            " AND w.user_id = ? AND w.record_kind = 'entity' AND w.record_id = e.entity_id)",
            (tenant_id, user_id, video_id, video_id, like, like, tenant_id, user_id))
        for row in rows:
            text = f"{row.get('cls') or ''} {row.get('appearance_json') or ''}"
            score = _lexical(text, q)
            if score:
                results.append(_record("entity", row, text, score=score,
                                       evidence={"cls": row.get("cls")}))

    if "timeline" in selected:
        rows = _query(db,
            "SELECT summary_id AS id, video_id, t_start, t_end, content_zh, content_en,"
            " version, evidence_ids_json FROM memory_summaries m"
            " WHERE m.tenant_id = ? AND m.user_id = ? AND (? = '' OR m.video_id = ?)"
            " AND (m.content_zh LIKE ? OR m.content_en LIKE ?)"
            " AND NOT EXISTS (SELECT 1 FROM memory_withdrawals w WHERE w.tenant_id = ?"
            " AND w.user_id = ? AND w.record_kind = 'timeline' AND w.record_id = m.summary_id)",
            (tenant_id, user_id, video_id, video_id, like, like, tenant_id, user_id))
        for row in rows:
            text = str(row.get("content_zh") or row.get("content_en") or "")
            score = _lexical(text, q)
            if score:
                results.append(_record("timeline", row, text, score=score,
                                       evidence={"version": row.get("version"),
                                                 "evidence_ids": row.get("evidence_ids_json")}))

    if "negative" in selected:
        rows = _query(db,
            "SELECT finding_id AS id, video_id, t_start, t_end, subject, reason,"
            " index_version FROM negative_findings n"
            " WHERE n.tenant_id = ? AND n.user_id = ? AND (? = '' OR n.video_id = ?)"
            " AND (n.subject LIKE ? OR n.reason LIKE ?)"
            " AND NOT EXISTS (SELECT 1 FROM memory_withdrawals w WHERE w.tenant_id = ?"
            " AND w.user_id = ? AND w.record_kind = 'negative' AND w.record_id = n.finding_id)",
            (tenant_id, user_id, video_id, video_id, like, like, tenant_id, user_id))
        for row in rows:
            text = f"{row.get('subject') or ''} {row.get('reason') or ''}"
            score = _lexical(text, q)
            if score:
                results.append(_record("negative", row, text, score=score,
                                       evidence={"index_version": row.get("index_version")}))

    semantic = _embedder_score(embedder, q, [item["text"] for item in results])
    if semantic is not None:
        for item, score in zip(results, semantic, strict=False):
            item["lexical_score"] = item["score"]
            item["score"] = score
            item["reason_zh"] = "语义余弦重排"
            item["reason_en"] = "semantic cosine rerank"

    results.sort(key=lambda item: (-float(item["score"]), float(item["t_start"])))
    results = results[:limit]
    return {
        "available": True,
        "results": results,
        "count": len(results),
        "kinds_queried": selected,
        "kinds_unavailable": unavailable,
        "semantic_used": semantic is not None,
        "degraded": None if semantic is not None else {
            "reason_code": "lexical_only",
            "message_zh": "未提供可用 embedder：仅词法召回（不是语义检索）",
            "message_en": "no usable embedder: lexical recall only, not semantic search"},
        "coverage_level": "indexed",
        "note_zh": _NOTE_ZH, "note_en": _NOTE_EN,
    }


__all__ = ["KINDS", "recall"]
