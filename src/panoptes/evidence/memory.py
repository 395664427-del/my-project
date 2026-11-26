"""证据记忆的读模型与写入（012 T020/FR-015–022；data-model §3.2/§3.3）。

四种记忆共用 `MemoryRecord`：

- **working**：上一轮的槽位与已看区间（存在 assistant payload，不在这里）；
- **episodic**：Observation（看过什么，带帧/时间）；
- **semantic**：有证据支撑的结论（含 Claim 与带证据的摘要）；
- **negative**：覆盖充分后的“没看到”（必须带覆盖与索引版本，否则不得否定）。

硬规则：
1. 摘要**永不作为证据**——`evidence_ids` 只能指向 `obs_*`；摘要本身只在
   `content` 里，供叙事复用。
2. 负记忆必须带 `coverage`，且 `index_version` 与当前索引一致；过期负记忆读出来
   也要标 `stale=true`，由调用方拒绝用它否定。
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, TypeVar

from ..platform.db import Database, now_iso
from . import store as evidence_store

MEMORY_KINDS = ("working", "episodic", "semantic", "negative")
_WORD_RE = re.compile(r"[\w\u4e00-\u9fff]+", re.UNICODE)
# Generic interrogative/function words only; scenario/entity vocabulary stays out.
_QUESTION_FILLER_RE = re.compile(r"有没有|是否|什么|哪些|哪个|哪里|何时|怎么|怎样|吗|呢|请|一下")


class MemoryError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


# ---------------------------------------------------------------------------
# 043 T095: the single withdrawal predicate for SQL and in-memory read models
# ---------------------------------------------------------------------------
_RECORD_KIND_ALIASES = {
    "summary": "timeline",
    "summaries": "timeline",
    "memory_summary": "timeline",
    "memory_summaries": "timeline",
    "working": "timeline",
    "semantic": "timeline",
    "negative_finding": "negative",
    "negative_findings": "negative",
    "episodic": "observation",
    "observations": "observation",
    "evidence_units": "evidence_unit",
    "unit": "evidence_unit",
    "claims": "claim",
}
_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_KIND_RE = re.compile(r"[a-z][a-z0-9_]*\Z")
_Record = TypeVar("_Record")


def canonical_record_kind(record_kind: str) -> str:
    """Normalize storage/API aliases without validating the writer's allow-list.

    Writer validation remains at the withdrawal endpoint.  Read models accept a
    future ``[a-z][a-z0-9_]*`` kind so adding a new evidence type cannot silently
    bypass filtering.  Empty/malformed kinds fail closed with ``MemoryError``.
    """
    value = str(record_kind or "").strip().lower().replace("-", "_").replace(" ", "_")
    value = _RECORD_KIND_ALIASES.get(value, value)
    if not _KIND_RE.fullmatch(value):
        raise MemoryError("unsupported_kind", str(record_kind or ""))
    return value


def _as_datetime(value: datetime | str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError) as exc:
            raise MemoryError("invalid_as_of", str(value)) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _as_of_text(value: datetime | str | None) -> str | None:
    return None if value is None else _as_datetime(value).isoformat()


def not_withdrawn_sql(
    *,
    table_alias: str,
    record_id_column: str,
    record_kind: str,
    as_of: datetime | str | None = None,
) -> tuple[str, tuple[Any, ...]]:
    """Return the shared correlated ``NOT EXISTS`` predicate and its parameters.

    ``table_alias`` must name a content row carrying ``tenant_id``/``user_id``;
    those owner columns are correlated directly and cannot be supplied by a
    caller-controlled record id.  With ``as_of``, only withdrawals effective at
    that historical cutoff participate.  Invalid SQL identifiers raise
    ``MemoryError('invalid_sql_identifier')`` instead of interpolating raw text.
    """
    if not _IDENTIFIER_RE.fullmatch(str(table_alias or "")):
        raise MemoryError("invalid_sql_identifier", "table_alias")
    if not _IDENTIFIER_RE.fullmatch(str(record_id_column or "")):
        raise MemoryError("invalid_sql_identifier", "record_id_column")
    kind = canonical_record_kind(record_kind)
    cutoff = _as_of_text(as_of)
    sql = (
        "NOT EXISTS (SELECT 1 FROM memory_withdrawals w"
        f" WHERE w.tenant_id = {table_alias}.tenant_id"
        f" AND w.user_id = {table_alias}.user_id"
        " AND w.record_kind = ?"
        f" AND w.record_id = {table_alias}.{record_id_column}"
    )
    params: tuple[Any, ...] = (kind,)
    if cutoff is not None:
        sql += " AND w.withdrawn_at <= ?"
        params = (*params, cutoff)
    return sql + ")", params


def is_withdrawn(
    db: Database,
    *,
    tenant_id: str,
    user_id: str,
    record_kind: str,
    record_id: str,
    as_of: datetime | str | None = None,
) -> bool:
    """Point lookup using the same owner/kind/id/cutoff rule as list reads."""
    kind = canonical_record_kind(record_kind)
    identity = str(record_id or "").strip()
    if not identity:
        raise MemoryError("record_id_required")
    cutoff = _as_of_text(as_of)
    clauses = [
        "tenant_id = ?", "user_id = ?", "record_kind = ?", "record_id = ?",
    ]
    params: list[Any] = [tenant_id, user_id, kind, identity]
    if cutoff is not None:
        clauses.append("withdrawn_at <= ?")
        params.append(cutoff)
    rows = db.query(
        f"SELECT 1 AS ok FROM memory_withdrawals WHERE {' AND '.join(clauses)} LIMIT 1",
        tuple(params),
    )
    return bool(rows)


def load_withdrawals(
    db: Database,
    *,
    tenant_id: str,
    user_id: str,
    as_of: datetime | str | None = None,
) -> list[dict[str, Any]]:
    """Load one owner's append-only facts for the equivalent in-memory filter."""
    clauses = ["tenant_id = ?", "user_id = ?"]
    params: list[Any] = [tenant_id, user_id]
    cutoff = _as_of_text(as_of)
    if cutoff is not None:
        clauses.append("withdrawn_at <= ?")
        params.append(cutoff)
    rows = db.query(
        "SELECT withdrawal_id, tenant_id, user_id, record_kind, record_id, reason,"
        f" withdrawn_at FROM memory_withdrawals WHERE {' AND '.join(clauses)}"
        " ORDER BY withdrawn_at, withdrawal_id",
        tuple(params),
    )
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["record_kind"] = canonical_record_kind(str(item.get("record_kind") or ""))
        item["record_id"] = str(item.get("record_id") or "")
        result.append(item)
    return result


