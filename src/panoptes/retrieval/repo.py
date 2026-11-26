"""检索仓储层：唯一写 SQL 的地方（004 data-model.md）。

租户纪律：**内容**记录一律 `tenant_id + user_id` 双条件；代际/能力等配置
按 `tenant_id`。跨租户/跨用户与不存在同形返回空，不泄露存在性。

向量暂以 JSON 文本存储，原因见 migrations.py V4 注释：P0/P1 不依赖 pgvector，
真实模型接入后再加 `halfvec(768)` 列，记录表不动。
"""

from __future__ import annotations

import hashlib
import json
import math
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from ..platform.db import Database, now_iso
from ..platform.security import gen_id
from .embeddings import STUB_PROFILE_ID
from .errors import RetrievalError

_RECORD_COLUMNS = (
    "generation_id", "tenant_id", "user_id", "video_id", "task_id", "event_id",
    "report_id", "source_id", "content_type", "source_type", "doc_group_id",
    "scenario_pack", "language", "title_zh", "title_en", "snippet_zh",
    "snippet_en", "text_norm", "t_start", "t_end", "thumb_key", "camera_id",
    "site_id", "geo_json", "confidence", "status", "attributes_json",
    "evidence_json", "created_at", "updated_at", "segment_id",
)


def _row(value: Any) -> dict:
    return dict(value) if value is not None else {}


def _now() -> str:
    return now_iso()


def _parse_iso(value: str) -> datetime | None:
    try:
        raw = str(value or "").replace("Z", "+00:00")
        return datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None


def profile_fingerprint(profile: dict) -> str:
    payload = "|".join(str(profile.get(k, "")) for k in (
        "id", "model_id", "revision", "dimension", "dtype", "quantization",
    ))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def ensure_profile(db: Database, profile: dict) -> dict:
    fingerprint = profile_fingerprint(profile)
    existing = db.one("SELECT * FROM embedding_profiles WHERE fingerprint = ?", (fingerprint,))
    if existing:
        return _row(existing)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO embedding_profiles (id, family, model_id, revision, modalities_json,"
            " encoder_config_json, dimension, mrl_dims_json, max_tokens, normalize, distance,"
            " dtype, quantization, prompt_version, license, semantic, fingerprint, status, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                str(profile.get("id") or STUB_PROFILE_ID),
                str(profile.get("family") or ""),
                str(profile.get("model_id") or ""),
                str(profile.get("revision") or ""),
                json.dumps(profile.get("modalities") or [], ensure_ascii=False),
                json.dumps(profile.get("encoder_config") or {}, ensure_ascii=False),
                int(profile.get("dimension") or 768),
                json.dumps(profile.get("mrl_dims") or [512, 256, 128], ensure_ascii=False),
                int(profile.get("max_tokens") or 8192),
                1 if profile.get("normalize", True) else 0,
                str(profile.get("distance") or "cosine"),
                str(profile.get("dtype") or "f32"),
                str(profile.get("quantization") or "none"),
                str(profile.get("prompt_version") or "v1"),
                str(profile.get("license") or ""),
                1 if profile.get("semantic") else 0,
                fingerprint,
                str(profile.get("status") or "active"),
                _now(),
            ),
        )
    row = db.one("SELECT * FROM embedding_profiles WHERE fingerprint = ?", (fingerprint,))
    return _row(row)


def ensure_generation(db: Database, *, tenant_id: str, user_id: str, profile_id: str) -> dict:
    existing = db.one(
        "SELECT * FROM index_generations WHERE tenant_id = ? AND generation_no = 1",
        (tenant_id,),
    )
    if existing:
        row = _row(existing)
        # 换编码器后复用同一代际：记录 id 不变，向量按 profile 追加；
        # 代际上的 profile_id 只作当前口径标记，不代表旧向量被删除。
        if str(row.get("profile_id") or "") != str(profile_id or ""):
            with db.tx() as cur:
                cur.execute(
                    "UPDATE index_generations SET profile_id = ? WHERE id = ?",
                    (str(profile_id or ""), row["id"]),
                )
            row["profile_id"] = str(profile_id or "")
        return row
    generation_id = gen_id("gen_")
    try:
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO index_generations (id, tenant_id, user_id, profile_id, generation_no,"
                " status, created_at, activated_at) VALUES (?,?,?,?,1,'active',?,?)",
                (generation_id, tenant_id, user_id, profile_id, _now(), _now()),
            )
    except Exception:  # noqa: BLE001 - 并发下唯一约束冲突：以已存在的那一行为准
        pass
    row = db.one(
        "SELECT * FROM index_generations WHERE tenant_id = ? AND generation_no = 1",
        (tenant_id,),
    )
    return _row(row)


