"""回归：跨轮交付引用必须与交付账本同步裁剪（2026-11-18 线上 500）。

**事故**：用户在对话里先问"统计本片段内：传球多少次…"（命中"片段"→ 产生一个
clip 交付要求），再追问"对，我需要你全片分析"（本轮不要求任何交付物）。
第二轮 `POST /api/agent/chat` 直接 500。

**根因**：上一轮的问题节点会带着旧的 `delivery_ids` 继承到下一轮，而账本
（DeliveryState）把"本轮不再要求的一次性交付"移出了账本。于是
`QuestionGraph.delivery_ids` 解析不到 `DeliveryState`，
WorkingSet 校验抛 `QuestionGraph.delivery_ids 必须解析到 DeliveryState`。

**修法**：图与账本用同一个口径（`core._surviving_delivery_ids`）裁剪——
本轮要求的交付 + 上一轮**已交付**的交付才算仍然成立。
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from panoptes.agent import core
from panoptes.agent.session.service import InvestigationSession, SessionTurnResult
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration

OWNER = {"tenant_id": "tenant_reg", "user_id": "user_reg"}
INV = "inv_delivery_reference_reg"


def _video(video_id: str = "vid_reg") -> dict[str, Any]:
    return {
        "id": video_id,
        "duration_s": 42.0,
        "width": 1280,
        "height": 720,
        "timebase_id": f"tb_{video_id}",
        "timebase_version": "decoded-v1",
        "sha256": "a" * 64,
    }


def _source_refs(video_id: str = "vid_reg") -> list[dict[str, Any]]:
    return [{
        "source_id": video_id,
        "content_hash": "a" * 64,
        "timebase_id": f"tb_{video_id}",
        "timebase_version": "decoded-v1",
        "media_kind": "video",
        "duplicate_of": None,
        "independence_group_id": "source-group-reg",
    }]


def _service(db: Database) -> InvestigationSession:
    return InvestigationSession(
        db,
        **OWNER,
        tools=(),
        turn_runner=lambda _context: SessionTurnResult(),
        evidence_graph_loader=lambda _ref: None,
        config_hash="reg.delivery-reference@1",
    )


def _contract(text: str, *, current=None):
    return core._session_contract(
        investigation_id=INV,
        tenant_id=OWNER["tenant_id"],
        user_id=OWNER["user_id"],
        text=text,
        lang="zh",
        profile_id="prof_reg",
        context={},
        videos=[_video()],
        current=current,
    )


def test_follow_up_without_delivery_request_does_not_break_working_set(tmp_path: Path) -> None:
    """第二轮不再要求交付时，图与账本必须同步裁剪（旧代码在这里 500）。"""
    db = Database(tmp_path / "delivery-reference.db")
    service = _service(db)

    # Turn 1：明确要求导出片段 → 产生一个 required 的 clip 交付要求。
    contract1 = _contract("给我一个片段并统计传球多少次、投篮多少次、成功进球多少次")
    assert [item.kind for item in contract1.delivery_requirements] == ["clip"]
    graph1 = core._session_graph(contract1)
    assert graph1.questions[0].delivery_ids == (contract1.delivery_requirements[0].delivery_id,)

    created = service.create(
        investigation_id=INV,
        task_contract=contract1,
        question_graph=graph1,
        source_refs=_source_refs(),
        idempotency_key="reg-create-0001",
        prompt_version="reg.delivery-reference@1",
    )
    assert created.working_set_revision == 1

    # Turn 2：本轮不要求任何交付物（"全片分析"不含交付物关键词）。
    current = service.get(INV)
    contract2 = _contract("对，我需要你全片分析", current=current)
    assert contract2.delivery_requirements == ()
    graph2 = core._session_graph(contract2, current=current)
    delivery2 = core._turn_deliveries(contract2, current=current)
    assert delivery2 is not None

    # 图引用的交付 id 必须都能在账本里解析到（WorkingSet 校验的硬约束）。
    referenced = {did for node in graph2.questions for did in (node.delivery_ids or ())}
    present = {item.delivery_id for item in delivery2.items}
    assert referenced <= present, "QuestionGraph.delivery_ids 必须解析到 DeliveryState"

    # 真实接缝：service.turn 会组装 WorkingSet 并跑全量校验（旧代码在此抛 ValidationError）。
    result = service.turn(
        INV,
        task_contract=contract2,
        expected_working_set_revision=created.working_set_revision,
        idempotency_key="reg-turn-0002",
        question_graph=graph2,
        delivery_state=delivery2,
    )
    assert result.investigation_id == INV
    assert result.working_set_revision > created.working_set_revision
    working_set = result.session["working_set"]
    assert working_set["question_graph"]["questions"], "图必须有子问题"
    assert working_set["delivery_state"]["items"] == []


def test_delivered_delivery_survives_follow_up_turn(tmp_path: Path) -> None:
    """上一轮**已交付**的交付是既成事实：账本与引用都必须留住它。"""
    db = Database(tmp_path / "delivered-survives.db")
    service = _service(db)

    contract1 = _contract("给我一个片段")
    graph1 = core._session_graph(contract1)
    delivery_id = contract1.delivery_requirements[0].delivery_id
    delivered = core._turn_deliveries(contract1)
    assert delivered is None, "首轮没有上一轮账本时返回 None（沿用既有行为）"

    created = service.create(
        investigation_id=INV,
        task_contract=contract1,
        question_graph=graph1,
        source_refs=_source_refs(),
        idempotency_key="reg-create-delivered-0001",
        prompt_version="reg.delivery-reference@1",
    )
    assert created.working_set_revision == 1
    current = service.get(INV)
    delivery_state = current.session["working_set"]["delivery_state"]
    assert [item["delivery_id"] for item in delivery_state["items"]] == [delivery_id]
    # 模拟"上一轮已交付"：产物真实存在时 id 必须继续成立。
    delivery_state["items"][0]["status"] = "delivered"
    delivery_state["items"][0]["artifact_refs"] = [{
        "artifact_id": "art_reg",
        "kind": "clip",
        "sha256": "b" * 64,
        "content_type": "video/mp4",
        "size_bytes": 1024,
        "download_ref": "session/reg/clip.mp4",
    }]
    delivery_state["items"][0]["validation"] = {
        "exists": True,
        "schema_valid": True,
        "content_valid": True,
        "references_valid": True,
        "bilingual_valid": True,
        "checked_at": datetime.now(UTC).isoformat(),
        "error_codes": [],
    }
    current.session["working_set"]["delivery_state"] = delivery_state

    contract2 = _contract("继续看第 30 秒", current=current)
    assert contract2.delivery_requirements == ()
    graph2 = core._session_graph(contract2, current=current)
    delivery2 = core._turn_deliveries(contract2, current=current)
    assert delivery2 is not None
    assert [item.delivery_id for item in delivery2.items] == [delivery_id]
    referenced = {did for node in graph2.questions for did in (node.delivery_ids or ())}
    assert referenced <= {item.delivery_id for item in delivery2.items}
