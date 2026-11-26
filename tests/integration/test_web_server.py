"""控制台本地数据面（web/server.py）的契约与推导测试。

**为什么要给"预览数据面"写测试**：它推导的是**任务级事实**（状态、阶段、事件统计），
界面只负责显示——推导错了，界面就会稳定地显示错的东西。实测已经踩到两个：
  · 对照层未标定被当成"P1 阶段失败"；
  · 仅跑过 scan 的任务把 P0/P1 显示成"未开始"。
两条都补成了下面的用例。

不依赖 ffmpeg / 网络：直接构造观影包 JSON 与临时 runs 目录。
"""

from __future__ import annotations

import json
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "web"))

import server  # noqa: E402

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# 夹具：手工构造观影包（只写测试关心的字段）
# ---------------------------------------------------------------------------
def _layers(**states) -> dict:
    base = {"l0": "measured", "sweep": "measured", "focus": "measured",
            "measure": "measured", "events": "measured", "control": "measured", "budget": "measured"}
    base.update(states)
    return {k: {"state": v, "note": f"{k} 的说明"} for k, v in base.items()}


def _pkg(*, layers=None, events=None, durations=None, skipped=None, exhausted=False,
         windows=None, spikes=None, stats_models=None) -> dict:
    return {
        "package_version": "1.0",
        "generated_at": "2026-10-20T01:00:00+08:00",
        "scenario_pack": "traffic@1.0",
        "lang": "zh",
        # uri 用裸文件名：_resolve_video 会在 RUNS（测试里=临时目录）下找到它
        "video": {"video_id": "vid_x", "uri": "seed.mp4", "n_frames": 1022, "fps": 24.0,
                  "width": 1280, "height": 720, "duration_s": 42.583, "container_duration_s": 42.583,
                  "duration_mismatch_s": 0.0, "below_720p": False},
        "plan": {"window_s": 5.0, "stride_s": 2.0, "fps": 10, "width": 640, "budget_calls_est": 30,
                 "stages": ["P0", "P1", "P2", "P3", "P4", "P5", "P6"]},
        "layers": layers if layers is not None else _layers(),
        "signals": [], "spikes": spikes or [],
        "kept_frames": {"indices": [], "dropped_count": 0},
        "windows": windows or [],
        "candidates": [], "measurements": [],
        "events": events if events is not None else [],
        "reportable_event_ids": [], "non_reportable_event_ids": [],
        "control": {"windows": [], "false_positive_baseline": 0.0},
        "budget": {"calls": 23, "calls_budget": 30, "input_tokens": 1000, "token_budget": 5000,
                   "output_tokens": 100, "cached_windows": 2, "degradations": [],
                   "skipped_stages": skipped or [], "exhausted": exhausted},
        "stats": {"stage_durations_s": durations or {}, "total_duration_s": 0.0,
                  "prompt_versions_used": [], "models_used": stats_models or []},
        "notes": [],
    }


def _event(eid="evt_001", *, state="suspected", severity="high", label="event") -> dict:
    return {"event_id": eid, "video_id": "vid_x", "type": "collision", "severity": severity,
            "label": label, "t_start": 4.0, "t_end": 9.0, "t_contact_est": 8.36,
            "entities": [], "evidence": {"frames": [], "measurement": None, "model_quotes": []},
            "confidence": 0.8, "state": state, "reached_level": "L3a"}


def _write_run(tmp: Path, name: str, pkg: dict, *, report: str | None = None, video: bool = True) -> Path:
    d = tmp / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "player_package.json").write_text(json.dumps(pkg, ensure_ascii=False), encoding="utf-8")
    if report is not None:
        (d / "report.md").write_text(report, encoding="utf-8")
    if video:
        # 假视频只放在临时 runs 目录里（媒体端点只做字节服务与 Range，不需要能解码）。
        # **绝不**写进仓库的 eval/videos/——测试污染真实素材目录，git status 会当场露出来。
        (tmp / "seed.mp4").write_bytes(b"\x00" * 4096)
    return d


@pytest.fixture()
def runs(tmp_path, monkeypatch):
    """把数据面的 runs 目录指向临时目录（不碰仓库真实产物）"""
    monkeypatch.setattr(server, "RUNS", tmp_path)
    return tmp_path


# ---------------------------------------------------------------------------
# 阶段推导
# ---------------------------------------------------------------------------
def test_stages_scan_only_marks_p0_p1_done(runs):
    """仅跑 scan（只有免费信号层）时，P0/P1 必须显示为已完成，其余待执行。"""
    pkg = _pkg(layers=_layers(sweep="pending", focus="pending", measure="pending",
                              events="pending", control="pending", budget="pending"))
    stages = server.derive_stages(pkg, None)
    assert stages["P0"]["state"] == "done", "P0 的产物（video+plan）在，就该是已完成"
    assert stages["P1"]["state"] == "done", "L0 层实测过，P1 就完成了"
    for k in ("P2", "P3", "P4", "P5", "P6"):
        assert stages[k]["state"] == "pending", k
    assert "待执行" in stages["P2"]["note"]