def active_generation(db: Database, tenant_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM index_generations WHERE tenant_id = ? AND status = 'active'"
        " ORDER BY generation_no DESC LIMIT 1",
        (tenant_id,),
    )
    return _row(row) or None


def upsert_record(db: Database, record: dict) -> int:
    """按 `(generation, tenant, source_type, content_type, source_id)` 幂等写入。"""
    data = {key: record.get(key) for key in _RECORD_COLUMNS}
    data["status"] = data.get("status") or "active"
    # V13 加法列：旧调用方不传 segment_id，必须落到默认空串（列是 NOT NULL）。
    data["segment_id"] = data.get("segment_id") or ""
    data["created_at"] = data.get("created_at") or _now()
    data["updated_at"] = _now()
    existing = db.one(
        "SELECT id FROM index_records WHERE generation_id = ? AND tenant_id = ?"
        " AND source_type = ? AND content_type = ? AND source_id = ?",
        (data["generation_id"], data["tenant_id"], data["source_type"],
         data["content_type"], data["source_id"]),
    )
    cols = list(_RECORD_COLUMNS)
    if existing:
        record_id = int(_row(existing)["id"])
        sets = ", ".join(f"{col} = ?" for col in cols if col != "created_at")
        vals = tuple(data[col] for col in cols if col != "created_at") + (record_id,)
        with db.tx() as cur:
            cur.execute(f"UPDATE index_records SET {sets} WHERE id = ?", vals)
        return record_id

    placeholders = ",".join("?" for _ in cols)
    values = tuple(data[col] for col in cols)
    if db.dialect == "sqlite":
        with db.tx() as cur:
            cur.execute(
                f"INSERT INTO index_records ({','.join(cols)}) VALUES ({placeholders})",
                values,
            )
            return int(cur.lastrowid)
    with db.tx() as cur:
        cur.execute(
            f"INSERT INTO index_records ({','.join(cols)}) VALUES ({placeholders}) RETURNING id",
            values,
        )
        row = cur.fetchone()
        return int(_row(row)["id"])


def upsert_vector(db: Database, *, record_id: int, profile_id: str, vector: list[float]) -> None:
    clean = [float(round(x, 6)) for x in (vector or [])]
    norm = math.sqrt(sum(x * x for x in clean))
    payload = json.dumps(clean, separators=(",", ":"))
    existing = db.one(
        "SELECT record_id FROM index_vectors WHERE record_id = ? AND profile_id = ?",
        (record_id, profile_id),
    )
    if existing:
        with db.tx() as cur:
            cur.execute(
                "UPDATE index_vectors SET vector_json = ?, norm = ?, created_at = ?"
                " WHERE record_id = ? AND profile_id = ?",
                (payload, norm, _now(), record_id, profile_id),
            )
        return
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO index_vectors (record_id, profile_id, vector_json, norm, created_at)"
            " VALUES (?,?,?,?,?)",
            (record_id, profile_id, payload, norm, _now()),
        )


def tombstone_task(db: Database, *, tenant_id: str, task_id: str, user_id: str | None = None) -> int:
    sql = ("UPDATE index_records SET status = 'tombstoned', updated_at = ?"
           " WHERE tenant_id = ? AND task_id = ? AND status = 'active'")
    params: list[Any] = [_now(), tenant_id, task_id]
    if user_id is not None:
        sql += " AND user_id = ?"
        params.append(user_id)
    with db.tx() as cur:
        cur.execute(sql, tuple(params))
        return int(cur.rowcount or 0)


def tombstone_video(db: Database, *, tenant_id: str, video_id: str,
                    user_id: str | None = None) -> int:
    sql = ("UPDATE index_records SET status = 'tombstoned', updated_at = ?"
           " WHERE tenant_id = ? AND video_id = ? AND status = 'active'")
    params: list[Any] = [_now(), tenant_id, video_id]
    if user_id is not None:
        sql += " AND user_id = ?"
        params.append(user_id)
    with db.tx() as cur:
        cur.execute(sql, tuple(params))
        return int(cur.rowcount or 0)


