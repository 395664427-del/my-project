"""030 契约：`/api/playbooks` 读接口、validate 与 dry-run（T065 / T050）。

覆盖任务书要求的 6 类：
1. 路由注册（读端点不被 `/{flow_id}` 吃掉）；
2. 内置 IR 读取 + `source=builtin`（真实 1.0.0，不是演示数据）；
3. `validate` 缺 rationale 的 IR → `publishable=false` 且 issues 带 node_id；
4. `dry-run` 零调用（零 token、不产生运行记录）；
5. 跨租户 / 不存在同形 404；
6. 双语错误（`detail_zh` + `detail_en`，新增错误码有文案）。

认证复用既有 `tests/contract` 的 `login_admin` / `register_user`，不新造认证。
租户 flow 的种子数据直接走 `agent/playbook/store.py`（V21 已迁移），不经未实现的写接口。
"""

from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient

from panoptes.agent.playbook import store as playbook_store
from panoptes.scenario.playbooks import loader as playbook_loader
from panoptes.scenario.playbooks.schema import PackFlow

from support import H, client, login_admin, register_user, settings  # noqa: F401

pytestmark = pytest.mark.contract

# 029 时为 6 个；040 增加 film_index（叙事索引型，无事件清单、无 playbook）。
BUILTIN_PACKS = ("traffic", "road_debris", "wrong_way", "flow_stats",
                 "zone_intrusion", "rail_intrusion", "station_congestion", "film_index")


# ---------------------------------------------------------------------------
# 夹具/助手
# ---------------------------------------------------------------------------
def _has_builtin_playbook(pack_id: str) -> bool:
    """该内置包是否真有 playbook YAML（不是"应该有一个"）。

    040 的 `film_index` 目前只有声明、没有 playbook，所以这里必须按事实判，
    不能假设"内置包都有 playbook"——那会把诚实降级变成测试通过。
    """
    try:
        playbook_loader.load_builtin(pack_id)
    except Exception:  # noqa: BLE001 - 判据只有"能不能读出来"
        return False
    return True


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _builtin_payload(pack_id: str = "traffic") -> dict:
    return playbook_loader.load_builtin(pack_id).model_dump(mode="json")


def _tenant_flow(flow_id: str = "acme.demo", version: str = "0.1.0",
                 pack_id: str = "traffic", **overrides) -> PackFlow:
    data = _builtin_payload(pack_id)
    data["flow_id"] = flow_id
    data["version"] = version
    data["pack_id"] = pack_id
    data.update(overrides)
    return PackFlow.model_validate(data)


def _seed(client: TestClient, tenant_id: str, flow: PackFlow, *,
          status: str = "draft", maturity: str = "draft") -> dict:
    return playbook_store.save_version(
        client.app.state.db, tenant_id=tenant_id, flow_id=flow.flow_id,
        pack_id=flow.pack_id, ir_json=flow, semantic_hash=flow.semantic_hash(),
        status=status, maturity=maturity,
        changelog={"zh": "pytest 种子版本", "en": "pytest seed version"},
        created_by="pytest",
    )


def _admin(client: TestClient) -> tuple[dict, str, str]:
    payload = login_admin(client)
    return payload, payload["token"], payload["tenant"]["id"]


def _member_token(client: TestClient, admin_tenant_id: str) -> str:
    # 056：邀请改为一次性凭证，由平台管理员签发后兑换
    login_admin(client)
    inv = client.post("/api/admin/invites", headers=H,
                      json={"tenant_id": admin_tenant_id, "role": "member"})
    assert inv.status_code == 201, inv.text
    r = client.post("/api/auth/register", headers=H, json={
        "username": "pb_member", "password": "Passw0rd-123", "org": "member org",
        "invite_code": inv.json()["token"],
    })
    assert r.status_code == 201, r.text
    assert r.json()["user"]["role"] == "member"
    return r.json()["token"]


