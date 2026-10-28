"""观影包（player_package）契约与构建的单测。

守三类不变量：
1. **降采样不得抹掉尖峰**（min/max 包络），且点数、原始点数、桶长三者自洽；
2. **缺失必须显式**：没跑的层是 `pending`、跑挂的是 `failed`、示例数据必须自报 `sample`；
3. **契约不漂移**：磁盘上的 `player-package.schema.json` 与模型生成的一致，
   且一次真实构建出来的包能通过该 schema 校验（含 JSON 往返）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_SRC = str(_REPO / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from panoptes import contracts  # noqa: E402
from panoptes.models.candidate import (  # noqa: E402
    Candidate,
    CandidateSource,
    ControlWindowResult,
    GapTrigger,
    LadderLevel,
    Window,
    WindowKind,
)
from panoptes.models.event import (  # noqa: E402
    ConfirmationState,
    Event,
    EventLabel,
    EventType,
    Severity,
)
from panoptes.models.evidence import (  # noqa: E402
    Entity,
    Evidence,
    Measurement,
    MeasurementVerdict,
)
from panoptes.models.player_package import (  # noqa: E402
    LAYER_KEYS,
    LayerState,
    PackageBoxTrack,
    PlayerPackage,
)
from panoptes.models.profile import AnalysisPlan, VideoProfile  # noqa: E402
from panoptes.models.signal import (  # noqa: E402
    FreeSignalResult,
    SignalSeries,
    SpikeMoment,
)
from panoptes.pipeline import p2_focus, p4_measure, player_package as pp  # noqa: E402
from panoptes.pipeline.p1_sweep import SweepResult  # noqa: E402
from panoptes.pipeline.p5_annotate import BoxTrack  # noqa: E402


# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------
def _profile() -> VideoProfile:
    return VideoProfile(
        video_id="vid_deadbeef",
        path="eval/videos/seed.mp4",
        n_frames=600,
        fps=25.0,
        width=1280,
        height=720,
    )


def _plan() -> AnalysisPlan:
    return AnalysisPlan(window_s=5.0, stride_s=2.0, fps=10, width=512, budget_calls_est=12)


def _l0_with_series(n: int = 300, *, peak_at: int = 150, peak: float = 42.0) -> FreeSignalResult:
    values = [1.0] * n
    values[peak_at] = peak
    return FreeSignalResult(
        spikes=[SpikeMoment(t_s=(peak_at + 1) / 25.0, frame_index=peak_at + 1, strength=6.5)],
        kept_frame_indices=[0, 100, 299],
        dropped_frame_count=297,
        motion_energy=1.2,
        coverage_s=12.0,
        series=[
            SignalSeries(
                name="frame_diff",
                unit="abs_diff_0_255",
                t_start_s=0.04,
                t_step_s=0.04,
                values=values,
                n_points=n,
            )
        ],
    )


def _measurement() -> Measurement:
    return Measurement(
        method="template_match+phase_correlate+gap_scan",
        verdict=MeasurementVerdict.COLLISION,
        dx_series=[0.0, 1.0, 3.0, 12.0],
        gap_series=[80.0, 60.0, 20.0, 1.0],
        gap_px_end=1.0,
        impact_detected=True,
        confidence=0.81,
        notes="跟踪丢失 2/100 帧",
    )


def _event(
    *, frames: list[str], with_measurement: bool, t_start: float = 4.0, t_end: float = 9.0
) -> Event:
    """构造事件；区间与候选一致——真实管线里事件区间**就是**候选区间
    （`p5_annotate._build_event` 直接取 `cand.t_start/t_end`），
    因此测量与事件的对应关系可以按区间对上。"""
    m = _measurement() if with_measurement else None
    return Event(
        event_id="evt_001",
        video_id="vid_deadbeef",
        type=EventType.COLLISION,
        severity=Severity.HIGH,
        label=EventLabel.EVENT,
        t_start=t_start,
        t_end=t_end,
        t_contact_est=5.2,
        entities=[
            Entity(
                role="目标1",
                desc="画面左上的白色轿车",
                bbox_track=[[5.0, 10.0, 20.0, 30.0, 40.0], [5.04, 12.0, 20.0, 30.0, 40.0]],
            )
        ],
        evidence=Evidence(frames=frames, measurement=m, model_quotes=["两车接触（v-gap@1.1）"]),
        confidence=0.8,
        state=(
            ConfirmationState.CONFIRMED if with_measurement else ConfirmationState.SUSPECTED
        ),
        name_zh="碰撞",
        name_en="Collision",
        guidance_zh="建议人工复核",
        guidance_en="Suggest human review",
    )


# ---------------------------------------------------------------------------
# 1) 降采样：保峰、限点、可对账
# ---------------------------------------------------------------------------
def test_downsample_keeps_full_series_under_cap():
    s = pp.downsample_series([3.0, 1.0, 4.0, 1.0, 5.0], name="frame_diff", t_step_s=0.5, max_points=10)
    assert s.downsampled is False
    assert s.envelope is None
    assert s.values == [3.0, 1.0, 4.0, 1.0, 5.0]
    assert s.n_points == 5
    assert s.t_end_s == pytest.approx(2.0)


def test_downsample_envelope_preserves_peak_and_caps_buckets():
    n = 5000
    values = [1.0] * n
    values[3777] = 99.0
    s = pp.downsample_series(
        values, name="frame_diff", t_step_s=0.04, t_start_s=0.04, max_points=1000
    )
    assert s.downsampled is True
    assert s.values == []
    assert s.n_points == n, "原始点数不得因降采样失真"
    assert s.envelope is not None
    assert s.envelope.n_buckets <= 1000
    # 保峰是包络存在的**唯一理由**：全局峰值必须原样出现在包络里
    assert max(s.envelope.max) == pytest.approx(99.0)
    assert min(s.envelope.min) == pytest.approx(1.0)
    # 桶长 × 桶数必须覆盖整条序列
    assert s.envelope.bucket_s * s.envelope.n_buckets >= n * s.t_step_s - 1e-6
    assert s.envelope_at(3777 * 0.04 + 0.04) is not None


def test_series_rejects_silent_loss():
    with pytest.raises(ValueError, match="不得静默丢失"):
        SignalSeries(name="gap_px", t_step_s=0.1, n_points=10)
    with pytest.raises(ValueError, match="降采样却没有包络"):
        SignalSeries(name="gap_px", t_step_s=0.1, values=[1.0], downsampled=True)


def test_series_value_at_never_extrapolates():
    s = SignalSeries(name="frame_diff", t_step_s=0.5, values=[1.0, 2.0], n_points=2)
    assert s.value_at(0.5) == 2.0
    assert s.value_at(10.0) is None
    assert s.value_at(-1.0) is None


# ---------------------------------------------------------------------------
# 2) 层状态：没跑 / 跑挂 / 示例，三种都要能说出来
# ---------------------------------------------------------------------------
def test_l0_only_package_marks_model_layers_pending():
    pkg = pp.build(
        profile=_profile(),
        plan=_plan(),
        sweep=SweepResult(l0=_l0_with_series(), l0_seconds=1.5),
        events=None,  # 事件定型没跑——与"跑了没检出"是两件事
        scenario_pack="traffic@1.2",
    )
    assert pkg.layer("l0").state is LayerState.MEASURED
    for key in ("sweep", "focus", "measure", "events", "control", "budget"):
        assert pkg.layer(key).state is LayerState.PENDING, key
    assert pkg.windows == [] and pkg.events == [] and pkg.candidates == []
    assert pkg.sampled_layers == []
    assert pkg.budget.calls == 0
    # 顺序固定（界面按 LAYER_KEYS 渲染）
    assert list(pkg.layers) == LAYER_KEYS
    # 未跑的阶段必须给出原因，不能只有状态
    assert all(pkg.layer(k).note for k in ("sweep", "focus", "measure", "events"))


def test_events_layer_distinguishes_not_run_from_empty():
    not_run = pp.build(
        profile=_profile(), plan=_plan(), sweep=SweepResult(l0=_l0_with_series()), events=None
    )
    ran_empty = pp.build(
        profile=_profile(), plan=_plan(), sweep=SweepResult(l0=_l0_with_series()), events=[]
    )
    assert not_run.layer("events").state is LayerState.PENDING
    assert ran_empty.layer("events").state is LayerState.MEASURED
    assert "0 起" in ran_empty.layer("events").note


def test_failed_measurement_layer_is_failed_not_empty():
    measure = p4_measure.MeasureResult(available=False, notes=["L4 模块不可用"])
    pkg = pp.build(
        profile=_profile(),
        plan=_plan(),
        sweep=SweepResult(l0=_l0_with_series()),
        measure=measure,
    )
    assert pkg.layer("measure").state is LayerState.FAILED
    assert "疑似" in pkg.layer("measure").note


def test_control_layer_reports_invalid_baseline():
    sweep = SweepResult(l0=_l0_with_series(), windows=[_hit_window()], calls_made=3)
    pkg = pp.build(profile=_profile(), plan=_plan(), sweep=sweep)
    # 有窗口但阴性对照窗不足 2 个 → 状态是 failed，说明"基线不可信"而不是"没标定"
    assert pkg.layer("sweep").state is LayerState.MEASURED
    assert pkg.layer("control").state is LayerState.FAILED
    assert "2 个" in pkg.layer("control").note


def test_control_layer_measures_with_two_negative_controls():
    sweep = SweepResult(
        l0=_l0_with_series(),
        windows=[_hit_window()],
        calls_made=3,
        control=ControlWindowResult(
            windows=[
                Window(
                    t_start=20.0,
                    t_end=25.0,
                    kind=WindowKind.CONTROL,
                    control_role="negative",
                    verdict=False,
                ),
                Window(
                    t_start=30.0,
                    t_end=35.0,
                    kind=WindowKind.CONTROL,
                    control_role="negative",
                    verdict=False,
                ),
                Window(
                    t_start=4.0,
                    t_end=9.0,
                    kind=WindowKind.CONTROL,
                    control_role="positive",
                    verdict=True,
                ),
            ],
            false_positive_baseline=0.0,
            positive_control_passed=True,
        ),
    )
    assert sweep.control.negative_control_count == 2, "角色必须显式记录，不能靠 kind 反推"
    assert sweep.control.valid is True
    assert sweep.control.positive_control_window is not None
    pkg = pp.build(profile=_profile(), plan=_plan(), sweep=sweep)
    assert pkg.layer("control").state is LayerState.MEASURED
    assert "阳性对照 通过" in pkg.layer("control").note


def test_sample_layer_state_is_never_emitted_by_production_code():
    """`LayerState.SAMPLE` 只允许在模型包内被引用（原型自报家门用）。

    这是**策略守卫**：一旦生产代码把示例数据标成 measured，界面就会把演示当实测——
    这条红线的成本远高于一次源码扫描。扫描范围排除 `models/`（枚举定义与
    `sampled_layers` 视图本就住在那里）。
    """
    offenders: list[str] = []
    for path in (_REPO / "src" / "panoptes").rglob("*.py"):
        if path.parent.name == "models":
            continue
        text = path.read_text(encoding="utf-8")
        if "LayerState.SAMPLE" in text or 'state="sample"' in text:
            offenders.append(str(path.relative_to(_REPO)))
    assert offenders == [], f"生产代码不得构造示例层状态：{offenders}"


# ---------------------------------------------------------------------------
# 3) 契约：模型 → schema → 实包校验
# ---------------------------------------------------------------------------
def _hit_window(start: float = 4.0) -> Window:
    return Window(
        t_start=start,
        t_end=start + 5.0,
        kind=WindowKind.HIT,
        verdict=True,
        text="画面右侧车辆异常运动",
        latency_s=1.2,
        input_tokens=1200,
        output_tokens=40,
        fps=10,
        prompt_version="v-sweep@1.0",
    )


def test_schema_on_disk_matches_model():
    path = _REPO / "specs" / "001-pipeline-engine" / "contracts" / "player-package.schema.json"
    assert path.exists(), "契约文件缺失，请运行 python -m panoptes.contracts 生成"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == contracts.player_package_schema(), (
        "player-package.schema.json 与模型不一致——模型是源，schema 是产物；"
        "请重新生成：python -m panoptes.contracts"
    )


def test_committed_design_packages_stay_schema_valid():
    """设计留痕里提交的观影包必须始终过契约校验。

    它们被前端原型直接消费（`console-player.html` 的三档数据源），一旦与契约漂移，
    界面会静默少字段——而"界面少了一行"通常不会有人报错，只会有人看不出来。
    生成方式：`design/build_sample_package.py`（真实 L0 + 示例模型层）。
    """
    import jsonschema

    design = _REPO / "specs" / "005-command-center" / "design"
    files = sorted(design.glob("player-package-*.json"))
    assert len(files) >= 3, f"设计目录应有三档观影包，实际 {[f.name for f in files]}"
    schema = contracts.player_package_schema()
    for path in files:
        payload = json.loads(path.read_text(encoding="utf-8"))
        jsonschema.validate(payload, schema)
        # 层键必须齐（缺键＝前端会渲染出空白，而不是"未执行"）
        assert set(payload["layers"]) == set(LAYER_KEYS), path.name
        sample_layers = [k for k, v in payload["layers"].items() if v["state"] == "sample"]
        if "sample" in path.name:
            assert sample_layers, "示例包必须标明哪些层是示例数据"
            assert payload["layers"]["l0"]["state"] == "measured", "示例包的 L0 层是真实实测"
        else:
            assert sample_layers == [], f"实测包不得含示例层：{path.name}"


def test_built_package_passes_schema_validation():
    import jsonschema

    windows = [_hit_window(4.0), Window(t_start=10.0, t_end=15.0, kind=WindowKind.MISS, verdict=False)]
    control = ControlWindowResult(
        windows=[
            Window(
                t_start=20.0,
                t_end=25.0,
                kind=WindowKind.CONTROL,
                control_role="negative",
                verdict=False,
            ),
            Window(
                t_start=30.0,
                t_end=35.0,
                kind=WindowKind.CONTROL,
                control_role="negative",
                verdict=False,
            ),
            Window(
                t_start=4.0,
                t_end=9.0,
                kind=WindowKind.CONTROL,
                control_role="positive",
                verdict=True,
            ),
        ],
        false_positive_baseline=0.0,
        positive_control_passed=True,
        positive_control_note="代理对照：以最强命中窗复跑 P2 配置",
    )
    sweep = SweepResult(
        l0=_l0_with_series(),
        windows=windows,
        control=control,
        candidates=[
            Candidate(
                t_start=4.0,
                t_end=9.0,
                source=CandidateSource.MODEL_SWEEP,
                dynamics="两目标间距缩小",
                decision="escalate",
                trigger=GapTrigger.GAP_APPROACHING_ZERO,
                target_level=LadderLevel.L3A,
                confidence=0.7,
            )
        ],
        calls_made=len(windows) + 2,
    )
    focus = p2_focus.FocusResult(candidates=list(sweep.candidates), calls_made=2)
    outcome = p4_measure.MeasureOutcome(
        candidate=sweep.candidates[0],
        measurement=_measurement(),
        boxes=[
            BoxTrack(role="目标1", t0=4.0, fps=25.0, boxes=[(10.0, 20.0, 30.0, 40.0)] * 50),
            BoxTrack(role="目标2", t0=4.0, fps=25.0, boxes=[(90.0, 20.0, 30.0, 40.0)] * 50),
        ],
        notes=["测量结论 collision"],
    )
    measure = p4_measure.MeasureResult(outcomes=[outcome], elapsed_s=0.4)
    events = [
        _event(frames=["frames/f_004s.jpg", "frames/f_005s.jpg"], with_measurement=True),
        _event(frames=[], with_measurement=False),
    ]

    pkg = pp.build(
        profile=_profile(),
        plan=_plan(),
        video_uri="eval/videos/seed.mp4",
        sweep=sweep,
        focus=focus,
        measure=measure,
        events=events,
        scenario_pack="traffic@1.2",
        lang="zh",
    )

    # 事件分区：证据齐备 vs 不齐备（宪法 Principle I）
    assert pkg.reportable_event_ids == ["evt_001"]
    assert pkg.non_reportable_event_ids == ["evt_001"]

    # 测量：曲线被换了时间基准（候选起点 + 测量帧率），框轨迹可按时取框
    assert len(pkg.measurements) == 1
    m = pkg.measurements[0]
    assert m.measurement_fps == 25.0
    assert m.gap_series is not None and m.gap_series.t_start_s == pytest.approx(4.0)
    assert m.gap_series.t_step_s == pytest.approx(1 / 25.0)
    assert m.box_tracks[0].box_at(4.0) == [10.0, 20.0, 30.0, 40.0]
    assert m.box_tracks[0].box_at(99.0) is None
    assert m.box_tracks[0].space == "source", "播放器包必须声明源视频像素坐标"
    assert m.event_id == "evt_001"

    # 全黄信号层与对照层都被标为实测
    assert pkg.layer("l0").state is LayerState.MEASURED
    assert pkg.layer("control").state is LayerState.MEASURED

    payload = json.loads(json.dumps(pkg.model_dump(mode="json", by_alias=True), ensure_ascii=False))
    jsonschema.validate(payload, contracts.player_package_schema())

    # 往返可重建（契约可被消费方独立实现）
    again = PlayerPackage.model_validate(payload)
    assert again.video.duration_s == pytest.approx(24.0)
    assert again.signal("frame_diff") is not None


# ---------------------------------------------------------------------------
# 4) 证据三元组的「模型原话」必须是可读原话，不是 JSON 原文
# ---------------------------------------------------------------------------
def test_readable_quote_extracts_verbatim_field_from_json():
    from panoptes.pipeline.p5_annotate import readable_quote

    raw = '{"biography": "画面右侧的浅色车辆在前半段静止，约 8 秒时骤停", "verdict": "contact"}'
    out = readable_quote(raw)
    assert out.startswith("画面右侧的浅色车辆在前半段静止")
    assert "结构化字段：biography" in out
    assert "{" not in out.split("（")[0], "摘取的是字段值，不是整段 JSON"

    # 截断（JSON 不完整）也要能逐字抓出字段值
    truncated = '{"biography": "两车距离持续缩小，末段出现停顿'
    out2 = readable_quote(truncated)
    assert out2.startswith("两车距离持续缩小")
    assert "结构化字段：biography" in out2

    # 非结构化（V-sweep 两行判定）原样返回
    two_line = "画面右侧车辆异常运动\n判定：有异常"
    assert readable_quote(two_line) == two_line

    # 完全解析不了又抓不到字段：如实标注，不编造
    junk = '{"weird": [1,2,3'
    assert "未完整解析" in readable_quote(junk)