def tombstone_stale_for_task(db: Database, *, task_id: str, keep_source_ids: set[str]) -> int:
    rows = db.query(
        "SELECT id, source_id FROM index_records WHERE task_id = ? AND status = 'active'",
        (task_id,),
    )
    stale = [int(_row(r)["id"]) for r in rows if str(_row(r)["source_id"]) not in keep_source_ids]
    if not stale:
        return 0
    with db.tx() as cur:
        for record_id in stale:
            cur.execute(
                "UPDATE index_records SET status = 'tombstoned', updated_at = ? WHERE id = ?",
                (_now(), record_id),
            )
    return len(stale)


def tombstone_stale_for_video(db: Database, *, tenant_id: str, user_id: str, video_id: str,
                              source_type: str, keep_source_ids: set[str]) -> int:
    """视频重新入库后，把同一来源里本轮没产出的旧帧置为失效。"""
    rows = db.query(
        "SELECT id, source_id FROM index_records WHERE tenant_id = ? AND user_id = ?"
        " AND video_id = ? AND source_type = ? AND status = 'active'",
        (tenant_id, user_id, video_id, source_type),
    )
    stale = [int(_row(r)["id"]) for r in rows if str(_row(r)["source_id"]) not in keep_source_ids]
    if not stale:
        return 0
    with db.tx() as cur:
        for record_id in stale:
            cur.execute(
                "UPDATE index_records SET status = 'tombstoned', updated_at = ? WHERE id = ?",
                (_now(), record_id),
            )
    return len(stale)


def vectors_for_records(db: Database, record_ids: list[int], *, profile_id: str) -> dict[int, list[float]]:
    """按记录 id 批量取向量；超过 SQLite 变量上限时分块。"""
    ids = [int(x) for x in record_ids]
    out: dict[int, list[float]] = {}
    for start in range(0, len(ids), 400):
        chunk = ids[start:start + 400]
        placeholders = ",".join("?" for _ in chunk)
        rows = db.query(
            f"SELECT record_id, vector_json FROM index_vectors"
            f" WHERE profile_id = ? AND record_id IN ({placeholders})",
            (profile_id, *chunk),
        )
        for row in rows:
            item = _row(row)
            try:
                vector = json.loads(item.get("vector_json") or "[]")
            except (TypeError, ValueError):
                continue
            if isinstance(vector, list) and vector:
                out[int(item["record_id"])] = [float(x) for x in vector]
    return out


def task_has_profile_vectors(db: Database, *, tenant_id: str, task_id: str,
                             profile_id: str) -> bool:
    """任务是否已有当前 profile 的可用向量（用于换模型后的增量回填）。"""
    row = db.one(
        "SELECT 1 AS ok FROM index_vectors v JOIN index_records r ON r.id = v.record_id"
        " WHERE r.tenant_id = ? AND r.task_id = ? AND r.status = 'active'"
        " AND v.profile_id = ? LIMIT 1",
        (tenant_id, task_id, profile_id),
    )
    return bool(row)


def task_has_active_records(db: Database, *, tenant_id: str, task_id: str) -> bool:
    """任务是否有任何可索引记录；没有记录的任务不应被反复回填。"""
    row = db.one(
        "SELECT 1 AS ok FROM index_records WHERE tenant_id = ? AND task_id = ?"
        " AND status = 'active' LIMIT 1",
        (tenant_id, task_id),
    )
    return bool(row)


def enqueue_outbox(db: Database, *, tenant_id: str, user_id: str, task_id: str,
                   video_id: str = "", payload: dict | None = None,
                   kind: str = "task") -> str:
    payload_json = json.dumps(payload or {}, ensure_ascii=False)
    existing = db.one(
        "SELECT id FROM index_outbox WHERE tenant_id = ? AND task_id = ? AND kind = ?",
        (tenant_id, task_id, kind),
    )
    if existing:
        outbox_id = str(_row(existing)["id"])
        with db.tx() as cur:
            cur.execute(
                "UPDATE index_outbox SET status = 'pending', attempts = 0, last_error = '',"
                " payload_json = ?, updated_at = ? WHERE id = ?",
                (payload_json, _now(), outbox_id),
            )
        return outbox_id
    outbox_id = gen_id("out_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO index_outbox (id, tenant_id, user_id, task_id, video_id, kind, status,"
            " attempts, last_error, payload_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,'pending',0,'',?,?,?)",
            (outbox_id, tenant_id, user_id, task_id, video_id, kind, payload_json, _now(), _now()),
        )
    return outbox_id


