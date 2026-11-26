"""检索空间视图的数据面单测：投影落库、状态机、租户隔离、点亮归一。

不加载真实模型：直接写 index_records / index_vectors 后验证空间模块，
保证业务逻辑与模型精度解耦（与 test_visual.py 的假编码器同一思路）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.platform import repo as platform_repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from panoptes.retrieval import repo, space

REPO = Path(__file__).resolve().parents[3]
PROFILE = "fake_space_v1"


def _settings(tmp_path: Path) -> PlatformSettings:
    settings = PlatformSettings(
        var_dir=tmp_path / "var", repo_root=REPO, task_concurrency=1,
        embedded_worker=False, retrieval_embedder="stub",
    )
    settings.ensure_dirs()
    return settings


def _seed(db: Database, tenant_id: str, user_id: str, vectors: list[list[float]],
          *, titles: list[str] | None = None) -> str:
    generation = repo.ensure_generation(
        db, tenant_id=tenant_id, user_id=user_id, profile_id=PROFILE
    )
    titles = titles or [f"场景 {index} · scene" for index in range(len(vectors))]
    with db.tx() as cur:
        for index, vector in enumerate(vectors):
            cur.execute(
                "INSERT INTO index_records (generation_id, tenant_id, user_id, source_id,"
                " content_type, source_type, title_zh, video_id, t_start, status,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (generation["id"], tenant_id, user_id, f"src_{index}", "frame", "ingest",
                 titles[index], f"v_{index // 3}", float(index), "active",
                 "2026-10-23T00:00:00+07:00", "2026-10-23T00:00:00+07:00"),
            )
            record_id = int(cur.lastrowid)
            cur.execute(
                "INSERT INTO index_vectors (record_id, profile_id, vector_json, norm, created_at)"
                " VALUES (?,?,?,?,?)",
                (record_id, PROFILE, str(vector).replace("'", '"'), 1.0,
                 "2026-10-23T00:00:00+07:00"),
            )
    return str(generation["id"])


@pytest.fixture()
def seeded(tmp_path: Path):
    settings = _settings(tmp_path)
    db = Database(settings.db_target)
    tenant = platform_repo.create_tenant(db, "space-test")
    user = platform_repo.create_user(
        db, tenant_id=tenant["id"], username="space", password="Passw0rd-123"
    )
    other = platform_repo.create_user(
        db, tenant_id=tenant["id"], username="other", password="Passw0rd-123"
    )
    vectors = [
        [1.0, 0.0, 0.0, 0.0], [0.98, 0.1, 0.0, 0.0], [0.96, 0.12, 0.0, 0.0],
        [0.0, 1.0, 0.0, 0.0], [0.05, 0.99, 0.0, 0.0], [0.0, 0.97, 0.1, 0.0],
        [0.0, 0.0, 1.0, 0.0], [0.0, 0.1, 0.95, 0.0], [0.0, 0.0, 0.93, 0.1],
        [0.0, 0.0, 0.0, 1.0], [0.1, 0.0, 0.0, 0.97], [0.0, 0.1, 0.0, 0.95],
    ]
    generation_id = _seed(db, tenant["id"], user["id"], vectors)
    return db, settings, tenant, user, other, generation_id, vectors


def test_build_projects_every_record(seeded):
    db, _settings, tenant, user, _other, generation_id, vectors = seeded
    snapshot = space.build(
        db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE
    )
    assert snapshot["point_count"] == len(vectors)
    assert snapshot["generation_id"] == generation_id
    assert snapshot["algo"].startswith(("pca64_tsne2", "pca2"))
    assert len({(point["x"], point["y"]) for point in snapshot["points"]}) > 1
    assert all(point["title"].startswith("场景") for point in snapshot["points"])


def test_view_reports_missing_before_build(seeded):
    db, _settings, tenant, user, _other, _generation, _vectors = seeded
    result = space.view(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    assert result["status"] == "missing"
    assert result["reason"] == "projection_missing"
    assert "build_space_projection" in result["remediation"]


def test_view_packs_points_and_titles(seeded):
    db, _settings, tenant, user, _other, _generation, vectors = seeded
    snapshot = space.build(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    projection_id = space.save(db, snapshot, tenant_id=tenant["id"], user_id=user["id"])
    result = space.view(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    assert result["status"] == "ok"
    assert result["projection"]["id"] == projection_id
    assert len(result["points"]) == len(vectors)
    first = result["points"][0]
    assert len(first) == 7
    assert first[3] == 0  # frame
    assert result["titles"][first[6]].startswith("场景")
    assert result["videos"]


def test_view_is_stale_after_generation_change(seeded):
    db, _settings, tenant, user, _other, _generation, _vectors = seeded
    snapshot = space.build(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    space.save(db, snapshot, tenant_id=tenant["id"], user_id=user["id"])
    # 重建索引 = 新代际；旧投影必须失效，而不是继续画。
    with db.tx() as cur:
        cur.execute("UPDATE index_generations SET status = 'retired' WHERE tenant_id = ?",
                    (tenant["id"],))
        cur.execute(
            "INSERT INTO index_generations (id, tenant_id, user_id, profile_id, generation_no,"
            " status, created_at, activated_at) VALUES (?,?,?,?,2,'active',?,?)",
            ("gen_space_next", tenant["id"], user["id"], PROFILE,
             "2026-10-23T01:00:00+07:00", "2026-10-23T01:00:00+07:00"),
        )
    result = space.view(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    assert result["status"] == "stale"
    assert "points" not in result


def test_projection_is_per_owner(seeded):
    db, _settings, tenant, user, other, _generation, _vectors = seeded
    snapshot = space.build(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    space.save(db, snapshot, tenant_id=tenant["id"], user_id=user["id"])
    result = space.view(db, tenant_id=tenant["id"], user_id=other["id"], profile_id=PROFILE)
    assert result["status"] == "missing"


def test_score_orders_by_cosine_and_anchors_inside(seeded):
    db, _settings, tenant, user, _other, _generation, _vectors = seeded
    snapshot = space.build(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    space_mod = space.attach_vectors(db, snapshot, PROFILE)
    result = space.score(space_mod, [[1.0, 0.0, 0.0, 0.0]])
    assert len(result["scores"]) == len(_vectors)
    best = max(result["scores"], key=lambda item: item[1])
    assert best[1] == 100
    assert result["stats"]["max"] == 1.0
    assert result["stats"]["margin"] >= 0
    xs = [point["x"] for point in snapshot["points"]]
    assert min(xs) - 1e-6 <= result["anchor"][0] <= max(xs) + 1e-6


def test_score_is_empty_without_vectors(seeded):
    db, _settings, tenant, user, _other, _generation, _vectors = seeded
    snapshot = space.build(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    result = space.score(snapshot, [[1.0, 0.0, 0.0, 0.0]])
    # 未挂向量时不得凭空点亮，也不得退化成按二维距离排序。
    assert result["scores"] == []
    assert result["anchor"] is None


def test_projection_is_deterministic(seeded):
    db, _settings, tenant, user, _other, _generation, _vectors = seeded
    first = space.build(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    second = space.build(db, tenant_id=tenant["id"], user_id=user["id"], profile_id=PROFILE)
    assert [(p["x"], p["y"]) for p in first["points"]] == [
        (p["x"], p["y"]) for p in second["points"]
    ]


def test_search_does_not_reference_projection():
    """FR-011 的门禁：检索链路不得引用空间模块。"""
    import re

    from panoptes.retrieval import search as search_mod

    assert not hasattr(search_mod, "space")
    source = Path(search_mod.__file__).read_text()
    assert not re.search(r"from \. import space|import space\b|\bspace\.(score|view|build|load)\b", source)
