"""端到端骨架测试（T038/T044/T054/T067）：桩客户端跑通 P0-P6，零 token 消耗。

覆盖的验收判据：
- 三类交付物齐备（SC-001）；
- L0 免费信号**先于**首次模型调用（SC-004）；
- 对照窗与假阳率基线存在（SC-005）；
- 无测量 → 事件只能是"疑似"（SC-006）；
- 截断必须识别为解析失败，绝不等于"无异常"（SC-013）；
- 报告六章 + 降级记录（SC-007/SC-008）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fixtures.stubs import StubLLMClient, synthetic_video  # noqa: E402

from panoptes.config import RunConfig  # noqa: E402
from panoptes.i18n import strings as i18n  # noqa: E402
from panoptes.pipeline import orchestrator, p3_continuity  # noqa: E402


def _cfg(tmp_path: Path, **kw) -> RunConfig:
    base = dict(
        out_dir=tmp_path / "runs",
        cache_dir=tmp_path / "cache",
        lang="zh",
        pack="traffic",
        concurrency=2,
    )
    base.update(kw)
    return RunConfig(**base)


def _continuity_plan(monkeypatch, *, duration_s, start, end, pack_cap):
    """捕获 P3 的实际窗口计划；桩掉窗口执行，不访问媒体或模型。"""
    specs = []

    def fake_run_window(_video_path, _profile, spec, *_args):
        specs.append(spec)
        parsed = SimpleNamespace(
            biography="continuous observation",
            dynamics="",
            verdict="normal",
            confidence=0.5,
            artifact_suspected=False,
            parse_failed=False,
            entities=[],
        )
        window = SimpleNamespace(text="", prompt_version="v-track@1.1")
        return SimpleNamespace(parsed=parsed, window=window)

    monkeypatch.setattr(p3_continuity, "run_window", fake_run_window)
    candidate = SimpleNamespace(
        t_start=start, t_end=end, decision="escalate", dynamics=""
    )
    ledger = SimpleNamespace(calls=0, record_payload_downgrade=lambda **_: None)
    result = p3_continuity.run(
        video_path="unused.mp4",
        profile=SimpleNamespace(duration_s=duration_s),
        plan=None,
        candidates=[candidate],
        cfg=SimpleNamespace(drop_continuity=False, frame_width=640, concurrency=1),
        pack=SimpleNamespace(thresholds={"continuity_max_frames": pack_cap}),
        registry=None,
        client=None,
        cache=None,
        ledger=ledger,
    )
    assert len(specs) == 1
    return result, specs[0]


@pytest.mark.parametrize(
    (
        "duration_s", "start", "end", "pack_cap", "expected_cap",
        "expected_spec_fps", "expected_used_fps", "expected_downgrades",
    ),
    [
        pytest.param(5.0, 0.0, 5.0, 90, 90, 12, 12.0, [], id="short-cap"),
        pytest.param(
            20.0, 0.0, 20.0, 90, 90, 4, 4.5, [(0.0, 20.0)],
            id="short-fps-downgrade",
        ),
        pytest.param(
            90.0, 5.0, 6.0, 90, 90, 5, 5.0, [(0.0, 18.0)],
            id="long-unchanged",
        ),
        pytest.param(
            5.0, 0.0, 5.0, 45, 45, 9, 9.0, [(0.0, 5.0)],
            id="lower-pack-cap",
        ),
    ],
)
def test_p3_frame_cap_and_fps_planning(
    monkeypatch, duration_s, start, end, pack_cap, expected_cap,
    expected_spec_fps, expected_used_fps, expected_downgrades,
):
    result, spec = _continuity_plan(
        monkeypatch,
        duration_s=duration_s,
        start=start,
        end=end,
        pack_cap=pack_cap,
    )

    assert spec.max_frames == expected_cap
    assert spec.max_frames <= min(pack_cap, 90)
    assert spec.fps == expected_spec_fps
    assert result.cases[0].used_fps == pytest.approx(expected_used_fps)
    assert result.downgrades == expected_downgrades


@pytest.mark.integration
def test_end_to_end_skeleton(synthetic_video, tmp_path):
    client = StubLLMClient()
    cfg = _cfg(tmp_path)
    result = orchestrator.run_analysis(synthetic_video, cfg, client=client)

    # --- SC-001 三类交付物齐备 ---
    assert result.profile is not None
    for name in ("events.json", "report.md", "report.html", "run_log.json", "player_package.json"):
        assert (result.out_dir / name).exists(), f"缺少产物 {name}"
    assert (result.out_dir / "video_annotated.mp4").exists()
    assert (result.out_dir / "contact_sheet.jpg").exists()

    # --- SC-004 免费信号先行：首次调用必须晚于 L0 完成 ---
    log = json.loads((result.out_dir / "run_log.json").read_text(encoding="utf-8"))
    assert log["l0"]["full_coverage"] is True
    assert log["first_model_call_offset_s"] is not None
    assert log["first_model_call_offset_s"] <= 0, "首次模型调用早于 L0 完成（违反宪法 II）"
    assert log["l0"]["seconds"] >= 0.0

    # --- SC-015 强 L0 突变覆盖审计 ---
    audit = log["l0"].get("spike_audit")
    assert audit, "run_log.l0 必须记录 spike_audit"
    assert audit["coverage_after_repair"] == 1.0, audit
    assert audit["repaired"] <= audit["uncovered_before_repair"], audit

    # --- SC-005 对照窗与假阳率基线 ---
    assert log["control"]["false_positive_baseline"] >= 0.0
    control = result.report.control
    # 阴性对照窗是**跑过的**（角色显式记录，不靠 kind 反推）
    negatives = [w for w in control.windows if w.control_role == "negative"]
    positives = [w for w in control.windows if w.control_role == "positive"]
    assert control.negative_control_count == len(negatives)
    # 默认桩把每个窗口都判为"有异常"，因此没有未命中窗可用 → 基线无法标定，
    # 这正是 Principle VI 要求如实暴露的状态（而不是假装基线是 0.0）
    if not negatives:
        assert control.valid is False, "无阴性对照窗时不得声称基线可信"
        assert "无未命中窗可用于阴性对照" in "；".join(control.notes)
    else:
        assert control.valid is True and len(negatives) == 2
    # 有命中窗时必须生成阳性对照结论
    if any(w["verdict"] for w in log["windows"]):
        assert len(positives) == 1
        assert control.positive_control_passed is not None
        assert "代理阳性对照" in control.positive_control_note

    # --- 载荷封顶（SC-010）---
    assert all(c["n_frames"] <= 45 for c in client.calls if c["max_tokens"] <= 100)
    assert all(c["n_frames"] <= 90 for c in client.calls)

    # --- 报告六章齐备（SC-007 的容器条件）---
    md = (result.out_dir / "report.md").read_text(encoding="utf-8")
    for _key, zh, _en in [
        ("executive_summary", "执行摘要", ""),
        ("timeline", "事件时间线", ""),
        ("evidence_chains", "逐事件证据链", ""),
        ("limitations", "已知局限", ""),
        ("params_and_cost", "参数与成本", ""),
        ("human_review", "人工复核建议", ""),
    ]:
        assert zh in md, f"报告缺少章节：{zh}"
    # 结论必须说清"是什么"，并列出检查范围/未检出，而不是只写"险情"
    assert "明确结论" in md
    assert "检查范围" in md
    assert "未检出" in md
    # 提示词版本必须记录（宪法 VI）
    assert "v-sweep@1.0" in md and "v-gap@1.1" in md
    # 对照窗数量必须与事实一致（防"报告写了 0 个阴性对照窗"这类假话回归）
    assert f"{control.negative_control_count} 个阴性对照窗" in md
    # 免责声明存在（产品红线）
    assert i18n.t("review.disclaimer", "zh") in md

    # --- 链路确实经过了 P0-P6 ---
    stages = log["stats"]["stage_durations_s"]
    for st in ("P1", "P2", "P3P4_parallel", "P5", "P5_render", "P6"):
        assert st in stages, f"阶段 {st} 未执行"
    assert result.exit_code == orchestrator.EXIT_OK


@pytest.mark.integration
def test_evidence_triple_is_materialized(synthetic_video, tmp_path):
    """宪法 Principle I：三元组必须**真的落地**——证据帧是磁盘上的可打开文件。"""
    client = StubLLMClient()
    result = orchestrator.run_analysis(synthetic_video, _cfg(tmp_path), client=client)

    assert result.events, "应有事件产出"
    for ev in result.events:
        evd = ev.evidence
        if evd.is_complete:
            assert ev.reportable
            # 证据帧必须是真实存在的文件
            for ref in evd.frames:
                assert (result.out_dir / ref).exists(), f"证据帧不存在：{ref}"
            # 模型原话必须带提示词版本（宪法 VI）
            assert any("@" in q for q in evd.model_quotes), "模型原话未记录提示词版本"
            # 实体（若有）必须通过锚定校验，且带 bbox 轨迹
            for ent in ev.entities:
                assert ent.desc
                assert "画面" in ent.desc or "left" in ent.desc.lower() or "right" in ent.desc.lower()
        else:
            # 三元组不全 → 必须被挡在正文之外
            assert not ev.reportable


@pytest.mark.integration
def test_candidates_are_merged_by_time(synthetic_video, tmp_path):
    """FR-011：候选必须按时间区间合并，同一事件不得被重复计数成多起事件。

    桩客户端对所有初筛窗都报"有异常"（最坏情况），因此本断言只依赖**时间去重逻辑**，
    与模型行为无关：合并后事件的时间区间不得两两重叠。
    """
    client = StubLLMClient()
    result = orchestrator.run_analysis(synthetic_video, _cfg(tmp_path), client=client)
    events = sorted(result.events, key=lambda e: e.t_start)
    assert events, "应有事件产出"
    for a, b in zip(events, events[1:]):  # noqa: B905 - adjacent pairs
        assert b.t_start >= a.t_end, (
            f"事件区间重叠（未按时间去重）：{a.event_id} {a.t_start}-{a.t_end} 与 "
            f"{b.event_id} {b.t_start}-{b.t_end}"
        )


@pytest.mark.integration
def test_suspected_gate_without_measurement(synthetic_video, tmp_path):
    """SC-006：L4 不可用时，任何事件都不得定型为碰撞，只能是"疑似"。"""
    from fixtures.stubs import NoMeasurementEnv

    client = StubLLMClient()
    with NoMeasurementEnv():
        result = orchestrator.run_analysis(
            synthetic_video, _cfg(tmp_path), client=client
        )

    assert result.events, "应有事件产出（桩客户端在命中窗报了异常）"
    for ev in result.events:
        assert ev.state.value == "suspected", f"{ev.event_id} 无测量却被定型"
        assert ev.type.value != "collision" or ev.state.value != "confirmed"
    md = (result.out_dir / "report.md").read_text(encoding="utf-8")
    assert "保持「疑似」" in md or "疑似" in md


@pytest.mark.integration
def test_truncated_is_parse_failure_not_negative(synthetic_video, tmp_path):
    """SC-013：截断必须判为解析失败；若全部窗口截断则整体报错而不是"无异常"。"""
    client = StubLLMClient(truncated_every=1)  # 每一次调用都截断
    result = orchestrator.run_analysis(
        synthetic_video, _cfg(tmp_path), client=client
    )
    assert result.exit_code == orchestrator.EXIT_ALL_PARSE_FAILED, (
        f"全部截断时应返回解析失败退出码，实际 {result.exit_code}"
    )
    assert "解析失败" in result.error or "parse" in result.error.lower()


@pytest.mark.integration
def test_budget_degradation_recorded(synthetic_video, tmp_path):
    """SC-008：低预算必须触发降级链，且降级链按固定顺序、被记录在报告里。"""
    cfg = _cfg(tmp_path, max_calls_per_minute=1, min_call_budget=1, min_token_budget=1)
    client = StubLLMClient()
    result = orchestrator.run_analysis(synthetic_video, cfg, client=client)

    ledger = result.report.ledger
    assert ledger.budget_degradations, "低预算应触发预算降级"
    # 降级链必须按固定顺序推进（不得跳序）
    assert ledger.budget_chain_in_order, (
        f"降级顺序不符：{[d.step.value for d in ledger.budget_degradations]}"
    )
    # 载荷封顶降档（若有）不占用预算链条的档位
    for d in ledger.payload_degradations:
        assert d.kind == "payload"
    md = (result.out_dir / "report.md").read_text(encoding="utf-8")
    assert "降级记录" in md
    assert "预算超限" in md


@pytest.mark.integration
def test_english_report_is_bilingual_sourced(synthetic_video, tmp_path):
    """SC-009：英文报告与中文同源，章节与字段一一对应。"""
    client = StubLLMClient()
    result = orchestrator.run_analysis(
        synthetic_video, _cfg(tmp_path, lang="en"), client=client
    )
    md = (result.out_dir / "report.md").read_text(encoding="utf-8")
    for en in ("Executive Summary", "Event Timeline", "Per-Event Evidence Chains",
               "Known Limitations", "Parameters & Cost", "Human Review Recommendations"):
        assert en in md, f"英文报告缺少章节：{en}"
    assert "Panoptes" in md
    # 事件名英文字段存在
    payload = json.loads((result.out_dir / "events.json").read_text(encoding="utf-8"))
    for ev in payload["events"]:
        assert ev["name_en"] and ev["name_zh"]
        assert ev["guidance_en"] and ev["guidance_zh"]


@pytest.mark.integration
def test_player_package_is_complete_and_honest(synthetic_video, tmp_path):
    """观影包：三个镜头要的数据都在，且每层的状态都如实。

    - 逐帧视图 → `signals` 里的逐帧曲线（真实解码算出，含尖峰）
    - 扫描视图 → `windows`（含判定与解析失败标记）+ `spikes`
    - AR HUD → 事件的 `entities[].bbox_track`（绝对时刻的框轨迹）+ 测量曲线
    """
    import jsonschema

    from panoptes import contracts
    from panoptes.models.player_package import LayerState

    client = StubLLMClient()
    result = orchestrator.run_analysis(synthetic_video, _cfg(tmp_path), client=client)
    payload = json.loads(
        (result.out_dir / "player_package.json").read_text(encoding="utf-8")
    )
    jsonschema.validate(payload, contracts.player_package_schema())

    # 六层状态必须与"实际发生了什么"一致（control 层是唯一可能因基线缺失而 failed 的）
    for key in ("l0", "sweep", "focus", "measure", "events"):
        assert payload["layers"][key]["state"] == LayerState.MEASURED.value, key
    n_neg = sum(
        1 for w in payload["control"]["windows"] if w["control_role"] == "negative"
    )
    expected_control = (
        LayerState.MEASURED.value if n_neg >= 2 else LayerState.FAILED.value
    )
    assert payload["layers"]["control"]["state"] == expected_control
    assert payload["layers"]["control"]["note"], "控制层失败时必须说明原因"

    # 逐帧曲线：真实逐点值 + 时间基（t = t_start + i * step）
    series = payload["signals"][0]
    assert series["name"] == "frame_diff"
    assert series["n_points"] == len(series["values"]) > 0
    assert series["downsampled"] is False
    assert series["t_start_s"] == pytest.approx(1.0 / payload["video"]["fps"], abs=1e-6)

    # 扫描视图：窗口含判定，且解析失败被单独标记
    assert payload["windows"], "扫描视图必须有窗口"
    assert all("parse_failed" in w for w in payload["windows"])
    # 对照窗角色显式落盘（阴性按实际数量，阳性在有命中窗时为 1 个）
    roles = [w["control_role"] for w in payload["control"]["windows"]]
    assert roles.count("negative") == n_neg
    if any(w["verdict"] for w in payload["windows"]):
        assert roles.count("positive") == 1

    # AR HUD：事件实体带框轨迹（绝对时刻 + 源像素框）
    hud_docs = [
        e
        for e in payload["events"]
        if any(ent.get("bbox_track") for ent in e["entities"])
    ]
    assert hud_docs, "至少一起事件应带可画的框轨迹（否则 HUD 无从下笔）"
    track = hud_docs[0]["entities"][0]["bbox_track"]
    assert all(len(row) == 5 for row in track), "框轨迹每行是 [t, x, y, w, h]"
    assert all(row[0] >= 0.0 for row in track)

    # 事件分区与报告口径一致
    assert set(payload["reportable_event_ids"]) | set(
        payload["non_reportable_event_ids"]
    ) == {e["event_id"] for e in payload["events"]}


@pytest.mark.integration
def test_negative_control_calibration_is_recorded(synthetic_video, tmp_path):
    """阴性对照路径（宪法 Principle VI）：有未命中窗时必须真的标定基线。

    这条路径此前测不到——默认桩把**每个**窗口都判为有异常，于是没有未命中窗、
    没有阴性对照、`valid=False`。用 `always_miss=True` 的桩把整条路径跑一遍：
    假阳率基线只能由**真的复跑过的**阴性对照窗算出，而不是缺省 0.0。
    """
    from panoptes.models.player_package import LayerState

    client = StubLLMClient(always_miss=True)
    result = orchestrator.run_analysis(synthetic_video, _cfg(tmp_path), client=client)
    control = result.report.control

    assert control.negative_control_count == 2, "有未命中窗时应当标定 2 个阴性对照"
    assert control.valid is True
    assert control.false_positive_baseline == 0.0, "全部复跑仍判无异常 → 基线 0.0"
    assert control.positive_control_passed is None, "无命中窗时不得编造阳性对照结论"

    payload = json.loads(
        (result.out_dir / "player_package.json").read_text(encoding="utf-8")
    )
    assert payload["layers"]["control"]["state"] == LayerState.MEASURED.value
    assert "假阳率基线 0.00" in payload["layers"]["control"]["note"]

    # 报告与产物口径一致（同一份 control 对象）
    md = (result.out_dir / "report.md").read_text(encoding="utf-8")
    assert "2 个阴性对照窗" in md


@pytest.mark.integration
def test_scan_is_zero_token_and_marks_model_layers_pending(synthetic_video, tmp_path):
    """扫描分析：不碰模型、不读凭证，却给出真实的免费信号全景。"""
    from panoptes.models.player_package import LayerState
    from panoptes.pipeline.scan import run_scan

    result = run_scan(synthetic_video, _cfg(tmp_path))
    assert result.exit_code == 0
    assert result.package_path is not None and result.package_path.exists()

    payload = json.loads(result.package_path.read_text(encoding="utf-8"))
    assert payload["layers"]["l0"]["state"] == LayerState.MEASURED.value
    for key in ("sweep", "focus", "measure", "events", "control"):
        assert payload["layers"][key]["state"] == LayerState.PENDING.value, key
    # 免费信号确实是好的：全片覆盖 + 有突变时刻 + 逐帧曲线在
    assert payload["signals"][0]["n_points"] > 0
    assert len(payload["spikes"]) >= 1, "12s 合成片有骤停，应有突变时刻"
    assert result.l0.is_full_coverage(result.profile.duration_s)
    # 零成本：起的是一次调用都没有的运行
    assert payload["budget"]["calls"] == 0 and payload["windows"] == []