def get_outbox(db: Database, *, tenant_id: str, task_id: str, kind: str = "task") -> dict | None:
    row = db.one(
        "SELECT * FROM index_outbox WHERE tenant_id = ? AND task_id = ? AND kind = ?",
        (tenant_id, task_id, kind),
    )
    return _row(row) or None


def get_video_outbox(db: Database, *, tenant_id: str, video_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM index_outbox WHERE tenant_id = ? AND video_id = ? AND kind = 'video'"
        " ORDER BY created_at DESC LIMIT 1",
        (tenant_id, video_id),
    )
    return _row(row) or None


def reset_stale_running_outbox(db: Database, *, older_than_s: int = 1800) -> int:
    """启动恢复：把上次进程崩溃时留下的 running 行放回 pending。

    不依赖 SQL 字符串比较时间（`now_iso()` 带本地时区偏移），统一在 Python 里解析。
    """
    rows = db.query("SELECT id, updated_at FROM index_outbox WHERE status = 'running'")
    now = datetime.now(timezone.utc)
    stale: list[str] = []
    for row in rows:
        item = _row(row)
        parsed = _parse_iso(str(item.get("updated_at") or ""))
        if parsed is None:
            stale.append(str(item["id"]))
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        if (now - parsed.astimezone(timezone.utc)).total_seconds() >= older_than_s:
            stale.append(str(item["id"]))
    if not stale:
        return 0
    with db.tx() as cur:
        for outbox_id in stale:
            cur.execute(
                "UPDATE index_outbox SET status = 'pending', attempts = 0, updated_at = ?"
                " WHERE id = ?",
                (_now(), outbox_id),
            )
    return len(stale)


def claim_outbox(db: Database, *, limit: int = 5, max_attempts: int = 2,
                 kind: str | None = None, video_id: str = "") -> list[dict]:
    sql = ("SELECT * FROM index_outbox WHERE status IN ('pending','failed')"
           " AND attempts < ?")
    params: list[Any] = [max_attempts]
    if kind:
        sql += " AND kind = ?"
        params.append(kind)
    if video_id:
        sql += " AND video_id = ?"
        params.append(video_id)
    sql += " ORDER BY created_at LIMIT ?"
    params.append(limit)
    if db.dialect == "postgresql":
        sql += " FOR UPDATE SKIP LOCKED"
    with db.tx() as cur:
        cur.execute(sql, tuple(params))
        rows = [_row(r) for r in (cur.fetchall() or [])]
        for row in rows:
            cur.execute(
                "UPDATE index_outbox SET status = 'running', attempts = attempts + 1,"
                " updated_at = ? WHERE id = ?",
                (_now(), row["id"]),
            )
    return rows


def finish_outbox(db: Database, outbox_id: str, *, status: str, error: str = "") -> None:
    with db.tx() as cur:
        cur.execute(
            "UPDATE index_outbox SET status = ?, last_error = ?, updated_at = ? WHERE id = ?",
            (status, str(error or "")[:500], _now(), outbox_id),
        )


def update_outbox_payload(db: Database, outbox_id: str, payload: dict) -> None:
    with db.tx() as cur:
        cur.execute(
            "UPDATE index_outbox SET payload_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(payload or {}, ensure_ascii=False), _now(), outbox_id),
        )