def _withdrawal_entries(withdrawn: Iterable[Any] | Any) -> list[tuple[str, str, Any]]:
    if isinstance(withdrawn, (str, bytes, Mapping)) or not isinstance(withdrawn, Iterable):
        values = [withdrawn]
    else:
        values = list(withdrawn)
    entries: list[tuple[str, str, Any]] = []
    for item in values:
        kind = ""
        record_id = ""
        withdrawn_at = None
        if isinstance(item, (str, bytes)):
            # Legacy WorkingSet invalidations are raw ids, intentionally kind-agnostic.
            record_id = item.decode() if isinstance(item, bytes) else item
        elif isinstance(item, Mapping):
            kind = str(item.get("record_kind") or item.get("kind") or "")
            record_id = str(
                item.get("record_id") or item.get("unit_id")
                or item.get("observation_id") or item.get("id") or ""
            )
            withdrawn_at = item.get("withdrawn_at") or item.get("as_of")
        elif isinstance(item, (tuple, list)) and len(item) in (2, 3):
            kind = str(item[0] or "")
            record_id = str(item[1] or "")
            withdrawn_at = item[2] if len(item) == 3 else None
        identity = str(record_id or "").strip()
        if not identity:
            continue
        entries.append((canonical_record_kind(kind) if kind else "", identity, withdrawn_at))
    return entries


def _value(record: Any, name: str) -> Any:
    return record.get(name) if isinstance(record, Mapping) else getattr(record, name, None)


def _record_ids(record: Any) -> set[str]:
    # record_id is the memory projection id; observation_id/unit_id/etc. retain
    # the authoritative source id.  Matching both prevents a delayed projection
    # from resurrecting the same underlying record under its other identifier.
    names = (
        "record_id", "unit_id", "observation_id", "event_id", "entity_id",
        "claim_id", "finding_id", "summary_id", "id",
    )
    return {
        str(value).strip()
        for name in names
        if (value := _value(record, name)) is not None and str(value).strip()
    }