def _second_tenant(client: TestClient, username: str = "pb_tenant_b") -> tuple[str, str]:
    payload = register_user(client, username)
    return payload["token"], payload["tenant"]["id"]


# ---------------------------------------------------------------------------
# T065-1：路由注册（含字面量段顺序陷阱）
# ---------------------------------------------------------------------------
class TestRouteRegistration:
    READ_PATHS = (
        "/api/playbooks",
        "/api/playbooks/packs",
        "/api/playbooks/node-types",
        "/api/playbooks/traffic.collision",
        "/api/playbooks/traffic.collision/versions",
        "/api/playbooks/traffic.collision/versions/1.0.0",
        "/api/playbooks/traffic.collision/text",
    )

    def test_read_routes_are_registered_and_reachable(self, client: TestClient):
        _admin(client)
        for path in self.READ_PATHS:
            r = client.get(path, headers=H)
            assert r.status_code == 200, f"{path} -> {r.status_code}: {r.text[:200]}"

    def test_literal_segments_beat_flow_id_wildcard(self, client: TestClient):
        """/packs 与 /node-types 必须在 /{flow_id} 之前注册，否则会被吃掉并 404。"""
        _admin(client)
        packs = client.get("/api/playbooks/packs", headers=H)
        assert packs.status_code == 200, packs.text
        assert packs.json()["items"], "packs 端点被 /{flow_id} 吃掉或返回空"
        node_types = client.get("/api/playbooks/node-types", headers=H)
        assert node_types.status_code == 200, node_types.text
        assert node_types.json()["items"], "node-types 端点被 /{flow_id} 吃掉或返回空"

    def test_write_routes_are_registered(self, client: TestClient):
        _admin(client)
        r = client.post("/api/playbooks/traffic.collision/validate", headers=H, json={})
        assert r.status_code == 200, r.text
        r = client.post("/api/playbooks/traffic.collision/dry-run", headers=H, json={})
        assert r.status_code == 200, r.text
        spec = client.get("/api/openapi.json").json()
        for path in ("/api/playbooks", "/api/playbooks/packs",
                     "/api/playbooks/node-types", "/api/playbooks/{flow_id}",
                     "/api/playbooks/{flow_id}/versions",
                     "/api/playbooks/{flow_id}/versions/{version}",
                     "/api/playbooks/{flow_id}/text",
                     "/api/playbooks/{flow_id}/validate",
                     "/api/playbooks/{flow_id}/dry-run"):
            assert path in spec["paths"], f"OpenAPI 未覆盖 {path}"