def test_stages_control_uncalibrated_is_not_a_stage_failure(runs):
    """对照窗未标定是**质量事实**，不是阶段失败（实测踩过：曾把 P1 标成 failed）。"""
    pkg = _pkg(layers=_layers(control="failed"), durations={"P1": 4.0, "P2": 3.0})
    stages = server.derive_stages(pkg, None)
    assert stages["P1"]["state"] == "done"
    assert all(v["state"] != "failed" for v in stages.values())


def test_stages_layer_failure_marks_stage_failed():
    pkg = _pkg(layers=_layers(measure="failed"))
    stages = server.derive_stages(pkg, None)
    assert stages["P4"]["state"] == "failed"
    assert "measure 的说明" in stages["P4"]["note"]


def test_stages_skipped_stage_reported_with_reason():
    pkg = _pkg(durations={"P1": 1.0}, skipped=["P3"])
    stages = server.derive_stages(pkg, None)
    assert stages["P3"]["state"] == "skipped"
    assert "预算" in stages["P3"]["note"]


def test_stages_p3_p4_share_parallel_duration():
    pkg = _pkg(durations={"P3P4_parallel": 1.234})
    stages = server.derive_stages(pkg, None)
    assert stages["P3"]["duration_s"] == pytest.approx(1.234)
    assert stages["P4"]["duration_s"] == pytest.approx(1.234)
    assert stages["P3"]["parallel"] is True and stages["P4"]["parallel"] is True


# ---------------------------------------------------------------------------
# 任务状态
# ---------------------------------------------------------------------------
def test_status_l0_only_distinguishes_from_no_anomaly():
    status, note = server.derive_status(_pkg(layers=_layers(
        sweep="pending", focus="pending", measure="pending", events="pending",
        control="pending", budget="pending")))
    assert status == "l0_only"
    assert "不等于「没有异常」" in note


def test_status_control_uncalibrated_keeps_completed_with_note():
    status, note = server.derive_status(_pkg(layers=_layers(control="failed"), events=[_event()]))
    assert status == "completed"
    assert "可信度依据缺失" in note


def test_status_partial_when_creditable_layer_failed():
    status, note = server.derive_status(_pkg(layers=_layers(events="failed"), events=[_event()]))
    assert status == "partial"
    assert "结论需谨慎" in note


def test_status_completed_without_events_explains_principle_vi():
    status, note = server.derive_status(_pkg(events=[]))
    assert status == "completed"
    assert "Principle VI" in note


# ---------------------------------------------------------------------------
# 任务摘要 / 详情
# ---------------------------------------------------------------------------
def test_task_summary_shape_and_event_stats(runs):
    _write_run(runs, "vid_x_1022", _pkg(events=[_event(), _event("evt_002", state="confirmed", label="near_miss")],
                                        spikes=[{"t_s": 5.0, "frame_index": 120, "strength": 2.5}],
                                        windows=[{"t_start": 0.0, "t_end": 5.0, "from_cache": True,
                                                  "prompt_version": "v-sweep@1.0", "latency_s": 1.2,
                                                  "parse_failed": False, "verdict": True}]))
    s = server.task_summary(runs / "vid_x_1022")
    assert s["id"] == "vid_x_1022"
    assert s["events"]["total"] == 2 and s["events"]["suspected"] == 1 and s["events"]["confirmed"] == 1
    assert s["events"]["severity"]["high"] == 2
    assert s["events"]["label"]["near_miss"] == 1
    assert s["cost"]["calls"] == 23 and s["cost"]["cached_windows"] == 2
    assert s["spikes"] == 1 and s["windows"] == 1
    assert s["has"]["package"] is True and s["has"]["report"] is False
    assert s["has"]["video"] is True
    assert s["video"]["n_frames"] == 1022


def test_task_detail_video_url_is_site_root_absolute(runs):
    _write_run(runs, "vid_x_1022", _pkg(events=[]))
    d = server.task_detail(runs / "vid_x_1022")
    assert d["video_url"].startswith("/api/media/"), "必须是站点根绝对路径（相对路径在 /web/ 下会 404）"
    assert any("没有报告文件" in n for n in d["notes"])


def test_task_detail_without_video_says_so(runs, monkeypatch):
    monkeypatch.setattr(server, "_resolve_video", lambda pkg: None)
    _write_run(runs, "vid_x_1022", _pkg(events=[]))
    d = server.task_detail(runs / "vid_x_1022")
    assert d["video_url"] == ""
    assert any("未找到视频文件" in n for n in d["notes"])


def test_report_markdown_is_returned_when_present(runs):
    _write_run(runs, "vid_x_1022", _pkg(events=[]), report="# 执行摘要\n\n测试报告正文")
    d = server.task_detail(runs / "vid_x_1022")
    assert "测试报告正文" in d["report"]["md"]


