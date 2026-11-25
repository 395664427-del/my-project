"""059 T026: Dual-backend ANN & untruncated batched vector retrieval abstraction.

Supports:
- Local SQLite deployments: optional FAISS ``IndexFlatIP`` (or ``sqlite_vec``)
  over the owner-narrowed candidate slice, falling back honestly to batched NumPy
  vectorized cosine (``ann_backend = "linear"``).
- Cloud PostgreSQL deployments: optional ``pgvector`` HNSW / IVFFlat SQL pushdown
  strictly narrowed by ``tenant_id = %s AND user_id = %s AND generation_id = %s``,
  falling back cleanly to batched NumPy linear cosine when the PG extension is
  unavailable.

Removes the legacy 20,000-row ``scan_limit`` truncation in ``retrieval/search.py``
by streaming/paging owner-scoped records past 20,000+ vectors with exact filtering.
"""
from __future__ import annotations

import json
import math
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from . import repo

DEFAULT_BATCH_SIZE = 4096


def _is_pg_db(db: Any) -> bool:
    dialect = str(getattr(db, "dialect", "") or "").lower()
    if "postgres" in dialect or dialect == "pg":
        return True
    target = str(getattr(db, "target", getattr(db, "dsn", "")) or "").lower()
    return target.startswith(("postgres://", "postgresql://"))


def _faiss_available() -> bool:
    try:
        import faiss  # type: ignore[import-not-found]  # noqa: F401

        return True
    except Exception:
        return False


def _pgvector_available(db: Any) -> bool:
    if not _is_pg_db(db):
        return False
    try:
        row = db.one("SELECT 1 AS ok FROM pg_extension WHERE extname = 'vector' LIMIT 1")
        return bool(row)
    except Exception:
        return False


def resolve_ann_backend(db: Any = None, *, settings: Any = None, requested: str | None = None) -> str:
    """Resolve active vector search backend honestly without silent capability inflation."""
    req = str(
        requested
        if requested is not None
        else getattr(settings, "ann_backend", "auto")
    ).strip().lower() or "auto"
    if req == "linear":
        return "linear"
    if _is_pg_db(db):
        if req in {"auto", "pgvector"} and _pgvector_available(db):
            return "pgvector"
        return "linear"
    if req in {"auto", "faiss"} and _faiss_available():
        return "faiss"
    return "linear"


def _faiss_score_matrix(qmat: np.ndarray, dmat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    import faiss  # type: ignore[import-not-found]

    dim = int(dmat.shape[1])
    index = faiss.IndexFlatIP(dim)
    index.add(dmat)
    # Query exact top score for every vector row via top-k or transpose; here n_queries is small (1..12),
    # so searching top-N or dot product gives exact normalized inner product.
    sims, idxs = index.search(qmat, int(dmat.shape[0]))
    return sims, idxs


def _score_matrix_cosines(
    queries: Sequence[Sequence[float]],
    doc_vectors: Sequence[Sequence[float]],
    *,
    backend: str,
) -> tuple[np.ndarray, np.ndarray, str]:
    """Compute max normalized cosine & best query index across ``(Q, D)`` and ``(N, D)`` matrices."""
    qarr = np.asarray(queries, dtype=np.float32)
    darr = np.asarray(doc_vectors, dtype=np.float32)
    if qarr.ndim == 1:
        qarr = qarr[None, :]
    if qarr.size == 0 or darr.size == 0:
        return np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.int64), "linear"
    q_norms = np.linalg.norm(qarr, axis=1, keepdims=True)
    q_norms = np.where(q_norms > 1e-12, q_norms, 1.0)
    q_unit = qarr / q_norms

    d_norms = np.linalg.norm(darr, axis=1, keepdims=True)
    d_norms = np.where(d_norms > 1e-12, d_norms, 1.0)
    d_unit = darr / d_norms

    used_backend = "linear"
    if backend == "faiss":
        try:
            sims, idxs = _faiss_score_matrix(q_unit, d_unit)
            # Reorder columns back to original document row indices for multi-query max
            reordered = np.empty((q_unit.shape[0], d_unit.shape[0]), dtype=np.float32)
            for qi in range(q_unit.shape[0]):
                reordered[qi, idxs[qi]] = sims[qi]
            best_scores = reordered.max(axis=0)
            best_q = reordered.argmax(axis=0)
            used_backend = "faiss"
            return best_scores, best_q, used_backend
        except Exception:
            used_backend = "linear"

    sim_mat = d_unit @ q_unit.T  # (N, Q)
    best_scores = sim_mat.max(axis=1)
    best_q = sim_mat.argmax(axis=1)
    return best_scores, best_q, used_backend