def list_records(db: Database, *, tenant_id: str, user_id: str, filters: dict | None = None,
                 limit: int = 5000) -> list[dict]:
    generation = active_generation(db, tenant_id)
    if not generation:
        return []
    filters = filters or {}
    where = ["tenant_id = ?", "user_id = ?", "status = 'active'", "generation_id = ?"]
    params: list[Any] = [tenant_id, user_id, generation["id"]]

    for key, column in (
        ("task_ids", "task_id"), ("video_ids", "video_id"),
        ("scenario_packs", "scenario_pack"), ("content_types", "content_type"),
        ("source_types", "source_type"),
        # 055 FR-027：相机/区域过滤（列 V1 基线已存在，migrations.py:317-319）。
        ("camera_ids", "camera_id"), ("site_ids", "site_id"),
    ):
        values = [str(v) for v in (filters.get(key) or []) if str(v)]
        if values:
            where.append(f"{column} IN ({','.join('?' for _ in values)})")
            params.extend(values)

    time_range = filters.get("time_range") or None
    if time_range:
        from .models import normalize_time_range

        try:
            normalized = normalize_time_range(time_range)
        except ValueError as exc:
            raise RetrievalError("invalid_filter", 400, str(exc)) from None
        if normalized:
            start_f, end_f = normalized.get("start"), normalized.get("end")
            if start_f is not None:
                where.append("(t_end IS NULL OR t_end >= ?)")
                params.append(start_f)
            if end_f is not None:
                where.append("(t_start IS NULL OR t_start <= ?)")
                params.append(end_f)

    sql = f"SELECT * FROM index_records WHERE {' AND '.join(where)} ORDER BY id LIMIT ?"
    params.append(int(limit))
    rows = [_row(r) for r in db.query(sql, tuple(params))]
    attributes = filters.get("attributes") or {}
    if attributes:
        rows = [row for row in rows if _attributes_match(row, attributes)]
    return rows


def _attributes_match(row: dict, wanted: dict) -> bool:
    try:
        actual = json.loads(row.get("attributes_json") or "{}")
    except (TypeError, ValueError):
        actual = {}
    for key, values in wanted.items():
        if key not in actual:
            return False
        have = actual[key]
        have_list = have if isinstance(have, list) else [have]
        have_norm = {str(v).lower() for v in have_list}
        if not any(str(v).lower() in have_norm for v in values):
            return False
    return True


def fill_missing_region_meta(db: Database, *, tenant_id: str, user_id: str, video_id: str,
                             camera_id: str = "", site_id: str = "") -> int:
    """只补该视频 active 记录里**空**的 camera_id/site_id（055 FR-027 历史回填）。

    不覆盖已有非空值、不动向量与代际；与 videos 行全量同步走
    `scripts/reindex_library.py`（`upsert_record` 冲突时更新全部列）。
    返回实际补齐的记录×字段数。
    """
    filled = 0
    for column, value in (("camera_id", str(camera_id or "")), ("site_id", str(site_id or ""))):
        if not value:
            continue
        with db.tx() as cur:
            cur.execute(
                f"UPDATE index_records SET {column} = ?, updated_at = ?"
                " WHERE tenant_id = ? AND user_id = ? AND video_id = ?"
                f" AND status = 'active' AND {column} = ''",
                (value, _now(), tenant_id, user_id, video_id),
            )
            filled += int(cur.rowcount or 0)
    return filled


def write_search_audit(db: Database, *, query_id: str, tenant_id: str, user_id: str,
                       modality: str, query_len: int, filters: dict, hits: int,
                       took_ms: float, degraded: bool, degraded_reason: str) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO search_audit (id, tenant_id, user_id, modality, query_len, filters_json,"
            " hits, took_ms, degraded, degraded_reason, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (query_id, tenant_id, user_id, modality, int(query_len),
             json.dumps(filters or {}, ensure_ascii=False)[:2000], int(hits),
             float(took_ms), 1 if degraded else 0, str(degraded_reason or "")[:500], _now()),
        )


