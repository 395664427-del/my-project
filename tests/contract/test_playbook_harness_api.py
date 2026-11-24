"""030 契约：Playbook 写接口 + harness 作业（T074–T077 / T098）。

覆盖任务书要求的 6 类：
1. 创建租户副本 → instructions → apply → `GET /{flow_id}` 读到新版本；
2. `If-Match` 缺失/不符 → 409（`precondition_required` / `playbook_stale_draft`）；
3. 重复 apply 幂等（不新建第二个版本）；
4. 跨租户 / 别人作业同形 404；
5. 内置直接写 → 403 `builtin_readonly`；
6. instruction 空 → 422；认不出的指令作业 `status=failed`（不假装成功）。

认证沿用既有 `tests/contract` 的 `login_admin` / `register_user`；种子数据只走
真实 HTTP 端点（不用 store 内部函数造行），避免"测试通过但接口没接上"。
"""

from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, register_user, settings  # noqa: F401

pytestmark = pytest.mark.contract

FLOW = "traffic.collision_copy"


def _admin(client: TestClient) -> tuple[dict, dict, str]:
    payload = login_admin(client)
    auth = {**H, "Authorization": f"Bearer {payload['token']}"}
    return payload, auth, payload["tenant"]["id"]


def _create_copy(client: TestClient, auth: dict, *, flow_id: str = FLOW,
                 pack_id: str = "traffic") -> dict:
    r = client.post("/api/playbooks", headers=auth, json={
        "pack_id": pack_id,
        "flow_id": flow_id,
        "display_name": {"zh": "路口碰撞（副本）", "en": "Intersection collision (copy)"},
        "description": {"zh": "pytest 租户副本", "en": "pytest tenant copy"},
    })
    assert r.status_code == 201, r.text
    return r.json()


def _instructions(client: TestClient, auth: dict, instruction: str, *,
                  flow_id: str = FLOW, **extra) -> dict:
    r = client.post(f"/api/playbooks/{flow_id}/harness/instructions", headers=auth,
                    json={"instruction": instruction, **extra})
    assert r.status_code == 201, r.text
    return r.json()


def _apply(client: TestClient, auth: dict, job: dict, *, flow_id: str = FLOW,
           **body):
    headers = {**auth, "If-Match": f'"{job["base_semantic_hash"]}"'}
    r = client.post(f"/api/playbooks/{flow_id}/harness/jobs/{job['job_id']}/apply",
                    headers=headers, json=body)
    return r


def _second_tenant(client: TestClient, username: str = "harness_tenant_b") -> tuple[dict, str]:
    payload = register_user(client, username)
    return {**H, "Authorization": f"Bearer {payload['token']}"}, payload["tenant"]["id"]


