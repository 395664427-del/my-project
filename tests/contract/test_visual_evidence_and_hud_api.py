"""Contract tests for screenshot + small-model BBOX chat hydration, AR HUD APIs, and workbench UI."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from panoptes.agent import agent_runtime, evidence_visuals
from panoptes.agent.session.service import SessionTurnResult
from panoptes.platform.app import create_app
from panoptes.smallmodel.types import Detection
from support import H, REPO, login_admin, make_video, platform_settings, register_user, upload_seed_video

pytestmark = pytest.mark.contract


class _FakeYoloX:
    available = True

    def detect(self, frame, t_s: float = 0.0, frame_index: int = 0):
        h, w = frame.shape[:2]
        return [
            Detection(
                label="person",
                confidence=0.86,
                bbox=(int(w * 0.2), int(h * 0.2), int(w * 0.25), int(h * 0.5)),
                frame_index=frame_index,
                t_s=t_s,
            )
        ]


def test_chat_hydrates_screenshots_bbox_snapshot_report_and_hud_video(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = platform_settings(tmp_path, var_dir=tmp_path / "var", agent_loop_enabled=True)
    app = create_app(cfg)
    with TestClient(app, raise_server_exceptions=False) as client:
        login_admin(client)
        video = upload_seed_video(client, make_video(tmp_path / "incident.mp4", 2.0), "incident.mp4")

        monkeypatch.setattr(evidence_visuals, "_get_detector", lambda: (_FakeYoloX(), ""))

        def fake_builder(*_args, **_kwargs):
            def _runner(turn_context):
                return SessionTurnResult(
                    working_set=turn_context.working_set,
                    updates={},
                    harness=SimpleNamespace(
                        ok=True,
                        text="在 0.8s 看到一名行人进入画面。",
                        usage={"input_tokens": 12, "output_tokens": 8},
                        reason="",
                        error="",
                        tool_trace=[
                            {
                                "tool": "inspect_video_window",
                                "ok": True,
                                "summary": "0.2–1.8s 6 frames",
                            }
                        ],
                        evidence_ids=[],
                        citations=[
                            {
                                "citation_id": "cit_obs_1",
                                "observation_id": "obs_v1",
                                "accessible": False,
                                "locator": {
                                    "source_id": video["id"],
                                    "time": 0.8,
                                    "window": {"t_start": 0.2, "t_end": 1.8},
                                },
                            }
                        ],
                        observations=[
                            {
                                "observation_id": "obs_v1",
                                "source_id": video["id"],
                                "window": {"t_start": 0.2, "t_end": 1.8},
                                "summary": "行人出现在画面中",
                            }
                        ],
                        coverage={
                            "duration_s": 2.0,
                            "watched_frames": 6,
                            "observed_windows": [{"t_start": 0.2, "t_end": 1.8}],
                        },
                        latency_ms=15,
                        engine_path="openjiuwen.ReActAgent",
                    ),
                    stop_kwargs={},
                )

            return _runner, ()

        monkeypatch.setattr(agent_runtime, "build_session_turn_runner", fake_builder)
        res = client.post("/api/agent/chat", headers=H, json={
            "text": "请给我截图并画框标注一下视频里的行人",
            "video_ids": [video["id"]],
            "mode": "auto",
        })
        assert res.status_code == 201, res.text
        data = res.json()
        payload = data["messages"][1]["payload"]
        answer = payload["answer"]
        run_id = payload["run_id"]

        # 1. Answer + card carry real screenshots & normalized BBOX overlays
        assert answer["evidence_frames"]
        assert payload["cards"][0]["evidence_frames"] == answer["evidence_frames"]
        frame0 = answer["evidence_frames"][0]
        assert frame0["accessible"] is True
        assert frame0["overlay_count"] == 1
        assert frame0["overlays"][0]["label"] == "person"
        assert answer["deliverables"]["missing"] == []
        assert "screenshots" in answer["deliverables"]["delivered"]
        assert "bbox_overlay" in answer["deliverables"]["delivered"]

        # 2. Frame URL serves actual HTTP 200 JPEG with auth & owner isolation
        img_resp = client.get(frame0["frame_url"], headers=H)
        assert img_resp.status_code == 200, img_resp.text
        assert img_resp.headers["content-type"].startswith("image/jpeg")
        assert len(img_resp.content) > 100

        # 3. Answer snapshot persisted cleanly and report preserves screenshots + hud_tracks
        snap_resp = client.get(f"/api/agent/runs/{run_id}/answers/1", headers=H)
        assert snap_resp.status_code == 200, snap_resp.text
        snap_ans = snap_resp.json()["snapshot"]["answer"]
        assert len(snap_ans["evidence_frames"]) == len(answer["evidence_frames"])
        assert snap_ans["hud_tracks"]["detector_available"] is True

        rep_resp = client.post(
            f"/api/agent/runs/{run_id}/reports",
            headers={**H, "Idempotency-Key": "idem-vis-rpt-1"},
            json={"source_answer_version": 1, "template_id": "general_investigation"},
        )
        assert rep_resp.status_code == 202, rep_resp.text
        rep = rep_resp.json()["report"]
        assert rep["evidence_frames"]
        assert rep["hud_tracks"]["detector_available"] is True

        # 4. HUD boxes endpoint works for owner and returns 404 for another user/tenant
        hud_resp = client.get(f"/api/videos/{video['id']}/hud-boxes?times=0.5,1.2", headers=H)
        assert hud_resp.status_code == 200, hud_resp.text
        hud_json = hud_resp.json()
        assert hud_json["detector_available"] is True
        assert len(hud_json["frames"]) == 2
        assert hud_json["frames"][0]["boxes"][0]["label"] == "person"

        # 5. On-demand AR HUD MP4 generation & streaming works for owner
        gen_resp = client.post(
            f"/api/agent/runs/{run_id}/hud-video",
            headers=H,
            json={"video_id": video["id"]},
        )
        assert gen_resp.status_code == 200, gen_resp.text
        gen_json = gen_resp.json()
        assert gen_json["ok"] is True
        assert gen_json["hud_video_url"] == f"/api/agent/runs/{run_id}/hud-video"

        mp4_resp = client.get(gen_json["hud_video_url"], headers=H)
        assert mp4_resp.status_code == 200, mp4_resp.text
        assert mp4_resp.headers["content-type"].startswith("video/mp4")
        assert len(mp4_resp.content) > 1000

        # 6. Cross-user tenant isolation: another user gets identical 404 on frames, hud-boxes, hud-video
        register_user(client, "other_user_visuals")
        assert client.get(frame0["frame_url"], headers=H).status_code == 404
        assert client.get(f"/api/videos/{video['id']}/hud-boxes", headers=H).status_code == 404
        assert client.post(f"/api/agent/runs/{run_id}/hud-video", headers=H, json={}).status_code == 404
        assert client.get(f"/api/agent/runs/{run_id}/hud-video", headers=H).status_code == 404
    app.state.runner.shutdown()


def test_frontend_renders_answer_screenshots_bbox_overlays_and_workbench_hud() -> None:
    node = shutil.which("node") or ("/usr/local/bin/node" if Path("/usr/local/bin/node").is_file() else None)
    assert node, "node binary required for frontend ESM check"

    cards_url = (REPO / "web/app/cards.js").as_uri()
    workbench_text = (REPO / "web/app/reasoning-workbench.js").read_text(encoding="utf-8")
    assert "getVideoHudBoxes" in workbench_text
    assert "renderAgentRunHudVideo" in workbench_text
    assert "rwHudBoxLayer" in workbench_text
    assert "rwReportFrames" in workbench_text
    assert "keyframeGalleryHtml" in workbench_text

    script = f"""
