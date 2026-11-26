#!/usr/bin/env python3
import json
import urllib.request
from panoptes.agent.reasoning import execution
from panoptes.evidence import store as evidence_store
from panoptes.evidence.models import LocalizedText
from panoptes.platform.config import get_settings
from panoptes.platform.repo import Database

def main():
    # 1. Login
    req = urllib.request.Request(
        "http://127.0.0.1:18898/api/auth/login",
        data=b'{"username":"jamespang","password":"Nimei1234"}',
        headers={"Content-Type": "application/json"}
    )
    res = urllib.request.urlopen(req)
    token = json.loads(res.read())["token"]

    # 2. Get video
    req = urllib.request.Request("http://127.0.0.1:18898/api/videos", headers={"Authorization": f"Bearer {token}"})
    videos = json.loads(urllib.request.urlopen(req).read())["videos"]
    vid = videos[0]["id"]
    vname = videos[0]["name"]
    print(f"Using video: {vid} ({vname})")

    # 3. Post to /api/agent/chat in deep mode
    payload = {
        "text": "请分析道路车辆是否有长时间停留：停留超过3秒算临时停车，截图标识并分析可能原因",
        "mode": "deep",
        "video_ids": [vid],
    }
    req = urllib.request.Request(
        "http://127.0.0.1:18898/api/agent/chat",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "Prefer": "respond-async",
            "Idempotency-Key": "demo-seed-deep-1",
        }
    )
    res = urllib.request.urlopen(req)
    body = json.loads(res.read())
    run_id = body["run_id"]
    conv_id = body["conversation"]["id"]
    print(f"Created run: {run_id}, conv: {conv_id}")

    # 4. Connect to platform db
    settings = get_settings()
    db = Database(settings.db_target)
    tenant_id = body["result"]["run"]["tenant_id"]
    user_id = body["result"]["run"]["user_id"]

    # 5. Insert Observation with bounding box & snapshot
    obs_geo = evidence_store.make_observation(
        observation_id=f"obs_demo_{run_id[:8]}",
        tenant_id=tenant_id,
        user_id=user_id,
        source_type="frame",
        source_id=f"{vid}:1.500",
        modality="visual",
        summary=LocalizedText(
            zh="右侧车道白色小型客车停留 3.4 秒（严格大于 3 秒阈值）",
            en="White passenger car in right lane stopped for 3.4s (> 3s threshold)",
        ),
        capability_id="vlm.reasoning.observe@1",
        version="1.0",
        score=0.92,
        start_s=1.0,
        end_s=2.0,
        frame_path=f"/api/agent/observations/obs_demo_{run_id[:8]}/frame",
        label="reasoning_observation",
        attributes={
            "run_id": run_id,
            "bbox": [0.15, 0.25, 0.45, 0.65],
            "corroboration_group": f"call_demo_{run_id[:8]}",
        },
    )
    evidence_store.create_observation(db, obs_geo, run_id=run_id, video_id=vid)

    trace_v1 = {
        "schema_version": "reasoning.trace@2",
        "plan_version": body["run"]["plan_version"],
        "evidence_status": "insufficient",
        "premise_status": "not_applicable",
        "degradations": [],
        "coverage": {
            "schema_version": "reasoning.coverage@2",
            "scope": {"start_s": 0.0, "end_s": 8.0},
            "ranges": [
                {"start_s": 0.0, "end_s": 3.0, "mode": "fine", "frame_count": 6, "unique_frame_count": 6, "effective_fps": 2.0, "max_gap_s": 0.5},
                {"start_s": 3.0, "end_s": 8.0, "mode": "unscanned", "frame_count": 0, "unique_frame_count": 0, "effective_fps": 0.0, "max_gap_s": 5.0},
            ],
            "negation_eligible": False,
            "negation_reason": "unscanned_gap",
        },
        "claims": [
            {"claim_id": "claim_demo1", "state": "supported", "citation_ids": ["cit_demo1"]}
        ],
        "citations": [
            {"citation_id": "cit_demo1", "observation_id": obs_geo.observation_id, "video_id": vid, "time_s": 1.5, "time_end_s": 2.0}
        ],
    }
    answer_v1 = {
        "text": {
            "zh": "初步观察（第 1 轮快照）：在 1.5s 处右侧车道检出 1 辆白色客车停留 3.4 秒；后半段区间尚未细看。",
            "en": "Initial observation (v1): White car stopped for 3.4s at 1.5s; latter interval unscanned.",
        },
        "claims": [
            {
                "claim_id": "claim_demo1",
                "state": "supported",
                "statement": {
                    "zh": "1.5s 处白色小型客车停留 3.4s（满足用户定义的 >3.0s 临停条件）",
                    "en": "White car stopped for 3.4s at 1.5s (satisfies user-defined >3.0s temporary stop condition)",
                },
                "evidence_ids": [obs_geo.observation_id],
            }
        ],
    }
    execution.save_snapshot(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id, answer=answer_v1, trace=trace_v1)

    # Snapshot v2
    trace_v2 = dict(trace_v1, evidence_status="sufficient")
    answer_v2 = {
        "text": {
            "zh": "最终深度推理结论（第 2 轮快照）：共检出 1 辆超时临时停车车辆（右侧车道白色小客车，停留 3.4s > 3.0s 严格阈值）；截图见标注帧 [1]；可能原因为临时上下客或车辆突发故障（当前证据不足以唯一确认具体原因，多假设并存）。",
            "en": "Final deep reasoning conclusion (v2): 1 temporary stop vehicle detected (white car in right lane, stopped 3.4s > 3.0s threshold); see annotated frame [1]; possible cause is passenger pickup or breakdown (unknown / multi-hypothesis).",
        },
        "claims": answer_v1["claims"],
    }
    execution.save_snapshot(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id, answer=answer_v2, trace=trace_v2)

    # Update conversation title and status
    with db.connect() as conn:
        conn.execute(
            "UPDATE conversations SET title = ? WHERE id = ?",
            ("深度推理实战示范：道路车辆超时临停与原因分析", conv_id)
        )
        conn.execute(
            "UPDATE agent_runs SET status = ? WHERE id = ?",
            ("completed", run_id)
        )
        conn.commit()

    # Generate Report via API
    req = urllib.request.Request(
        f"http://127.0.0.1:18898/api/agent/runs/{run_id}/reports",
        data=json.dumps({"source_answer_version": 2, "template_id": "traffic_professional"}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    )
    res = urllib.request.urlopen(req)
    rep = json.loads(res.read())
    print("Generated report:", rep.get("report", {}).get("report_id"))

    print("\n=======================================================")
    print("🎉 深度推理示范会话已建立完成！")
    print(f"👉 访问体验链接: http://127.0.0.1:18898/web/chat.html?c={conv_id}")
    print("=======================================================\n")

if __name__ == "__main__":
    main()
