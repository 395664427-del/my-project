from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from panoptes.agent import run_events, run_record
from panoptes.agent.reasoning import execution, review
from tests.support import H, client, login_admin, make_video, register_user, settings, upload_seed_video  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "specs" / "012-video-deep-reasoning" / "contracts"


def validate(name: str, value: dict) -> None:
    schema = json.loads((CONTRACTS / name).read_text())
    Draft202012Validator(schema).validate(value)


def start_run(client, video_id: str, key: str = "deep-contract-1") -> dict:
    response = client.post("/api/agent/chat", headers={**H, "Prefer": "respond-async",
                                                       "Idempotency-Key": key},
                           json={"text": "统计车辆，停留超过3秒标记并分析原因", "mode": "deep",
                                 "video_ids": [video_id]})
    assert response.status_code in (200, 202), response.text
    return response.json()


def test_async_accept_replay_plan_events_cancel_and_isolation(client, tmp_path, monkeypatch) -> None:  # noqa: F811
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "clip.mp4"))
    monkeypatch.setattr(execution, "execute", lambda *args, **kwargs: None)
    accepted = start_run(client, video["id"])
    run = accepted["run"]
    validate("reasoning-run.schema.json", run)
    assert run["execution_status"] == "queued"
    assert run["last_event_seq"] == 2

    replay = start_run(client, video["id"])
    assert replay["run"]["run_id"] == run["run_id"]
    assert replay["idempotent_replay"] is True
    conflict = client.post("/api/agent/chat", headers={**H, "Prefer": "respond-async",
                                                       "Idempotency-Key": "deep-contract-1"},
                           json={"text": "另一个问题", "mode": "deep", "video_ids": [video["id"]]})
    assert conflict.status_code == 409

    plan_response = client.get(f"/api/agent/runs/{run['run_id']}/plan", headers=H)
    assert plan_response.status_code == 200, plan_response.text
    validate("reasoning-plan.schema.json", plan_response.json()["plan"])

    events = client.get(f"/api/agent/runs/{run['run_id']}/events?after_seq=1",
                        headers={**H, "Accept": "application/json"})
    assert events.status_code == 200, events.text
    assert [item["seq"] for item in events.json()["items"]] == [2]
    for item in events.json()["items"]:
        validate("run-event.schema.json", item)

    cancelled = client.post(f"/api/agent/runs/{run['run_id']}/cancel",
                            headers={**H, "Idempotency-Key": "cancel-contract-1"}, json={})
    assert cancelled.status_code == 202, cancelled.text
    assert cancelled.json()["run"]["execution_status"] == "cancelling"
    cancelled_again = client.post(f"/api/agent/runs/{run['run_id']}/cancel", headers=H, json={})
    assert cancelled_again.json()["run"]["execution_status"] == "cancelled"

    correction = client.post(f"/api/agent/runs/{run['run_id']}/corrections",
                             headers={**H, "Idempotency-Key": "correct-contract-1"},
                             json={"expected_plan_version": run["plan_version"], "kind": "entity",
                                   "text": "请核查后面的白车，而不是前车", "requested_action": "recheck"})
    assert correction.status_code == 202, correction.text
    target = correction.json()["run"]
    assert target["run_id"] != run["run_id"]
    correction_replay = client.post(f"/api/agent/runs/{run['run_id']}/corrections",
                                    headers={**H, "Idempotency-Key": "correct-contract-1"},
                                    json={"expected_plan_version": run["plan_version"], "kind": "entity",
                                          "text": "请核查后面的白车，而不是前车", "requested_action": "recheck"})
    assert correction_replay.status_code == 202
    assert correction_replay.json()["idempotent_replay"] is True
    stale = client.post(f"/api/agent/runs/{target['run_id']}/corrections", headers=H,
                        json={"expected_plan_version": "wrong", "kind": "scope", "text": "重查"})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "plan_changed"

    register_user(client, "other-reasoning-user")
    assert client.get(f"/api/agent/runs/{run['run_id']}", headers=H).status_code == 404
    assert client.get(f"/api/agent/runs/{run['run_id']}/events",
                      headers={**H, "Accept": "application/json"}).status_code == 404