# ---------------------------------------------------------------------------
# T065-2 / T050：内置 IR 读取、双语、ETag、版本、节点目录、包健康
# ---------------------------------------------------------------------------
class TestBuiltinRead:
    def test_list_returns_all_builtin_packs(self, client: TestClient):
        _admin(client)
        r = client.get("/api/playbooks?include_builtin=true", headers=H)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["lang"] == "zh"
        builtin = [item for item in data["items"] if item["source"] == "builtin"]
        # 029 时 6 个；040 的 film_index 目前只有声明、还没有 playbook YAML，
        # 所以它不会出现在 flow 列表里——这是事实，不是缺陷。
        with_playbook = [pack for pack in BUILTIN_PACKS if _has_builtin_playbook(pack)]
        assert len(builtin) == len(with_playbook)
        expected = {playbook_loader.load_builtin(pack).flow_id for pack in with_playbook}
        assert {item["flow_id"] for item in builtin} == expected
        for item in builtin:
            # T066 要求的字段一个都不能少
            assert {"flow_id", "pack_id", "live_version", "maturity", "status",
                    "semantic_hash", "updated_at"} <= set(item)
            assert len(item["semantic_hash"]) == 64
            assert item["updated_at"].endswith("+08:00") or item["updated_at"].endswith("Z")
            assert item["persisted"] is False
            assert item["display_name"]["zh"] and item["display_name"]["en"]

    def test_list_is_filterable_and_paginated(self, client: TestClient):
        _admin(client)
        r = client.get("/api/playbooks?pack_id=traffic", headers=H)
        assert r.status_code == 200
        assert {item["pack_id"] for item in r.json()["items"]} == {"traffic"}
        assert len(r.json()["items"]) == 1
        alias = client.get("/api/playbooks?pack=traffic", headers=H)
        assert alias.status_code == 200 and len(alias.json()["items"]) == 1
        tenant_only = client.get("/api/playbooks?include_builtin=false", headers=H)
        assert tenant_only.status_code == 200
        assert tenant_only.json()["items"] == []

        first = client.get("/api/playbooks?limit=2", headers=H).json()
        assert len(first["items"]) == 2
        assert first["next_cursor"]
        second = client.get(f"/api/playbooks?limit=2&cursor={first['next_cursor']}",
                            headers=H).json()
        seen = {item["flow_id"] for item in first["items"]}
        assert not seen & {item["flow_id"] for item in second["items"]}
        assert client.get("/api/playbooks?limit=0", headers=H).status_code == 400
        assert client.get("/api/playbooks?limit=1000", headers=H).status_code == 400
        assert client.get("/api/playbooks?status=bogus", headers=H).status_code == 400
        bad = client.get("/api/playbooks?cursor=not-a-cursor", headers=H)
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "invalid_cursor"
        assert bad.json()["error"]["detail_zh"] and bad.json()["error"]["detail_en"]

    def test_detail_returns_real_builtin_ir_with_etag(self, client: TestClient):
        _admin(client)
        r = client.get("/api/playbooks/traffic.collision", headers=H)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["source"] == "builtin"
        assert data["persisted"] is False
        assert data["version"] == "1.0.0"
        assert data["view"] == "published"
        assert data["ir"]["flow_id"] == "traffic.collision"
        assert {node["type"] for node in data["ir"]["nodes"]} >= {"video.input", "skill.traffic"}
        assert data["pinned_hint"]["ir_hash"] == data["semantic_hash"]
        assert data["graph"]["meta"]["node_count"] == len(data["ir"]["nodes"])

        etag = r.headers["ETag"]
        assert etag == f'"{data["semantic_hash"]}"'
        assert r.headers["X-Playbook-Semantic-Hash"] == data["semantic_hash"]
        cached = client.get("/api/playbooks/traffic.collision",
                            headers={**H, "If-None-Match": etag})
        assert cached.status_code == 304
        assert cached.content == b""

    def test_versions_list_and_detail(self, client: TestClient):
        _admin(client)
        r = client.get("/api/playbooks/traffic.collision/versions", headers=H)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["live"]["published_version"] == ""
        builtin = [item for item in data["items"] if item["source"] == "builtin"]
        assert len(builtin) == 1
        assert builtin[0]["version"] == "1.0.0"
        assert builtin[0]["is_published"] is True

        r = client.get("/api/playbooks/traffic.collision/versions/1.0.0", headers=H)
        assert r.status_code == 200, r.text
        detail = r.json()
        assert detail["immutable"] is True
        assert detail["ir"]["flow_id"] == "traffic.collision"
        assert detail["source"] == "builtin"

        missing = client.get("/api/playbooks/traffic.collision/versions/9.9.9", headers=H)
        assert missing.status_code == 404
        assert missing.json()["error"]["details"]["field"] == "version"

    def test_text_is_generated_from_ir(self, client: TestClient):
        _admin(client)
        r = client.get("/api/playbooks/traffic.collision/text", headers=H)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("text/plain")
        assert "traffic.collision@1.0.0" in r.text
        for heading in ("## 什么场景", "## 怎么做", "## 结论上限与证据",
                        "## 出问题怎么办", "## 监控与停机", "## 已知局限"):
            assert heading in r.text
        assert "ETag" in r.headers

        as_json = client.get("/api/playbooks/traffic.collision/text",
                             headers={**H, "Accept": "application/json"})
        assert as_json.status_code == 200
        payload = as_json.json()
        assert payload["generated_from"]["generator"] == "playbook-text@1"
        assert len(payload["generated_from"]["semantic_hash"]) == 64
        assert payload["text"]

        english = client.get("/api/playbooks/traffic.collision/text?lang=en", headers=H)
        assert english.status_code == 200
        assert "## What scene" in english.text
        section = client.get("/api/playbooks/traffic.collision/text?section=steps", headers=H)
        assert "## 怎么做" in section.text and "## 什么场景" not in section.text
        bad = client.get("/api/playbooks/traffic.collision/text?section=ghost", headers=H)
        assert bad.status_code == 400
        assert bad.json()["error"]["detail_zh"] and bad.json()["error"]["detail_en"]

    def test_node_types_are_honest_about_handlers(self, client: TestClient):
        _admin(client)
        r = client.get("/api/playbooks/node-types", headers=H)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["registry_version"] == "nodes@1"
        assert data["observed_at"]
        assert {"input", "measurement", "skill"} <= set(data["groups"])
        types = {item["type"] for item in data["items"]}
        assert {"video.input", "skill.traffic", "claim.emit"} <= types
        registered = set(data["handlers_registered"])
        for item in data["items"]:
            assert isinstance(item["handler_registered"], bool)
            # handler_registered 必须与注册表一致，不能假装可用
            assert item["handler_registered"] is (item["type"] in registered)
            assert item["display_name"]["zh"] and item["display_name"]["en"]
        filtered = client.get("/api/playbooks/node-types?group=skill", headers=H).json()
        assert {item["group"] for item in filtered["items"]} == {"skill"}

    def test_packs_report_playbook_health(self, client: TestClient):
        _admin(client)
        r = client.get("/api/playbooks/packs", headers=H)
        assert r.status_code == 200, r.text
        data = r.json()
        builtin = {item["pack_id"]: item for item in data["items"] if item["source"] == "builtin"}
        assert set(builtin) == set(BUILTIN_PACKS)
        for pack_id, item in builtin.items():
            if not _has_builtin_playbook(pack_id):
                # 没有 playbook 就必须如实说没有，不能编一个 flow_id 出来
                assert item["has_playbook"] is False, pack_id
                assert item["playbook_flow_id"] == "", pack_id
                continue
            assert item["has_playbook"] is True, pack_id
            assert item["playbook_flow_id"] == playbook_loader.load_builtin(pack_id).flow_id
        # 外部包未安装时 items 只有内置；读不到安装表要显式警告，不能静默空
        assert isinstance(data["items"], list)