def _effective(withdrawn_at: Any, as_of: datetime | str | None) -> bool:
    if as_of is None:
        return True
    cutoff = _as_datetime(as_of)
    try:
        return _as_datetime(withdrawn_at) <= cutoff
    except MemoryError:
        # An unauditable withdrawal timestamp must fail closed, never revive memory.
        return True


def _record_matches_withdrawal(
    record: Any,
    entries: list[tuple[str, str, Any]],
    *,
    record_kind: str | None,
    as_of: datetime | str | None,
) -> bool:
    raw_kind = record_kind or _value(record, "record_kind") or _value(record, "kind")
    kind = canonical_record_kind(str(raw_kind or ""))
    identities = _record_ids(record)
    if not identities:
        raise MemoryError("record_id_required")
    for withdrawn_kind, withdrawn_id, withdrawn_at in entries:
        if withdrawn_id not in identities or not _effective(withdrawn_at, as_of):
            continue
        if not withdrawn_kind or withdrawn_kind == kind:
            return True
    return False


def record_is_withdrawn(
    record: Any,
    *,
    record_kind: str | None = None,
    withdrawn: Iterable[Any] | Any = (),
    as_of: datetime | str | None = None,
) -> bool:
    """In-memory equivalent of :func:`not_withdrawn_sql`; never mutates ``record``."""
    return _record_matches_withdrawal(
        record, _withdrawal_entries(withdrawn), record_kind=record_kind, as_of=as_of
    )


def filter_withdrawn(
    records: Iterable[_Record],
    *,
    record_kind: str | None = None,
    withdrawn: Iterable[Any] | Any = (),
    as_of: datetime | str | None = None,
) -> list[_Record]:
    """Filter current records while preserving order, object type and source objects."""
    entries = _withdrawal_entries(withdrawn)
    return [
        record for record in records
        if not _record_matches_withdrawal(
            record, entries, record_kind=record_kind, as_of=as_of
        )
    ]


def _mem_id(seed: str) -> str:
    return "mem_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


def _localized(zh: str, en: str) -> dict:
    return {"zh": zh or en or "—", "en": en or zh or "—"}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(raw: str, default: Any) -> Any:
    try:
        return json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default


def _range(value: dict | None) -> dict | None:
    if not value:
        return None
    return {
        "start_s": float(value.get("start_s") or 0.0),
        "end_s": float(value.get("end_s") or 0.0),
        "alignment": str(value.get("alignment") or "unknown"),
    }


def make_record(*, tenant_id: str, user_id: str, kind: str, video_id: str,
                summary_zh: str, summary_en: str, evidence_ids: list[str] | None = None,
                scope_time: dict | None = None, task_id: str = "",
                coverage: dict | None = None, label: str = "",
                attributes: dict | None = None, capability_id: str = "reasoning.memory@1",
                version: str = "1.0.0", record_id: str = "",
                created_at: str = "") -> dict:
    """构造并校验 MemoryRecord；不合法直接抛错，不写半条记忆。"""
    if kind not in MEMORY_KINDS:
        raise MemoryError("invalid_kind", kind)
    evidence_ids = [str(e) for e in (evidence_ids or []) if str(e)]
    for evidence_id in evidence_ids:
        if not evidence_id.startswith("obs_"):
            raise MemoryError("invalid_evidence_id", evidence_id)
    if not str(tenant_id).strip() or not str(user_id).strip():
        raise MemoryError("missing_scope", "tenant_id and user_id are required")
    if not str(video_id).strip():
        raise MemoryError("missing_video", "memory records are scoped to a video")
    if kind in ("episodic", "semantic") and not evidence_ids:
        raise MemoryError("evidence_required", f"{kind} 记录必须指向至少一条证据")
    if kind == "negative":
        if not coverage:
            raise MemoryError("coverage_required", "负记忆必须带覆盖证明")
        missing = [key for key in
                   ("scanned_ranges", "unscanned_ranges", "sampling", "index_version")
                   if coverage.get(key) is None]
        if missing:
            raise MemoryError("coverage_incomplete", ",".join(missing))
    scope = {"video_id": str(video_id)}
    if task_id:
        scope["task_id"] = str(task_id)
    time_range = _range(scope_time)
    if time_range:
        scope["time"] = time_range
    record = {
        "record_id": record_id or _mem_id(
            f"{tenant_id}:{user_id}:{video_id}:{kind}:{summary_zh}:{summary_en}"),
        "tenant_id": str(tenant_id),
        "user_id": str(user_id),
        "kind": kind,
        "scope": scope,
        "content": {
            "summary": _localized(summary_zh, summary_en),
            "label": label,
            "attributes": attributes or {},
        },
        "evidence_ids": evidence_ids,
        "method": {"capability_id": capability_id, "version": version},
        "version": version,
        "created_at": created_at or now_iso(),
    }
    if coverage is not None:
        record["coverage"] = coverage
    return record


