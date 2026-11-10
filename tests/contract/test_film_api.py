"""040 T026 契约：`/api/videos/{id}/film-index` 的提交 / 查询 / 取消。

覆盖任务书要求的 6 类：
1. 未登录 → 401（不是 404，也不泄露存在性）；
2. 跨用户 404 与"不存在"**同形**（同一个 code / 同一句双语 detail）；
3. `film_enabled=false` → 422 `capability_gap`（不是 200 假装受理）；
4. 幂等键（内容哈希 + 配置指纹）重复提交 → 同一 `index_id` 且 200；
5. `limit` 超上限被钳制到 200，并回 `limit_clamped/requested/effective`；
6. 无索引 GET → **200 + index:null**（"还没建"是状态，不是资源不存在）。

**不调真实模型网关**：提交接口会起后台线程跑 `run_build`，这里把线程体替换成
记录器（`film_api._spawn_background`），只验证受理与状态机；真实 BUILD 的验证在
`specs/040-film-narrative-index/validation.md` 的实跑记录里，不塞进契约测试。
"""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from panoptes.film import acts as film_acts
from panoptes.film.store import FilmStore
from panoptes.retrieval import segment_repo
from panoptes.platform import film_api
from panoptes.platform.app import create_app

from support import (  # noqa: F401 - client/settings 是 support 里的夹具，导入即注册
    H,
    client,
    login_admin,
    make_video,
    platform_settings,
    register_user,
    settings,
    upload_seed_video,
)

pytestmark = pytest.mark.contract


# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------
@pytest.fixture()
def film_client(tmp_path):
    """film_enabled=True 的平台实例（默认 settings 是关闭的，那正是 422 用例要的）。"""
    settings = platform_settings(tmp_path, film_enabled=True)
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app = app
        yield c
    app.state.runner.shutdown()


def _stub_build(monkeypatch) -> list[str]:
    """替换后台线程：契约测试不跑真 BUILD（不碰 ffmpeg 之外的模型/权重）。"""
    started: list[str] = []

    def _fake(target, *, name: str = "film-build"):
        started.append(name)
        return None

    monkeypatch.setattr(film_api, "_spawn_background", _fake)
    return started


def _seed_video(client: TestClient, tmp_path, name: str = "clip.mp4") -> dict:
    return upload_seed_video(client, make_video(tmp_path / name))


def _store_of(client: TestClient, login: dict) -> FilmStore:
    user = login["user"]
    return FilmStore(client.app.state.db, tenant_id=user["tenant_id"], user_id=user["id"])


def _scene_row(video_id: str, n: int) -> dict:
    return {
        "scene_id": f"sc{video_id}_{n:03d}",
        "t_start": float(n),
        "t_end": float(n) + 5.0,
        "act_id": "",
        "place_text_zh": "车间",
        "place_text_en": "workshop",
        "place_inferred": 1,
        "action_zh": "列队行进",
        "action_en": "marching",
        "card_status": "unreviewed",
        "confidence": None,
        "evidence_frames": [],
        "merge_reasons": [],
        "segment_id": "",
    }


def _url(video_id: str) -> str:
    return f"/api/videos/{video_id}/film-index"


# ---------------------------------------------------------------------------
# 1. 未登录
# ---------------------------------------------------------------------------
def test_unauthenticated_401(film_client):
    r = film_client.get(_url("v_missing"), headers=H)
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "unauthenticated"

    r = film_client.post(_url("v_missing"), headers=H)
    assert r.status_code == 401, r.text


# ---------------------------------------------------------------------------
# 2. 跨用户与不存在同形
# ---------------------------------------------------------------------------
def test_cross_user_404_has_same_shape_as_missing(film_client, tmp_path):
    login_admin(film_client)
    video = _seed_video(film_client, tmp_path)

    other = register_user(film_client, "film_bob")  # 注册后 cookie 切到 bob
    assert other["user"]["id"] != ""
    r_cross = film_client.get(_url(video["id"]), headers=H)
    r_missing = film_client.get(_url("v_does_not_exist"), headers=H)

    assert r_cross.status_code == r_missing.status_code == 404
    cross = r_cross.json()["error"]
    missing = r_missing.json()["error"]
    assert cross["code"] == missing["code"] == "not_found"
    # 同形：文案逐字一致（只有 request_id 允许不同），不能靠差别反推"存在但无权"
    assert cross["message"] == missing["message"]
    assert cross.get("detail_zh") == missing.get("detail_zh")
    assert cross.get("detail_en") == missing.get("detail_en")

    # 换回 admin 就能看到（说明 404 是权限形状，不是记录坏了）
    login_admin(film_client)
    assert film_client.get(_url(video["id"]), headers=H).status_code == 200