# ---------------------------------------------------------------------------
# T065-3 / T068：validate
# ---------------------------------------------------------------------------
class TestValidate:
    def test_validate_builtin_readonly_ok(self, client: TestClient):
        _admin(client)
        r = client.post("/api/playbooks/traffic.collision/validate", headers=H, json={})
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["publishable"] is True
        assert data["issues"] == []
        assert data["semantic_hash"]
        assert data["persisted"] is False
        assert r.headers["ETag"] == f'"{data["semantic_hash"]}"'
        assert data["bilingual"] == {"ok": True, "missing": []}

    def test_builtin_with_modified_ir_is_403_builtin_readonly(self, client: TestClient):
        _admin(client)
        r = client.post("/api/playbooks/traffic.collision/validate", headers=H,
                        json={"ir": _builtin_payload("traffic")})
        assert r.status_code == 403, r.text
        error = r.json()["error"]
        assert error["code"] == "builtin_readonly"
        assert error["detail_zh"] and error["detail_en"]
        # 新增错误码必须有人话文案，不能只回裸码
        assert error["message"] != "builtin_readonly"

    def test_missing_rationale_blocks_publish_with_node_id(self, client: TestClient):
        _, _, tenant_id = _admin(client)
        flow = _tenant_flow()
        _seed(client, tenant_id, flow)

        data = copy.deepcopy(_builtin_payload("traffic"))
        data["flow_id"], data["version"], data["pack_id"] = "acme.demo", "0.1.0", "traffic"
        for node in data["nodes"]:
            if node["id"] == "skill":
                node.pop("rationale")
        r = client.post("/api/playbooks/acme.demo/validate", headers=H, json={"ir": data})
        assert r.status_code == 200, r.text
        payload = r.json()
        assert payload["publishable"] is False
        assert payload["counters"]["errors"] >= 1
        rationale = [item for item in payload["issues"] if item["code"] == "rationale_missing"]
        assert rationale, payload["issues"]
        assert rationale[0]["node_id"] == "skill"
        for issue in payload["issues"]:
            assert {"code", "severity", "node_id", "port", "zh", "en", "fix_hint"} <= set(issue)
            assert issue["zh"] and issue["en"]

    def test_validate_rejects_unparseable_ir(self, client: TestClient):
        _, _, tenant_id = _admin(client)
        _seed(client, tenant_id, _tenant_flow())
        r = client.post("/api/playbooks/acme.demo/validate", headers=H,
                        json={"ir": {"flow_id": "acme.demo", "version": "0.1.0"}})
        assert r.status_code == 422, r.text
        error = r.json()["error"]
        assert error["code"] == "invalid_input"
        assert error["details"]["issues"]
        assert error["details"]["issues"][0]["zh"] and error["details"]["issues"][0]["en"]

    def test_validate_if_match_mismatch_is_409(self, client: TestClient):
        _admin(client)
        r = client.post("/api/playbooks/traffic.collision/validate", headers=H,
                        json={})
        current = r.json()["semantic_hash"]
        stale = client.post("/api/playbooks/traffic.collision/validate",
                            headers={**H, "If-Match": '"deadbeef"'}, json={})
        assert stale.status_code == 409, stale.text
        error = stale.json()["error"]
        assert error["code"] == "playbook_stale_draft"
        assert error["details"]["current_semantic_hash"] == current
        assert error["detail_zh"] and error["detail_en"]

    def test_validate_lang_switch_keeps_both_languages(self, client: TestClient):
        _admin(client)
        r = client.post("/api/playbooks/traffic.collision/validate?lang=en", headers=H, json={})
        assert r.status_code == 200
        assert r.json()["lang"] == "en"