def write_summary(db: Database, record: dict) -> dict:
    """写 `memory_summaries`（work/semantic 摘要）。摘要不产生可引用证据。"""
    if record["kind"] not in ("working", "semantic"):
        raise MemoryError("invalid_kind", f"summaries cannot store kind={record['kind']}")
    scope = record.get("scope") or {}
    time_range = scope.get("time") or {}
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO memory_summaries (summary_id, tenant_id, user_id, video_id,"
            " task_id, kind, t_start, t_end, content_zh, content_en, evidence_ids_json,"
            " method_json, version, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                record["record_id"], record["tenant_id"], record["user_id"],
                scope.get("video_id", ""), scope.get("task_id", ""), record["kind"],
                float(time_range.get("start_s") or 0.0),
                float(time_range.get("end_s") or 0.0),
                record["content"]["summary"]["zh"], record["content"]["summary"]["en"],
                _dumps(record.get("evidence_ids") or []),
                _dumps(record.get("method") or {}),
                record.get("version", ""), record.get("created_at") or now_iso(),
            ),
        )
    return record


def write_negative(db: Database, record: dict) -> dict:
    """写 `negative_findings`；没有覆盖证明的负记忆拒绝落库。"""
    if record["kind"] != "negative":
        raise MemoryError("invalid_kind", "write_negative requires kind=negative")
    coverage = record.get("coverage") or {}
    scope = record.get("scope") or {}
    time_range = scope.get("time") or {}
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO negative_findings (finding_id, tenant_id, user_id, video_id,"
            " task_id, subject, t_start, t_end, method, coverage_json, index_version,"
            " reason, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                record["record_id"], record["tenant_id"], record["user_id"],
                scope.get("video_id", ""), scope.get("task_id", ""),
                str(record["content"]["summary"]["zh"]),
                float(time_range.get("start_s") or 0.0),
                float(time_range.get("end_s") or 0.0),
                str((record.get("method") or {}).get("capability_id") or ""),
                _dumps(coverage), str(coverage.get("index_version") or ""),
                str(record["content"]["summary"]["en"]),
                record.get("created_at") or now_iso(),
            ),
        )
    return record


def list_summaries(db: Database, tenant_id: str, user_id: str, *, video_id: str = "",
                   kind: str = "", start_s: float = 0.0, end_s: float | None = None,
                   limit: int = 100) -> list[dict]:
    clauses = ["tenant_id = ?", "user_id = ?", "t_end >= ?"]
    params: list[Any] = [tenant_id, user_id, float(start_s)]
    if video_id:
        clauses.append("video_id = ?")
        params.append(video_id)
    if kind:
        clauses.append("kind = ?")
        params.append(kind)
    if end_s is not None:
        clauses.append("t_start < ?")
        params.append(float(end_s))
    active_only, active_params = not_withdrawn_sql(
        table_alias="memory_summaries", record_id_column="summary_id",
        record_kind="timeline")
    clauses.append(active_only)
    params.extend(active_params)
    params.append(max(1, min(int(limit or 100), 1000)))
    rows = db.query(
        f"SELECT * FROM memory_summaries WHERE {' AND '.join(clauses)}"
        " ORDER BY t_start, created_at LIMIT ?",
        tuple(params),
    )
    out: list[dict] = []
    for row in rows:
        out.append(_summary_record(dict(row)))
    return out


