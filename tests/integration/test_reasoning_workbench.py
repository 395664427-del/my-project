"""T184 / T189 / T202：深推理四联动工作台、开放组合场景与浏览器主旅程集成验收。"""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from panoptes.agent import run_record
from panoptes.agent.reasoning import execution
from panoptes.evidence import store as evidence_store
from panoptes.evidence.models import LocalizedText
from tests.support import (  # noqa: F401
    ADMIN,
    H,
    client,
    login_admin,
    make_video,
    platform_settings,
    settings,
    upload_seed_video,
)

REPO = Path(__file__).resolve().parents[2]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_four_pane_workbench_api_coherence_and_open_scenarios(client, tmp_path, monkeypatch) -> None:  # noqa: F811
    """对话、任务图、时间轴覆盖、证据矩阵、回答快照、标注产物、同源报告与反馈保持单一事实源。"""
    login_admin(client)
    video = upload_seed_video(client, make_video(tmp_path / "road_open.mp4", seconds=4.0))
    monkeypatch.setattr(execution, "execute", lambda *args, **kwargs: None)

    accepted = client.post(
        "/api/agent/chat",
        headers={**H, "Prefer": "respond-async", "Idempotency-Key": "wb-coherence-1"},
        json={
            "text": "统计车辆数量；停留超过 3 秒算临时停车；截图标识并分析可能原因",
            "mode": "deep",
            "video_ids": [video["id"]],
        },
    )
    assert accepted.status_code == 202, accepted.text
    body = accepted.json()
    run_id = body["run_id"]
    conv_id = body["conversation"]["id"]
    assert body["messages"][-1]["payload"]["run_id"] == run_id

    tenant_id = body["result"]["run"]["tenant_id"]
    user_id = body["result"]["run"]["user_id"]
    db = client.app.state.db

    # 写入一条带真实归一化 bbox 的观察与一条无几何的观察
    obs_geo = evidence_store.make_observation(
        observation_id="obs_wbgeo1",
        tenant_id=tenant_id,
        user_id=user_id,
        source_type="frame",
        source_id=f"{video['id']}:1.500",
        modality="visual",
        summary=LocalizedText(
            zh="右侧车道白车停留 3.4 秒（严格大于 3 秒阈值）",
            en="White sedan stopped for 3.4s (> 3s strict threshold)",
        ),
        capability_id="vlm.reasoning.observe@1",
        version="1.0",
        score=0.9,
        start_s=1.0,
        end_s=2.0,
        frame_path="/api/agent/observations/obs_wbgeo1/frame",
        label="reasoning_observation",
        attributes={
            "run_id": run_id,
            "bbox": [0.15, 0.25, 0.45, 0.65],
            "corroboration_group": "call_wb1",
        },
    )
    evidence_store.create_observation(db, obs_geo, run_id=run_id, video_id=video["id"])

    trace_v1 = {
        "schema_version": "reasoning.trace@2",
        "plan_version": body["run"]["plan_version"],
        "evidence_status": "insufficient",
        "premise_status": "not_applicable",
        "degradations": [],
        "coverage": {
            "schema_version": "reasoning.coverage@2",
            "scope": {"start_s": 0.0, "end_s": 4.0},
            "ranges": [
                {
                    "start_s": 0.0,
                    "end_s": 2.0,
                    "mode": "fine",
                    "frame_count": 4,
                    "unique_frame_count": 4,
                    "effective_fps": 2.0,
                    "max_gap_s": 0.5,
                },
                {
                    "start_s": 2.0,
                    "end_s": 4.0,
                    "mode": "unscanned",
                    "frame_count": 0,
                    "unique_frame_count": 0,
                    "effective_fps": 0.0,
                    "max_gap_s": 2.0,
                },
            ],
            "negation_eligible": False,
            "negation_reason": "unscanned_gap",
        },
        "claims": [
            {
                "claim_id": "claim_wb1",
                "state": "supported",
                "citation_ids": ["cit_wb1"],
            }
        ],
        "citations": [
            {
                "citation_id": "cit_wb1",
                "observation_id": "obs_wbgeo1",
                "video_id": video["id"],
                "time_s": 1.5,
                "time_end_s": 2.0,
            }
        ],
    }
    answer_v1 = {
        "text": {
            "zh": "初步观察（v1）：1.5s 处发现 1 辆白车停留 3.4 秒；后半段尚未细看。",
            "en": "Interim (v1): 1 white vehicle stopped for 3.4s at 1.5s; second half unscanned.",
        },
        "claims": [
            {
                "claim_id": "claim_wb1",
                "state": "supported",
                "statement": {
                    "zh": "1.5s 处白车停留 3.4s（满足 >3s 临停规则）",
                    "en": "White car stopped 3.4s at 1.5s (satisfies >3s rule)",
                },
                "evidence_ids": ["obs_wbgeo1"],
            }
        ],
    }
    snap1 = execution.save_snapshot(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        run_id=run_id,
        answer=answer_v1,
        trace=trace_v1,
    )
    assert snap1["answer_version"] == 1

    trace_v2 = dict(trace_v1, evidence_status="sufficient")
    answer_v2 = {
        "text": {
            "zh": "最终结论（v2）：共检出 1 辆临时停车车辆（停留 3.4s > 3.0s）；原因可能为上下客或车辆故障（未知，证据不足以唯一确认）。",
            "en": "Final (v2): 1 temporary stop vehicle detected (3.4s > 3.0s); possible cause is passenger drop-off or breakdown (unknown).",
        },
        "claims": answer_v1["claims"],
    }
    snap2 = execution.save_snapshot(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        run_id=run_id,
        answer=answer_v2,
        trace=trace_v2,
    )
    assert snap2["answer_version"] == 2

    # 校验会话、计划、轨迹、快照版本、产物与同源报告完全一致
    conv_res = client.get(f"/api/conversations/{conv_id}", headers=H)
    assert conv_res.status_code == 200
    plan_res = client.get(f"/api/agent/runs/{run_id}/plan", headers=H)
    assert plan_res.status_code == 200
    assert len(plan_res.json()["plan"]["answer_snapshots"]) == 2

    art_res = client.get(f"/api/agent/runs/{run_id}/artifacts", headers=H)
    assert art_res.status_code == 200
    kinds = {a["kind"] for a in art_res.json()["items"]}
    assert {"data_table", "annotated_frame"} <= kinds

    # 同一快照生成通用调查报告与交通专业报告，事实引用同源
    rep_gen = client.post(
        f"/api/agent/runs/{run_id}/reports",
        headers=H,
        json={"source_answer_version": 2, "template_id": "general_investigation"},
    )
    rep_trf = client.post(
        f"/api/agent/runs/{run_id}/reports",
        headers=H,
        json={"source_answer_version": 2, "template_id": "traffic_professional"},
    )
    assert rep_gen.status_code == 202 and rep_trf.status_code == 202
    assert (
        rep_gen.json()["report"]["statements"][0]["claim_ids"]
        == rep_trf.json()["report"]["statements"][0]["claim_ids"]
        == ["claim_wb1"]
    )