# ---------------------------------------------------------------------------
# T065-4 / T069：dry-run 零 token
# ---------------------------------------------------------------------------
class TestDryRun:
    def test_dry_run_is_zero_token_and_never_executes(self, client: TestClient):
        _admin(client)
        r = client.post("/api/playbooks/traffic.collision/dry-run", headers=H, json={})
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["zero_token"] is True
        assert data["model_calls"] == 0
        assert data["tokens"] == {"in": 0, "out": 0}
        assert data["structure_only"] is True
        assert "run_id" not in data and "task_id" not in data
        plan = data["plan"]
        assert plan["order"][0] == "input" and plan["order"][-1] == "report"
        assert plan["levels"] and len(plan["ir_hash"]) == 64
        estimated = data["estimated"]
        assert estimated["calls"] == 0
        assert estimated["cost_usd"] == 0.0  # 零模型调用时成本是真实的 0
        assert data["budget_check"]["ok"] is True
        assert data["budget_policy"] == "warn"
        for blocked in data["blocked"]:
            assert blocked["zh"] and blocked["en"] and blocked["node_id"]

    def test_dry_run_requires_author_role(self, client: TestClient):
        _, _, tenant_id = _admin(client)
        member_token = _member_token(client, tenant_id)
        r = client.post("/api/playbooks/traffic.collision/dry-run",
                        headers={**H, **_auth(member_token)}, json={})
        assert r.status_code == 403, r.text
        error = r.json()["error"]
        assert error["code"] == "forbidden"
        assert error["details"]["required_role"] == "author"
        assert error["detail_zh"] and error["detail_en"]

    def test_dry_run_pins_version_and_warns_over_budget(self, client: TestClient):
        _, _, tenant_id = _admin(client)
        data = copy.deepcopy(_builtin_payload("traffic"))
        data["flow_id"], data["version"], data["pack_id"] = "acme.hot", "0.1.0", "traffic"
        data["budgets"]["max_frames"] = 10
        for node in data["nodes"]:
            if node["id"] == "input":
                node["operator"] = "model"
                node["model"] = {"tier": "fast", "deterministic": False, "max_calls": 2,
                                 "max_frames": 64, "tool_allowlist": [],
                                 "context": {"frames": 8, "metadata": True,
                                             "memory": False, "retrieval_top_k": 0}}
                node["on_failure"] = {"action": "degrade",
                                      "fallback": "mark suspected", "report_to": "report"}
        hot = PackFlow.model_validate(data)
        _seed(client, tenant_id, hot)

        r = client.post("/api/playbooks/acme.hot/dry-run", headers=H,
                        json={"version": "0.1.0", "face": "pipeline"})
        assert r.status_code == 200, r.text
        payload = r.json()
        assert payload["version"] == "0.1.0"
        assert payload["budget_check"]["ok"] is False
        assert payload["budget_check"]["over"][0]["field"] == "frames"
        codes = {warning["code"] for warning in payload["warnings"]}
        assert "budget_exceeded" in codes
        # 有模型节点但 IR 没有单价：成本是 None（不知道），不是 0
        assert payload["estimated"]["cost_usd"] is None
        assert payload["estimated"]["cost_known"] is False
        # 预演本身仍然零调用
        assert payload["model_calls"] == 0
        assert payload["skipped_by_dry_run"] == ["input"]

    def test_dry_run_unknown_version_and_video_are_same_shape_404(self, client: TestClient):
        _admin(client)
        r = client.post("/api/playbooks/traffic.collision/dry-run", headers=H,
                        json={"version": "9.9.9"})
        assert r.status_code == 404
        version_error = r.json()["error"]
        assert version_error["code"] == "not_found"
        assert version_error["details"]["field"] == "version"

        r = client.post("/api/playbooks/traffic.collision/dry-run", headers=H,
                        json={"sample_video_id": "v_does_not_exist"})
        assert r.status_code == 404
        video_error = r.json()["error"]
        assert video_error["code"] == "not_found"
        assert video_error["details"]["field"] == "video_id"
        assert video_error["detail_zh"] and video_error["detail_en"]