def _summary_record(data: dict) -> dict:
    method = _loads(data.get("method_json"), {}) or {}
    evidence_ids = _loads(data.get("evidence_ids_json"), []) or []
    kind = str(data.get("kind") or "working")
    return {
        "record_id": str(data["summary_id"]),
        "tenant_id": data["tenant_id"],
        "user_id": data["user_id"],
        "kind": kind,
        "scope": {
            "video_id": str(data.get("video_id") or ""),
            **({"task_id": str(data.get("task_id"))} if data.get("task_id") else {}),
            "time": {"start_s": float(data.get("t_start") or 0.0),
                     "end_s": float(data.get("t_end") or 0.0),
                     "alignment": "unknown"},
        },
        "content": {
            "summary": _localized(str(data.get("content_zh") or "—"),
                                  str(data.get("content_en") or "—")),
            "label": "summary",
            "attributes": {"can_cite": False},
        },
        "evidence_ids": [str(e) for e in evidence_ids if str(e).startswith("obs_")],
        "method": {
            "capability_id": str(method.get("capability_id") or "reasoning.memory@1"),
            "version": str(method.get("version") or data.get("version") or "1.0.0"),
        },
        "version": str(data.get("version") or "1.0.0"),
        "created_at": str(data.get("created_at") or ""),
    }


def list_negative_findings(db: Database, tenant_id: str, user_id: str, *,
                           video_id: str = "", subject: str = "",
                           start_s: float = 0.0, end_s: float | None = None,
                           limit: int = 100) -> list[dict]:
    clauses = ["tenant_id = ?", "user_id = ?", "t_end >= ?"]
    params: list[Any] = [tenant_id, user_id, float(start_s)]
    if video_id:
        clauses.append("video_id = ?")
        params.append(video_id)
    if subject:
        clauses.append("subject LIKE ?")
        params.append(f"%{subject}%")
    if end_s is not None:
        clauses.append("t_start < ?")
        params.append(float(end_s))
    # 043 T095：与摘要、检索和 EvidenceUnit 共用同一个撤回谓词。
    active_only, active_params = not_withdrawn_sql(
        table_alias="negative_findings", record_id_column="finding_id",
        record_kind="negative")
    clauses.append(active_only)
    params.extend(active_params)
    params.append(max(1, min(int(limit or 100), 1000)))
    rows = db.query(
        f"SELECT * FROM negative_findings WHERE {' AND '.join(clauses)}"
        " ORDER BY t_start, created_at LIMIT ?",
        tuple(params),
    )
    out: list[dict] = []
    for row in rows:
        data = dict(row)
        coverage = _loads(data.get("coverage_json"), {}) or {}
        out.append({
            "record_id": str(data["finding_id"]),
            "tenant_id": data["tenant_id"],
            "user_id": data["user_id"],
            "kind": "negative",
            "scope": {
                "video_id": str(data.get("video_id") or ""),
                **({"task_id": str(data.get("task_id"))} if data.get("task_id") else {}),
                "time": {"start_s": float(data.get("t_start") or 0.0),
                         "end_s": float(data.get("t_end") or 0.0),
                         "alignment": "unknown"},
            },
            "content": {
                "summary": _localized(str(data.get("reason") or "—"),
                                      str(data.get("reason") or "—")),
                "label": "negative_finding",
                "attributes": {"subject": data.get("subject") or ""},
            },
            "evidence_ids": [],
            "coverage": coverage,
            "method": {
                "capability_id": str(data.get("method") or "reasoning.negative@1"),
                "version": str(data.get("index_version") or "1.0.0"),
            },
            "version": str(data.get("index_version") or "1.0.0"),
            "created_at": str(data.get("created_at") or ""),
        })
    return out