def test_reasoning_workbench_browser_e2e(tmp_path) -> None:
    """用真实 FastAPI + Playwright 无头浏览器走通 chat.html 深度推理工作台 16 项主旅程。"""
    sys_py = shutil.which("python3") or "/opt/homebrew/bin/python3"
    chk = subprocess.run(
        [sys_py, "-c", "import playwright"],
        capture_output=True,
        text=True,
    )
    if chk.returncode != 0:
        pytest.skip("system python3 does not have playwright installed")

    import httpx
    import uvicorn
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).is_file():
            pytest.skip("Playwright Chromium executable is not installed; browser E2E is UNMEASURED")

    from panoptes.platform.app import create_app

    cfg = platform_settings(tmp_path)
    app = create_app(cfg)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(80):
            try:
                with httpx.Client(base_url=base, timeout=2.0) as c:
                    if c.get("/api/health").status_code == 200:
                        break
            except Exception:
                time.sleep(0.1)
        else:
            pytest.fail("E2E server did not start in time")

        clip_path = make_video(tmp_path / "wb_clip.mp4", seconds=4.0)
        with httpx.Client(
            base_url=base,
            timeout=30.0,
            headers={"X-Panoptes-Client": "web"},
        ) as c:
            r = c.post(
                "/api/auth/login",
                json={"username": ADMIN[0], "password": ADMIN[1]},
            )
            assert r.status_code == 200, r.text
            with open(clip_path, "rb") as f:
                up = c.post("/api/videos", files={"file": ("wb_clip.mp4", f, "video/mp4")})
            assert up.status_code == 201, up.text
            video_id = up.json()["video"]["id"]

            # 创建会话并获取 tenant_id / user_id
            from panoptes.platform import repo

            db = app.state.db
            sess = c.get("/api/auth/session").json()
            tenant_id = sess["user"]["tenant_id"]
            user_id = sess["user"]["id"]
            conv = repo.create_conversation(
                db, tenant_id=tenant_id, user_id=user_id, title="深度推理工作台验收"
            )
            conv_id = conv["id"]
            repo.add_message(
                db,
                conversation_id=conv_id,
                tenant_id=tenant_id,
                user_id=user_id,
                role="user",
                kind="attachment",
                text="统计车辆数量；停留超过 3 秒算临时停车；截图标识并分析可能原因",
                payload={
                    "mode": "deep",
                    "attachments": [
                        {
                            "kind": "video",
                            "video_id": video_id,
                            "name": "wb_clip.mp4",
                            "duration_s": 4.0,
                        }
                    ],
                },
            )

            # 1) 创建一条处于 queued 的活跃运行，用于浏览器验证 #rwCancel
            active_run = execution.accept(
                db,
                cfg,
                tenant_id=tenant_id,
                user_id=user_id,
                conversation_id=conv_id,
                assistant_message_id="msg_active_e2e",
                text="核查铁路边界内是否有儿童停留",
                video_ids=[video_id],
            )
            active_run_id = active_run["run_id"]
            repo.add_message(
                db,
                conversation_id=conv_id,
                tenant_id=tenant_id,
                user_id=user_id,
                role="assistant",
                kind="agent",
                text="已受理铁路区域深度推理运行",
                payload={
                    "run_id": active_run_id,
                    "execution_status": "queued",
                    "requested_mode": "deep",
                    "executed_mode": "deep",
                },
            )

            # 2) 创建种子运行（设为终态 completed，含 v1/v2 快照、带 bbox 的观察帧与派生证据产物）
            seeded_run = execution.accept(
                db,
                cfg,
                tenant_id=tenant_id,
                user_id=user_id,
                conversation_id=conv_id,
                assistant_message_id="msg_seeded_e2e",
                text="统计车辆数量；停留超过 3 秒算临时停车；截图标识并分析可能原因",
                video_ids=[video_id],
            )
            seeded_run_id = seeded_run["run_id"]
            obs_id = "obs_e2eframe1"
            obs = evidence_store.make_observation(
                observation_id=obs_id,
                tenant_id=tenant_id,
                user_id=user_id,
                source_type="frame",
                source_id=f"{video_id}:1.500",
                modality="visual",
                summary=LocalizedText(
                    zh="1.5s 处白车停留 3.4 秒",
                    en="White car stopped for 3.4s at 1.5s",
                ),
                capability_id="vlm.reasoning.observe@1",
                version="1.0",
                score=0.92,
                start_s=1.2,
                end_s=2.2,
                frame_path=f"/api/agent/observations/{obs_id}/frame",
                label="reasoning_observation",
                attributes={
                    "run_id": seeded_run_id,
                    "bbox": [0.18, 0.22, 0.42, 0.58],
                    "corroboration_group": "call_e2e1",
                },
            )
            evidence_store.create_observation(db, obs, run_id=seeded_run_id, video_id=video_id)

            rec = run_record.get(db, tenant_id, user_id, seeded_run_id)
            plan_ver = rec["plan"]["plan_version"]
            trace_payload = {
                "schema_version": "reasoning.trace@2",
                "plan_version": plan_ver,
                "evidence_status": "sufficient",
                "premise_status": "not_applicable",
                "degradations": [],
                "coverage": {
                    "schema_version": "reasoning.coverage@2",
                    "scope": {"start_s": 0.0, "end_s": 4.0},
                    "ranges": [
                        {
                            "start_s": 0.0,
                            "end_s": 4.0,
                            "mode": "fine",
                            "frame_count": 8,
                            "unique_frame_count": 8,
                            "effective_fps": 2.0,
                            "max_gap_s": 0.5,
                        }
                    ],
                    "negation_eligible": True,
                    "negation_reason": "fine_coverage_sufficient",
                },
                "claims": [
                    {
                        "claim_id": "claim_e2e1",
                        "state": "supported",
                        "citation_ids": ["cit_e2e1"],
                    }
                ],
                "citations": [
                    {
                        "citation_id": "cit_e2e1",
                        "observation_id": obs_id,
                        "video_id": video_id,
                        "time_s": 1.5,
                        "time_end_s": 2.2,
                    }
                ],
            }
            execution.save_snapshot(
                db,
                tenant_id=tenant_id,
                user_id=user_id,
                run_id=seeded_run_id,
                answer={
                    "text": {
                        "zh": "初步快照 v1：1.5s 发现白车停留。",
                        "en": "Interim snapshot v1: white car stopped at 1.5s.",
                    },
                    "claims": [
                        {
                            "claim_id": "claim_e2e1",
                            "state": "supported",
                            "statement": {
                                "zh": "1.5s 处白车停留 3.4 秒",
                                "en": "White car stopped 3.4s at 1.5s",
                            },
                            "evidence_ids": [obs_id],
                        }
                    ],
                },
                trace=trace_payload,
            )
            execution.save_snapshot(
                db,
                tenant_id=tenant_id,
                user_id=user_id,
                run_id=seeded_run_id,
                answer={
                    "text": {
                        "zh": "最终快照 v2：确认 1 辆白车停留 3.4s（满足 >3s 规则），原因待人工复核。",
                        "en": "Final snapshot v2: 1 white car stopped 3.4s (>3s rule), cause requires review.",
                    },
                    "claims": [
                        {
                            "claim_id": "claim_e2e1",
                            "state": "supported",
                            "statement": {
                                "zh": "1.5s 处白车停留 3.4 秒（>3s）",
                                "en": "White car stopped 3.4s (>3s) at 1.5s",
                            },
                            "evidence_ids": [obs_id],
                        }
                    ],
                },
                trace=trace_payload,
            )
            rec = run_record.get(db, tenant_id, user_id, seeded_run_id)
            plan = dict(rec["plan"])
            plan["status"] = "completed"
            for n in plan["task_graph"]["nodes"]:
                n["status"] = "completed"
            run_record.patch(db, tenant_id, user_id, seeded_run_id, plan=plan, reasoning=trace_payload)
            repo.add_message(
                db,
                conversation_id=conv_id,
                tenant_id=tenant_id,
                user_id=user_id,
                role="assistant",
                kind="agent",
                text="最终快照 v2：确认 1 辆白车停留 3.4s（满足 >3s 规则），原因待人工复核。",
                payload={
                    "run_id": seeded_run_id,
                    "execution_status": "completed",
                    "answer_version": 2,
                    "requested_mode": "deep",
                    "executed_mode": "deep",
                },
            )

        helper = REPO / "web" / "tools" / "check_reasoning_workbench.py"
        proc = subprocess.run(
            [
                sys_py,
                str(helper),
                "--base",
                base,
                "--conv-id",
                conv_id,
                "--seeded-run-id",
                seeded_run_id,
                "--active-run-id",
                active_run_id,
                "--obs-id",
                obs_id,
                "--video-id",
                video_id,
                "--user",
                ADMIN[0],
                "--password",
                ADMIN[1],
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        payload = None
        for line in proc.stdout.splitlines():
            if line.startswith("#WORKBENCH_JSON "):
                payload = json.loads(line[len("#WORKBENCH_JSON ") :])
        assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}\npayload={payload}"
        assert payload is not None
        assert payload["problems"] == []
        for key, passed in payload["checks"].items():
            assert passed is True, f"Browser check failed: {key}"
    finally:
        server.should_exit = True
        time.sleep(0.2)