# ---------------------------------------------------------------------------
# T065-5 / T065-6：租户隔离、同形 404、双语
# ---------------------------------------------------------------------------
class TestTenantIsolation:
    def test_tenant_flow_is_visible_only_inside_its_tenant(self, client: TestClient):
        _, admin_token, _admin_tenant_id = _admin(client)
        b_token, b_tenant = _second_tenant(client)
        _seed(client, b_tenant, _tenant_flow())

        r = client.get("/api/playbooks/acme.demo", headers=_auth(b_token))
        assert r.status_code == 200, r.text
        assert r.json()["source"] == "tenant"
        assert r.json()["persisted"] is True

        r = client.get("/api/playbooks/acme.demo", headers=_auth(admin_token))
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"

        listing = client.get("/api/playbooks", headers=_auth(admin_token)).json()
        assert "acme.demo" not in {item["flow_id"] for item in listing["items"]}
        listing_b = client.get("/api/playbooks", headers=_auth(b_token)).json()
        assert "acme.demo" in {item["flow_id"] for item in listing_b["items"]}

    def test_cross_tenant_and_missing_are_identical_404(self, client: TestClient):
        _, admin_token, _admin_tenant_id = _admin(client)
        b_token, b_tenant = _second_tenant(client)
        _seed(client, b_tenant, _tenant_flow())

        cross = client.get("/api/playbooks/acme.demo", headers=_auth(admin_token))
        missing = client.get("/api/playbooks/acme.ghost", headers=_auth(b_token))
        assert cross.status_code == missing.status_code == 404
        cross_error = cross.json()["error"]
        missing_error = missing.json()["error"]
        for body in (cross_error, missing_error):
            body.pop("request_id", None)
        assert cross_error == missing_error, (cross_error, missing_error)
        assert cross_error["detail_zh"] and cross_error["detail_en"]

    def test_invalid_flow_id_is_400_not_404(self, client: TestClient):
        _admin(client)
        r = client.get("/api/playbooks/not_a_flow_id", headers=H)
        assert r.status_code == 400, r.text
        error = r.json()["error"]
        assert error["code"] == "validation_failed"
        assert error["details"]["field"] == "flow_id"
        assert error["detail_zh"] and error["detail_en"]

    def test_unauthenticated_is_401_with_nested_envelope(self, client: TestClient):
        r = client.get("/api/playbooks")
        assert r.status_code == 401
        body = r.json()
        assert body["error"]["code"] == "unauthenticated"
        assert body["error"]["request_id"] == r.headers["X-Request-Id"]

    def test_request_bodies_do_not_carry_identity(self, client: TestClient):
        """租户身份只能来自登录态：body 里出现 tenant_id 不改变任何结果。"""
        _, _, tenant_id = _admin(client)
        _seed(client, tenant_id, _tenant_flow())
        r = client.post("/api/playbooks/acme.demo/validate", headers=H,
                        json={"tenant_id": "tenant-someone-else", "ir": None})
        assert r.status_code == 200, r.text
        assert r.json()["flow_id"] == "acme.demo"