def observations_as_records(db: Database, tenant_id: str, user_id: str, *,
                            video_id: str, start_s: float = 0.0,
                            end_s: float | None = None, limit: int = 100) -> list[dict]:
    rows = evidence_store.list_observations(
        db, tenant_id, user_id, video_id=video_id, start_s=start_s, end_s=end_s,
        limit=limit)
    out: list[dict] = []
    for row in rows:
        summary = (row.get("content") or {}).get("summary") or {}
        out.append({
            "record_id": _mem_id(f"obs:{row['observation_id']}"),
            "observation_id": row["observation_id"],
            "tenant_id": tenant_id,
            "user_id": user_id,
            "kind": "episodic",
            "scope": {
                "video_id": video_id,
                **({"task_id": row.get("task_id")} if row.get("task_id") else {}),
                "time": {"start_s": float(row["time"]["start_s"]),
                         "end_s": float(row["time"]["end_s"]),
                         "alignment": "exact"},
            },
            "content": {
                "summary": _localized(str(summary.get("zh") or "—"),
                                      str(summary.get("en") or "—")),
                "label": str((row.get("content") or {}).get("label") or ""),
                "attributes": {
                    "capability_id": (row.get("method") or {}).get("capability_id", ""),
                    "frame_path": (row.get("evidence_ref") or {}).get("frame_path", ""),
                },
            },
            "evidence_ids": [row["observation_id"]],
            "method": {
                "capability_id": str((row.get("method") or {}).get(
                    "capability_id") or "unknown"),
                "version": str((row.get("method") or {}).get("version") or "unknown"),
            },
            "version": "1.0.0",
            "created_at": str(row.get("created_at") or ""),
        })
    return filter_withdrawn(
        out,
        record_kind="observation",
        withdrawn=load_withdrawals(db, tenant_id=tenant_id, user_id=user_id),
    )


def _tokens(text: str) -> set[str]:
    return {token.lower() for token in _WORD_RE.findall(str(text or "")) if len(token) > 1}


def _relevance_score(question: str, text: str) -> float:
    """Positive lexical relevance without treating whole Chinese sentences as one token."""
    overlap = len(_tokens(question) & _tokens(text))
    compact_text = "".join(_WORD_RE.findall(str(text or ""))).lower()
    compact_question = "".join(_WORD_RE.findall(str(question or ""))).lower()
    if compact_question and compact_question in compact_text:
        return float(max(1, overlap))
    for phrase in _WORD_RE.findall(str(question or "")):
        subject = _QUESTION_FILLER_RE.sub("", phrase).lower()
        if len(subject) > 1 and subject in compact_text:
            return float(max(1, overlap))
    return float(overlap)


def _overlaps(record: dict, time_range: dict | None) -> bool:
    if not time_range:
        return True
    scope_time = (record.get("scope") or {}).get("time") or {}
    start = float(time_range.get("start_s") or time_range.get("start") or 0.0)
    end = time_range.get("end_s", time_range.get("end"))
    end_f = float(end) if end is not None else None
    rec_start = float(scope_time.get("start_s") or 0.0)
    rec_end = float(scope_time.get("end_s") or 0.0)
    if end_f is not None and rec_start > end_f:
        return False
    return not (rec_end and rec_end < start)


def recall(db: Database, tenant_id: str, user_id: str, *, video_id: str,
           question: str, time_range: dict | None = None,
           kinds: tuple[str, ...] = ("episodic", "semantic", "negative"),
           limit: int = 20) -> list[dict]:
    """按问题词与时间范围召回记忆；当前索引版本用于标记过期负记忆。"""
    now_version = current_index_version(db, tenant_id, user_id, video_id)
    records: list[dict] = []
    if "episodic" in kinds or "semantic" in kinds:
        records.extend(observations_as_records(
            db, tenant_id, user_id, video_id=video_id, limit=max(20, limit * 2)))
        records.extend(list_summaries(
            db, tenant_id, user_id, video_id=video_id, limit=max(20, limit * 2)))
    if "negative" in kinds:
        for record in list_negative_findings(
                db, tenant_id, user_id, video_id=video_id, limit=max(20, limit * 2)):
            record["stale"] = bool(
                now_version and record["coverage"].get("index_version") != now_version)
            records.append(record)
    scored: list[tuple[float, dict]] = []
    for record in records:
        if not _overlaps(record, time_range):
            continue
        content = record.get("content") or {}
        summary = content.get("summary") or {}
        subject = str((content.get("attributes") or {}).get("subject") or "")
        text = f"{summary.get('zh') or ''} {summary.get('en') or ''} {subject}"
        score = _relevance_score(question, text)
        # Zero-relevance records are audit storage, not context candidates (043 T096).
        if score <= 0:
            continue
        scored.append((score, record))
    scored.sort(key=lambda pair: (-pair[0], pair[1].get("created_at") or ""))
    return [record for _score, record in scored[:max(1, int(limit or 20))]]


def current_index_version(db: Database, tenant_id: str, user_id: str,
                           video_id: str) -> str:
    from ..retrieval.segment_repo import latest_version

    return latest_version(db, tenant_id, user_id, video_id)
