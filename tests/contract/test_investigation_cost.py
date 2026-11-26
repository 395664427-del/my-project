"""T106 契约：按能力的成本报表（033 FR-096 / SC-012）。

三条线：

1. **可直接归因**：`by_capability()` 按 `capability > op > role` 聚合 tokens /
   墙钟 / cpu / 金额 / 帧，并给出份额；`merge`（合并/调度）是公共成本，单独列。
2. **端点只读且不编数字**：`GET /api/investigations/{id}/cost` 从账本逐笔汇总；
   未知用量计入 `unknown_entries` 而不是 0；没有账本时 `available=false`、
   `totals=null` + 双语说明（不是"成本为 0"）。
3. **租户 + 属主隔离**：跨用户与不存在同形 404；未登录 401。
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from panoptes.agent.loop import cost as cost_mod
from panoptes.agent.loop import store as investigation_store
from panoptes.agent.loop.state import InvestigationState
from support import H, client, login_admin, register_user, settings  # noqa: E402,F401

pytestmark = pytest.mark.contract


@pytest.fixture()
def api(client: TestClient, settings):
    """打开勘查能力并登录管理员。"""
    settings.investigation_enabled = True
    login_admin(client)
    return client


def _admin(client: TestClient) -> dict:
    return dict(client.app.state.db.one(
        "SELECT id, tenant_id FROM users WHERE username = ?", ("jamespang",)))


def _seed(client: TestClient, entries: list[dict], *, question: str = "这次勘查花了多少") -> str:
    """直接落一份带账本的勘查状态：不跑管线、不碰网关。"""
    db = client.app.state.db
    admin = _admin(client)
    state = InvestigationState.new(question=question, lang="zh", video_id="v_cost", duration_s=30.0)
    for entry in entries:
        state = state.record_cost(entry)
    investigation_store.save(db, state, tenant_id=admin["tenant_id"], user_id=admin["id"])
    return state.investigation_id


def _ledger_entries() -> list[dict]:
    """四笔真实形态的账：LLM 规划 / 视觉 / 合并（公共成本）/ 工具（无 token）。"""
    return [
        cost_mod.new_entry(role="make_plan", input_tokens=100, output_tokens=20, wall_ms=500.0),
        cost_mod.new_entry(role="vision", input_tokens=900, output_tokens=None,
                           wall_ms=1200.0, frames=8),
        cost_mod.new_entry(role="merge", input_tokens=10, output_tokens=5, wall_ms=100.0),
        cost_mod.new_entry(role="tool", wall_ms=300.0, cpu_s=0.4, frames=4),
    ]


# ---------------------------------------------------------------------------
# 报表内容
# ---------------------------------------------------------------------------
def test_cost_report_attributes_by_capability(api: TestClient) -> None:
    investigation_id = _seed(api, _ledger_entries())
    r = api.get(f"/api/investigations/{investigation_id}/cost", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["available"] is True
    assert body["ledger"] == {"present": True, "entries": 4}
    assert body["lang"] in ("zh", "en")

    totals = body["totals"]
    assert totals["entries"] == 4
    assert totals["tokens"] == pytest.approx(1035.0)   # 100+20 + 900 + 10+5 + 0（工具未知）
    assert totals["wall_ms"] == pytest.approx(2100.0)
    assert totals["cpu_s"] == pytest.approx(0.4)
    assert totals["frames"] == pytest.approx(12.0)
    assert totals["unknown_entries"] == 1, "工具调用没有 token 用量，必须计未知而不是 0"

    rows = {row["capability"]: row for row in body["capabilities"]}
    assert set(rows) == {"vision", "make_plan", "tool"}
    assert "merge" not in rows, "合并/调度是公共成本，不能冒充具体能力"
    assert rows["vision"]["tokens"] == pytest.approx(900.0)
    assert rows["vision"]["frames"] == pytest.approx(8.0)
    assert rows["vision"]["label_zh"] == "视觉取证"
    assert rows["vision"]["label_en"] == "vision evidence"
    assert rows["tool"]["unknown_entries"] == 1
    assert rows["tool"]["tokens"] == pytest.approx(0.0)
    assert body["capabilities"][0]["capability"] == "vision", "按份额降序"
    assert body["capabilities"][0]["share"] > rows["make_plan"]["share"]

    assert body["common"]["capabilities"][0]["capability"] == "merge"
    assert body["common"]["totals"]["entries"] == 1
    assert body["unattributed"]["capabilities"] == []

    # SC-012：归因到 ≥90% 的已用预算（1020/1035）
    assert body["attributed_share"] == pytest.approx(1020.0 / 1035.0, abs=1e-4)
    assert body["meets_target"] is True
    assert body["target"] == pytest.approx(0.9)
    budget = body["budget"]
    assert budget["axis"] == "tokens"
    assert budget["ratio"] == pytest.approx(1020.0 / 1035.0, abs=1e-4)
    assert budget["meets_target"] is True

    assert "按能力归因" in body["summary_zh"]
    assert "未知用量 1 笔" in body["summary_zh"]
    assert "attributable" in body["summary_en"]
    assert body["note_zh"] and body["note_en"]


def test_cost_report_keeps_unknown_usage_out_of_sums(api: TestClient) -> None:
    investigation_id = _seed(api, [
        cost_mod.new_entry(role="tool", wall_ms=800.0),
        cost_mod.new_entry(role="vision", wall_ms=200.0, cpu_s=0.2),
    ])
    body = api.get(f"/api/investigations/{investigation_id}/cost", headers=H).json()

    assert body["totals"]["tokens"] == pytest.approx(0.0)
    assert body["totals"]["input_tokens"] == pytest.approx(0.0)
    assert body["totals"]["output_tokens"] == pytest.approx(0.0)
    assert body["totals"]["unknown_entries"] == 2
    # token 全未知时，份额基准退到墙钟，而不是"0 token 各占 0%"
    assert body["share_basis"] == "wall_ms"
    assert body["capabilities"][0]["share"] == pytest.approx(0.8)
    assert body["capabilities"][0]["shares"]["tokens"] is None


def test_cost_report_without_ledger_is_an_explanation_not_zero(api: TestClient) -> None:
    investigation_id = _seed(api, [])
    r = api.get(f"/api/investigations/{investigation_id}/cost", headers=H)
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["available"] is False
    assert body["ledger"]["present"] is False
    assert body["totals"] is None, "没有账本时不得给出 0 之类的数字"
    assert body["capabilities"] == []
    assert body["common"] is None
    assert body["attributed_share"] is None
    assert body["meets_target"] is None
    assert body["budget"] is None
    assert "没有成本账本" in body["summary_zh"]
    assert "没有记录" in body["summary_zh"] and "成本为零" in body["summary_zh"]
    assert "no cost ledger" in body["summary_en"]
    assert "no record" in body["summary_en"]


def test_cost_endpoint_is_read_only(api: TestClient) -> None:
    investigation_id = _seed(api, _ledger_entries())
    db = api.app.state.db
    before = dict(db.one(
        "SELECT state_version, state_json FROM investigation_states WHERE investigation_id = ?",
        (investigation_id,)))
    r = api.get(f"/api/investigations/{investigation_id}/cost", headers=H)
    assert r.status_code == 200, r.text
    after = dict(db.one(
        "SELECT state_version, state_json FROM investigation_states WHERE investigation_id = ?",
        (investigation_id,)))
    assert after == before, "只读端点不得改动状态（含 state_version）"
    # 报表不是"把 JSON 原样吐回来"：它确实是聚合结构
    assert "capabilities" in json.loads(json.dumps(r.json()))


# ---------------------------------------------------------------------------
# 鉴权与租户隔离
# ---------------------------------------------------------------------------
def test_cost_endpoint_requires_auth(client: TestClient) -> None:
    r = client.get("/api/investigations/inv_x/cost", headers=H)
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "unauthenticated"


def test_cost_404_is_same_shape_for_missing_and_cross_user(client: TestClient, settings) -> None:
    settings.investigation_enabled = True
    login_admin(client)
    investigation_id = _seed(client, _ledger_entries())
    ok = client.get(f"/api/investigations/{investigation_id}/cost", headers=H)
    assert ok.status_code == 200, ok.text

    missing = client.get("/api/investigations/inv_does_not_exist/cost", headers=H)
    assert missing.status_code == 404

    register_user(client, "cost_bob")
    other_login = client.post("/api/auth/login", headers=H,
                              json={"username": "cost_bob", "password": "Passw0rd-123"})
    assert other_login.status_code == 200, other_login.text
    cross = client.get(f"/api/investigations/{investigation_id}/cost", headers=H)
    assert cross.status_code == 404

    cross_error = cross.json()["error"]
    missing_error = missing.json()["error"]
    assert cross_error["code"] == missing_error["code"] == "not_found"
    # 同形：文案逐字一致（只有 request_id 允许不同），不能靠差别反推"存在但无权"
    assert cross_error.get("detail_zh") == missing_error.get("detail_zh")
    assert cross_error.get("detail_en") == missing_error.get("detail_en")
    assert cross_error["lang"] in ("zh", "en")


# ---------------------------------------------------------------------------
# by_capability 纯函数口径
# ---------------------------------------------------------------------------
def test_by_capability_prefers_op_and_keeps_common_and_unattributed() -> None:
    entries = [
        # 账本 schema（investigation-state@1）暂不容纳 op；这里用普通 dict 验证
        # by_capability 的 "op 优先于 role" 口径（接线时先扩 schema 再落 op）。
        {**cost_mod.new_entry(role="tool", input_tokens=10, output_tokens=5, wall_ms=100.0),
         "op": "measure"},
        {**cost_mod.new_entry(role="tool", input_tokens=20, output_tokens=10, wall_ms=100.0),
         "op": "measure"},
        cost_mod.new_entry(role="merge", input_tokens=5, output_tokens=5, wall_ms=50.0),
        {"role": "", "wall_ms": 10.0},  # 没写任何能力字段 → unattributed
    ]
    report = cost_mod.by_capability(entries)

    rows = {row["capability"]: row for row in report["capabilities"]}
    assert set(rows) == {"measure"}, "op 优先于 role，两笔工具成本归到同一能力"
    assert rows["measure"]["entries"] == 2
    assert rows["measure"]["tokens"] == pytest.approx(45.0)
    assert report["common"]["capabilities"][0]["capability"] == "merge"
    assert report["unattributed"]["totals"]["entries"] == 1
    assert report["unattributed"]["capabilities"][0]["capability"] == "unattributed"
    # 未归因那一笔没有 token，不进 token 合计；归因份额 = 45/55
    assert report["totals"]["tokens"] == pytest.approx(55.0)
    assert report["attributed_share"] == pytest.approx(45.0 / 55.0, abs=1e-4)
    assert report["meets_target"] is False, "低于 90% 时必须如实标未达标"
    assert sum(row["shares"]["tokens"] or 0.0 for row in report["capabilities"]) == pytest.approx(45.0 / 55.0)
    assert report["budget"] is None, "没传预算时不编一个预算块"


def test_by_capability_budget_block_is_not_applicable_without_usage() -> None:
    report = cost_mod.by_capability(
        [cost_mod.new_entry(role="vision")],
        budget={"dims": {"tokens": {"total": 0, "used": 0},
                         "frames": {"total": 0, "used": 0},
                         "cpu_s": {"total": 0, "used": 0},
                         "wall_s": {"total": 0, "used": 0}}},
    )
    block = report["budget"]
    assert block["axis"] is None
    assert block["ratio"] is None
    assert block["meets_target"] is None, "没有已用预算时不得假装达标"
    assert "不适用" in block["note_zh"]
    assert "does not apply" in block["note_en"]
    assert report["meets_target"] is None
