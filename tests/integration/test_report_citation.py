"""011 集成：报告每条结论可解析到证据；双语、局限与红线。"""

from __future__ import annotations

import pytest

from fixtures.agent import event, observation
from panoptes.agent.composer import compose_report
from panoptes.evidence import store
from panoptes.evidence.binder import build_event_claim
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration


def test_report_citations_resolve_and_render_bilingual(tmp_path) -> None:
    db = Database(tmp_path / "report.db")
    tenant_id, user_id = "t1", "u1"
    observations = [
        observation(obs_id="obs_f1", tenant_id=tenant_id, user_id=user_id,
                    source_type="frame", source_id="v1:1",
                    capability_id="video.frame.evidence", frame_path="frames/f1.jpg",
                    start_s=1.0, end_s=1.0),
        observation(obs_id="obs_f2", tenant_id=tenant_id, user_id=user_id,
                    source_type="frame", source_id="v1:2",
                    capability_id="video.frame.evidence", frame_path="frames/f2.jpg",
                    start_s=2.0, end_s=2.0),
        observation(obs_id="obs_m1", tenant_id=tenant_id, user_id=user_id,
                    source_type="task", source_id="ev1",
                    capability_id="cv.measure.l4", modality="structured",
                    frame_path="", start_s=1.0, end_s=2.0),
        observation(obs_id="obs_q1", tenant_id=tenant_id, user_id=user_id,
                    source_type="model", source_id="ev1",
                    capability_id="vlm.gateway.frame_qa", modality="text",
                    frame_path="", start_s=1.0, end_s=2.0),
    ]
    for obs in observations:
        store.create_observation(db, obs, run_id="run_report")
    claim, limitations = build_event_claim(
        event(state="confirmed"), observations, claim_id="claim_report",
        tenant_id=tenant_id, user_id=user_id, pack_id="traffic", min_evidence=2)
    store.create_claim(db, claim, run_id="run_report", task_id="task_1",
                       pack_id="traffic", high_risk=True)
    resolved = store.validate_citations(db, tenant_id, user_id, claim.citations)
    assert all(c.accessible for c in resolved)

    report = compose_report(
        claims=[claim], observations=observations,
        scope={"video_ids": ["v1"]}, limitations=limitations,
        cost={"calls": 4, "amount": 0.12, "currency": "USD"},
        pack_name={"zh": "交通监控", "en": "Traffic Monitoring"},
        recipe_version="traffic.deep_anomaly.v1@1.0.0",
    )
    assert report["citations"]
    assert report["evidence_coverage"]["watched_frames"] == 4
    assert "证据覆盖" in report["report"]["zh"]
    assert "已知局限" in report["report"]["zh"]
    assert "Fault" not in report["report"]["en"] or "does not determine fault" in report["report"]["en"]
    assert report["report"]["zh"] and report["report"]["en"]
    # 高风险 confirmed 必须要求人工复核
    assert claim.review is not None and claim.review.required is True