def index_counts(db: Database, *, tenant_id: str, user_id: str, task_id: str) -> dict:
    outbox = db.one(
        "SELECT * FROM index_outbox WHERE tenant_id = ? AND task_id = ? AND kind = 'task'",
        (tenant_id, task_id),
    )
    payload: dict = {}
    status = "missing"
    last_error = ""
    if outbox:
        row = _row(outbox)
        status = str(row.get("status") or "")
        last_error = str(row.get("last_error") or "")
        try:
            payload = json.loads(row.get("payload_json") or "{}")
        except (TypeError, ValueError):
            payload = {}

    expected = payload.get("expected") or {}
    counts = db.query(
        "SELECT content_type, COUNT(*) AS n FROM index_records"
        " WHERE tenant_id = ? AND user_id = ? AND task_id = ? AND status = 'active'"
        " GROUP BY content_type",
        (tenant_id, user_id, task_id),
    )
    indexed = {str(_row(r)["content_type"]): int(_row(r)["n"]) for r in counts}
    pending = 1 if status in ("pending", "running") else 0
    failed = 1 if status == "failed" else 0
    expected_events = int(expected.get("events") or 0)
    expected_reports = int(expected.get("report_chunks") or 0)
    expected_frames = int(expected.get("frames") or 0)
    indexed_events = int(indexed.get("event") or 0)
    indexed_reports = int(indexed.get("report_chunk") or 0)
    indexed_frames = int(indexed.get("frame") or 0)
    complete = (
        status == "done"
        and pending == 0
        and failed == 0
        and indexed_events >= expected_events
        and indexed_reports >= expected_reports
        and indexed_frames >= expected_frames
    )
    return {
        "task_id": task_id,
        "expected": {"events": expected_events, "frames": expected_frames,
                     "report_chunks": expected_reports},
        "indexed": {"events": indexed_events, "frames": indexed_frames,
                    "report_chunks": indexed_reports},
        "pending": {"events": max(0, expected_events - indexed_events) if pending else 0,
                    "frames": max(0, expected_frames - indexed_frames) if pending else 0,
                    "report_chunks": max(0, expected_reports - indexed_reports) if pending else 0},
        "failed": ({"events": expected_events, "frames": expected_frames,
                    "report_chunks": expected_reports}
                   if status == "failed" else {"events": 0, "frames": 0, "report_chunks": 0}),
        "status": status,
        "last_error": last_error or None,
        "complete": complete,
        "indexed_at": freshness(db, tenant_id)["indexed_at"],
    }


def video_index_counts(db: Database, *, tenant_id: str, user_id: str, video_id: str) -> dict:
    outbox = get_video_outbox(db, tenant_id=tenant_id, video_id=video_id)
    payload: dict = {}
    status = "missing"
    last_error = ""
    if outbox:
        status = str(outbox.get("status") or "")
        last_error = str(outbox.get("last_error") or "")
        try:
            payload = json.loads(outbox.get("payload_json") or "{}")
        except (TypeError, ValueError):
            payload = {}
    expected = payload.get("expected") or {}
    counts = db.query(
        "SELECT content_type, COUNT(*) AS n FROM index_records"
        " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND status = 'active'"
        " GROUP BY content_type",
        (tenant_id, user_id, video_id),
    )
    indexed = {str(_row(r)["content_type"]): int(_row(r)["n"]) for r in counts}
    expected_frames = int(expected.get("frames") or 0)
    indexed_frames = int(indexed.get("frame") or 0)
    pending = 1 if status in ("pending", "running") else 0
    failed = 1 if status == "failed" else 0
    complete = (
        status == "done"
        and pending == 0
        and failed == 0
        and expected_frames > 0
        and indexed_frames >= expected_frames
    )
    return {
        "video_id": video_id,
        "expected": {"frames": expected_frames},
        "indexed": {"frames": indexed_frames},
        "pending": {"frames": max(0, expected_frames - indexed_frames) if pending else 0},
        "failed": {"frames": expected_frames if status == "failed" else 0},
        "status": status,
        "last_error": last_error or None,
        "complete": complete,
        "sample_fps": payload.get("sample_fps"),
        "duration_s": payload.get("duration_s"),
        "embedder": payload.get("embedder"),
        "semantic": bool(payload.get("semantic")),
        "indexed_at": freshness(db, tenant_id)["indexed_at"],
    }


def freshness(db: Database, tenant_id: str) -> dict:
    generation = active_generation(db, tenant_id)
    pending = db.one(
        "SELECT COUNT(*) AS n FROM index_outbox WHERE tenant_id = ?"
        " AND status IN ('pending','running','failed')",
        (tenant_id,),
    )
    pending_count = int(_row(pending).get("n") or 0)
    last = db.one(
        "SELECT MAX(updated_at) AS ts FROM index_records WHERE tenant_id = ? AND status = 'active'",
        (tenant_id,),
    )
    indexed_at = str(_row(last).get("ts") or "") or _now()
    parsed = _parse_iso(indexed_at)
    lag = 0.0
    if parsed:
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        lag = max(0.0, (datetime.now(timezone.utc) - parsed).total_seconds())
    return {
        "indexed_at": indexed_at,
        "lag_s": round(lag, 1),
        "pending_count": pending_count,
        "generation": int((generation or {}).get("generation_no") or 1),
        "rebuilding": False,
    }


def new_query_id() -> str:
    return str(uuid.uuid4())


def monotonic_ms() -> float:
    return time.perf_counter() * 1000.0