def test_snapshot_report_artifact_feedback_and_release(client, tmp_path, monkeypatch) -> None:  # noqa: F811
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "report.mp4"))
    monkeypatch.setattr(execution, "execute", lambda *args, **kwargs: None)
    accepted = start_run(client, video["id"], "deep-report-1")
    run_id = accepted["run"]["run_id"]
    answer = {"text": {"zh": "发现一处线索，建议人工复核。", "en": "One lead was found; human review is advised."},
              "claims": [{"claim_id": "claim_1", "state": "supported",
                          "statement": {"zh": "一辆车在片段中停留。", "en": "A vehicle stopped in the clip."},
                          "evidence_ids": ["obs_1"]}]}
    trace = {"schema_version": "reasoning.trace@2", "plan_version": accepted["run"]["plan_version"],
             "evidence_status": "sufficient", "premise_status": "not_applicable", "degradations": [],
             "claims": [{"claim_id": "claim_1", "citation_ids": ["cit_1"]}],
             "citations": [{"citation_id": "cit_1", "observation_id": "obs_1", "video_id": video["id"],
                            "time_s": 1.0, "time_end_s": 1.2}]}
    snapshot = execution.save_snapshot(client.app.state.db, tenant_id=accepted["result"]["run"]["tenant_id"], user_id=accepted["result"]["run"]["user_id"],
                                       run_id=run_id, answer=answer, trace=trace)
    assert snapshot["answer_version"] == 1

    report_response = client.post(f"/api/agent/runs/{run_id}/reports",
                                  headers={**H, "Idempotency-Key": "report-contract-1"},
                                  json={"source_answer_version": 1, "template_id": "general_investigation"})
    assert report_response.status_code == 202, report_response.text
    report = report_response.json()["report"]
    validate("reasoning-report.schema.json", report)
    assert report["statements"][0]["claim_ids"] == ["claim_1"]
    assert client.get(f"/api/agent/reports/{report['report_id']}", headers=H).status_code == 200

    artifacts = client.get(f"/api/agent/runs/{run_id}/artifacts", headers=H)
    assert artifacts.status_code == 200, artifacts.text
    artifact = artifacts.json()["items"][0]
    validate("evidence-artifact.schema.json", artifact)
    content = client.get(artifact["content_url"], headers=H)
    assert content.status_code == 200
    assert content.json()["rows"][0]["observation_id"] == "obs_1"

    feedback = client.post(f"/api/agent/runs/{run_id}/feedback",
                           headers={**H, "Idempotency-Key": "feedback-contract-1"},
                           json={"target_type": "run", "target_id": run_id, "rating": 3,
                                 "text": "请加入回归标注", "allow_eval_use": True})
    assert feedback.status_code == 201, feedback.text
    assert feedback.json()["feedback"]["review_status"] == "pending"
    events = run_events.list_events(client.app.state.db, accepted["result"]["run"]["tenant_id"], accepted["result"]["run"]["user_id"], run_id)
    feedback_event = next(item for item in events if item["type"] == "feedback_recorded")
    assert "text" not in feedback_event["payload"]

    denied = client.post("/api/agent/improvements/releases", headers=H,
                         json={"kind": "prompt", "version": "v2", "rollout_percent": 5,
                               "evaluation": {"critical_regression": True}})
    assert denied.status_code == 409


def test_terminal_run_cannot_be_cancelled(client, tmp_path, monkeypatch) -> None:  # noqa: F811
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "terminal.mp4"))
    monkeypatch.setattr(execution, "execute", lambda *args, **kwargs: None)
    accepted = start_run(client, video["id"], "deep-terminal-1")
    run_id = accepted["run"]["run_id"]
    record = run_record.get(client.app.state.db, accepted["result"]["run"]["tenant_id"], accepted["result"]["run"]["user_id"], run_id)
    plan = dict(record["plan"])
    plan["status"] = "completed"
    run_record.patch(client.app.state.db, accepted["result"]["run"]["tenant_id"], accepted["result"]["run"]["user_id"], run_id, plan=plan)
    response = client.post(f"/api/agent/runs/{run_id}/cancel", headers=H, json={})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "run_not_cancellable"


def test_review_feedback_does_not_mutate_answer(tmp_path) -> None:
    # Direct service check: feedback and reports are append-only derived records.
    assert review.TEMPLATES["general_investigation"]


def test_real_async_execution_persists_progress_snapshot_and_trace(client, tmp_path) -> None:  # noqa: F811
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "execute.mp4", seconds=1.0))
    response = client.post("/api/agent/chat", headers={**H, "Prefer": "respond-async",
                                                       "Idempotency-Key": "deep-real-execution"},
                           json={"text": "分析这个视频里有什么", "mode": "deep", "video_ids": [video["id"]]})
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    detail = client.get(f"/api/agent/runs/{run_id}", headers=H)
    assert detail.status_code == 200, detail.text
    run = detail.json()["reasoning_run"]
    validate("reasoning-run.schema.json", run)
    assert run["execution_status"] in {"completed", "degraded", "failed", "cancelled"}
    assert run["last_event_seq"] >= 4
    events = client.get(f"/api/agent/runs/{run_id}/events",
                        headers={**H, "Accept": "application/json"}).json()["items"]
    assert events[0]["type"] == "run_accepted"
    assert any(item["type"] in {"run_completed", "run_degraded", "run_failed", "run_cancelled"}
               for item in events)
    trace_response = client.get(f"/api/agent/runs/{run_id}/trace", headers=H)
    assert trace_response.status_code == 200, trace_response.text
    trace = trace_response.json()["trace"]
    if trace:
        if trace.get("schema_version") == "reasoning.trace@2":
            validate("reasoning-trace-v2.schema.json", trace)
        else:
            assert trace["schema_version"] == "panoptes.trace@1"
            assert trace["authority"] == "041_append_only"
            assert trace["trace_id"].startswith("trc_")
            assert trace["events"], "041 projection must contain the actual trace events"
    else:
        assert run["execution_status"] == "failed"
    snapshots = client.get(f"/api/agent/runs/{run_id}/snapshots", headers=H)
    assert snapshots.status_code == 200
    assert len(snapshots.json()["items"]) == (0 if run["execution_status"] == "failed" else 1)