# ---------------------------------------------------------------------------
# 3. 能力关闭 → 422
# ---------------------------------------------------------------------------
def test_film_disabled_returns_422_capability_gap(client, tmp_path):
    # `client` 来自 support：film_enabled 默认 False
    login_admin(client)
    video = _seed_video(client, tmp_path, "disabled.mp4")
    r = client.post(_url(video["id"]), headers=H)

    assert r.status_code == 422, r.text
    error = r.json()["error"]
    assert error["code"] == "capability_gap"
    assert error["detail_zh"] and error["detail_en"]
    assert error["details"]["capability"] == "film.index.build"
    # 不得留下"building"的幽灵索引
    assert client.get(_url(video["id"]), headers=H).json()["index"] is None


# ---------------------------------------------------------------------------
# 4. 幂等键
# ---------------------------------------------------------------------------
def test_submit_is_idempotent_for_same_content_and_config(film_client, tmp_path, monkeypatch):
    spawned = _stub_build(monkeypatch)
    login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "idem.mp4")

    first = film_client.post(_url(video["id"]), headers=H)
    assert first.status_code == 202, first.text
    body1 = first.json()
    assert body1["status"] == "building"
    assert body1["idempotent"] is False
    assert body1["index_id"] == film_api.index_id_for(video["id"])
    assert body1["estimate"]["estimated"] is True

    second = film_client.post(_url(video["id"]), headers=H)
    assert second.status_code == 200, second.text
    body2 = second.json()
    assert body2["index_id"] == body1["index_id"]
    assert body2["idempotent"] is True
    assert body2["status"] == "building"
    assert body2["submitted_at"] == body1["submitted_at"]
    assert len(spawned) == 1, "同键重放不得再起一个 BUILD 线程"

    detail = film_client.get(_url(video["id"]), headers=H).json()
    assert detail["index"]["index_id"] == body1["index_id"]
    assert detail["index"]["status"] == "building"
    # 未完成的索引不渲染场景表：空表会被读成"整理完了但没场景"
    assert detail["artifacts"]["items"]["scene_table"]["reason"] == "index_not_ready"
    submit_key = detail["index"]["coverage"]["submit_key"]
    # 键的形状是 `<内容哈希>:<配置指纹>`，两段都必须非空
    assert submit_key.count(":") == 1
    assert all(part.strip() for part in submit_key.split(":"))


def test_different_config_key_conflicts_while_building(film_client, tmp_path, monkeypatch):
    _stub_build(monkeypatch)
    login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "conflict.mp4")
    assert film_client.post(_url(video["id"]), headers=H).status_code == 202

    # 同片不同配置（模拟改阈值/改预算后重提）→ 409，而不是悄悄并行两个 BUILD
    monkeypatch.setattr(film_api, "config_fingerprint", lambda settings: "different-config")
    r = film_client.post(_url(video["id"]), headers=H)
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "idempotency_conflict"


# ---------------------------------------------------------------------------
# 4b. 后台失败必须落 failed + 原因（不吞异常、不写 ready）
# ---------------------------------------------------------------------------
def test_build_failure_is_persisted_as_failed(film_client, tmp_path, monkeypatch):
    login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "boom.mp4")

    def _boom(*args, **kwargs):
        raise RuntimeError("decode exploded (contract test)")

    monkeypatch.setattr(film_api.film_build, "run_build", _boom)
    assert film_client.post(_url(video["id"]), headers=H).status_code == 202

    deadline = time.time() + 20
    body = None
    while time.time() < deadline:
        body = film_client.get(_url(video["id"]), headers=H).json()
        if body["index"] and body["index"]["status"] != "building":
            break
        time.sleep(0.2)

    assert body["index"]["status"] == "failed", body["index"]
    error = body["index"]["coverage"]["error"]
    assert error["type"] == "RuntimeError"
    assert "decode exploded" in error["message"]
    # 失败后允许立即重提（幂等只在 building/ready 时生效）
    assert body["index"]["coverage"]["submit_key"].count(":") == 1