# ---------------------------------------------------------------------------
# T067 补充：租户版本的视图解析（published 指针 / version / 回退）
# ---------------------------------------------------------------------------
class TestTenantViews:
    def test_published_view_follows_live_pointer(self, client: TestClient):
        _, _, tenant_id = _admin(client)
        flow = _tenant_flow()
        _seed(client, tenant_id, flow)

        # 只有草稿：默认 published 视图回退到草稿，并明确写出回退原因（不冒充已发布）
        before = client.get("/api/playbooks/acme.demo", headers=H)
        assert before.status_code == 200, before.text
        assert before.json()["resolved_view"] == "draft"
        assert before.json()["fallback_reason"] == "no_published_version"

        playbook_store.set_live(client.app.state.db, tenant_id=tenant_id,
                                flow_id=flow.flow_id, version=flow.version, actor="pytest")
        after = client.get("/api/playbooks/acme.demo", headers=H)
        assert after.status_code == 200, after.text
        data = after.json()
        assert data["view"] == "published"
        assert data["resolved_view"] == "published"
        assert data["version"] == "0.1.0"
        assert data["status"] == "published"
        assert data["persisted"] is True
        assert data["pinned_hint"]["version"] == "0.1.0"
        assert after.headers["ETag"] == f'"{data["semantic_hash"]}"'

        versions = client.get("/api/playbooks/acme.demo/versions", headers=H).json()
        assert versions["live"]["published_version"] == "0.1.0"
        published = [item for item in versions["items"] if item["is_published"]]
        assert [item["version"] for item in published] == ["0.1.0"]

        pinned = client.get("/api/playbooks/acme.demo?view=version&version=0.1.0", headers=H)
        assert pinned.status_code == 200
        assert pinned.json()["resolved_view"] == "version"
        no_version = client.get("/api/playbooks/acme.demo?view=version", headers=H)
        assert no_version.status_code == 422
        assert no_version.json()["error"]["detail_zh"] and no_version.json()["error"]["detail_en"]
        bad_view = client.get("/api/playbooks/acme.demo?view=ghost", headers=H)
        assert bad_view.status_code == 400