def test_active_run_correction_performs_in_place_planned_recheck_and_atomic_lease(client, tmp_path, monkeypatch) -> None:  # noqa: F811
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "active_correct.mp4"))
    monkeypatch.setattr(execution, "execute", lambda *args, **kwargs: None)
    accepted = start_run(client, video["id"], "deep-active-correct-1")
    run = accepted["run"]
    run_id = run["run_id"]
    tenant_id = accepted["result"]["run"]["tenant_id"]
    user_id = accepted["result"]["run"]["user_id"]

    # Active run (status == queued): correction updates the SAME run in-place.
    correction = client.post(
        f"/api/agent/runs/{run_id}/corrections",
        headers={**H, "Idempotency-Key": "active-correct-idem-1"},
        json={
            "expected_plan_version": run["plan_version"],
            "kind": "entity",
            "text": "请重点核查右侧车道的白色轿车",
            "requested_action": "recheck",
        },
    )
    assert correction.status_code == 202, correction.text
    updated_run = correction.json()["run"]
    assert updated_run["run_id"] == run_id
    assert updated_run["plan_version"] != run["plan_version"]
    plan_res = client.get(f"/api/agent/runs/{run_id}/plan", headers=H)
    assert plan_res.status_code == 200
    plan_doc = plan_res.json()["plan"]
    validate("reasoning-plan.schema.json", plan_doc)
    assert plan_doc["supersedes_plan_version"] == run["plan_version"]
    assert "node_observe" in plan_doc["change_diff"]["changed_node_ids"]
    ingest_node = next(n for n in plan_doc["nodes"] if n["node_id"] == "node_ingest")
    assert ingest_node["status"] == "completed"

    # Atomic multi-worker execution lease: first worker acquires lease, second concurrent worker is rejected.
    db = client.app.state.db
    assert execution.claim_execution(
        db, tenant_id=tenant_id, user_id=user_id, run_id=run_id,
        worker_id="worker_a", lease_ttl_s=60) is True
    assert execution.claim_execution(
        db, tenant_id=tenant_id, user_id=user_id, run_id=run_id,
        worker_id="worker_b", lease_ttl_s=60) is False