# ---------------------------------------------------------------------------
# 可观测（双速通道）
# ---------------------------------------------------------------------------
def test_observability_groups_by_prompt_and_infers_channel(runs):
    wins = [
        {"t_start": 0.0, "t_end": 5.0, "from_cache": False, "prompt_version": "v-sweep@1.0",
         "latency_s": 1.0, "input_tokens": 900, "output_tokens": 40, "parse_failed": False},
        {"t_start": 5.0, "t_end": 10.0, "from_cache": False, "prompt_version": "v-sweep@1.0",
         "latency_s": 3.0, "input_tokens": 950, "output_tokens": 40, "parse_failed": True},
        {"t_start": 10.0, "t_end": 15.0, "from_cache": True, "prompt_version": "v-sweep@1.0",
         "latency_s": 9.9, "input_tokens": 0, "output_tokens": 0, "parse_failed": False},
        {"t_start": 4.0, "t_end": 9.0, "from_cache": False, "prompt_version": "v-gap@1.1",
         "latency_s": 2.0, "input_tokens": 1200, "output_tokens": 60, "parse_failed": False},
    ]
    _write_run(runs, "vid_x_1022", _pkg(windows=wins, stats_models=["deepseek-v4.1-flash"]))
    o = server.observability()
    assert len(o["samples"]) == 3, "缓存命中不产生调用，不计入时延统计"
    by_prompt = {r["prompt_version"]: r for r in o["by_prompt"]}
    assert by_prompt["v-sweep@1.0"]["n"] == 2
    assert by_prompt["v-sweep@1.0"]["latency_p50"] == pytest.approx(1.0)
    assert by_prompt["v-sweep@1.0"]["parse_failed"] == 1
    channels = {r["channel"]: r for r in o["by_channel"]}
    assert channels["fast"]["n"] == 3
    assert o["models_used"][0]["model"] == "deepseek-v4.1-flash"
    assert any("按提示词版本推断" in n for n in o["notes"]), "通道归属是推断，必须在 notes 里声明"


def test_observability_declares_stub_runs(runs):
    """统计里含桩产物时必须声明（否则"实测产物"会被误读成真实模型表现）。"""
    pkg = _pkg(windows=[{"t_start": 0.0, "t_end": 5.0, "from_cache": False,
                         "prompt_version": "v-sweep@1.0", "latency_s": 0.05,
                         "input_tokens": 900, "output_tokens": 40, "parse_failed": False}])
    pkg["stub_generated"] = True
    _write_run(runs, "vid_x_1022", pkg)
    o = server.observability()
    assert any("桩运行" in n for n in o["notes"])
    assert server.task_summary(runs / "vid_x_1022")["stub_generated"] is True


def test_observability_empty_is_honest(runs):
    o = server.observability()
    assert o["samples"] == []
    assert any("暂无逐窗调用记录" in n for n in o["notes"])


# ---------------------------------------------------------------------------
# HTTP 端点（含媒体 Range）
# ---------------------------------------------------------------------------
@pytest.fixture()
def live(runs):
    handler = lambda *a, **kw: server.Handler(*a, directory=str(_REPO), **kw)  # noqa: E731
    httpd = server._server(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    httpd.shutdown()


def _get(url: str, headers: dict | None = None):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.headers, r.read()


def test_http_endpoints(runs, live):
    _write_run(runs, "vid_x_1022", _pkg(events=[_event()]), report="# 报告")
    st, _, body = _get(f"{live}/api/health")
    assert st == 200 and json.loads(body)["ok"] is True

    st, _, body = _get(f"{live}/api/tasks")
    tasks = json.loads(body)["tasks"]
    assert [t["id"] for t in tasks] == ["vid_x_1022"]

    st, _, body = _get(f"{live}/api/tasks/vid_x_1022")
    assert json.loads(body)["summary"]["events"]["total"] == 1

    st, _, body = _get(f"{live}/api/packs")
    assert "packs" in json.loads(body)

    st, _, body = _get(f"{live}/api/observability")
    assert "by_channel" in json.loads(body)


def test_http_media_supports_range(runs, live):
    _write_run(runs, "vid_x_1022", _pkg(events=[]))
    st, headers, body = _get(f"{live}/api/media/vid_x_1022", {"Range": "bytes=100-199"})
    assert st == 206
    assert headers.get("Content-Range", "").endswith("/4096")
    assert len(body) == 100
    assert headers.get("Accept-Ranges") == "bytes"


def test_http_unknown_task_is_404(runs, live):
    with pytest.raises(urllib.error.HTTPError) as e:
        _get(f"{live}/api/tasks/nope")
    assert e.value.code == 404


def test_root_redirects_to_console(runs, live):
    import urllib.error  # noqa: F401

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **kw):
            return None

    opener = urllib.request.build_opener(_NoRedirect)
    try:
        opener.open(f"{live}/")
        raise AssertionError("根路径应当返回 302")
    except urllib.error.HTTPError as e:
        assert e.code == 302
        assert "/web/index.html" in e.headers.get("Location", "")