# ---------------------------------------------------------------------------
# T066 补充：已安装外部包的 playbook_ref 健康（真装包，不假装）
# ---------------------------------------------------------------------------
_MANIFEST = """
manifest_version: '2'
pack_id: demo_pack
kind: {kind}
name: {{zh: 演示包, en: Demo pack}}
description: {{zh: 演示, en: Demo}}
version: 0.1.0
maturity: draft
uses_free_signals: true
free_signal_stages: [l0_motion]
tools: [{{name: scan, layer: measurement}}]
event_types:
  - id: collision
    name: {{zh: 碰撞, en: Collision}}
    severity: high
    guidance: {{zh: 复核接触, en: review contact}}
{extra}
"""


def _write_external_pack(root, *, with_playbook: bool) -> "Path":  # noqa: F821
    import yaml

    root.mkdir(parents=True, exist_ok=True)
    extra = "playbook_ref: playbook.yaml" if with_playbook else ""
    (root / "manifest.yaml").write_text(
        _MANIFEST.format(kind="workflow" if with_playbook else "execution", extra=extra),
        encoding="utf-8")
    (root / "rules.yaml").write_text("thresholds: {min_gap_px: 3}\n", encoding="utf-8")
    if with_playbook:
        data = _builtin_payload("traffic")
        data["flow_id"], data["version"], data["pack_id"] = "demo.flow", "0.1.0", "demo_pack"
        (root / "playbook.yaml").write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return root


class TestInstalledPacks:
    def test_external_pack_playbook_ref_is_reported_honestly(self, client: TestClient,
                                                              tmp_path, monkeypatch):
        from pathlib import Path

        from panoptes.packs import loader as packs_loader

        _, _, tenant_id = _admin(client)
        packs_root = Path(tmp_path) / "packs"
        monkeypatch.setattr(packs_loader, "packs_root", lambda root=None: packs_root)

        with_playbook = _write_external_pack(Path(tmp_path) / "src_ok" / "demo_pack",
                                             with_playbook=True)
        packs_loader.install_pack(with_playbook, tenant_id=tenant_id,
                                  db=client.app.state.db, root=packs_root)

        r = client.get("/api/playbooks/packs", headers=H)
        assert r.status_code == 200, r.text
        external = [item for item in r.json()["items"] if item["source"] == "external"]
        assert [item["pack_id"] for item in external] == ["demo_pack"]
        item = external[0]
        assert item["playbook_ref"] == "playbook.yaml"
        assert item["has_playbook"] is True
        assert item["playbook_flow_id"] == "demo.flow"
        assert item["playbook_source"] == "pack"
        assert item["warnings"] == ["requires_platform_undeclared"]

    def test_pack_without_playbook_ref_reports_empty(self, client: TestClient,
                                                     tmp_path, monkeypatch):
        from pathlib import Path

        from panoptes.packs import loader as packs_loader

        _, _, tenant_id = _admin(client)
        packs_root = Path(tmp_path) / "packs"
        monkeypatch.setattr(packs_loader, "packs_root", lambda root=None: packs_root)
        plain = _write_external_pack(Path(tmp_path) / "src_plain" / "demo_pack",
                                     with_playbook=False)
        packs_loader.install_pack(plain, tenant_id=tenant_id,
                                  db=client.app.state.db, root=packs_root)

        item = next(item for item in client.get("/api/playbooks/packs", headers=H).json()["items"]
                    if item["pack_id"] == "demo_pack")
        assert item["source"] == "external"
        assert item["playbook_ref"] == ""      # 未声明就是空，不假装读过 manifest 字段
        assert item["has_playbook"] is False
        assert item["playbook_flow_id"] == ""
