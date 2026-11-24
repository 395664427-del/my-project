"""055 US6/T056 契约：检索 camera_ids/site_ids 过滤 + ingest 相机元数据写入。

覆盖 contracts/chat-multisource-api.md §2 与 quickstart.md §7：
- `SearchFilters` 加法字段（extra="forbid" 保持，未知字段拒绝，空过滤合法）；
- 按 site/camera 过滤只返回本区域记录；camera×site 为 AND、字段内多值为 OR；
- 租户+用户双收窄：跨用户/跨租户同形（只回自己的记录，不泄露存在性）；
- 写侧：indexer 从 videos 行直读 camera_id/site_id（事件/报告块/证据帧/入库帧），
  不再硬编码空；videos 行缺失时如实留空，不伪造；
- 历史回填：空元数据记录经 backfill 从 videos 行补齐（仅 metadata，不重嵌入）；
  回填不覆盖非空值，全量同步以 reindex（upsert）为准；
- 未命中≠不存在（宪法 V）：区域过滤排空时 no_hit_reason=filters_excluded_all。

全部用临时 DB + 合成 videos/tasks 行与假编码器，不加载真实权重、不消耗 token。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from panoptes.platform import repo as platform_repo
from panoptes.platform.app import create_app
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from panoptes.retrieval import indexer
from panoptes.retrieval import repo as retrieval_repo
from panoptes.retrieval import search as search_mod
from panoptes.retrieval.models import SearchFilters, SearchRequest
from support import H, login_admin, make_video, platform_settings

pytestmark = pytest.mark.contract

REPO = Path(__file__).resolve().parents[2]
KEYWORD = "白色面包车"


class FakeVisualEmbedder:
    """4 维假编码器：只验证链路形状，不承诺语义（同 tests/unit/retrieval/test_visual.py）。"""

    profile_id = "fake_visual_region_v1"
    model_id = "fake-visual-region"
    revision = "test"
    dimension = 4
    modalities = ("text", "image", "video")
    semantic = True

    def profile(self) -> dict:
        return {
            "id": self.profile_id, "family": "fake", "model_id": self.model_id,
            "revision": self.revision, "modalities": list(self.modalities),
            "dimension": self.dimension, "mrl_dims": [4], "dtype": "f32",
            "quantization": "none", "semantic": True, "status": "ok", "reason": None,
        }

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] if "red" in text.lower() else [0.0, 1.0, 0.0, 0.0]
                for text in texts]

    def embed_images(self, paths: list[Path]) -> list[list[float]]:
        return [[1.0, 0.0, 0.0, 0.0] if index == 1 else [0.0, 1.0, 0.0, 0.0]
                for index, _path in enumerate(paths, start=1)]


@pytest.fixture()
def settings(tmp_path: Path) -> PlatformSettings:
    s = PlatformSettings(
        var_dir=tmp_path / "var", repo_root=REPO, task_concurrency=1,
        embedded_worker=False, retrieval_embedder="stub",
        retrieval_index_max_frames=4,
    )
    s.ensure_dirs()
    return s


@pytest.fixture()
def db(settings: PlatformSettings) -> Database:
    return Database(settings.db_target)


@pytest.fixture()
def owner(db: Database) -> tuple[dict, dict]:
    tenant = platform_repo.create_tenant(db, "region-filter-test")
    user = platform_repo.create_user(
        db, tenant_id=tenant["id"], username="region_owner", password="Passw0rd-123"
    )
    return tenant, user


def _make_video(db: Database, settings: PlatformSettings, tenant: dict, user: dict,
                name: str, *, camera_id: str = "", site_id: str = "",
                with_media: bool = False) -> dict:
    """合成 videos 行；camera/site 经白名单元数据接口写入（FR-015 可编辑）。"""
    rel = Path("uploads") / tenant["id"] / user["id"] / name
    if with_media:
        make_video(settings.var_dir / rel, seconds=2.0)
    video = platform_repo.create_video(
        db, tenant_id=tenant["id"], user_id=user["id"], name=name,
        rel_path=str(rel), size_bytes=1,
        probe={"duration_s": 2, "fps": 25, "width": 320, "height": 240, "n_frames": 50},
    )
    if camera_id or site_id:
        video = platform_repo.update_video_metadata(
            db, tenant["id"], user["id"], video["id"],
            {"camera_id": camera_id, "site_id": site_id},
        )
    return video


def _seed_task_run(db: Database, settings: PlatformSettings, tenant: dict, user: dict,
                   video: dict, run_root: Path, *, pkg_camera_id: str = "") -> dict:
    """合成「已完成任务 + 本地产物」：player_package.json + 双语报告 + 证据帧文件。

    pkg["video"] 刻意不带 camera_id/site_id——PackageVideo（extra=forbid）没有
    这两个字段，真实管线恒空；元数据必须来自 videos 行。
    """
    run_dir = run_root / f"run_{video['id']}"
    (run_dir / "frames").mkdir(parents=True, exist_ok=True)
    from PIL import Image

    Image.new("RGB", (32, 32), (200, 30, 30)).save(run_dir / "frames" / "f_001.jpg")
    pkg_video: dict = {"video_id": video["id"]}
    if pkg_camera_id:
        pkg_video["camera_id"] = pkg_camera_id  # 历史包自带值（raw dict 允许）
    pkg = {
        "lang": "zh",
        "scenario_pack": "road_debris@1.0",
        "video": pkg_video,
        "events": [{
            # 生产事件 id 全局唯一（run_events.gen_id("evt_")）；004 幂等键
            # (generation, tenant, source_type, content_type, source_id) 不含
            # task_id，合成包必须同样唯一，否则跨任务互相覆盖。
            "event_id": f"evt_{video['id']}_001",
            "name_zh": f"{KEYWORD}碰撞",
            "name_en": "White van collision",
            "type": "collision",
            "state": "confirmed",
            "severity": "high",
            "confidence": 0.9,
            "t_start": 1.0,
            "t_end": 2.0,
            "entities": [{"role": "目标1", "desc": KEYWORD}],
            "rationale": f"{KEYWORD}倒车时与灰色轿车接触",
            "guidance_zh": "建议人工复核",
            "guidance_en": "Recommend human review",
            "evidence": {
                "frames": ["frames/f_001.jpg"],
                "measurement": {"method": "box_gap", "verdict": "collision", "gap_px_end": 0.0},
                "model_quotes": ["两车接触"],
            },
        }],
    }
    (run_dir / "player_package.json").write_text(json.dumps(pkg, ensure_ascii=False), encoding="utf-8")
    (run_dir / "report.zh.md").write_text(f"## 一、摘要\n{KEYWORD}碰撞。\n", encoding="utf-8")
    (run_dir / "report.en.md").write_text("## 1. Summary\nWhite van collision.\n", encoding="utf-8")
    task = platform_repo.create_task(
        db, tenant_id=tenant["id"], user_id=user["id"], video_id=video["id"],
        mode="scan", concern="", pack="road_debris@1.0", strictness="normal", lang="zh",
        model_source="", model_label="", model_fast="", model_strong="",
    )
    platform_repo.update_task(db, task["id"], status="succeeded", run_dir=str(run_dir))
    return platform_repo.get_task(db, tenant["id"], task["id"], user["id"]) or task


def _search(db: Database, settings: PlatformSettings, tenant: dict, user: dict,
            *, filters: SearchFilters | None = None, embedder=None, text: str = KEYWORD,
            targets: list[str] | None = None) -> dict:
    return search_mod.search(
        db, settings=settings, tenant_id=tenant["id"], user_id=user["id"], lang="zh",
        request=SearchRequest(modality="text", text=text, top_k=50,
                              filters=filters or SearchFilters(), targets=targets),
        embedder=embedder,
    )


@pytest.fixture()
def region_library(db: Database, settings: PlatformSettings, owner: tuple[dict, dict],
                   tmp_path: Path) -> dict:
    """同一属主下两路视频：cam_a/site_a 与 cam_b/site_b，均已索引事件+报告。"""
    tenant, user = owner
    video_a = _make_video(db, settings, tenant, user, "a.mp4", camera_id="cam_a", site_id="site_a")
    video_b = _make_video(db, settings, tenant, user, "b.mp4", camera_id="cam_b", site_id="site_b")
    task_a = _seed_task_run(db, settings, tenant, user, video_a, tmp_path / "runs")
    task_b = _seed_task_run(db, settings, tenant, user, video_b, tmp_path / "runs")
    indexer.index_task(db, task_a, settings=settings)
    indexer.index_task(db, task_b, settings=settings)
    return {"tenant": tenant, "user": user, "video_a": video_a, "video_b": video_b,
            "task_a": task_a, "task_b": task_b}


# ---------------------------------------------------------------------------
# SearchFilters 契约（加法 + extra=forbid）
# ---------------------------------------------------------------------------
def test_filters_accept_camera_and_site_ids() -> None:
    empty = SearchFilters()
    assert empty.camera_ids == [] and empty.site_ids == []
    filters = SearchFilters(camera_ids=["cam_1", "cam_2"], site_ids=["site_a"])
    assert filters.model_dump()["camera_ids"] == ["cam_1", "cam_2"]
    assert filters.model_dump()["site_ids"] == ["site_a"]
    request = SearchRequest.model_validate({
        "modality": "text", "text": "找车",
        "filters": {"camera_ids": ["cam_1"], "site_ids": ["site_a"], "video_ids": []},
    })
    assert request.filters.camera_ids == ["cam_1"]
    assert request.filters.site_ids == ["site_a"]


def test_filters_still_forbid_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        SearchFilters(camera_ids=["cam_1"], region_id="r_1")
    with pytest.raises(ValidationError):
        SearchRequest.model_validate({
            "modality": "text", "text": "找车",
            "filters": {"site_ids": ["site_a"], "region": "r_1"},
        })


# ---------------------------------------------------------------------------
# 过滤行为：按区域收窄 + 双收窄 + 诚实无命中
# ---------------------------------------------------------------------------
def test_site_filter_returns_only_region_videos(region_library: dict, db: Database,
                                                settings: PlatformSettings) -> None:
    lib = region_library
    result = _search(db, settings, lib["tenant"], lib["user"],
                     filters=SearchFilters(site_ids=["site_a"]))
    assert result["hits"], result
    assert {hit["video_id"] for hit in result["hits"]} == {lib["video_a"]["id"]}
    for hit in result["hits"]:
        assert hit["attributes"]["site_id"] == ["site_a"]
        assert hit["attributes"]["camera_id"] == ["cam_a"]


def test_camera_filter_returns_only_camera_videos(region_library: dict, db: Database,
                                                  settings: PlatformSettings) -> None:
    lib = region_library
    result = _search(db, settings, lib["tenant"], lib["user"],
                     filters=SearchFilters(camera_ids=["cam_b"]))
    assert result["hits"], result
    assert {hit["video_id"] for hit in result["hits"]} == {lib["video_b"]["id"]}
    # 字段内多值是 OR：两路相机都命中。
    both = _search(db, settings, lib["tenant"], lib["user"],
                   filters=SearchFilters(camera_ids=["cam_a", "cam_b"]))
    assert {hit["video_id"] for hit in both["hits"]} == {
        lib["video_a"]["id"], lib["video_b"]["id"]}


def test_camera_and_site_filters_intersect(region_library: dict, db: Database,
                                           settings: PlatformSettings) -> None:
    lib = region_library
    # cam_a 属于 site_a：camera×site 跨字段是 AND，不相交必须排空。
    result = _search(db, settings, lib["tenant"], lib["user"],
                     filters=SearchFilters(camera_ids=["cam_a"], site_ids=["site_b"]))
    assert result["hits"] == []
    assert result["no_hit_reason"] == "filters_excluded_all"
    ok = _search(db, settings, lib["tenant"], lib["user"],
                 filters=SearchFilters(camera_ids=["cam_a"], site_ids=["site_a"]))
    assert {hit["video_id"] for hit in ok["hits"]} == {lib["video_a"]["id"]}


def test_empty_region_filters_are_noop(region_library: dict, db: Database,
                                       settings: PlatformSettings) -> None:
    lib = region_library
    baseline = _search(db, settings, lib["tenant"], lib["user"])
    empty = _search(db, settings, lib["tenant"], lib["user"],
                    filters=SearchFilters(camera_ids=[], site_ids=[]))
    assert baseline["hits"], baseline
    assert [h["record_id"] for h in empty["hits"]] == [h["record_id"] for h in baseline["hits"]]
    assert empty["no_hit_reason"] is None


def test_unknown_site_filter_is_honest_no_hit(region_library: dict, db: Database,
                                              settings: PlatformSettings) -> None:
    """未命中≠不存在：过滤排空必须归因 filters_excluded_all，而不是 no_match。"""
    lib = region_library
    result = _search(db, settings, lib["tenant"], lib["user"],
                     filters=SearchFilters(site_ids=["site_does_not_exist"]))
    assert result["hits"] == []
    assert result["no_hit_reason"] == "filters_excluded_all"
    assert result["suggestions"], "无命中必须给放宽建议，不能静默"


def test_region_filter_is_tenant_and_user_scoped(db: Database, settings: PlatformSettings,
                                                 owner: tuple[dict, dict],
                                                 tmp_path: Path) -> None:
    """三个属主用同一个 site_id 值：过滤只回自己的记录（双收窄，同形不泄露）。"""
    tenant1, user1 = owner
    tenant2 = platform_repo.create_tenant(db, "region-filter-other")
    user2 = platform_repo.create_user(
        db, tenant_id=tenant1["id"], username="region_other_user", password="Passw0rd-123"
    )
    user3 = platform_repo.create_user(
        db, tenant_id=tenant2["id"], username="region_other_tenant", password="Passw0rd-123"
    )
    videos = {}
    for label, (tenant, user) in {"u1": (tenant1, user1), "u2": (tenant1, user2),
                                  "t2": (tenant2, user3)}.items():
        video = _make_video(db, settings, tenant, user, f"{label}.mp4",
                            camera_id="cam_shared", site_id="site_shared")
        task = _seed_task_run(db, settings, tenant, user, video, tmp_path / f"runs_{label}")
        indexer.index_task(db, task, settings=settings)
        videos[label] = video

    result = _search(db, settings, tenant1, user1,
                     filters=SearchFilters(site_ids=["site_shared"]))
    assert result["hits"], result
    assert {hit["video_id"] for hit in result["hits"]} == {videos["u1"]["id"]}

    # repo 层同样双收窄：换属主只回换属主后的记录，跨租户同形。
    rows_u2 = retrieval_repo.list_records(
        db, tenant_id=tenant1["id"], user_id=user2["id"],
        filters={"site_ids": ["site_shared"]},
    )
    assert rows_u2 and {row["video_id"] for row in rows_u2} == {videos["u2"]["id"]}
    rows_t2 = retrieval_repo.list_records(
        db, tenant_id=tenant2["id"], user_id=user3["id"],
        filters={"camera_ids": ["cam_shared"]},
    )
    assert rows_t2 and {row["video_id"] for row in rows_t2} == {videos["t2"]["id"]}
    # 不存在的属主组合：同形空集，不泄露存在性。
    assert retrieval_repo.list_records(
        db, tenant_id=tenant2["id"], user_id=user1["id"],
        filters={"site_ids": ["site_shared"]},
    ) == []


# ---------------------------------------------------------------------------
# 写侧：indexer 从 videos 行填充（ingest 帧 / 事件 / 报告块 / 证据帧）
# ---------------------------------------------------------------------------
def test_ingest_frames_carry_camera_metadata(db: Database, settings: PlatformSettings,
                                             owner: tuple[dict, dict]) -> None:
    tenant, user = owner
    video_a = _make_video(db, settings, tenant, user, "cam_a.mp4",
                          camera_id="cam_a", site_id="site_a", with_media=True)
    video_b = _make_video(db, settings, tenant, user, "cam_b.mp4",
                          camera_id="cam_b", site_id="site_b", with_media=True)
    embedder = FakeVisualEmbedder()
    for video in (video_a, video_b):
        result = indexer.index_library_video(db, video, settings=settings, embedder=embedder)
        assert result["indexed"]["frames"] > 0
    rows = retrieval_repo.list_records(
        db, tenant_id=tenant["id"], user_id=user["id"],
        filters={"source_types": ["ingest"], "site_ids": ["site_a"]},
    )
    assert rows, "ingest 路径必须写入 camera/site 元数据，否则区域过滤系统性漏召回"
    assert {row["video_id"] for row in rows} == {video_a["id"]}
    assert all(row["camera_id"] == "cam_a" and row["site_id"] == "site_a" for row in rows)

    # 视觉检索同样按 site 收窄，结果 attributes 投影 camera/site。
    result = _search(db, settings, tenant, user, embedder=embedder, text="red",
                     targets=["frame"], filters=SearchFilters(site_ids=["site_a"]))
    assert result["hits"], result
    assert {hit["video_id"] for hit in result["hits"]} == {video_a["id"]}
    for hit in result["hits"]:
        assert hit["attributes"]["camera_id"] == ["cam_a"]
        assert hit["attributes"]["site_id"] == ["site_a"]


def test_task_records_carry_camera_metadata(db: Database, settings: PlatformSettings,
                                            owner: tuple[dict, dict], tmp_path: Path) -> None:
    tenant, user = owner
    video = _make_video(db, settings, tenant, user, "task.mp4",
                        camera_id="cam_t", site_id="site_t")
    task = _seed_task_run(db, settings, tenant, user, video, tmp_path / "runs")
    indexer.index_task(db, task, settings=settings, embedder=FakeVisualEmbedder())
    rows = retrieval_repo.list_records(db, tenant_id=tenant["id"], user_id=user["id"],
                                       filters={"task_ids": [task["id"]]})
    kinds = {row["content_type"] for row in rows}
    assert {"event", "report_chunk", "frame"} <= kinds, kinds
    for row in rows:
        assert row["camera_id"] == "cam_t", (row["content_type"], row["camera_id"])
        assert row["site_id"] == "site_t", (row["content_type"], row["site_id"])


def test_missing_videos_row_stays_empty_not_fabricated(db: Database, settings: PlatformSettings,
                                                       owner: tuple[dict, dict],
                                                       tmp_path: Path) -> None:
    """videos 行不存在（已删除/合成 engine id）：如实留空，不伪造元数据。"""
    tenant, user = owner
    video = _make_video(db, settings, tenant, user, "ghost.mp4")
    task = _seed_task_run(db, settings, tenant, user, video, tmp_path / "runs")
    platform_repo.soft_delete_video(db, tenant["id"], video["id"], user_id=user["id"])
    indexer.index_task(db, task, settings=settings)
    rows = retrieval_repo.list_records(db, tenant_id=tenant["id"], user_id=user["id"],
                                       filters={"task_ids": [task["id"]]})
    assert rows
    assert all(row["camera_id"] == "" and row["site_id"] == "" for row in rows)


# ---------------------------------------------------------------------------
# 历史回填：只补缺失、不重嵌入、不覆盖非空；reindex 全量同步
# ---------------------------------------------------------------------------
def test_backfill_fills_historical_records_without_reembedding(
        db: Database, settings: PlatformSettings, owner: tuple[dict, dict],
        tmp_path: Path) -> None:
    tenant, user = owner
    video = _make_video(db, settings, tenant, user, "history.mp4")
    task = _seed_task_run(db, settings, tenant, user, video, tmp_path / "runs")
    indexer.index_task(db, task, settings=settings)  # 先索引：元数据恒空（旧代际）
    # 模拟「已完成索引」的旧任务：outbox 已 done，backfill_missing 不会重新入队，
    # 因此后面的补齐只能来自元数据回填，而不是重跑 embedding。
    outbox_id = indexer.enqueue_task(db, task, settings=settings)
    assert outbox_id
    retrieval_repo.finish_outbox(db, outbox_id, status="done")
    rows = retrieval_repo.list_records(db, tenant_id=tenant["id"], user_id=user["id"],
                                       filters={"task_ids": [task["id"]]})
    assert rows and all(row["camera_id"] == "" and row["site_id"] == "" for row in rows)
    vectors_before = db.one(
        "SELECT COUNT(*) AS n FROM index_vectors WHERE record_id IN"
        " (SELECT id FROM index_records WHERE tenant_id = ? AND user_id = ?)",
        (tenant["id"], user["id"]),
    )["n"]

    # 事后补登记相机/区域元数据（FR-015），再走检索前回填。
    platform_repo.update_video_metadata(
        db, tenant["id"], user["id"], video["id"],
        {"camera_id": "cam_h", "site_id": "site_h"},
    )
    result = indexer.backfill_missing(db, settings=settings,
                                      tenant_id=tenant["id"], user_id=user["id"])
    assert result["region_metadata_filled"] > 0
    rows = retrieval_repo.list_records(db, tenant_id=tenant["id"], user_id=user["id"],
                                       filters={"task_ids": [task["id"]]})
    assert all(row["camera_id"] == "cam_h" and row["site_id"] == "site_h" for row in rows)
    vectors_after = db.one(
        "SELECT COUNT(*) AS n FROM index_vectors WHERE record_id IN"
        " (SELECT id FROM index_records WHERE tenant_id = ? AND user_id = ?)",
        (tenant["id"], user["id"]),
    )["n"]
    assert vectors_after == vectors_before, "元数据回填不得重跑 embedding"

    # 回填后区域过滤立即有效（历史数据不再漏召回）。
    hit = _search(db, settings, tenant, user, filters=SearchFilters(site_ids=["site_h"]))
    assert hit["hits"], hit
    assert {h["video_id"] for h in hit["hits"]} == {video["id"]}


def test_backfill_keeps_nonempty_values_and_reindex_syncs(
        db: Database, settings: PlatformSettings, owner: tuple[dict, dict],
        tmp_path: Path) -> None:
    tenant, user = owner
    video = _make_video(db, settings, tenant, user, "pkgmeta.mp4")
    # 历史包自带 camera_id（raw dict）；videos 行此时为空。
    task = _seed_task_run(db, settings, tenant, user, video, tmp_path / "runs",
                          pkg_camera_id="cam_pkg")
    indexer.index_task(db, task, settings=settings)
    platform_repo.update_video_metadata(
        db, tenant["id"], user["id"], video["id"],
        {"camera_id": "cam_row", "site_id": "site_row"},
    )
    indexer.backfill_region_metadata(db, tenant_id=tenant["id"], user_id=user["id"])
    rows = retrieval_repo.list_records(db, tenant_id=tenant["id"], user_id=user["id"],
                                       filters={"task_ids": [task["id"]]})
    events = [row for row in rows if row["content_type"] == "event"]
    assert events and all(row["camera_id"] == "cam_pkg" for row in events), "回填只补缺失，不覆盖非空"
    assert all(row["site_id"] == "site_row" for row in rows), "空 site_id 应被补齐"

    # 全量重建（reindex_library 同路径）：videos 行是权威，非空值也同步。
    indexer.index_task(db, task, settings=settings)
    rows = retrieval_repo.list_records(db, tenant_id=tenant["id"], user_id=user["id"],
                                       filters={"task_ids": [task["id"]]})
    assert rows and all(row["camera_id"] == "cam_row" and row["site_id"] == "site_row"
                        for row in rows)


# ---------------------------------------------------------------------------
# HTTP 边界：/api/search 接受新过滤字段；未知字段 400（extra=forbid）
# ---------------------------------------------------------------------------
@pytest.fixture()
def api_client(tmp_path: Path):
    s = platform_settings(tmp_path, retrieval_embedder="stub", embedded_worker=False)
    s.agent_runtime = "off"
    app = create_app(s)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app = app
        yield c
    app.state.runner.shutdown()


def test_api_search_accepts_region_filters(api_client: TestClient, tmp_path: Path) -> None:
    login_admin(api_client)
    db = api_client.app.state.db
    settings = api_client.app.state.settings
    user = dict(db.one("SELECT * FROM users WHERE username = ?", ("jamespang",)))
    tenant = {"id": user["tenant_id"]}
    video_a = _make_video(db, settings, tenant, user, "api_a.mp4",
                          camera_id="cam_a", site_id="site_a")
    video_b = _make_video(db, settings, tenant, user, "api_b.mp4",
                          camera_id="cam_b", site_id="site_b")
    for video in (video_a, video_b):
        task = _seed_task_run(db, settings, tenant, user, video, tmp_path / "api_runs")
        indexer.index_task(db, task, settings=settings)

    r = api_client.post("/api/search", headers=H, json={
        "modality": "text", "text": KEYWORD, "top_k": 50,
        "filters": {"site_ids": ["site_a"]},
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["hits"], data
    assert {hit["video_id"] for hit in data["hits"]} == {video_a["id"]}

    r = api_client.post("/api/search", headers=H, json={
        "modality": "text", "text": KEYWORD,
        "filters": {"camera_ids": ["cam_b"], "site_ids": ["site_b"]},
    })
    assert r.status_code == 200, r.text
    assert {hit["video_id"] for hit in r.json()["hits"]} == {video_b["id"]}


def test_api_search_rejects_unknown_filter_field(api_client: TestClient) -> None:
    login_admin(api_client)
    r = api_client.post("/api/search", headers=H, json={
        "modality": "text", "text": KEYWORD,
        "filters": {"camera_ids": ["cam_a"], "region": "r_1"},
    })
    assert r.status_code == 400, r.text
    assert r.json()["error"]["code"] == "validation_failed"
