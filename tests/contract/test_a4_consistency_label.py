"""033 T103 / FR-076：A4 旁路迁移前的口径标注契约。

A4 目前仍走 `investigation.investigate` + dossier 的**旁路**，不是同一循环的 for-each，
执行口径与账本和勘查循环不一致。迁移完成前，dossier 产物与 A4 执行响应必须带：

- `execution_consistency = "bypass_pending_migration"`
- `execution_consistency_note = {zh, en}`（双语说明，点明 for-each 迁移未完成）

标注是**附加字段**：不得改变既有 status / dossier / timeline / plan 字段与红线声明。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from support import H, client, login_admin, make_video, settings, upload_seed_video  # noqa: F401

pytestmark = pytest.mark.contract

LABEL = "bypass_pending_migration"


def _assert_label(payload: dict, where: str) -> None:
    assert payload.get("execution_consistency") == LABEL, where
    note = payload.get("execution_consistency_note")
    assert isinstance(note, dict), where
    assert note.get("zh") and note.get("en"), where
    assert "for-each" in note["zh"] and "for-each" in note["en"], where
    assert "迁移" in note["zh"], where
    assert "migration" in note["en"].lower(), where


def _two_videos(c: TestClient, tmp_path) -> list[str]:
    login_admin(c)
    first = upload_seed_video(c, make_video(tmp_path / "a4a.mp4", 1.0), "a4a.mp4")
    second = upload_seed_video(c, make_video(tmp_path / "a4b.mp4", 1.0), "a4b.mp4")
    return [first["id"], second["id"]]


def test_investigate_dossier_carries_label_without_changing_fields(
    client: TestClient, tmp_path,
) -> None:
    video_ids = _two_videos(client, tmp_path)
    r = client.post("/api/agent/investigate", headers=H,
                    json={"video_ids": video_ids, "query": ""})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == "ok"

    # 标注既在 A4 响应上，也在 dossier 产物里（产物转存/离线读取时不会丢）。
    _assert_label(data, "response")
    _assert_label(data["dossier"], "dossier")

    # 原字段不变：dossier 形状与红线声明照旧。
    dossier = data["dossier"]
    for key in ("timeline", "candidate_links", "coverage_gaps", "unexplained_periods",
                "limitations", "evidence_coverage", "report", "videos", "search_status"):
        assert key in dossier, key
    assert dossier["level"] == "A4"
    assert "身份确认" in dossier["report"]["zh"]
    assert "责任" in dossier["report"]["zh"]
    assert data["timeline"]["alignment"] in ("exact", "unknown")
    assert isinstance(data["run"], dict) and data["run"]
    # A4 旁路没有新增"执行体成功"的假象：status 仍是 ok，不是 completed。
    assert dossier["level"] == "A4"


def test_a4_plan_confirmation_execution_carries_label(
    client: TestClient, tmp_path,
) -> None:
    video_ids = _two_videos(client, tmp_path)
    chat = client.post("/api/agent/chat", headers=H, json={
        "text": "这两段里有哪些相似片段", "video_ids": video_ids,
    }).json()
    result = chat["result"]
    # A4 计划响应即声明"这次执行走未迁移的旁路"；消息历史里也保留同一标注。
    _assert_label(chat, "chat A4 response")
    _assert_label(chat["messages"][-1]["payload"], "chat A4 message payload")
    # A4 本身仍要求确认（原有行为不变）。
    assert result["ladder"]["level"] == "A4"
    assert result["requires_confirmation"] is True
    plan = result["plan"]
    confirmation = result["confirmation"]

    r = client.post(f"/api/agent/plans/{plan['plan_id']}/confirm", headers=H,
                    json={"token": confirmation["confirmation_token"]})
    assert r.status_code == 202, r.text
    data = r.json()
    execution = data["execution"]
    _assert_label(execution, "execution")
    _assert_label(execution["dossier"], "execution.dossier")

    # 原字段不变：执行状态、dossier 内容与 plan 状态都照旧。
    assert execution["status"] == "completed"
    assert execution["dossier"]["level"] == "A4"
    assert "candidate_links" in execution["dossier"]
    assert data["plan"]["status"] == "completed"


def test_unavailable_a4_result_still_carries_label(
    client: TestClient, settings,
) -> None:
    """失败也是一次 A4 执行：不能只在成功时标注口径。"""
    login_admin(client)
    from panoptes.agent import investigation

    row = client.app.state.db.one(
        "SELECT tenant_id, id FROM users WHERE username = ?", ("jamespang",))
    principal = dict(row)
    result = investigation.investigate(
        client.app.state.db, settings,
        tenant_id=principal["tenant_id"], user_id=principal["id"],
        video_ids=["v_not_owned"],
    )
    assert result["status"] == "unavailable"
    assert result["reason"] == "no_videos"
    _assert_label(result, "unavailable")
    assert result["message"]["zh"] and result["message"]["en"]


def test_label_constant_is_machine_readable_and_immutable() -> None:
    from panoptes.agent import investigation

    assert investigation.EXECUTION_CONSISTENCY == LABEL
    label = investigation.consistency_label()
    assert label["execution_consistency"] == LABEL
    assert set(label["execution_consistency_note"]) == {"zh", "en"}
    # 返回的是副本：调用方改响应不应污染常量（否则后续响应会被改掉）。
    label["execution_consistency_note"]["zh"] = "mutated"
    assert investigation.EXECUTION_CONSISTENCY_NOTE["zh"] != "mutated"