# ---------------------------------------------------------------------------
# 5. limit 钳制
# ---------------------------------------------------------------------------
def test_get_clamps_limit_over_cap(film_client, tmp_path):
    login = login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "clamp.mp4")
    store = _store_of(film_client, login)
    store.upsert_index(
        index_id=film_api.index_id_for(video["id"]), video_id=video["id"],
        fingerprint="film@test", status="ready",
        coverage={"shots_total": 3, "shots_attributed": 3, "shots_unprocessed": 0},
        cost={"cpu_s": {"shots": 0.1}, "token": {"measured": 0, "estimated": 0}},
    )
    store.replace_scenes(video["id"], [_scene_row(video["id"], n) for n in range(3)])

    r = film_client.get(_url(video["id"]) + "?limit=500", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["limit"] == film_api.MAX_SCENES_LIMIT == 200
    assert body["limit_requested"] == 500
    assert body["limit_clamped"] is True
    assert body["scenes_total"] == 3
    assert body["scenes_returned"] == 3
    # 钳制不是截断数据：3 条场景都还在
    assert len(body["scenes"]) == 3

    page = film_client.get(_url(video["id"]) + "?limit=2", headers=H).json()
    assert (page["limit"], page["limit_requested"], page["limit_clamped"]) == (2, 2, False)
    assert page["scenes_total"] == 3 and page["scenes_returned"] == 2

    bad = film_client.get(_url(video["id"]) + "?limit=abc", headers=H)
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "validation_failed"


def test_get_reports_actual_coverage_not_stale_metadata(film_client, tmp_path):
    """coverage_json 可以被后续阶段写旧；GET 必须以表内实际计数为准（2026-11-10 修）。"""
    login = login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "coverage.mp4")
    store = _store_of(film_client, login)
    store.upsert_index(
        index_id=film_api.index_id_for(video["id"]), video_id=video["id"],
        fingerprint="film@stale", status="ready",
        coverage={"cards_unreviewed": 99, "cards_ok": 0, "shots_total": 99},
        cost={},
    )
    store.replace_scenes(video["id"], [_scene_row(video["id"], 1)])  # card_status=unreviewed

    coverage = film_client.get(_url(video["id"]), headers=H).json()["index"]["coverage"]

    assert coverage["cards_unreviewed"] == 1, "实际 1 条未出卡，不接受元数据里的 99"
    assert coverage["cards_ok"] == 0
    assert coverage["shots_total"] == 0, "没有镜头行，实际就是 0"
    assert coverage["coverage_source"] == "recomputed_from_tables"
    assert coverage["coverage_mismatch"] is True
    assert coverage["coverage_recorded"]["cards_unreviewed"] == 99


def test_characters_expose_possible_same_person(film_client, tmp_path):
    """T030/T033：GET 要如实透传 `possible_same_person`（有就返回、没有就空数组）。"""
    login = login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "merge.mp4")
    store = _store_of(film_client, login)
    store.upsert_index(
        index_id=film_api.index_id_for(video["id"]), video_id=video["id"],
        fingerprint="film@merge", status="ready", coverage={}, cost={},
    )
    entry = {
        "candidate_id": "chr_other_01",
        "candidate_video_id": "v_other",
        "similarity": 0.91,
        "desc_compat": 0.75,
        "similarity_basis": "centroid_prefix16_cosine",
        "merged": False,
        "cross_video": True,
        "canonical": None,
        "evidence": {"self": {"character_id": "chr_v1_01"}, "candidate": {"character_id": "chr_other_01"}},
    }
    store.replace_characters(video["id"], [
        {"character_id": "chr_v1_01", "label_zh": "角色01 · 深色长衫",
         "label_en": "Character 01 · dark gown", "ordinal_label": "",
         "appearance_desc": {"hue": 1}, "first_seen_t": 1.0,
         "total_duration_s": None, "scene_count": 2,
         "naming_source": "descriptive", "centroid": [0.1] * 16,
         "possible_same_person": [entry]},
        {"character_id": "chr_v1_02", "label_zh": "角色02 · 浅色上衣",
         "label_en": "Character 02 · light top", "ordinal_label": "",
         "appearance_desc": {"hue": 2}, "first_seen_t": 3.0,
         "total_duration_s": None, "scene_count": 1,
         "naming_source": "descriptive", "centroid": [0.2] * 16,
         "possible_same_person": []},
    ])

    characters = film_client.get(_url(video["id"]), headers=H).json()["characters"]
    by_id = {c["character_id"]: c for c in characters}
    stored = by_id["chr_v1_01"]["possible_same_person"]
    assert len(stored) == 1
    assert stored[0]["candidate_id"] == "chr_other_01"
    assert stored[0]["cross_video"] is True and stored[0]["merged"] is False
    assert stored[0]["similarity"] == 0.91
    assert stored[0]["similarity_basis"] == "centroid_prefix16_cosine"
    assert stored[0]["evidence"]["self"]["character_id"] == "chr_v1_01"
    assert by_id["chr_v1_02"]["possible_same_person"] == [], "没有候选时必须给空数组"


