"""检索空间视图的规模路径（spec 010 · T039）。

抽样的正确性用 120 条 / `max_points=50` 就能验完（分支与步长公式与规模无关）；
真正的 20,000 条路径单独放一个 opt-in 的慢测试——它要跑一次 t-SNE，
不适合每次 CI。需要时：

    PANOPTES_SLOW_TESTS=1 pytest tests/integration/test_space_scale.py -q
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

import numpy as np
import pytest

from panoptes.platform import repo as platform_repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from panoptes.retrieval import repo, space

REPO = Path(__file__).resolve().parents[2]
PROFILE = "fake_space_v1"
SLOW = os.environ.get("PANOPTES_SLOW_TESTS") == "1"
NOW = "2026-10-23T00:00:00+07:00"


def _db(tmp_path: Path) -> Database:
    settings = PlatformSettings(
        var_dir=tmp_path / "var", repo_root=REPO, task_concurrency=1,
        embedded_worker=False, retrieval_embedder="stub",
    )
    settings.ensure_dirs()
    return Database(settings.db_target)


def _seed(db: Database, tenant_id: str, user_id: str, count: int, dim: int = 8) -> None:
    """写入 count 条记录与向量；维度取小值，规模测试关心的是行数与分支。"""
    generation = repo.ensure_generation(
        db, tenant_id=tenant_id, user_id=user_id, profile_id=PROFILE
    )
    rng = np.random.default_rng(7)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    with db.tx() as cur:
        for index in range(count):
            cur.execute(
                "INSERT INTO index_records (generation_id, tenant_id, user_id, source_id,"
                " content_type, source_type, title_zh, video_id, t_start, status,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (generation["id"], tenant_id, user_id, f"scale_{index}", "frame", "ingest",
                 f"场景 {index % 17} · scene", f"v_{index // 40}", float(index % 60),
                 "active", NOW, NOW),
            )
            record_id = int(cur.lastrowid)
            cur.execute(
                "INSERT INTO index_vectors (record_id, profile_id, vector_json, norm, created_at)"
                " VALUES (?,?,?,?,?)",
                (record_id, PROFILE,
                 json.dumps([round(float(value), 5) for value in vectors[index]]), 1.0, NOW),
            )


@pytest.fixture()
def owner(tmp_path: Path):
    db = _db(tmp_path)
    tenant = platform_repo.create_tenant(db, "space-scale")
    user = platform_repo.create_user(
        db, tenant_id=tenant["id"], username="scale", password="Passw0rd-123"
    )
    return db, tenant["id"], user["id"]


def test_sampling_kicks_in_at_the_configured_limit(owner):
    db, tenant_id, user_id = owner
    _seed(db, tenant_id, user_id, 120)
    snapshot = space.build(
        db, tenant_id=tenant_id, user_id=user_id, profile_id=PROFILE, max_points=50
    )
    assert snapshot["sampled"] is True
    assert snapshot["source_count"] == 120
    assert snapshot["point_count"] == len(snapshot["points"]) <= 50
    # 步长是 ceil(120/50)=3，确定性抽样：点数与 120/3 对齐
    assert snapshot["point_count"] == math.ceil(120 / 3)
    assert all(np.isfinite(point["x"]) and np.isfinite(point["y"])
               for point in snapshot["points"])

    again = space.build(
        db, tenant_id=tenant_id, user_id=user_id, profile_id=PROFILE, max_points=50
    )
    assert [(p["record_id"]) for p in snapshot["points"]] == [
        p["record_id"] for p in again["points"]
    ]


def test_no_sampling_under_the_limit(owner):
    db, tenant_id, user_id = owner
    _seed(db, tenant_id, user_id, 40)
    snapshot = space.build(
        db, tenant_id=tenant_id, user_id=user_id, profile_id=PROFILE, max_points=50
    )
    assert snapshot["sampled"] is False
    assert snapshot["point_count"] == snapshot["source_count"] == 40


@pytest.mark.skipif(not SLOW, reason="需要 PANOPTES_SLOW_TESTS=1（跑一次 20k 的 t-SNE）")
def test_twenty_thousand_records(owner):
    db, tenant_id, user_id = owner
    total = 20_100
    _seed(db, tenant_id, user_id, total)
    snapshot = space.build(
        db, tenant_id=tenant_id, user_id=user_id, profile_id=PROFILE, max_points=20_000
    )
    assert snapshot["sampled"] is True
    assert snapshot["source_count"] == total
    assert snapshot["point_count"] == len(snapshot["points"]) <= 20_000
    stride = math.ceil(total / 20_000)
    assert stride == 2
    assert snapshot["point_count"] == math.ceil(total / stride)
    assert snapshot["algo"] in {"pca64_tsne2_v1", "pca2_v1"}
    assert len(snapshot["clusters"]) <= 12