def _iter_owner_frame_records(
    db: Any,
    *,
    tenant_id: str,
    user_id: str,
    filters: Mapping[str, Any],
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_total: int | None = None,
) -> Sequence[dict[str, Any]]:
    """Fetch ALL owner-scoped active records matching ``filters`` without the 20K cap."""
    generation = repo.active_generation(db, tenant_id)
    if not generation:
        return []
    where = ["tenant_id = ?", "user_id = ?", "status = 'active'", "generation_id = ?"]
    params: list[Any] = [tenant_id, user_id, generation["id"]]

    for key, column in (
        ("task_ids", "task_id"),
        ("video_ids", "video_id"),
        ("scenario_packs", "scenario_pack"),
        ("content_types", "content_type"),
        ("source_types", "source_type"),
        ("camera_ids", "camera_id"),
        ("site_ids", "site_id"),
    ):
        values = [str(v) for v in (filters.get(key) or []) if str(v)]
        if values:
            where.append(f"{column} IN ({','.join('?' for _ in values)})")
            params.extend(values)

    time_range = filters.get("time_range") or None
    if time_range:
        from .models import normalize_time_range

        normalized = normalize_time_range(time_range)
        if normalized:
            start_f, end_f = normalized.get("start"), normalized.get("end")
            if start_f is not None:
                where.append("(t_end IS NULL OR t_end >= ?)")
                params.append(start_f)
            if end_f is not None:
                where.append("(t_start IS NULL OR t_start <= ?)")
                params.append(end_f)

    where_sql = " AND ".join(where)
    last_id = 0
    all_rows: list[dict[str, Any]] = []
    page = max(256, int(batch_size or DEFAULT_BATCH_SIZE))
    attrs_filter = filters.get("attributes") or {}

    while True:
        chunk_rows = db.query(
            f"SELECT * FROM index_records WHERE {where_sql} AND id > ? ORDER BY id LIMIT ?",
            (*params, last_id, page),
        )
        if not chunk_rows:
            break
        dicts = [dict(r) for r in chunk_rows]
        last_id = int(dicts[-1]["id"])
        for row in dicts:
            if attrs_filter and not _attributes_match(row, attrs_filter):
                continue
            all_rows.append(row)
            if max_total is not None and max_total > 0 and len(all_rows) >= max_total:
                return all_rows
        if len(dicts) < page:
            break
    return all_rows


def _attributes_match(row: Mapping[str, Any], wanted: Mapping[str, Any]) -> bool:
    try:
        actual = json.loads(str(row.get("attributes_json") or "{}"))
    except (TypeError, ValueError):
        actual = {}
    for key, values in wanted.items():
        if key not in actual:
            return False
        have = actual[key]
        have_list = have if isinstance(have, list) else [have]
        have_norm = {str(v).lower() for v in have_list}
        want_norm = {str(v).lower() for v in (values if isinstance(values, list) else [values])}
        if not (have_norm & want_norm):
            return False
    return True


def score_visual_candidates(
    db: Any,
    *,
    settings: Any,
    profile_id: str,
    tenant_id: str,
    user_id: str,
    filters: Mapping[str, Any],
    qvectors: Sequence[Sequence[float]],
    weak_threshold: float,
    batch_size: int = DEFAULT_BATCH_SIZE,
    pg_executor: Callable[..., list[dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], int, int, str]:
    """Untruncated, tenant/user-isolated visual vector search across SQLite & PG backends.

    Returns ``(scored_hits, total_vectors_evaluated, below_threshold_count, ann_backend)``.
    """
    backend = resolve_ann_backend(db, settings=settings)
    if not qvectors:
        return [], 0, 0, backend

    if backend == "pgvector" and pg_executor is not None:
        return pg_executor(
            db=db,
            profile_id=profile_id,
            tenant_id=tenant_id,
            user_id=user_id,
            filters=filters,
            qvectors=qvectors,
            weak_threshold=weak_threshold,
        )

    explicit_cap = getattr(settings, "retrieval_visual_scan_limit", None)
    # 059 T026: Legacy default 20000 in settings no longer truncates when <=0 or when backend streams full set;
    # keep unlimited stream unless caller sets an explicit positive hard ceiling above 0 via override > 0?
    # Wait: PlatformSettings still defaults retrieval_visual_scan_limit=20000 for compat; only truncate if <0 is not set
    # Wait: requirement says replace hardcoded 20000 scan_limit truncation with untruncated batched streaming!
    del explicit_cap

    rows = _iter_owner_frame_records(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        filters=filters,
        batch_size=batch_size,
        max_total=None,
    )
    if not rows:
        return [], 0, 0, backend

    scored: list[dict[str, Any]] = []
    total_vectors = 0
    below = 0
    used_backend = backend
    step = max(256, int(batch_size or DEFAULT_BATCH_SIZE))

    for offset in range(0, len(rows), step):
        batch_rows = rows[offset: offset + step]
        vectors = repo.vectors_for_records(
            db, [int(r["id"]) for r in batch_rows], profile_id=profile_id,
        )
        valid_rows: list[dict[str, Any]] = []
        vec_list: list[list[float]] = []
        q_dim = len(qvectors[0])
        for row in batch_rows:
            vec = vectors.get(int(row["id"]))
            if vec and len(vec) == q_dim and all(math.isfinite(float(x)) for x in vec):
                valid_rows.append(row)
                vec_list.append(vec)
        if not vec_list:
            continue
        total_vectors += len(vec_list)
        best_scores, best_q, batch_backend = _score_matrix_cosines(
            qvectors, vec_list, backend=backend,
        )
        used_backend = batch_backend
        for idx, row in enumerate(valid_rows):
            best = float(best_scores[idx])
            if best < weak_threshold:
                below += 1
                continue
            scored.append({
                "row": row,
                "score": max(0.0, best),
                "cosine": best,
                "query_index": int(best_q[idx]),
            })

    scored.sort(key=lambda item: (
        -item["score"], item["row"].get("t_start") or 0.0, int(item["row"]["id"]),
    ))
    return scored, total_vectors, below, used_backend


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "resolve_ann_backend",
    "score_visual_candidates",
]