# ---------------------------------------------------------------------------
# 1. 创建副本 → instructions → apply → GET 读到新版本
# ---------------------------------------------------------------------------
class TestHarnessHappyPath:
    def test_create_instructions_apply_and_read_back(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        created = _create_copy(client, auth)
        assert created["flow_id"] == FLOW
        assert created["version"] == "1.0.1", "租户副本 = 内置版本 patch+1"
        assert created["status"] == "draft"
        assert created["persisted"] is True
        assert created["ir"]["flow_id"] == FLOW
        assert created["ir"]["display_name"]["zh"] == "路口碰撞（副本）"
        assert created["publishable"] is True
        assert created["shadowed_by_builtin"] is False

        job = _instructions(client, auth, "把最后的报告步骤改成需要人工确认")
        assert job["status"] == "succeeded", job
        assert job["stage"] == "done"
        assert job["engine"] == "rule_based"
        assert job["model"]["model_name"] == ""
        assert job["model"]["tokens_in"] == job["model"]["tokens_out"] == 0
        assert [step["name"] for step in job["steps"]] == [
            "read_ir", "generate_patch", "validate", "dry_run", "diff"]
        assert all(step["status"] == "succeeded" for step in job["steps"])
        assert job["patch"]["ops"] == [{"op": "set", "node_id": "report",
                                        "field": "checkpoint", "value": True}]
        assert job["summary"]["zh"] and job["summary"]["en"]
        assert job["proposed_version"] == "1.0.2"
        assert job["base_version"] == "1.0.1"
        assert [item["path"] for item in job["high_risk"]] == ["nodes[report].checkpoint"]
        assert job["dry_run"]["zero_token"] is True
        assert job["error"] is None

        # 作业可读，且带"会改什么"的确认清单
        fetched = client.get(
            f"/api/playbooks/{FLOW}/harness/jobs/{job['job_id']}", headers=auth)
        assert fetched.status_code == 200, fetched.text
        detail = fetched.json()
        assert detail["status"] == "succeeded"
        assert detail["can_apply"] is True
        assert detail["apply_blockers"] == []
        assert detail["confirmations"] == [
            {"path": "nodes[report].checkpoint", "before": False, "after": True}]

        applied = _apply(client, auth, job, confirm_high_risk=True)
        assert applied.status_code == 200, applied.text
        result = applied.json()
        assert result["version"] == "1.0.2"
        assert result["applied_version"] == "1.0.2"
        assert result["idempotent_replay"] is False
        assert result["based_on_version"] == "1.0.1"
        assert result["publishable"] is True
        assert result["issues"] == []
        assert result["high_risk_confirmed"] is True
        assert result["dry_run"]["model_calls"] == 0
        report = next(node for node in result["ir"]["nodes"] if node["id"] == "report")
        assert report["checkpoint"] is True
        assert result["semantic_hash"] == applied.headers["ETag"].strip('"')

        # GET /{flow_id} 读到新版本（租户 flow，不被内置吃掉）
        read = client.get(f"/api/playbooks/{FLOW}", headers=auth)
        assert read.status_code == 200, read.text
        flow = read.json()
        assert flow["source"] == "tenant"
        assert flow["version"] == "1.0.2"
        assert flow["semantic_hash"] == result["semantic_hash"]
        assert read.headers["ETag"] == f'"{result["semantic_hash"]}"'

        versions = client.get(f"/api/playbooks/{FLOW}/versions", headers=auth).json()
        assert [item["version"] for item in versions["items"]] == ["1.0.2", "1.0.1"]
        assert versions["items"][0]["based_on_version"] == "1.0.1"
        assert versions["live"]["published_version"] == "", "apply 不发布"

        diff = client.get(f"/api/playbooks/{FLOW}/diff?from=1.0.1&to=1.0.2", headers=auth)
        assert diff.status_code == 200, diff.text
        payload = diff.json()
        assert payload["from"]["version"] == "1.0.1"
        assert payload["to"]["version"] == "1.0.2"
        assert [(entry["kind"], entry["node_id"], entry["field"])
                for entry in payload["diff"]] == [("set", "report", "checkpoint")]
        assert [item["path"] for item in payload["high_risk"]] == ["nodes[report].checkpoint"]

        # 审计留痕（apply 不能是"悄悄改"）
        audit_rows = client.app.state.db.query(
            "SELECT action FROM playbook_audit WHERE tenant_id = ? AND action = 'harness_applied'",
            (_tenant,))
        assert audit_rows, "apply 必须写 playbook_audit"

    def test_rename_job_does_not_create_version_before_apply(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        job = _instructions(client, auth, "把 report 标题改成出报告")
        assert job["status"] == "succeeded"
        versions = client.get(f"/api/playbooks/{FLOW}/versions", headers=auth).json()
        assert [item["version"] for item in versions["items"]] == ["1.0.1"], \
            "succeeded 只表示可应用，不得自动产生版本"

        applied = _apply(client, auth, job)
        assert applied.status_code == 200, applied.text
        result = applied.json()
        report = next(node for node in result["ir"]["nodes"] if node["id"] == "report")
        assert report["label"]["zh"] == "出报告"
        assert report["label"]["en"], "双语 label 不得缺语言"


# ---------------------------------------------------------------------------
# 2. 乐观锁
# ---------------------------------------------------------------------------
class TestOptimisticLock:
    def test_apply_requires_if_match(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        job = _instructions(client, auth, "把最后的报告步骤改成需要人工确认")
        r = client.post(f"/api/playbooks/{FLOW}/harness/jobs/{job['job_id']}/apply",
                        headers=auth, json={})
        assert r.status_code == 409, r.text
        error = r.json()["error"]
        assert error["code"] == "precondition_required"
        assert error["details"]["field"] == "If-Match"
        assert error["detail_zh"] and error["detail_en"]

    def test_apply_stale_if_match(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        job = _instructions(client, auth, "把最后的报告步骤改成需要人工确认")
        r = client.post(f"/api/playbooks/{FLOW}/harness/jobs/{job['job_id']}/apply",
                        headers={**auth, "If-Match": '"deadbeef"'}, json={})
        assert r.status_code == 409, r.text
        error = r.json()["error"]
        assert error["code"] == "playbook_stale_draft"
        assert error["details"]["your_semantic_hash"] == "deadbeef"
        assert error["details"]["current_semantic_hash"] == job["base_semantic_hash"]

    def test_save_draft_requires_if_match_and_increasing_version(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        created = _create_copy(client, auth)
        flow = client.get(f"/api/playbooks/{FLOW}", headers=auth).json()
        ir = copy.deepcopy(flow["ir"])
        ir["version"] = "1.0.2"

        missing = client.put(f"/api/playbooks/{FLOW}/draft", headers=auth, json={"ir": ir})
        assert missing.status_code == 409
        assert missing.json()["error"]["code"] == "precondition_required"

        wrong = client.put(f"/api/playbooks/{FLOW}/draft",
                           headers={**auth, "If-Match": '"deadbeef"'}, json={"ir": ir})
        assert wrong.status_code == 409
        assert wrong.json()["error"]["code"] == "playbook_stale_draft"

        ok = client.put(f"/api/playbooks/{FLOW}/draft",
                        headers={**auth, "If-Match": f'"{created["semantic_hash"]}"'},
                        json={"ir": ir, "base_semantic_hash": created["semantic_hash"],
                              "changelog": {"zh": "手改预算", "en": "Manual budget edit"}})
        assert ok.status_code == 200, ok.text
        assert ok.json()["version"] == "1.0.2"
        assert ok.json()["version_created"] is True
        assert ok.json()["based_on_version"] == "1.0.1"

        stale = client.put(f"/api/playbooks/{FLOW}/draft",
                           headers={**auth, "If-Match": f'"{created["semantic_hash"]}"'},
                           json={"ir": ir})
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "playbook_stale_draft"

        old = copy.deepcopy(ir)
        old["version"] = "1.0.1"
        decreasing = client.put(f"/api/playbooks/{FLOW}/draft",
                                headers={**auth, "If-Match": f'"{ok.headers["ETag"]}"'},
                                json={"ir": old})
        assert decreasing.status_code == 409
        assert decreasing.json()["error"]["code"] == "version_not_increasing"


# ---------------------------------------------------------------------------
# 3. 重复 apply 幂等
# ---------------------------------------------------------------------------
class TestIdempotentReplay:
    def test_repeat_apply_returns_same_version(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        job = _instructions(client, auth, "把最后的报告步骤改成需要人工确认")
        first = _apply(client, auth, job)
        assert first.status_code == 200, first.text
        assert first.json()["idempotent_replay"] is False

        again = _apply(client, auth, job)
        assert again.status_code == 200, again.text
        replay = again.json()
        assert replay["idempotent_replay"] is True
        assert replay["version"] == first.json()["version"]
        assert replay["semantic_hash"] == first.json()["semantic_hash"]
        assert replay["job_status"] == "applied"

        versions = client.get(f"/api/playbooks/{FLOW}/versions", headers=auth).json()
        assert [item["version"] for item in versions["items"]] == ["1.0.2", "1.0.1"], \
            "重放不得产生第二个版本"

        other_version = _apply(client, auth, job, version="1.0.3")
        assert other_version.status_code == 409
        assert other_version.json()["error"]["code"] == "job_already_applied"


# ---------------------------------------------------------------------------
# 4. 租户隔离 / 同形 404
# ---------------------------------------------------------------------------
class TestTenantIsolation:
    def test_other_tenant_job_and_flow_are_same_shape_404(self, client: TestClient):
        _, admin_auth, _tenant = _admin(client)
        _create_copy(client, admin_auth)
        job = _instructions(client, admin_auth, "把最后的报告步骤改成需要人工确认")
        other_auth, _other_tenant = _second_tenant(client)

        cross_job = client.get(
            f"/api/playbooks/{FLOW}/harness/jobs/{job['job_id']}", headers=other_auth)
        missing_job = client.get(
            f"/api/playbooks/{FLOW}/harness/jobs/hjb_doesnotexist", headers=other_auth)
        assert cross_job.status_code == missing_job.status_code == 404
        cross_error = cross_job.json()["error"]
        missing_error = missing_job.json()["error"]
        for body in (cross_error, missing_error):
            body.pop("request_id", None)
        assert cross_error == missing_error
        assert cross_error["detail_zh"]
        assert cross_error["detail_en"]

        cross_instruction = client.post(
            f"/api/playbooks/{FLOW}/harness/instructions", headers=other_auth,
            json={"instruction": "把最后的报告步骤改成需要人工确认"})
        assert cross_instruction.status_code == 404
        assert cross_instruction.json()["error"]["code"] == "not_found"
        assert str(cross_instruction.json()["error"]["details"].get("field")) in (
            "flow_id", "job_id")

    def test_cross_tenant_apply_is_404(self, client: TestClient):
        _, admin_auth, _tenant = _admin(client)
        _create_copy(client, admin_auth)
        job = _instructions(client, admin_auth, "把最后的报告步骤改成需要人工确认")
        other_auth, _ = _second_tenant(client)
        r = client.post(f"/api/playbooks/{FLOW}/harness/jobs/{job['job_id']}/apply",
                        headers={**other_auth, "If-Match": f'"{job["base_semantic_hash"]}"'},
                        json={})
        assert r.status_code == 404, r.text


# ---------------------------------------------------------------------------
# 5. 内置只读 / 角色
# ---------------------------------------------------------------------------
class TestBuiltinReadonly:
    def test_builtin_draft_write_is_403(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        builtin = client.get("/api/playbooks/traffic.collision", headers=auth).json()
        ir = copy.deepcopy(builtin["ir"])
        ir["version"] = "1.0.1"
        r = client.put("/api/playbooks/traffic.collision/draft",
                       headers={**auth, "If-Match": f'"{builtin["semantic_hash"]}"'},
                       json={"ir": ir})
        assert r.status_code == 403, r.text
        error = r.json()["error"]
        assert error["code"] == "builtin_readonly"
        assert error["detail_zh"] and error["detail_en"]
        assert error["message"] != "builtin_readonly"

    def test_draft_write_on_builtin_id_targets_tenant_copy_when_present(self, client: TestClient):
        """有租户副本后，写同名 flow 改的是租户行；内置原版仍然只读。"""
        _, auth, _tenant = _admin(client)
        builtin = client.get("/api/playbooks/traffic.collision", headers=auth).json()
        assert builtin["source"] == "builtin"
        # 先由 harness 自动复制出 v1.0.1 租户草稿
        _instructions(client, auth, "把最后的报告步骤改成需要人工确认",
                      flow_id="traffic.collision")
        flow = client.get("/api/playbooks/traffic.collision", headers=auth).json()
        assert flow["source"] == "tenant" and flow["version"] == "1.0.1"

        ir = copy.deepcopy(flow["ir"])
        ir["version"] = "1.0.2"
        ir["description"] = {"zh": "手改副本描述", "en": "Manually edited copy description"}
        saved = client.put("/api/playbooks/traffic.collision/draft",
                           headers={**auth, "If-Match": f'"{flow["semantic_hash"]}"'},
                           json={"ir": ir, "changelog": {"zh": "手改", "en": "manual"}})
        assert saved.status_code == 200, saved.text
        assert saved.json()["version"] == "1.0.2"
        assert saved.json()["based_on_version"] == "1.0.1"

        read = client.get("/api/playbooks/traffic.collision", headers=auth).json()
        assert read["source"] == "tenant" and read["version"] == "1.0.2"
        assert read["ir"]["description"]["zh"] == "手改副本描述"
        pinned = client.get("/api/playbooks/traffic.collision?view=version&version=1.0.0",
                            headers=auth).json()
        assert pinned["source"] == "builtin"
        assert pinned["ir"]["description"]["zh"] != "手改副本描述"
        validated = client.post("/api/playbooks/traffic.collision/validate",
                                headers=auth, json={}).json()
        assert validated["source"] == "tenant"
        assert validated["version"] == "1.0.2"

    def test_builtin_flow_gets_tenant_copy_and_builtin_stays_intact(self, client: TestClient):
        """无租户版本时 instructions 自动把内置复制成 1.0.1 草稿（不改内置）。"""
        _, auth, _tenant = _admin(client)
        job = _instructions(client, auth, "把最后的报告步骤改成需要人工确认",
                            flow_id="traffic.collision")
        assert job["status"] == "succeeded", job
        assert job["draft_created"] is True
        assert job["auto_copied"] is True
        assert job["origin_version"] == "1.0.0"
        assert job["base_version"] == "1.0.1"
        assert job["base_semantic_hash"] == job["semantic_hash"], "作业基准 = 副本语义哈希"

        versions = client.get("/api/playbooks/traffic.collision/versions", headers=auth).json()
        tenant_rows = [item for item in versions["items"] if item["source"] == "tenant"]
        assert [item["version"] for item in tenant_rows] == ["1.0.1"], "只复制一次"
        builtin_rows = [item for item in versions["items"] if item["source"] == "builtin"]
        assert [item["version"] for item in builtin_rows] == ["1.0.0"], "内置版本不得被改"

        applied = _apply(client, auth, job, flow_id="traffic.collision")
        assert applied.status_code == 200, applied.text
        assert applied.json()["version"] == "1.0.2"

        # 租户副本优先：apply 之后刷新页面能读到新版本（内置只作 fallback）
        read = client.get("/api/playbooks/traffic.collision", headers=auth).json()
        assert read["source"] == "tenant"
        assert read["version"] == "1.0.2"
        assert read["persisted"] is True

        # 内置原版仍可只读对照（不改内置）
        pinned = client.get("/api/playbooks/traffic.collision?view=version&version=1.0.0",
                            headers=auth)
        assert pinned.status_code == 200, pinned.text
        assert pinned.json()["source"] == "builtin"
        assert pinned.json()["version"] == "1.0.0"

    def test_first_instruction_accepts_builtin_base(self, client: TestClient):
        """内置 flow 首次 harness：请求带内置 base 也不能判 stale（本次自动复制为基准）。"""
        _, auth, _tenant = _admin(client)
        builtin = client.get("/api/playbooks/traffic.collision", headers=auth).json()
        assert builtin["source"] == "builtin" and builtin["version"] == "1.0.0"

        r = client.post("/api/playbooks/traffic.collision/harness/instructions", headers=auth,
                        json={"instruction": "把最后的报告步骤改成需要人工确认",
                              "base_version": "1.0.0",
                              "base_semantic_hash": builtin["semantic_hash"]})
        assert r.status_code == 201, r.text
        job = r.json()
        assert job["status"] == "succeeded", job
        assert job["auto_copied"] is True
        assert job["base_version"] == "1.0.1"
        assert job["base_semantic_hash"] == r.json()["semantic_hash"]
        assert job["proposed_version"] == "1.0.2"

        # 用作业回报的新基准 apply：不需要前端再自愈一次
        applied = _apply(client, auth, job, flow_id="traffic.collision")
        assert applied.status_code == 200, applied.text
        assert applied.json()["version"] == "1.0.2"

        # 再发一条：这次基准已同步，正常 201（不再 409）
        again = client.post("/api/playbooks/traffic.collision/harness/instructions", headers=auth,
                            json={"instruction": "把 skill 的 acceptance 改成必须给出覆盖",
                                  "base_version": applied.json()["version"],
                                  "base_semantic_hash": applied.json()["semantic_hash"]})
        assert again.status_code == 201, again.text
        assert again.json()["status"] == "succeeded"
        assert again.json()["auto_copied"] is False

    def test_first_instruction_with_stale_builtin_hash_still_409(self, client: TestClient):
        """自动复制只接受「本次复制来源的那份内置 IR」，别的哈希仍是 stale。"""
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        r = client.post(f"/api/playbooks/{FLOW}/harness/instructions", headers=auth,
                        json={"instruction": "把最后的报告步骤改成需要人工确认",
                              "base_semantic_hash": "deadbeef"})
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "playbook_stale_draft"

    def test_creating_requires_author_role(self, client: TestClient):
        _, admin_auth, tenant_id = _admin(client)
        inv = client.post("/api/admin/invites", headers=admin_auth,
                          json={"tenant_id": tenant_id, "role": "member"})
        assert inv.status_code == 201, inv.text
        r = client.post("/api/auth/register", headers=H, json={
            "username": "harness_member", "password": "Passw0rd-123",
            "org": "member org", "invite_code": inv.json()["token"],
        })
        assert r.status_code == 201, r.text
        assert r.json()["user"]["role"] == "member"
        member = {**H, "Authorization": f"Bearer {r.json()['token']}"}
        created = client.post("/api/playbooks", headers=member,
                              json={"pack_id": "traffic", "flow_id": FLOW})
        assert created.status_code == 403
        assert created.json()["error"]["code"] == "forbidden"
        instruction = client.post(f"/api/playbooks/{FLOW}/harness/instructions",
                                  headers=member, json={"instruction": "改名"})
        assert instruction.status_code == 403


# ---------------------------------------------------------------------------
# 6. 输入校验 + 失败作业的真实状态
# ---------------------------------------------------------------------------
class TestInstructionValidation:
    def test_empty_instruction_is_422(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        for body in ({}, {"instruction": "   "}):
            r = client.post(f"/api/playbooks/{FLOW}/harness/instructions",
                            headers=auth, json=body)
            assert r.status_code == 422, r.text
            error = r.json()["error"]
            assert error["code"] == "invalid_input"
            assert error["details"]["field"] == "instruction"
            assert error["detail_zh"] and error["detail_en"]

    def test_invalid_scope_and_max_ops(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        bad_scope = client.post(f"/api/playbooks/{FLOW}/harness/instructions", headers=auth,
                                json={"instruction": "把 report 标题改成出报告", "scope": "nope"})
        assert bad_scope.status_code == 400
        assert bad_scope.json()["error"]["code"] == "validation_failed"
        bad_max = client.post(f"/api/playbooks/{FLOW}/harness/instructions", headers=auth,
                              json={"instruction": "把 report 标题改成出报告", "max_ops": 99})
        assert bad_max.status_code == 422
        assert bad_max.json()["error"]["details"]["field"] == "max_ops"
        missing_node = client.post(f"/api/playbooks/{FLOW}/harness/instructions", headers=auth,
                                   json={"instruction": "把 report 标题改成出报告",
                                         "scope": "node:ghost"})
        assert missing_node.status_code == 400
        assert missing_node.json()["error"]["code"] == "validation_failed"

    def test_unsupported_instruction_is_failed_not_success(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        job = _instructions(client, auth, "让流程更聪明一点")
        assert job["status"] == "failed", "认不出的指令不能返回 succeeded"
        assert job["stage"] == "generate_patch"
        assert job["error"]["code"] == "unsupported_instruction"
        assert job["error"]["detail_zh"] and job["error"]["detail_en"]
        assert job["patch"]["ops"] == []
        assert job["proposed_version"] == ""
        steps = {step["name"]: step for step in job["steps"]}
        assert steps["read_ir"]["status"] == "succeeded"
        assert steps["generate_patch"]["status"] == "failed"
        assert steps["validate"]["status"] == "pending"

        # 失败作业不可应用
        r = _apply(client, auth, job)
        assert r.status_code == 409
        assert r.json()["error"]["code"] == "job_not_applicable"
        versions = client.get(f"/api/playbooks/{FLOW}/versions", headers=auth).json()
        assert [item["version"] for item in versions["items"]] == ["1.0.1"]

    def test_scope_violation_reported_as_unsupported(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        job = _instructions(client, auth, "把 input 的 acceptance 改成先校验可解码",
                            scope="node:report")
        assert job["status"] == "failed"
        assert job["error"]["code"] == "scope_violation"

    def test_stale_base_is_409(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        r = client.post(f"/api/playbooks/{FLOW}/harness/instructions", headers=auth,
                        json={"instruction": "把最后的报告步骤改成需要人工确认",
                              "base_version": "9.9.9"})
        assert r.status_code == 409, r.text
        error = r.json()["error"]
        assert error["code"] == "playbook_stale_draft"
        assert error["details"]["current_version"] == "1.0.1"
        assert error["detail_zh"] and error["detail_en"]

    def test_create_duplicate_and_unknown_pack(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        dup = client.post("/api/playbooks", headers=auth,
                          json={"pack_id": "traffic", "flow_id": FLOW})
        assert dup.status_code == 409
        assert dup.json()["error"]["code"] == "playbook_exists"
        assert dup.json()["error"]["details"]["existing_version"] == "1.0.1"

        ghost = client.post("/api/playbooks", headers=auth,
                            json={"pack_id": "ghost_pack", "flow_id": "ghost.flow"})
        assert ghost.status_code == 404
        assert ghost.json()["error"]["code"] == "not_found"
        assert ghost.json()["error"]["details"]["field"] == "pack_id"

        bad_lang = client.post("/api/playbooks", headers=auth, json={
            "pack_id": "traffic", "flow_id": "traffic.bad_lang",
            "display_name": {"zh": "只有中文"}})
        assert bad_lang.status_code == 422
        assert bad_lang.json()["error"]["code"] == "invalid_input"


# ---------------------------------------------------------------------------
# 7. 取消作业
# ---------------------------------------------------------------------------
class TestCancel:
    def test_cancel_succeeded_job(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        job = _instructions(client, auth, "把最后的报告步骤改成需要人工确认")
        r = client.post(f"/api/playbooks/{FLOW}/harness/jobs/{job['job_id']}/cancel",
                        headers=auth, json={"reason": "指令写错了"})
        assert r.status_code == 200, r.text
        payload = r.json()
        assert payload["job"]["status"] == "canceled"
        assert payload["job"]["cancel_reason"] == "指令写错了"
        assert payload["canceled_at"]
        assert payload["job"]["applied_version"] == ""

    def test_cancel_terminal_job_is_409(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        job = _instructions(client, auth, "把最后的报告步骤改成需要人工确认")
        applied = _apply(client, auth, job)
        assert applied.status_code == 200

        r = client.post(f"/api/playbooks/{FLOW}/harness/jobs/{job['job_id']}/cancel",
                        headers=auth, json={})
        assert r.status_code == 409, r.text
        error = r.json()["error"]
        assert error["code"] == "invalid_state_transition"
        assert error["details"]["job_status"] == "applied"
        assert error["detail_zh"] and error["detail_en"]
        # 取消不改已生成的版本
        versions = client.get(f"/api/playbooks/{FLOW}/versions", headers=auth).json()
        assert [item["version"] for item in versions["items"]] == ["1.0.2", "1.0.1"]

    def test_cancel_reason_limit(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        job = _instructions(client, auth, "把最后的报告步骤改成需要人工确认")
        r = client.post(f"/api/playbooks/{FLOW}/harness/jobs/{job['job_id']}/cancel",
                        headers=auth, json={"reason": "x" * 201})
        assert r.status_code == 422
        assert r.json()["error"]["details"]["field"] == "reason"


# ---------------------------------------------------------------------------
# 8. 路由注册 / OpenAPI
# ---------------------------------------------------------------------------
def test_write_routes_are_registered(client: TestClient):
    _admin(client)
    spec = client.get("/api/openapi.json").json()
    for path, method in (
        ("/api/playbooks", "post"),
        ("/api/playbooks/{flow_id}/draft", "put"),
        ("/api/playbooks/{flow_id}/harness/instructions", "post"),
        ("/api/playbooks/{flow_id}/harness/jobs/{job_id}", "get"),
        ("/api/playbooks/{flow_id}/harness/jobs/{job_id}/apply", "post"),
        ("/api/playbooks/{flow_id}/harness/jobs/{job_id}/cancel", "post"),
        ("/api/playbooks/{flow_id}/diff", "get"),
    ):
        assert path in spec["paths"], path
        assert method in spec["paths"][path], f"{method.upper()} {path}"
    # 读端点没有被吞掉
    for path in ("/api/playbooks", "/api/playbooks/packs", "/api/playbooks/node-types",
                 "/api/playbooks/{flow_id}"):
        assert path in spec["paths"], path


# ---------------------------------------------------------------------------
# 9. GET diff 的版本解析
# ---------------------------------------------------------------------------
class TestDiffEndpoint:
    def test_diff_requires_both_versions(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        r = client.get(f"/api/playbooks/{FLOW}/diff?from=1.0.1", headers=auth)
        assert r.status_code == 400
        assert r.json()["error"]["code"] == "validation_failed"
        assert r.json()["error"]["details"]["field"] == "to"

    def test_diff_builtin_versions_is_empty(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        r = client.get("/api/playbooks/traffic.collision/diff?from=1.0.0&to=1.0.0",
                       headers=auth)
        assert r.status_code == 200, r.text
        payload = r.json()
        assert payload["from"]["source"] == "builtin"
        assert payload["diff"] == [] and payload["high_risk"] == []

    def test_diff_one_sided_missing_version_is_404(self, client: TestClient):
        _, auth, _tenant = _admin(client)
        _create_copy(client, auth)
        r = client.get(f"/api/playbooks/{FLOW}/diff?from=1.0.1&to=9.9.9", headers=auth)
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "not_found"
        assert r.json()["error"]["details"]["field"] == "version"