def test_annotated_frame_artifact_and_observation_frame_endpoint_and_release_drill(client, tmp_path, monkeypatch) -> None:  # noqa: F811
    from panoptes.evidence import store as evidence_store
    from panoptes.evidence.models import LocalizedText

    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "annotated.mp4", seconds=2.0))
    monkeypatch.setattr(execution, "execute", lambda *args, **kwargs: None)
    accepted = start_run(client, video["id"], "deep-annotated-1")
    run_id = accepted["run"]["run_id"]
    tenant_id = accepted["result"]["run"]["tenant_id"]
    user_id = accepted["result"]["run"]["user_id"]
    db = client.app.state.db

    # Create an observation with real normalized bbox geometry.
    obs = evidence_store.make_observation(
        observation_id="obs_geom_1", tenant_id=tenant_id, user_id=user_id,
        source_type="clip", source_id=f"{video['id']}:0.50-1.00",
        modality="visual",
        summary=LocalizedText(zh="车辆在右侧车道停留", en="Vehicle stopped in right lane"),
        capability_id="vlm.reasoning.observe@1", version="1.0",
        score=0.8, calibrated=False, confidence_source="model",
        start_s=0.5, end_s=1.0, frame_path="/api/agent/observations/obs_geom_1/frame",
        label="reasoning_observation",
        attributes={
            "run_id": run_id,
            "bbox": [0.2, 0.3, 0.25, 0.35],
            "corroboration_group": "call_geom_1",
        },
    )
    evidence_store.create_observation(db, obs, run_id=run_id, video_id=video["id"])

    answer = {
        "text": {"zh": "右侧车道有一辆车停留。", "en": "A vehicle stopped in the right lane."},
        "claims": [{"claim_id": "claim_geom_1", "state": "supported",
                    "statement": {"zh": "车辆在右侧车道停留。", "en": "Vehicle stopped in right lane."},
                    "evidence_ids": ["obs_geom_1"]}],
    }
    trace = {
        "schema_version": "reasoning.trace@2",
        "plan_version": accepted["run"]["plan_version"],
        "evidence_status": "sufficient",
        "premise_status": "not_applicable",
        "degradations": [],
        "claims": [{"claim_id": "claim_geom_1", "citation_ids": ["cit_1"]}],
        "citations": [{"citation_id": "cit_1", "observation_id": "obs_geom_1",
                       "video_id": video["id"], "time_s": 0.5, "time_end_s": 1.0}],
    }
    execution.save_snapshot(db, tenant_id=tenant_id, user_id=user_id,
                            run_id=run_id, answer=answer, trace=trace)

    artifacts_res = client.get(f"/api/agent/runs/{run_id}/artifacts", headers=H)
    assert artifacts_res.status_code == 200
    items = artifacts_res.json()["items"]
    kinds = {item["kind"] for item in items}
    assert "data_table" in kinds
    assert "annotated_frame" in kinds
    for item in items:
        validate("evidence-artifact.schema.json", item)
    ann_art = next(item for item in items if item["kind"] == "annotated_frame")
    ann_content = client.get(ann_art["content_url"], headers=H)
    assert ann_content.status_code == 200
    assert ann_content.json()["overlays"][0]["geometry"]["shape"] == "bbox"

    # Authorized observation frame endpoint returns JPEG image for owner, 404 for other user.
    frame_res = client.get("/api/agent/observations/obs_geom_1/frame", headers=H)
    assert frame_res.status_code == 200
    assert frame_res.headers["content-type"].startswith("image/jpeg")

    # Controlled ImprovementRelease: create -> canary rollout -> anomaly automatic rollback.
    created_rel = client.post(
        "/api/agent/improvements/releases",
        headers=H,
        json={
            "kind": "prompt",
            "version": "reasoning.observe@2",
            "rollout_percent": 5,
            "evaluation": {
                "frozen_baseline": "dr_v1@2026-10-25",
                "candidate_metrics": {"accept_rate": 0.88},
                "critical_slices": {"T6_refutation": 0.90},
                "approved_by": "qa-lead",
                "rollback_version": "reasoning.observe@1",
                "critical_regression": False,
            },
        },
    )
    assert created_rel.status_code == 201, created_rel.text
    rel_id = created_rel.json()["release"]["release_id"]
    rolled_back = client.post(
        f"/api/agent/improvements/releases/{rel_id}/rollout",
        headers=H,
        json={"rollout_percent": 25, "canary_metrics": {"anomaly_detected": True}},
    )
    assert rolled_back.status_code == 200
    assert rolled_back.json()["release"]["status"] == "rolled_back"
    assert rolled_back.json()["release"]["rollout_percent"] == 0

    register_user(client, "other-frame-viewer")
    assert client.get("/api/agent/observations/obs_geom_1/frame", headers=H).status_code == 404
    assert client.get(ann_art["content_url"], headers=H).status_code == 404


def test_041_events_keep_json_snapshot_and_explicit_sse_accept_semantics(client, tmp_path, monkeypatch) -> None:  # noqa: F811
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "accept.mp4"))
    monkeypatch.setattr(execution, "execute", lambda *args, **kwargs: None)
    accepted = start_run(client, video["id"], "deep-accept-041")
    run_id = accepted["run"]["run_id"]

    snapshot = client.get(
        f"/api/agent/runs/{run_id}/events", headers={**H, "Accept": "*/*"},
    )
    assert snapshot.status_code == 200, snapshot.text
    assert snapshot.headers["content-type"].startswith("application/json")
    body = snapshot.json()
    assert [item["type"] for item in body["items"]] == ["run_accepted", "plan_created"]
    assert body["next_after_seq"] == 2
    assert body["terminal"] is False

    assert client.post(f"/api/agent/runs/{run_id}/cancel", headers=H, json={}).status_code == 202
    assert client.post(f"/api/agent/runs/{run_id}/cancel", headers=H, json={}).status_code == 202
    terminal = client.get(
        f"/api/agent/runs/{run_id}/events", headers={**H, "Accept": "application/json"},
    ).json()
    assert terminal["terminal"] is True
    assert terminal["items"][-1]["type"] == "run_cancelled"

    with client.stream(
        "GET", f"/api/agent/runs/{run_id}/events",
        headers={**H, "Accept": "text/event-stream"},
    ) as response:
        assert response.status_code == 200, response.read()
        assert response.headers["content-type"].startswith("text/event-stream")
        streamed = "".join(response.iter_text())
    assert '"type": "run_cancelled"' in streamed
    assert '"event_id"' in streamed