globalThis.localStorage = {{ getItem: () => "zh", setItem: () => {{}} }};
globalThis.document = {{ documentElement: {{ lang: "zh-CN" }} }};
const cards = await import({json.dumps(cards_url)});
const html = cards.answerCard({{
  type: "answer",
  level: "A2",
  text: {{ zh: "画面 0.8s 出现行人。", en: "Person visible at 0.8s." }},
  evidence_coverage: {{ observed_windows: [{{ t_start: 0.2, t_end: 1.8 }}], watched_frames: 6, sufficient: true }},
  evidence_frames: [
    {{
      frame_id: "kf_1",
      t_s: 0.8,
      frame_url: "/api/videos/v1/frames/0.80s.jpg",
      accessible: true,
      overlays: [{{ label: "person", confidence: 0.86, track_id: "1", bbox: [0.2, 0.2, 0.25, 0.5] }}],
      overlay_count: 1,
    }}
  ],
  citations: [
    {{
      citation_id: "cit_1",
      observation_id: "obs_1",
      time_s: 0.8,
      accessible: true,
      frame_url: "/api/videos/v1/frames/0.80s.jpg",
      overlays: [{{ label: "person", confidence: 0.86, track_id: "1", bbox: [0.2, 0.2, 0.25, 0.5] }}],
      overlay_count: 1,
      locator: {{ source_id: "v1", time: 0.8 }},
    }}
  ],
}}, {{ citeSeek: true }});
if (!html.includes("ans-frames") || !html.includes("/api/videos/v1/frames/0.80s.jpg")) {{
  throw new Error("answerCard missing screenshot gallery: " + html);
}}
if (!html.includes("ans-frame-svg") || !html.includes("#1 person 0.86")) {{
  throw new Error("answerCard missing BBOX overlay SVG/tag: " + html);
}}
if (!html.includes("data-seek-hud") || !html.includes("data-toggle-all-boxes")) {{
  throw new Error("answerCard missing AR HUD jump or BBOX toggle controls: " + html);
}}
if (!html.includes("ans-cite-thumb")) {{
  throw new Error("answerCard missing citation thumbnail: " + html);
}}
"""
    proc = subprocess.run(
        [node, "--no-warnings", "--input-type=module", "-e", script],
        cwd=REPO, text=True, capture_output=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
