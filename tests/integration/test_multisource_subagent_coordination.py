"""046 US5 (T034): Multi-source SubagentRail dynamic dispatch, cross-tenant 404 isolation, and legacy bypass removal."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, core
from panoptes.agent.harness import HarnessBudget, HarnessRuntime, ROLE_TOOLS, TOOL_SPECS
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.invocation import ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import (
    CountSemantics,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.platform import repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration


def _make_video(path: Path, color: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8.0, (160, 90))
    for _ in range(16):
        img = np.full((90, 160, 3), 25, dtype=np.uint8)
        img[20:70, 30:80] = color
        writer.write(img)
    writer.release()
    return path


def test_core_removes_legacy_multi_video_observe_agent_bypass(tmp_path: Path, monkeypatch) -> None:
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path, embedded_worker=False, agent_runtime="off")
    db = Database(settings.db_path)
    u = repo.bootstrap_admin(db, username="u_multi", password="pw-non-prod", tenant_name="TMulti")["user"]
    v1_path = _make_video(settings.var_dir / "uploads" / "cam_a.mp4", (200, 50, 50))
    v2_path = _make_video(settings.var_dir / "uploads" / "cam_b.mp4", (50, 200, 50))
    v1 = repo.create_video(
        db, tenant_id=u["tenant_id"], user_id=u["id"], name="cam_a.mp4",
        rel_path="uploads/cam_a.mp4", size_bytes=v1_path.stat().st_size,
        probe={"duration_s": 2.0, "fps": 8, "width": 160, "height": 90, "n_frames": 16}, sha256="a" * 64,
    )
    v2 = repo.create_video(
        db, tenant_id=u["tenant_id"], user_id=u["id"], name="cam_b.mp4",
        rel_path="uploads/cam_b.mp4", size_bytes=v2_path.stat().st_size,
        probe={"duration_s": 2.0, "fps": 8, "width": 160, "height": 90, "n_frames": 16}, sha256="b" * 64,
    )
    resolved = SimpleNamespace(configured=True, vision=True, vision_ok=True, fast_model="m", strong_model="m", source="t", base_url="http://127.0.0.1:9/v1", api_key="k")
    monkeypatch.setattr(core, "_resolve_model", lambda *a, **kw: (resolved, ""))

    legacy_called: list[bool] = []

    def _legacy_obs(**_kw):
        legacy_called.append(True)
        raise AssertionError("Legacy multi-video observe_agent bypass must not run")

    res = core.handle_turn(
        db, settings, None,
        tenant_id=u["tenant_id"], user_id=u["id"],
        conversation_id="conv_no_bypass",
        text="两段视频里是不是同一辆车？",
        video_ids=[v1["id"], v2["id"]],
        observe_agent=_legacy_obs,
        session_turn_runner=None,
    )
    assert legacy_called == []
    assert res["status"] == "degraded"
    assert any("investigation_session_runtime_unavailable" in str(d) for d in res["degradations"])


def test_investigate_source_subagent_rail_and_cross_tenant_404(tmp_path: Path, monkeypatch) -> None:
    assert "investigate_source" in TOOL_SPECS
    assert "investigate_source" in ROLE_TOOLS["assistant"]

    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path, embedded_worker=False, agent_runtime="off")
    db = Database(settings.db_path)
    owner = repo.bootstrap_admin(db, username="owner_m", password="pw-non-prod", tenant_name="TOwner")["user"]
    alien = repo.bootstrap_admin(db, username="alien_m", password="pw-non-prod", tenant_name="TAlien")["user"]

    va_path = _make_video(settings.var_dir / "uploads" / "a.mp4", (220, 40, 40))
    vb_path = _make_video(settings.var_dir / "uploads" / "b.mp4", (40, 220, 40))
    vc_path = _make_video(settings.var_dir / "uploads" / "alien.mp4", (40, 40, 220))

    cam_a = repo.create_video(
        db, tenant_id=owner["tenant_id"], user_id=owner["id"], name="a.mp4",
        rel_path="uploads/a.mp4", size_bytes=va_path.stat().st_size,
        probe={"duration_s": 2.0, "fps": 8, "width": 160, "height": 90, "n_frames": 16}, sha256="a" * 64,
    )
    cam_b = repo.create_video(
        db, tenant_id=owner["tenant_id"], user_id=owner["id"], name="b.mp4",
        rel_path="uploads/b.mp4", size_bytes=vb_path.stat().st_size,
        probe={"duration_s": 2.0, "fps": 8, "width": 160, "height": 90, "n_frames": 16}, sha256="b" * 64,
    )
    cam_alien = repo.create_video(
        db, tenant_id=alien["tenant_id"], user_id=alien["id"], name="alien.mp4",
        rel_path="uploads/alien.mp4", size_bytes=vc_path.stat().st_size,
        probe={"duration_s": 2.0, "fps": 8, "width": 160, "height": 90, "n_frames": 16}, sha256="c" * 64,
    )

    from panoptes.agent import scene_guard

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})

    scope = agent_runtime._Scope(
        db=db, settings=settings, tenant_id=owner["tenant_id"], user_id=owner["id"], lang="zh",
        context={"video_ids": [cam_a["id"], cam_b["id"]]}, conversation_id="conv_multi_coord",
    )
    inv_id = "inv_multi_1"
    now = datetime.now(UTC)
    node = QuestionNode(
        question_id="q_turn_1", parent_id=None,
        text={"zh": "cam_b 是否出现同一目标？", "en": "Does cam_b show the same target?"},
        requirement="required",
        acceptance_criteria=(AcceptanceCriterion(criterion_id="c_1", kind="evidence", description={"zh": "需证据", "en": "Need"}, evidence_policy_ref="043.claim-policy@1"),),
        required_evidence=RequiredEvidence(claim_types=("cross_source_association",), observation_kinds=("visual",), measurement_requirement="not_applicable", measurement_not_applicable_reason=Reason(code="test", text={"zh": "t", "en": "t"}), min_independent_sources=1),
        status="investigating",
    )
    ws = WorkingSet(
        working_set_id="wrk_m_1", investigation_id=inv_id, tenant_id=owner["tenant_id"], user_id=owner["id"],
        revision=1, parent_revision=0, as_of=now, created_at=now,
        trace_cursor=TraceRef.after_planned(trace_id="trc_m", run_id="run_m", last_event_id="evt_m0", last_seq=1),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_m", revision=1),
        question_graph=QuestionGraph(question_graph_id="qg_m", investigation_id=inv_id, revision=1, as_of=now, root_question_ids=("q_turn_1",), questions=(node,), status="open"),
        entity_graph=EntityGraph(entity_graph_id="eg_m", investigation_id=inv_id, revision=1, as_of=now, status="active", count_semantics=CountSemantics(detection_count=None, unique_tracklet_count=None, candidate_entity_count=None, dedupe_policy="tracklets_not_entities.v1", fragmentation_policy="breaks_not_merged.v1")),
        hypothesis_set=HypothesisSet(hypothesis_set_id="hs_m", investigation_id=inv_id, revision=1, as_of=now, status="open"),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_m", revision=1),
        coverage_cube={"coverage_cube_id": "cc_m", "investigation_id": inv_id, "revision": 1},
        budget_ledger={"revision": 1, "status": "active", "stopped_by_budget": False},
        delivery_state={"delivery_state_id": "ds_m", "investigation_id": inv_id, "revision": 1, "as_of": now, "contract_revision": 1, "items": [], "status": "pending"},
        source_joint_state={},
        fingerprints=(
            Fingerprint(source_id=cam_a["id"], content_hash="a" * 64, timebase_version="v1", index_version="none", criteria_version="c", model_profile_id="p", tool_versions={"scan": "1"}, prompt_version="p1"),
            Fingerprint(source_id=cam_b["id"], content_hash="b" * 64, timebase_version="v1", index_version="none", criteria_version="c", model_profile_id="p", tool_versions={"scan": "1"}, prompt_version="p1"),
        ),
        status="current",
    )
    ledger = BudgetLedger(inv_id, budget_ledger_id="bl_m1", limits={"model_calls": 10, "wall_s": 60, "input_tokens": 10000, "output_tokens": 2000, "cpu_s": 60, "decoded_frames": 200, "storage_bytes": 100000})
    wrapper = ToolInvocationWrapper(db, tenant_id=owner["tenant_id"], user_id=owner["id"], trace_id="trc_m", run_id="run_m", turn_id="turn_m", investigation_id=inv_id, tools=(), ledger=ledger, config_hash="cfg_m")
    adapter = SessionRuntimeAdapter(
        HarnessRuntime(settings), invocations=wrapper, working_set=ws,
    )
    assert adapter.subagent_rail is not None
    assert adapter.multisource_coordinator is not None

    scope.session_context = lambda: {
        **adapter.session_context(),
        "subagent_rail": adapter.subagent_rail,
        "multisource_coordinator": adapter.multisource_coordinator,
        "authorized_source_ids": (cam_a["id"], cam_b["id"]),
    }
    resolved = SimpleNamespace(api_key="k", base_url="http://127.0.0.1:9/v1", source="", fast_model="m", strong_model="m", vision=True)
    tools = agent_runtime._make_tools(scope, "run_m", resolved=resolved, model="m", session_state=True)
    assert "investigate_source" in tools

    # Authorized sibling source cam_b dispatches through SubagentRail and produces unconfirmed observation/claims.
    ok_res = json.loads(asyncio.run(tools["investigate_source"].invoke({
        "source_id": cam_b["id"],
        "question_zh": "检查 cam_b 0-2 秒绿衣目标",
        "question_en": "Inspect green target in cam_b 0-2s",
        "start_s": 0.0,
        "end_s": 2.0,
    })))
    assert ok_res["ok"] is True
    assert ok_res["source_id"] == cam_b["id"]
    assert ok_res["subagent_lease"]["subagent_invocation_id"].startswith("subinv_")
    assert adapter.subagent_rail.leases

    # Cross-tenant source MUST fail closed with 404 / scope_denied semantics (same as nonexistent).
    alien_res = json.loads(asyncio.run(tools["investigate_source"].invoke({
        "source_id": cam_alien["id"],
        "question_zh": "越权读取",
        "question_en": "Cross tenant read",
    })))
    missing_res = json.loads(asyncio.run(tools["investigate_source"].invoke({
        "source_id": "v_does_not_exist",
        "question_zh": "不存在视频",
        "question_en": "Missing video",
    })))
    assert alien_res["ok"] is False
    assert missing_res["ok"] is False
    assert alien_res["code"] == missing_res["code"] == "scope_denied"
    assert alien_res["status"] == missing_res["status"] == 404