def test_scene_act_id_joins_acts(film_client, tmp_path):
    """T033/FR-010：`scenes[].act_id` 必须能在 `acts[].act_id` 里找到（同一套规范 id）。"""
    login = login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "acts.mp4")
    store = _store_of(film_client, login)
    store.upsert_index(
        index_id=film_api.index_id_for(video["id"]), video_id=video["id"],
        fingerprint="film@acts", status="ready", coverage={}, cost={},
    )
    store.replace_scenes(video["id"], [
        {"scene_id": "sc_a", "t_start": 0.0, "t_end": 2.0, "act_id": "",
         "card_status": "unreviewed", "evidence_frames": [], "merge_reasons": []},
        {"scene_id": "sc_b", "t_start": 2.0, "t_end": 5.0, "act_id": "",
         "card_status": "unreviewed", "evidence_frames": [], "merge_reasons": []},
    ])
    act_id = film_acts.act_segment_id(video["id"], 0)
    segment_repo.create_segments(
        film_client.app.state.db,
        tenant_id=login["user"]["tenant_id"], user_id=login["user"]["id"],
        video_id=video["id"],
        segments=[{
            "segment_id": act_id, "level": "act", "parent_id": "",
            "t_start": 0.0, "t_end": 5.0, "method": "test", "version": "v@test",
            "change_score": 0.0, "keyframe_count": 2,
            "attributes": {"act_index": 0, "scene_ids": ["sc_a", "sc_b"]},
        }],
        duration_s=5.0, allow_gaps=True,
    )
    store.set_scene_act_ids(video["id"], {"sc_a": act_id, "sc_b": act_id})

    body = film_client.get(_url(video["id"]), headers=H).json()
    act_ids = {str(a["act_id"]) for a in body["acts"]}
    scene_act_ids = {str(s["act_id"]) for s in body["scenes"]}

    assert act_ids == {act_id}
    assert scene_act_ids == {act_id}, "场景的 act_id 必须与幕段 id 逐字一致"
    assert scene_act_ids <= act_ids, "孤儿 act_id 必须为 0"


# ---------------------------------------------------------------------------
# 6. 无索引 → 200 + index:null
# ---------------------------------------------------------------------------
def test_get_without_index_is_200_and_null(film_client, tmp_path):
    login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "fresh.mp4")

    r = film_client.get(_url(video["id"]), headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["index"] is None
    assert body["scenes"] == [] and body["characters"] == [] and body["acts"] == []
    assert body["scenes_total"] == 0
    assert body["artifacts"]["items"]["scene_table"]["reason"] == "no_index"
    assert body["honesty"]["no_audio"] is True


# ---------------------------------------------------------------------------
# 取消：诚实地只做标记
# ---------------------------------------------------------------------------
def test_cancel_accepts_request_without_claiming_it_stopped(film_client, tmp_path, monkeypatch):
    """取消端点只受理**请求**：`interrupted=true` 表示已接受，不是"已停下"。"""
    _stub_build(monkeypatch)
    login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "cancel.mp4")
    assert film_client.post(_url(video["id"]), headers=H).status_code == 202

    r = film_client.post(_url(video["id"]) + "/cancel", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "building", "取消不会立刻把状态改成 failed（那是假的中断）"
    assert body["cancel_requested"] is True
    assert body["interrupted"] is True, "表示请求已受理"
    assert body["cancel_effective"] is False, "线程还没到检查点"
    assert body["poll_after_ms"] > 0
    assert body["note_zh"] and body["note_en"]

    detail = film_client.get(_url(video["id"]), headers=H).json()
    coverage = detail["index"]["coverage"]
    assert coverage["cancel_requested"] is True
    assert "cancelled" not in coverage or coverage["cancelled"] is False
    # GET 顶层也必须有这三个字段（前端才能区分"没请求/请求了/真停了"）
    assert detail["cancel_requested"] is True
    assert detail["cancelled"] is False
    assert detail["interrupted"] is False


def test_cancel_on_ready_index_is_a_noop(film_client, tmp_path):
    login = login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "ready.mp4")
    store = _store_of(film_client, login)
    store.upsert_index(
        index_id=film_api.index_id_for(video["id"]), video_id=video["id"],
        fingerprint="film@ready", status="ready", coverage={}, cost={},
    )

    body = film_client.post(_url(video["id"]) + "/cancel", headers=H).json()

    assert body["cancel_requested"] is False
    assert body["interrupted"] is False
    assert body["reason"] == "not_building"
    assert film_client.get(_url(video["id"]), headers=H).json()["index"]["status"] == "ready"


def test_cancel_without_index_is_404(film_client, tmp_path):
    login_admin(film_client)
    video = _seed_video(film_client, tmp_path, "cancel404.mp4")
    r = film_client.post(_url(video["id"]) + "/cancel", headers=H)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
