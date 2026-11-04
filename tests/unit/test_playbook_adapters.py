"""030 T017：`skill.*` 适配器注册、参数校验与诚实降级。

这些用例**不跑真实管线**（除显式 monkeypatch 的接线用例）：真实管线的 golden 等价
属于 `tests/integration/test_playbook_golden.py`，本文件只回答四件事：

1. 6 个 `skill.*` 与 5 个 Playbook 层节点都注册了 handler，`human.confirm` 故意不注册
   （注册“自动批准”等于伪造人工确认）；
2. 缺必需参数 / 路径不可用 → **结构化失败码**（`invalid_input` / `not_found` / `unavailable`），
   失败结果里**没有** events/claims/report；
3. 管线结果按端口映射（events / coverage / ledger / report / usage / artifacts），
   接线用例用 monkeypatch 替换管线入口，明确不是“golden diff=0”的证据；
4. 管线异常 → 结构化失败，不会退化成“没有事件”。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.capabilities import node_adapters
from panoptes.scenario.playbooks.schema import PackFlow, PlaybookNode

PACKS = (
    "traffic",
    "road_debris",
    "wrong_way",
    "flow_stats",
    "zone_intrusion",
    "rail_intrusion",
)


def make_node(node_type: str, **params: Any) -> PlaybookNode:
    return PlaybookNode.model_validate({
        "id": "skill",
        "type": node_type,
        "operator": "tool",
        "layer": "measurement",
        "params": params,
    })


def call(node_type: str, inputs: dict[str, Any], **params: Any) -> dict[str, Any]:
    handler = node_adapters.get_handler(node_type)
    assert handler is not None, f"{node_type} 没有 handler"
    return handler(make_node(node_type, **params), inputs)


def failed(output: dict[str, Any], code: str) -> None:
    assert output["status"] == code
    assert output["detail_zh"] and output["detail_en"]
    # 失败结果不得携带任何“结果”键（否则就是伪造 events/报告）
    for key in ("events", "claims", "report", "ledger", "coverage"):
        assert key not in output, f"失败结果不应包含 {key}"


@pytest.fixture(autouse=True)
def _isolated_playbook_workdir(monkeypatch, tmp_path):
    """产物目录默认落 runs/playbook；用例一律改到临时目录，避免污染仓库。"""
    monkeypatch.setenv("PANOPTES_PLAYBOOK_WORKDIR", str(tmp_path / "playbook_work"))


@pytest.fixture()
def video(tmp_path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"not-a-real-video")  # 接线用例里管线被替换，不需要真解码
    return path


# ---------------------------------------------------------------------------
# 注册面
# ---------------------------------------------------------------------------


def test_six_skill_handlers_are_registered():
    registered = set(node_adapters.list_handlers())
    for pack_id in PACKS:
        assert f"skill.{pack_id}" in registered
        assert node_adapters.get_handler(f"skill.{pack_id}") is node_adapters.handle_skill


def test_playbook_layer_handlers_are_registered():
    registered = set(node_adapters.list_handlers())
    assert {
        "video.input",
        "time.scope",
        "evidence.bind",
        "claim.emit",
        "report.compose",
    } <= registered


def test_human_confirm_has_no_auto_approve_handler():
    # 没有交互通道时由 execute_flow 按 checkpoint 语义处置；这里绝不注册自动批准
    assert node_adapters.get_handler("human.confirm") is None


def test_tool_version_is_declared_for_registered_nodes():
    assert node_adapters.tool_version("skill.traffic") == node_adapters.ADAPTER_VERSION
    assert node_adapters.tool_version("no.such.node") == "unknown"


# ---------------------------------------------------------------------------
# 参数校验（缺必需参数 → invalid_input）
# ---------------------------------------------------------------------------


def test_skill_without_video_is_invalid_input():
    for pack_id in PACKS:
        output = call(f"skill.{pack_id}", {})
        failed(output, "invalid_input")
        assert output["reason"] == "video_path_missing"


def test_zone_pack_without_zones_is_invalid_input(video):
    for pack_id in ("zone_intrusion", "rail_intrusion"):
        output = call(f"skill.{pack_id}", {"video": {"path": str(video)}})
        failed(output, "invalid_input")
        assert output["reason"] == "zones_missing"


def test_zone_pack_with_malformed_zones_is_invalid_input(video):
    output = call(
        "skill.zone_intrusion",
        {"video": {"path": str(video)}},
        zones=[{"name": "bad", "polygon": [[0, 0], [1, 1]]}],
    )
    failed(output, "invalid_input")
    assert output["reason"] == "zones_invalid"


def test_invalid_lang_is_invalid_input(video):
    output = call("skill.traffic", {"video": {"path": str(video)}}, lang="fr")
    failed(output, "invalid_input")
    assert output["reason"] == "invalid_lang"


def test_missing_local_video_is_not_found(tmp_path):
    output = call("skill.traffic", {"video": {"path": str(tmp_path / "missing.mp4")}})
    failed(output, "not_found")
    assert output["reason"] == "video_not_found"


def test_asset_reference_is_unavailable_not_empty_events(tmp_path):
    # 平台资产 id / URL 不是本地文件：如实说“适配器只接受本地路径”，不返回空 events
    output = call("skill.traffic", {"video": {"path": "v_1234567890ab"}})
    failed(output, "unavailable")
    assert output["reason"] == "video_not_local"


def test_unknown_skill_node_is_invalid_input():
    output = node_adapters.handle_skill(
        make_node("skill.traffic").model_copy(update={"type": "skill.nope"}),
        {"video": {"path": "/tmp/x.mp4"}},
    )
    failed(output, "invalid_input")
    assert output["reason"] == "unknown_skill_pack"


# ---------------------------------------------------------------------------
# 接线：monkeypatch 管线入口，验证端口映射（不是 golden 等价证据）
# ---------------------------------------------------------------------------


def _fake_run_result(out_dir, *, exit_code=0, events=None, report=None, error=""):
    return SimpleNamespace(
        out_dir=out_dir,
        events=events if events is not None else [],
        report=report,
        exit_code=exit_code,
        error=error,
        notes=["fake pipeline note"],
        warnings=[],
    )


def test_traffic_result_maps_to_ports(monkeypatch, video):
    captured: dict[str, Any] = {}

    def fake_run(path, cfg, *, pack=None, client=None, count_frames=True):
        captured.update({"path": path, "pack": getattr(pack, "id", ""), "frame_count": count_frames})
        return _fake_run_result(
            cfg.out_dir,
            events=[{"event_id": "e1", "state": "suspected"}],
            report={"scenario_pack": "traffic", "events": [{"event_id": "e1"}]},
        )

    monkeypatch.setattr("panoptes.pipeline.orchestrator.run_analysis", fake_run)
    output = call(
        "skill.traffic",
        {"video": {"path": str(video), "duration_s": 10.0}},
        count_frames=False,
    )
    assert output["status"] == "ok"
    assert output["pack_id"] == "traffic"
    assert output["analysis_mode"] == "collision"
    assert captured["path"] == str(video)
    assert captured["pack"] == "traffic"
    assert captured["frame_count"] is False
    assert [item["event_id"] for item in output["events"]] == ["e1"]
    assert output["report"]["scenario_pack"] == "traffic"
    # 没有 run_log.json 时覆盖率必须如实为 null，而不是编一个 100%
    assert output["coverage"]["duration_ratio"] is None
    assert output["coverage"]["source"] == "run_log.json:missing"
    assert output["usage"]["usd"] is None
    assert output["engine"] == "orchestrator.run_analysis"


def test_coverage_and_usage_come_from_pipeline_run_log(monkeypatch, video, tmp_path):
    monkeypatch.setattr(
        node_adapters, "_resolve_out_dir", lambda *args, **kwargs: tmp_path
    )
    (tmp_path / "run_log.json").write_text(
        '{"video": {"duration_s": 10.0}, "l0": {"coverage_s": 8.0},'
        ' "windows": [{"t_start": 0, "t_end": 1}],'
        ' "budget": {"calls": 3, "input_tokens": 100, "output_tokens": 20}}',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "panoptes.pipeline.orchestrator.run_analysis",
        lambda path, cfg, *, pack=None, client=None, count_frames=True: _fake_run_result(
            cfg.out_dir, events=[{"event_id": "e1"}], report={"scenario_pack": "traffic"}
        ),
    )
    output = call("skill.traffic", {"video": {"path": str(video), "duration_s": 10.0}})
    assert output["coverage"]["duration_ratio"] == 0.8
    assert output["coverage"]["source"] == "run_log.json:l0.coverage_s"
    assert output["coverage"]["observed_counts"]["calls"] == 3
    assert output["usage"]["calls"] == 3
    assert output["usage"]["input_tokens"] == 100


def test_stats_result_maps_ledger_and_empty_events(monkeypatch, video):
    def fake_stats(path, *, out_dir, pack, lang="zh", render_hud=True, detector=None, **_):
        return SimpleNamespace(
            ledger=[{"vehicle_id": 1, "class": "car"}],
            summary={"rows": 1},
            duration_s=10.0,
            fps=2.0,
            width=1280,
            height=720,
            samples=20,
            elapsed_s=1.0,
            notes=[],
        )

    monkeypatch.setattr("panoptes.pipeline.stats_pipeline.run_statistics", fake_stats)
    output = call(
        "skill.flow_stats", {"video": {"path": str(video), "duration_s": 10.0}}
    )
    assert output["status"] == "ok"
    # 统计包没有事件清单：events 必须为空并且显式说明原因，不能把台账冒充事件
    assert output["events"] == []
    assert "台账" in output["events_note_zh"]
    assert len(output["ledger"]) == 1
    assert output["coverage"]["sampled_frames"] == 20
    assert output["coverage"]["observed_counts"]["ledger_rows"] == 1


def test_zone_result_maps_events_and_train_intervals(monkeypatch, video):
    def fake_zone(path, *, zones, out_dir, pack, lang="zh", render_hud=True, **_):
        assert zones and zones[0]["name"] == "band"
        return SimpleNamespace(
            events=[{"event_id": "z1", "t_enter": 1.0, "t_exit": 2.0, "train_state": "confirmed"}],
            tracks=[{"track_id": 1}],
            train_intervals=[{"t0": 1.0, "t1": 2.0}],
            signal_curve=[],
            duration_s=10.0,
            fps=2.0,
            width=1280,
            height=720,
            samples=20,
            elapsed_s=1.0,
            calls=0,
            notes=[],
        )

    monkeypatch.setattr("panoptes.pipeline.zone_pipeline.run_zone_monitoring", fake_zone)
    output = call(
        "skill.rail_intrusion",
        {"video": {"path": str(video), "duration_s": 10.0}},
        zones=[{"name": "band", "polygon": [[0, 0], [10, 0], [10, 5]]}],
    )
    assert output["status"] == "ok"
    assert output["events"][0]["event_id"] == "z1"
    assert output["coverage"]["observed_counts"]["train_intervals"] == 1


def test_hazard_exit_5_keeps_candidates_but_marks_degraded(monkeypatch, video):
    """抛洒物/逆行在没有凭证时仍跑完小模型候选：这是部分成功，不是 ok 也不是空事件。"""
    monkeypatch.setattr(
        "panoptes.pipeline.hazard_pipeline.run_hazard_analysis",
        lambda path, cfg, pack, client, *, count_frames=True: _fake_run_result(
            cfg.out_dir,
            exit_code=5,
            events=[{"event_id": "h1"}],
            report={"scenario_pack": "road_debris"},
            error="没有可用的大模型凭证",
        ),
    )
    output = call(
        "skill.road_debris", {"video": {"path": str(video), "duration_s": 10.0}}
    )
    assert output["status"] == "ok"
    assert output["degradation"]["code"] == "unavailable"
    assert output["degradation"]["reason"] == "credentials_missing"
    assert output["events"][0]["event_id"] == "h1"


def test_traffic_exit_5_without_events_is_unavailable(monkeypatch, video):
    monkeypatch.setattr(
        "panoptes.pipeline.orchestrator.run_analysis",
        lambda path, cfg, *, pack=None, client=None, count_frames=True: _fake_run_result(
            cfg.out_dir, exit_code=5, events=[], report=None, error="no credentials"
        ),
    )
    output = call("skill.traffic", {"video": {"path": str(video), "duration_s": 10.0}})
    failed(output, "unavailable")
    assert output["reason"] == "credentials_missing"


def test_pipeline_exception_becomes_structured_failure(monkeypatch, video):
    def boom(path, cfg, *, pack=None, client=None, count_frames=True):
        raise RuntimeError("detector exploded")

    monkeypatch.setattr("panoptes.pipeline.orchestrator.run_analysis", boom)
    output = call("skill.traffic", {"video": {"path": str(video), "duration_s": 10.0}})
    failed(output, "unavailable")
    assert "pipeline_error" in output["reason"]
    assert "detector exploded" in output["detail_zh"]


def test_known_pipeline_error_code_is_mapped(monkeypatch, video):
    class ModelMissing(RuntimeError):
        code = "model_missing"
        detail = "权重不存在：var/models/yolox_s.onnx"

    def boom(path, *, out_dir, pack, lang="zh", render_hud=True, **_):
        raise ModelMissing()

    monkeypatch.setattr("panoptes.pipeline.stats_pipeline.run_statistics", boom)
    output = call("skill.flow_stats", {"video": {"path": str(video), "duration_s": 10.0}})
    failed(output, "unavailable")
    assert output["reason"] == "model_missing"
    assert output["pipeline_code"] == "model_missing"


def test_unknown_params_are_not_executed_and_are_reported(monkeypatch, video):
    monkeypatch.setattr(
        "panoptes.pipeline.orchestrator.run_analysis",
        lambda path, cfg, *, pack=None, client=None, count_frames=True: _fake_run_result(
            cfg.out_dir, events=[], report={"scenario_pack": "traffic"}
        ),
    )
    output = call(
        "skill.traffic",
        {"video": {"path": str(video), "duration_s": 10.0}},
        command="rm -rf /",
        shell="/bin/sh",
    )
    assert output["status"] == "ok"
    # 未知参数既不执行也不透传，只在 ignored_params 里留痕
    assert output["ignored_params"] == ["command", "shell"]
    assert "command" not in output["params"]


# ---------------------------------------------------------------------------
# video.input / time.scope
# ---------------------------------------------------------------------------


def test_video_input_accepts_caller_metadata_without_probing(video):
    output = node_adapters.handle_video_input(
        make_node("video.input"),
        {"video": {"path": str(video), "duration_s": 12.5, "fps": 25}},
    )
    assert output["status"] == "ok"
    assert output["video"]["duration_s"] == 12.5
    assert output["video"]["source"] == "caller"


def test_video_input_missing_reference_is_invalid_input():
    output = node_adapters.handle_video_input(make_node("video.input"), {})
    failed(output, "invalid_input")
    assert output["reason"] == "video_path_missing"


def test_video_input_missing_file_is_not_found(tmp_path):
    output = node_adapters.handle_video_input(
        make_node("video.input"), {"video": {"path": str(tmp_path / "nope.mp4")}}
    )
    failed(output, "not_found")


def test_video_input_zero_duration_is_invalid_input(video):
    output = node_adapters.handle_video_input(
        make_node("video.input"), {"video": {"path": str(video), "duration_s": 0}}
    )
    failed(output, "invalid_input")


def test_video_input_probes_real_video_when_metadata_absent(video):
    pytest.importorskip("cv2")
    import cv2
    import numpy as np

    writer = cv2.VideoWriter(
        str(video), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (64, 48)
    )
    if not writer.isOpened():
        pytest.skip("no mp4 writer available in this environment")
    for _ in range(10):
        writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
    writer.release()
    output = node_adapters.handle_video_input(
        make_node("video.input"), {"video": {"path": str(video)}}
    )
    assert output["status"] == "ok"
    assert output["video"]["source"] == "probe"
    assert output["video"]["duration_s"] > 0


def test_time_scope_defaults_to_full_clip():
    output = node_adapters.handle_time_scope(
        make_node("time.scope"), {"video": {"path": "/tmp/x.mp4", "duration_s": 10.0}}
    )
    assert output["status"] == "ok"
    assert output["window"] == {
        "t0": 0.0,
        "t1": 10.0,
        "duration_s": 10.0,
        "basis": "full_clip",
    }


def test_time_scope_rejects_out_of_range_window():
    output = node_adapters.handle_time_scope(
        make_node("time.scope", t0=0, t1=99),
        {"video": {"path": "/tmp/x.mp4", "duration_s": 10.0}},
    )
    failed(output, "invalid_input")
    assert output["reason"] == "scope_invalid"


# ---------------------------------------------------------------------------
# evidence.bind / claim.emit / report.compose
# ---------------------------------------------------------------------------


def test_evidence_bind_collects_triple_and_gaps():
    events = [
        {
            "event_id": "e1",
            "t_start": 1.0,
            "t_end": 2.0,
            "evidence": {
                "frames": ["f1.jpg"],
                "measurement": {"verdict": "collision"},
                "model_quotes": ["车辆撞击"],
            },
        },
        {"event_id": "z1", "t_enter": 3.0, "t_exit": 4.0, "crop": "crop.jpg"},
    ]
    output = node_adapters.handle_evidence_bind(make_node("evidence.bind"), {"events": events})
    assert output["status"] == "ok"
    evidence = output["evidence"]
    assert evidence["complete"] is False
    assert evidence["items"][0]["complete"] is True
    assert evidence["items"][1]["frames"] == ["crop.jpg"]
    assert "measurement" in evidence["items"][1]["missing"]
    assert "model_quotes" in evidence["items"][1]["missing"]


def test_evidence_bind_missing_events_is_unavailable():
    output = node_adapters.handle_evidence_bind(make_node("evidence.bind"), {"events": None})
    failed(output, "unavailable")
    assert output["reason"] == "events_missing"


def test_claim_emit_copies_event_state_and_never_upgrades():
    events = [
        {"event_id": "e1", "state": "confirmed", "t_start": 1.0, "t_end": 2.0},
        # 监测事件只有 train_state=confirmed（列车在场），绝不能当成“闯入已确认”
        {"event_id": "z1", "t_enter": 3.0, "t_exit": 4.0, "train_state": "confirmed"},
    ]
    output = node_adapters.handle_claim_emit(
        make_node("claim.emit"), {"events": events, "evidence": {"items": []}}
    )
    assert output["status"] == "ok"
    statuses = {claim["event_id"]: claim["status"] for claim in output["claims"]}
    assert statuses["e1"] == "confirmed"
    assert statuses["z1"] == "suspected"


def test_claim_emit_keeps_measurement_vs_model_conflict():
    events = [{
        "event_id": "e1",
        "t_start": 1.0,
        "t_end": 2.0,
        "state": "suspected",
        "evidence": {
            "frames": ["f1.jpg"],
            "measurement": {"verdict": "collision", "impact_detected": True, "validity": "valid"},
            "model_quotes": ["两车未见接触"],
        },
    }]
    output = node_adapters.handle_claim_emit(make_node("claim.emit"), {"events": events})
    conflicts = output["conflicts"]
    assert len(conflicts) == 1
    assert conflicts[0]["kind"] == "measurement_vs_model"
    assert conflicts[0]["measurement"]["verdict"] == "collision"
    assert conflicts[0]["model_quotes"] == ["两车未见接触"]
    assert "并列保留" in conflicts[0]["resolution"]
    assert output["claims"][0]["status"] == "suspected"  # 冲突不改变 Claim 级别


def test_claim_emit_passes_explicit_pipeline_conflicts():
    events = [{
        "event_id": "e1",
        "conflicts": [{"kind": "measurement_vs_model", "axis": "gap"}],
    }]
    output = node_adapters.handle_claim_emit(make_node("claim.emit"), {"events": events})
    assert output["conflicts"][0]["source"] == "pipeline"
    assert output["conflicts"][0]["axis"] == "gap"


def test_claim_emit_missing_events_is_unavailable():
    output = node_adapters.handle_claim_emit(make_node("claim.emit"), {"events": None})
    failed(output, "unavailable")
    assert output["reason"] == "events_missing"


def test_report_compose_writes_bilingual_summary():
    output = node_adapters.handle_report_compose(
        make_node("report.compose"),
        {
            "claims": [{"id": "c1", "status": "suspected", "statement_zh": "1.00–2.00s 记录项", "evidence_complete": False}],
            "coverage": {"duration_ratio": 0.8, "sampled_frames": 20, "observed_counts": {"events": 1}},
        },
    )
    assert output["status"] == "ok"
    report = output["report"]
    assert "场景 Playbook 执行摘要" in report["zh"]
    assert "Scenario playbook execution summary" in report["en"]
    assert report["claims"] == 1
    assert report["limitations"]


def test_report_compose_without_upstream_is_unavailable():
    output = node_adapters.handle_report_compose(
        make_node("report.compose"), {"claims": None, "coverage": None}
    )
    failed(output, "unavailable")
    assert output["reason"] == "upstream_incomplete"


# ---------------------------------------------------------------------------
# T022：6 份内置 YAML 的拓扑执行（真实 handler + 注入管线）
#
# 这里注入管线入口，是为了在**没有视频/模型**的环境里验证拓扑与端口映射；
# 真实管线的等价性由 tests/integration/test_playbook_golden.py 在有 fixture 时比较，
# 两者不可互相替代（本文件不声称 diff=0）。
# ---------------------------------------------------------------------------


def _fake_pipeline_env(monkeypatch):
    """把 4 个管线入口换成确定性假实现；返回调用记录。"""
    calls: list[str] = []

    def fake_analysis(path, cfg, *, pack=None, client=None, count_frames=True):
        calls.append("orchestrator")
        return _fake_run_result(
            cfg.out_dir,
            events=[{
                "event_id": "e1",
                "t_start": 1.0,
                "t_end": 2.0,
                "state": "suspected",
                "evidence": {
                    "frames": ["f1.jpg"],
                    "measurement": {"verdict": "near_miss", "validity": "valid"},
                    "model_quotes": ["车辆减速"],
                },
            }],
            report={"scenario_pack": getattr(pack, "id", "")},
        )

    def fake_hazard(path, cfg, pack, client, *, count_frames=True):
        calls.append("hazard")
        return _fake_run_result(
            cfg.out_dir,
            events=[{"event_id": "h1", "t_start": 1.0, "t_end": 2.0, "state": "suspected"}],
            report={"scenario_pack": getattr(pack, "id", "")},
        )

    def fake_stats(path, *, out_dir, pack, lang="zh", render_hud=True, detector=None, adjudicator=None):
        calls.append("stats")
        return SimpleNamespace(
            ledger=[{"vehicle_id": 1, "class": "car"}],
            summary={"rows": 1},
            duration_s=10.0,
            fps=2.0,
            width=1280,
            height=720,
            samples=20,
            elapsed_s=1.0,
            notes=[],
        )

    def fake_zone(path, *, zones, out_dir, pack, lang="zh", render_hud=True,
                  detector=None, adjudicator=None, preset_intervals=None):
        calls.append("zone")
        return SimpleNamespace(
            events=[{"event_id": "z1", "t_enter": 1.0, "t_exit": 2.0, "train_state": ""}],
            tracks=[{"track_id": 1}],
            train_intervals=[],
            signal_curve=[],
            duration_s=10.0,
            fps=2.0,
            width=1280,
            height=720,
            samples=20,
            elapsed_s=1.0,
            calls=0,
            notes=[],
        )

    monkeypatch.setattr("panoptes.pipeline.orchestrator.run_analysis", fake_analysis)
    monkeypatch.setattr("panoptes.pipeline.hazard_pipeline.run_hazard_analysis", fake_hazard)
    monkeypatch.setattr("panoptes.pipeline.stats_pipeline.run_statistics", fake_stats)
    monkeypatch.setattr("panoptes.pipeline.zone_pipeline.run_zone_monitoring", fake_zone)
    return calls


def _with_skill_params(flow, params: dict[str, Any]):
    data = flow.model_dump(mode="json")
    for item in data["nodes"]:
        if item["id"] == "skill":
            item["params"] = {**dict(item.get("params") or {}), **params}
    return PackFlow.model_validate(data)


@pytest.mark.parametrize("pack_id", PACKS)
def test_builtin_flow_completes_topology(pack_id, monkeypatch, tmp_path, video):
    from panoptes.agent.playbook.execute import execute_flow
    from panoptes.scenario.playbooks import loader as playbook_loader

    monkeypatch.setenv("PANOPTES_PLAYBOOK_WORKDIR", str(tmp_path / "work"))
    calls = _fake_pipeline_env(monkeypatch)
    flow = playbook_loader.load_builtin(pack_id)
    params: dict[str, Any] = {}
    if pack_id in ("zone_intrusion", "rail_intrusion"):
        params["zones"] = [{"name": "band", "polygon": [[0, 0], [10, 0], [10, 5]]}]
    flow = _with_skill_params(flow, params)
    trace = execute_flow(
        flow, {}, {"video": {"path": str(video), "duration_s": 10.0}}
    )
    assert [item.node_id for item in trace.results] == [
        "input", "scope", "skill", "evidence", "claim", "report",
    ]
    assert all(item.status == "ok" for item in trace.results), trace.as_dict()
    assert trace.status == "ok"
    assert len(calls) == 1
    skill = next(item for item in trace.results if item.node_id == "skill")
    assert skill.output["pack_id"] == pack_id
    # 报告由 Playbook 的 report.compose 生成，并显式声明来源
    report = next(item for item in trace.results if item.node_id == "report")
    assert report.output["report"]["source"] == "playbook.report.compose"
    assert trace.coverage  # 覆盖记录被合并进 trace


@pytest.mark.parametrize("pack_id", PACKS)
def test_builtin_flow_without_video_is_honest(pack_id):
    """没有视频时 trace 必须如实失败；不允许 ok、更不允许伪造空事件。"""
    from panoptes.agent.playbook.execute import execute_flow
    from panoptes.scenario.playbooks import loader as playbook_loader

    flow = playbook_loader.load_builtin(pack_id)
    trace = execute_flow(flow, {}, {})
    assert trace.status == "failed"
    assert trace.claims == []
    first = trace.results[0]
    assert first.node_id == "input"
    assert first.status == "failed"
    assert first.code == "invalid_input"
    assert all(item.status == "skipped" for item in trace.results[1:])
    assert trace.as_dict()["status"] != "ok"


def test_adapter_has_no_arbitrary_code_execution_or_http_paths():
    """T017 约束：handler 只做白名单参数 → 既有管线的映射，不执行任意代码/HTTP。"""
    import inspect

    source = inspect.getsource(node_adapters)
    for banned in (
        "subprocess",
        "urllib",
        "httpx",
        "requests.",
        "os.system",
        "eval(",
        "exec(",
    ):
        assert banned not in source, f"适配器不得包含 {banned}"
