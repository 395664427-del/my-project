"""检索空间视图的数据面（spec 010）。

两件事：
1. **离线**把某个属主的向量投影到二维并落库——投影只服务展示，坐标绝不参与评分；
2. **在线**按与检索完全相同的查询编码给每个已投影记录打分，供前端点亮。

投影与「编码器代际 + 索引代际」绑定；两者任一变化即视为过期，宁可拒绝渲染也不混画。
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone

import numpy as np

from ..platform.db import Database
from . import repo
from .errors import RetrievalError

PROJECTION_ALGO = "pca64_tsne2_v1"
PCA_ONLY_ALGO = "pca2_v1"
MIN_POINTS = 4
DEFAULT_MAX_POINTS = 20000
# 单次构建最多载入的记录数：保护内存，同时远高于当前规模（5k）。
SCAN_CAP = 200_000
CLUSTER_COUNT = 12
# 前端按这五个码着色与计数：帧/分析关键帧分开，事件与报告段落各占一色，4 = 语音（当前恒为 0 条）。
CONTENT_TYPE_CODES = {"frame": 0, "event": 2, "report_chunk": 3}


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _type_code(row: dict) -> int:
    if str(row.get("content_type") or "") == "frame":
        return 1 if str(row.get("source_type") or "") == "analysis" else 0
    return CONTENT_TYPE_CODES.get(str(row.get("content_type") or ""), 4)


def _label(row: dict) -> str:
    """点云的悬浮与簇名：帧用视频名，事件/报告用自身标题。

    保留「中文 · English」的完整形式，由前端按界面语言取其中一段。
    """
    return str(row.get("title_zh") or row.get("title_en") or "").strip() or "未命名"


def _normalize(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.maximum(norms, 1e-9)


def _pca2(matrix: np.ndarray) -> np.ndarray:
    """无 sklearn 时的确定性退化：取前两个主成分。"""
    centered = matrix - matrix.mean(axis=0, keepdims=True)
    u, s, _ = np.linalg.svd(centered, full_matrices=False)
    return (u[:, :2] * s[:2]).astype(np.float32)


def project(matrix: np.ndarray, *, seed: int = 7) -> tuple[np.ndarray, str]:
    """PCA 降噪后 t-SNE 到二维；缺 scikit-learn 时退化为线性 PCA 并如实返回算法名。"""
    normalized = _normalize(matrix.astype(np.float32))
    try:
        from sklearn.decomposition import PCA
        from sklearn.manifold import TSNE
    except ImportError:
        return _pca2(normalized), PCA_ONLY_ALGO
    components = int(min(64, normalized.shape[0] - 1, normalized.shape[1]))
    reduced = PCA(n_components=components, random_state=seed).fit_transform(normalized)
    perplexity = float(min(40.0, max(5.0, (len(reduced) - 1) / 3.0)))
    coords = TSNE(
        n_components=2,
        perplexity=perplexity,
        learning_rate="auto",
        init="pca",
        random_state=seed,
        max_iter=1000,
    ).fit_transform(reduced)
    return np.asarray(coords, dtype=np.float32), PROJECTION_ALGO


def cluster_labels(coords: np.ndarray, labels: list[str]) -> list[dict]:
    try:
        from sklearn.cluster import KMeans
    except ImportError:
        return []
    k = int(min(CLUSTER_COUNT, max(2, len(coords) // 40)))
    if len(coords) < k * 4:
        return []
    assigned = KMeans(n_clusters=k, n_init=10, random_state=7).fit(coords).labels_
    out: list[dict] = []
    for index in range(k):
        mask = assigned == index
        if int(mask.sum()) < max(10, len(coords) // 200):
            continue
        counter = Counter(labels[i] for i in np.flatnonzero(mask))
        name, count = counter.most_common(1)[0]
        out.append({
            "x": round(float(np.median(coords[mask, 0])), 4),
            "y": round(float(np.median(coords[mask, 1])), 4),
            "label": name[:48],
            "n": int(mask.sum()),
            "share": round(count / int(mask.sum()), 2),
        })
    return out


def _projectable_count(db: Database, *, generation_id: str, tenant_id: str,
                       user_id: str, profile_id: str) -> int:
    """该属主在当前代际下、确有当前 profile 向量的记录数。

    不能用"取回的条数"当总数：那样一旦超过取数上限，抽样比例与
    `source_count` 都会说谎（5,000 人的库会自称 2,000）。
    """
    row = db.one(
        "SELECT COUNT(*) AS n FROM index_records r"
        " JOIN index_vectors v ON v.record_id = r.id AND v.profile_id = ?"
        " WHERE r.tenant_id = ? AND r.user_id = ? AND r.status = 'active'"
        "   AND r.generation_id = ?",
        (profile_id, tenant_id, user_id, generation_id),
    )
    return int((dict(row) if row else {}).get("n") or 0)


def build(db: Database, *, tenant_id: str, user_id: str, profile_id: str,
          max_points: int = DEFAULT_MAX_POINTS, seed: int = 7) -> dict:
    """为一个属主构建投影快照；不写库，返回待落库的字典。"""
    generation = repo.active_generation(db, tenant_id)
    if not generation:
        raise RetrievalError("projection_unavailable", 409, "index_generation_missing")
    total = _projectable_count(
        db, generation_id=str(generation["id"]), tenant_id=tenant_id,
        user_id=user_id, profile_id=profile_id,
    )
    if total < MIN_POINTS:
        raise RetrievalError("projection_unavailable", 409, "not_enough_records")
    rows = repo.list_records(
        db, tenant_id=tenant_id, user_id=user_id, limit=min(total, SCAN_CAP)
    )
    vectors = repo.vectors_for_records(
        db, [int(row["id"]) for row in rows], profile_id=profile_id
    )
    items = [(row, vectors[int(row["id"])]) for row in rows if int(row["id"]) in vectors]
    if len(items) < MIN_POINTS:
        raise RetrievalError("projection_unavailable", 409, "not_enough_records")

    sampled = False
    if len(items) > max_points:
        step = int(np.ceil(len(items) / max_points))
        items = items[::step]
        sampled = True

    matrix = np.asarray([vector for _, vector in items], dtype=np.float32)
    coords, algo = project(matrix, seed=seed)
    labels = [_label(row) for row, _ in items]
    points = [
        {
            "record_id": int(row["id"]),
            "x": round(float(coords[index, 0]), 4),
            "y": round(float(coords[index, 1]), 4),
            "content_type": str(row.get("content_type") or ""),
            "content_type_code": _type_code(row),
            "t_start": float(row["t_start"]) if isinstance(row.get("t_start"), (int, float)) else None,
            "video_id": str(row.get("video_id") or ""),
            "title": _label(row),
        }
        for index, (row, _) in enumerate(items)
    ]
    return {
        "profile_id": profile_id,
        "generation_id": str(generation["id"]),
        "algo": algo,
        "params": {"seed": seed, "max_points": max_points, "clusters": CLUSTER_COUNT},
        "point_count": len(points),
        "sampled": sampled,
        "source_count": total,
        "clusters": cluster_labels(coords, labels),
        "points": points,
        "created_at": _now(),
    }


def save(db: Database, snapshot: dict, *, tenant_id: str, user_id: str) -> str:
    projection_id = f"proj_{tenant_id[-6:]}_{snapshot['profile_id'][:8]}_{snapshot['generation_id'][-8:]}"
    payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
    with db.tx() as cur:
        cur.execute(
            "DELETE FROM space_projections WHERE tenant_id = ? AND user_id = ? AND profile_id = ?",
            (tenant_id, user_id, snapshot["profile_id"]),
        )
        cur.execute(
            "INSERT INTO space_projections"
            " (id, tenant_id, user_id, profile_id, generation_id, algo, point_count, sampled,"
            "  payload_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                projection_id, tenant_id, user_id, snapshot["profile_id"],
                snapshot["generation_id"], snapshot["algo"], int(snapshot["point_count"]),
                1 if snapshot["sampled"] else 0, payload, snapshot["created_at"],
            ),
        )
    return projection_id


def load(db: Database, *, tenant_id: str, user_id: str, profile_id: str) -> dict | None:
    row = db.one(
        "SELECT id, payload_json FROM space_projections"
        " WHERE tenant_id = ? AND user_id = ? AND profile_id = ?",
        (tenant_id, user_id, profile_id),
    )
    if not row:
        return None
    item = dict(row)
    try:
        snapshot = json.loads(item.get("payload_json") or "{}")
    except (TypeError, ValueError):
        return None
    snapshot["projection_id"] = str(item.get("id") or "")
    return snapshot


def view(db: Database, *, tenant_id: str, user_id: str, profile_id: str) -> dict:
    """GET /api/index/space 的响应体：状态、点、簇；过期不渲染旧图。"""
    generation = repo.active_generation(db, tenant_id)
    if not generation:
        return {"status": "missing", "reason": "index_generation_missing",
                "remediation": "先入库并建立检索索引"}
    snapshot = load(db, tenant_id=tenant_id, user_id=user_id, profile_id=profile_id)
    if not snapshot:
        return {
            "status": "missing",
            "reason": "projection_missing",
            "profile_id": profile_id,
            "generation_id": str(generation["id"]),
            "remediation": "运行 scripts/build_space_projection.py 生成投影",
        }
    if snapshot.get("generation_id") != str(generation["id"]):
        return {
            "status": "stale",
            "reason": "projection_stale",
            "profile_id": profile_id,
            "generation_id": str(generation["id"]),
            "projection_generation_id": snapshot.get("generation_id"),
            "remediation": "索引已重建，运行 scripts/build_space_projection.py 刷新投影",
        }
    points = snapshot.get("points") or []
    titles: list[str] = []
    title_index: dict[str, int] = {}
    videos: list[str] = []
    video_index: dict[str, int] = {}
    packed = []
    for point in points:
        title = str(point.get("title") or "")
        if title not in title_index:
            title_index[title] = len(titles)
            titles.append(title)
        video_id = str(point.get("video_id") or "")
        if video_id not in video_index:
            video_index[video_id] = len(videos)
            videos.append(video_id)
        packed.append([
            int(point["record_id"]),
            point["x"],
            point["y"],
            int(point.get("content_type_code")
                if point.get("content_type_code") is not None
                else CONTENT_TYPE_CODES.get(str(point.get("content_type") or ""), 4)),
            point.get("t_start") or 0.0,
            video_index[video_id],
            title_index[title],
        ])
    return {
        "status": "ok",
        "projection": {
            "id": snapshot.get("projection_id"),
            "algo": snapshot.get("algo"),
            "profile_id": snapshot.get("profile_id"),
            "generation_id": snapshot.get("generation_id"),
            "created_at": snapshot.get("created_at"),
            "point_count": snapshot.get("point_count"),
            "sampled": bool(snapshot.get("sampled")),
            "source_count": snapshot.get("source_count"),
            "params": snapshot.get("params") or {},
        },
        "points": packed,
        "titles": titles,
        "videos": videos,
        "clusters": snapshot.get("clusters") or [],
    }


def _stats(values: list[float]) -> dict:
    if not values:
        return {"max": 0.0, "p90": 0.0, "margin": 0.0, "count": 0}
    ordered = np.sort(np.asarray(values, dtype=np.float32))
    p90 = float(ordered[int(len(ordered) * 0.9)])
    top = float(ordered[-1])
    return {
        "max": round(top, 4),
        "p90": round(p90, 4),
        "margin": round(top - p90, 4),
        "count": int(len(ordered)),
    }


def score(snapshot: dict, qvectors: list[list[float]]) -> dict:
    """给投影里的每条记录打分（与检索同源：查询向量对记录向量的最大余弦）。

    用矩阵乘而不是逐条 Python 余弦：5,000 条 × 16 个查询帧在纯 Python 里要 3 秒，
    而空间视图本身不该给检索再加一份开销。
    """
    points = snapshot.get("points") or []
    vectors = snapshot.get("_vectors") or {}
    record_ids: list[int] = []
    rows: list[list[float]] = []
    for point in points:
        record_id = int(point["record_id"])
        vector = vectors.get(record_id)
        if not vector:
            continue
        record_ids.append(record_id)
        rows.append(vector)

    if not record_ids or not qvectors:
        return {"scores": [], "anchor": None, "stats": _stats([])}

    matrix = np.asarray(rows, dtype=np.float32)
    queries = np.asarray(qvectors, dtype=np.float32)
    matrix = matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)
    queries = queries / np.maximum(np.linalg.norm(queries, axis=1, keepdims=True), 1e-9)
    best = (matrix @ queries.T).max(axis=1)

    scores = [
        [record_id, int(round(max(0.0, float(value)) * 100))]
        for record_id, value in zip(record_ids, best, strict=True)
    ]
    ranked = sorted(scores, key=lambda item: -item[1])[:30]
    coords = {int(point["record_id"]): (float(point["x"]), float(point["y"])) for point in points}
    weights = [(max(0.0, score / 100 - 0.35) ** 3, coords[record_id])
               for record_id, score in ranked if record_id in coords]
    total = sum(weight for weight, _ in weights)
    if total <= 0:
        anchor = None
    else:
        anchor = [
            round(sum(weight * xy[0] for weight, xy in weights) / total, 4),
            round(sum(weight * xy[1] for weight, xy in weights) / total, 4),
        ]
    return {
        "scores": scores,
        "anchor": anchor,
        "stats": _stats([item[1] / 100 for item in scores]),
    }


def attach_vectors(db: Database, snapshot: dict, profile_id: str) -> dict:
    """给快照挂上向量（仅供本次打分，不落库、不出响应）。"""
    record_ids = [int(point["record_id"]) for point in snapshot.get("points") or []]
    snapshot["_vectors"] = repo.vectors_for_records(db, record_ids, profile_id=profile_id)
    return snapshot
