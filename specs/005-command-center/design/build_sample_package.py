#!/usr/bin/env python3
"""生成前端原型用的**观影包**（示例层 + 真实 L0 层），并校验其符合契约。

为什么要有这个脚本，而不是手写一份 JSON：

1. **免费信号层必须是真的**。逐帧曲线、突变榜、去冗帧集、覆盖时长都来自真实运行
   （`panoptes scan` 的产物）——原型上看到的曲线形状、峰值位置、榜单排名都是实测的，
   评审时不会对"这个界面能不能承载真数据"产生误判。
2. **模型层必须自报家门**。窗口判定、候选梯级、测量曲线、事件与框轨迹是**构造的示例**
   （构造真实运行需要真金白银的模型调用），因此逐层标 `sample`，界面上必须显示出来。
   示例层的时间位置刻意对齐真实 L0 突变（5.00s / 27-29s / 39.29s），使演示叙事与真实信号自洽。
3. **窗口网格用真规划器算**（`p0_profile.window_starts`），不用手搓——
   否则原型上的窗口排布与引擎实际跑出来的不一致，"看起来对、跑起来不对"。
4. 产出还要过一遍 JSON Schema，保证原型消费的字段与契约一字不差。

用法：
    .venv/bin/python specs/005-command-center/design/build_sample_package.py \
        --real runs/jilin_tonghua_rear_end_1022/player_package.json

产出：
    design/player-package-sample.json          全层（L0 实测 + 模型层示例）→ 原型默认数据源
    design/player-package-real-l0-jilin.json   仅 L0 实测（模型层 pending）→ 可切换的实测数据源
    design/player-package-real-l0-truck.json   同上，换一段视频（验证播放器是**数据驱动**的，
                                               且免费信号榜首正好落在 gt_v2 的撞击窗上）
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_DESIGN = Path(__file__).resolve().parent
_REPO = _DESIGN.parents[2]
sys.path.insert(0, str(_REPO / "src"))

from panoptes import contracts  # noqa: E402
from panoptes.config import RunConfig  # noqa: E402
from panoptes.models.player_package import LAYER_KEYS, LayerState  # noqa: E402
from panoptes.pipeline.p0_profile import window_starts  # noqa: E402

#: 原型里视频的相对路径（从 design/ 出发）
VIDEO_URI = "../../../eval/videos/jilin_tonghua_rear_end.mp4"

#: 第二段实测包（truck_hood）：其免费信号榜首落在 gt_v2 的撞击窗内，用作"数据驱动"的对照
VIDEO_URI_TRUCK = "../../../eval/videos/car_into_truck_hood.mp4"


def _sample_layer(note: str) -> dict:
    return {"state": LayerState.SAMPLE.value, "note": note}


def _boxes(x0: float, y0: float, w: float, h: float, *, vx: float, vy: float, fps: float, n: int):
    """生成一段平直的框轨迹 [[x,y,w,h], ...]（示例数据：匀速漂移）。"""
    out = []
    for i in range(n):
        out.append(
            [
                round(x0 + vx * i, 1),
                round(y0 + vy * i, 1),
                round(w, 1),
                round(h, 1),
            ]
        )
    return out


def _gap_curve(t_start: float, fps: float, *, g0: float, g1: float, n: int):
    """间隙曲线（示例）：线性收缩 + 末段抖动，模拟"逼近→停顿"。"""
    out = []
    for i in range(n):
        f = i / max(1, n - 1)
        jitter = 1.6 if 0.75 < f < 0.95 else 0.0
        out.append(round(g0 + (g1 - g0) * f + jitter, 2))
    return {
        "name": "gap_px",
        "unit": "px",
        "t_start_s": round(t_start, 3),
        "t_step_s": round(1.0 / fps, 6),
        "values": out,
        "envelope": None,
        "n_points": len(out),
        "downsampled": False,
    }


def _dx_curve(n: int):
    """位移曲线（示例）：前段低速、末段冲击型转折后归零。"""
    out = []
    for i in range(n):
        if i < n * 0.7:
            out.append(round(1.0 + 0.4 * (i % 3), 3))
        elif i < n * 0.8:
            out.append(round(14.0, 3))
        else:
            out.append(round(0.4, 3))
    return {
        "name": "dx_px",
        "unit": "px",
        "t_start_s": 0.0,
        "t_step_s": 0.08,
        "values": out,
        "envelope": None,
        "n_points": len(out),
        "downsampled": False,
    }


def build_sample(real: dict) -> dict:
    """真实 L0 层 + 构造的模型层（逐层标 sample）。"""
    video = dict(real["video"])
    video["uri"] = VIDEO_URI
    duration = video["duration_s"]
    fps = video["fps"]
    pkg = {
        "package_version": real["package_version"],
        "generated_at": real["generated_at"],
        "scenario_pack": "traffic@1.2",
        "lang": "zh",
        "video": video,
        "plan": real["plan"],
        "layers": {},
        "signals": real["signals"],          # ← 实测（真实解码逐帧算出）
        "spikes": real["spikes"],            # ← 实测
        "kept_frames": real["kept_frames"],
        "windows": [],
        "candidates": [],
        "measurements": [],
        "events": [],
        "reportable_event_ids": [],
        "non_reportable_event_ids": [],
        "control": {},
        "budget": {},
        "stats": {},
        "notes": [
            "本包为**前端原型数据**：l0/curve/spikes 为 jilin 实测（零 token 的真实解码结果），"
            "sweep/focus/measure/events/control/budget 为示例层（构造真实运行需要付费的模型调用）。",
            "示例层的时间位置对齐真实突变（5.00 / 27-29 / 39.29s），以便评审时判断界面能否承载真数据。",
        ],
    }

    # ---- 层状态：一层一层说清楚 ----
    pkg["layers"]["l0"] = dict(real["layers"]["l0"])  # 实测（原样搬过来）
    pkg["layers"]["sweep"] = _sample_layer("示例层：窗口判定为构造数据（真实初筛需模型调用）")
    pkg["layers"]["focus"] = _sample_layer("示例层：候选与触发器为构造数据")
    pkg["layers"]["measure"] = _sample_layer("示例层：测量曲线为构造数据（形状仿真实测量输出）")
    pkg["layers"]["events"] = _sample_layer("示例层：事件与框轨迹为构造数据（框来自真实运行的跟踪产物格式）")
    pkg["layers"]["control"] = _sample_layer("示例层：对照窗为构造数据")
    pkg["layers"]["budget"] = _sample_layer("示例层：成本数字为构造数据，不代表任何真实账单")
    pkg["layers"] = {k: pkg["layers"][k] for k in LAYER_KEYS}

    # ---- 窗口网格：用真规划器算，判定按真实突变位置给 ----
    cfg = RunConfig()
    starts = window_starts(duration, real["plan"]["window_s"], real["plan"]["stride_s"])
    spike_ts = [s["t_s"] for s in real["spikes"]]
    hit_centers = [5.0, 20.0, 22.0, 28.0, 29.3, 39.0]  # 真实榜单里的突变邻域
    parse_fail_center = 32.0  # 演示"解析失败≠无异常"这一状态

    def covers(a: float, b: float, ts: list[float]) -> bool:
        return any(a <= t <= b for t in ts)

    for i, a in enumerate(starts):
        b = min(duration, a + real["plan"]["window_s"])
        base = {
            "t_start": round(a, 3),
            "t_end": round(b, 3),
            "parse_failed": False,
            "from_cache": False,
            "input_tokens": 1180 + 12 * i,
            "output_tokens": 42,
            "fps": 10,
            "prompt_version": "v-sweep@1.0",
            "control_role": "",
        }
        if covers(a, b, [parse_fail_center]):
            pkg["windows"].append(
                {**base, "kind": "miss", "verdict": None, "parse_failed": True,
                 "latency_s": 31.4, "text": "第1行：画面中车辆行驶，末段怀疑有"}  # 截断样本
            )
            continue
        if covers(a, b, hit_centers) or covers(a, b, spike_ts):
            text = (
                "画面中两车距离明显缩小并于末段停顿\n"
                "判定：有异常"
            )
            pkg["windows"].append(
                {**base, "kind": "hit", "verdict": True, "latency_s": round(1.1 + 0.3 * (i % 4), 2), "text": text}
            )
        else:
            pkg["windows"].append(
                {**base, "kind": "miss", "verdict": False, "latency_s": round(0.9 + 0.25 * (i % 3), 2),
                 "text": "画面中车辆正常行驶\n判定：无异常"}
            )

    # ---- 对照窗：2 阴性 + 1 阳性（角色必须显式；判据见宪法 Principle VI）----
    miss_windows = [w for w in pkg["windows"] if w["kind"] == "miss" and not w["parse_failed"]]
    negatives = [miss_windows[1], miss_windows[4]] if len(miss_windows) >= 5 else miss_windows[:2]
    control_windows = []
    for i, w in enumerate(negatives):
        control_windows.append(
            {**w, "kind": "control", "control_role": "negative", "verdict": False,
             "latency_s": round(1.0 + 0.2 * i, 2), "from_cache": False,
             "text": "画面中车辆正常行驶\n判定：无异常"}
        )
    pkg["control"] = {
        "windows": control_windows
        + [
            {
                **negatives[0],
                "kind": "control",
                "control_role": "positive",
                "verdict": True,
                "prompt_version": "v-gap@1.1",
                "fps": 13,
                "text": '{"dynamics": "示例层：代理阳性对照复跑", "verdict": "contact", "confidence": 0.72}',
                "latency_s": 2.4,
            }
        ],
        "false_positive_baseline": 0.0,
        "positive_control_passed": True,
        "positive_control_note": (
            "示例层：以初筛命中窗（4.0-9.0s）作为「代理阳性对照」（无外部真值时的替代，非真值对照），"
            "用 P2 审问配置复跑；复现命中 → 该档配置在本视频上有效"
        ),
        "notes": ["示例层：对照窗为构造数据，用于评审对照区的展示形态"],
    }

    # ---- 候选（含一个被否的伪影嫌疑）+ 测量 ----
    pkg["candidates"] = [
        {"t_start": 4.0, "t_end": 9.0, "source": "model_sweep",
         "dynamics": "画面左中的白色轿车与前车距离持续缩小，末段出现停顿", "decision": "escalate",
         "reject_reason": "", "trigger": "gap_approaching_zero", "target_level": "L3a",
         "confidence": 0.71, "artifact_suspected": False},
        {"t_start": 26.0, "t_end": 31.0, "source": "model_sweep",
         "dynamics": "两车画面出现重叠，无法判断是否接触", "decision": "escalate",
         "reject_reason": "", "trigger": "overlap_ambiguity", "target_level": "L3c",
         "confidence": 0.64, "artifact_suspected": False},
        {"t_start": 38.0, "t_end": 42.583, "source": "free_signal",
         "dynamics": "", "decision": "reject",
         "reject_reason": "免费信号突变位置落在挡风玻璃反光区，伪影嫌疑，降档排除",
         "trigger": "artifact_suspected", "target_level": "L0",
         "confidence": None, "artifact_suspected": True},
    ]

    c1_fps, c2_fps = 25.0, 25.0
    n1, n2 = 125, 125
    a1_box = _boxes(300, 330, 190, 160, vx=0.35, vy=-0.15, fps=c1_fps, n=n1)
    b1_box = _boxes(360, 300, 200, 170, vx=0.55, vy=-0.02, fps=c1_fps, n=n1)
    a2_box = _boxes(320, 340, 190, 160, vx=0.30, vy=-0.10, fps=c2_fps, n=n2)
    b2_box = _boxes(380, 305, 200, 170, vx=0.50, vy=-0.04, fps=c2_fps, n=n2)

    pkg["measurements"] = [
        {
            "t_start": 4.0, "t_end": 9.0,
            "method": "template_match+phase_correlate+gap_scan",
            "verdict": "collision", "impact_detected": True, "gap_px_end": 1.2,
            "confidence": 0.83, "available": True, "measurement_fps": c1_fps,
            "event_id": "evt_001",
            "gap_series": _gap_curve(4.0, c1_fps, g0=118.0, g1=1.2, n=n1),
            "dx_series": _dx_curve(n1),
            "box_tracks": [
                {"role": "目标1", "t0_s": 4.0, "fps": c1_fps, "boxes": a1_box},
                {"role": "目标2", "t0_s": 4.0, "fps": c1_fps, "boxes": b1_box},
            ],
            "notes": "示例层：跟踪丢失 3/125 帧；两目标相对位移总变化 6.4px",
        },
        {
            "t_start": 26.0, "t_end": 31.0,
            "method": "template_match+phase_correlate+gap_scan",
            "verdict": "near_miss", "impact_detected": True, "gap_px_end": 18.4,
            "confidence": 0.66, "available": True, "measurement_fps": c2_fps,
            "event_id": "evt_002",
            "gap_series": _gap_curve(26.0, c2_fps, g0=150.0, g1=18.4, n=n2),
            "dx_series": _dx_curve(n2),
            "box_tracks": [
                {"role": "目标1", "t0_s": 26.0, "fps": c2_fps, "boxes": a2_box},
                {"role": "目标2", "t0_s": 26.0, "fps": c2_fps, "boxes": b2_box},
            ],
            "notes": "示例层：间隙未归零（终点 18.4px）→ 判据只能收口到险情，不得定型为碰撞",
        },
        {
            "t_start": 38.0, "t_end": 42.583,
            "method": "unavailable", "verdict": None, "impact_detected": False,
            "gap_px_end": None, "confidence": 0.0, "available": False, "measurement_fps": 0.0,
            "event_id": None, "gap_series": None, "dx_series": None, "box_tracks": [],
            "notes": "示例层：候选已被否（伪影嫌疑），未进入定量测量——不伪造测量值",
        },
    ]

    pkg["events"] = [
        {
            "event_id": "evt_001", "video_id": video["video_id"], "type": "collision",
            "severity": "medium", "label": "event", "t_start": 4.0, "t_end": 9.0,
            "t_contact_est": 8.36,
            "entities": [
                {"role": "目标1", "desc": "画面左中的白色轿车",
                 "bbox_track": [[round(4.0 + i / c1_fps, 3), *b] for i, b in enumerate(a1_box)]},
                {"role": "目标2", "desc": "画面右上的银灰轿车",
                 "bbox_track": [[round(4.0 + i / c1_fps, 3), *b] for i, b in enumerate(b1_box)]},
            ],
            "evidence": {
                "frames": ["frames/f_004_00s.jpg", "frames/f_006_50s.jpg", "frames/f_009_00s.jpg"],
                "measurement": {
                    "method": "template_match+phase_correlate+gap_scan", "verdict": "collision",
                    "dx_series": [1.0, 14.0, 0.4], "gap_series": [118.0, 60.0, 1.2],
                    "gap_px_end": 1.2, "impact_detected": True, "confidence": 0.83,
                    "notes": "示例层：撞击型转折 + 间隙归零",
                },
                "model_quotes": [
                    "两车距离持续缩小，末段出现停顿（v-gap@1.1, deepseek-v4.1-flash）"
                ],
            },
            "confidence": 0.83,
            "rationale": "示例层：连续过程 + 测量结论 + 窗口动态",
            "human_review": True, "state": "confirmed", "trigger": "gap_approaching_zero",
            "reached_level": "L3a",
            "name_zh": "低速碰撞", "name_en": "Low-speed collision",
            "guidance_zh": "建议人工复核，核对接触时刻与车损部位",
            "guidance_en": "Suggest human review; verify contact moment and damage area",
            "limitations": ["示例层：区间 4.0-9.0s 较宽，精确时刻以接触时刻 8.36s 为准"],
            "contradictions": [],
        },
        {
            "event_id": "evt_002", "video_id": video["video_id"], "type": "near_miss",
            "severity": "medium", "label": "near_miss", "t_start": 26.0, "t_end": 31.0,
            "t_contact_est": None,
            "entities": [
                {"role": "目标1", "desc": "画面左下的深灰色轿车",
                 "bbox_track": [[round(26.0 + i / c2_fps, 3), *b] for i, b in enumerate(a2_box)]},
                {"role": "目标2", "desc": "画面右中的银灰轿车",
                 "bbox_track": [[round(26.0 + i / c2_fps, 3), *b] for i, b in enumerate(b2_box)]},
            ],
            "evidence": {
                "frames": ["frames/f_026_00s.jpg", "frames/f_028_50s.jpg", "frames/f_031_00s.jpg"],
                "measurement": {
                    "method": "template_match+phase_correlate+gap_scan", "verdict": "near_miss",
                    "dx_series": [1.0, 8.0, 0.6], "gap_series": [150.0, 70.0, 18.4],
                    "gap_px_end": 18.4, "impact_detected": True, "confidence": 0.66,
                    "notes": "示例层：间隙未归零 → 不得定型为碰撞（画面重叠 ≠ 接触）",
                },
                "model_quotes": [
                    "两车画面出现重叠，无法判断是否接触（v-gap@1.1, deepseek-v4.1-flash）"
                ],
            },
            "confidence": 0.66,
            "rationale": "示例层：模型报重叠歧义 → L3c 视觉提示增强 → L4 测量收口为险情",
            "human_review": True, "state": "confirmed", "trigger": "overlap_ambiguity",
            "reached_level": "L3c",
            "name_zh": "近距离险情", "name_en": "Near miss",
            "guidance_zh": "建议人工复核：画面重叠不等于接触，以测量结论为界",
            "guidance_en": "Suggest human review: overlap is not contact; defer to measurement",
            "limitations": ["示例层：终点间隙 18.4px 未归零，仅构成险情"],
            "contradictions": [],
        },
        {
            "event_id": "evt_003", "video_id": video["video_id"], "type": "abnormal_stop",
            "severity": "low", "label": "event", "t_start": 38.0, "t_end": 42.583,
            "t_contact_est": None, "entities": [],
            "evidence": {"frames": [], "measurement": None, "model_quotes": []},
            "confidence": 0.4, "rationale": "示例层：免费信号突变，模型未给出可用描述",
            "human_review": True, "state": "suspected", "trigger": "artifact_suspected",
            "reached_level": "L0",
            "name_zh": "异常停车", "name_en": "Abnormal stop",
            "guidance_zh": "建议人工复核", "guidance_en": "Suggest human review",
            "limitations": [
                "示例层：无可用的锚定实体描述（模型输出未满足「方位+颜色+类别」规范）",
                "示例层：证据三元组不完整（缺 frames/measurement/model_quotes）——本事件不进入报告正文",
            ],
            "contradictions": [],
        },
    ]
    pkg["reportable_event_ids"] = ["evt_001", "evt_002"]
    pkg["non_reportable_event_ids"] = ["evt_003"]

    pkg["budget"] = {
        "calls": 31, "calls_budget": 40, "input_tokens": 210_400, "token_budget": 320_000,
        "output_tokens": 1_240, "cached_windows": 4,
        "degradations": [
            {"step": "reduce_fps", "kind": "budget", "reason": "预算超限（调用次数或输入 token 触顶）",
             "before": "fps=10", "after": "fps=6", "at_stage": "preflight_P1",
             "over_calls": True, "over_tokens": False},
            {"step": "reduce_fps", "kind": "payload", "reason": "叙事档 90 帧上限",
             "before": "fps=13", "after": "fps=8", "at_stage": "P3",
             "over_calls": False, "over_tokens": False},
        ],
        "skipped_stages": [], "exhausted": False, "floor_applied": True,
        "floor_note": "示例层：短片额度下限生效（调用额度 40 次）",
    }
    pkg["stats"] = {
        "stage_durations_s": {"P0": 1.4, "P1": 62.8, "P2": 18.2, "P3P4_parallel": 9.6,
                              "P5": 3.1, "P5_render": 12.4, "P6": 0.6},
        "total_duration_s": 108.1, "prompt_versions_used": ["v-sweep@1.0", "v-gap@1.1", "v-track@1.0"],
        "models_used": ["deepseek-v4.1-flash", "qwen3.7-max"], "l0_first_call_delta_s": -0.9,
    }
    return pkg


def _real_copy(real: dict, *, uri: str) -> dict:
    out = json.loads(json.dumps(real))
    out["video"]["uri"] = uri
    out["notes"] = list(out.get("notes", [])) + [
        "本包为 `panoptes scan` 的真实产出（零 token）：只有免费信号层是实测的，模型层如实标 pending。"
    ]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--real",
        default="runs/jilin_tonghua_rear_end_1022/player_package.json",
        help="jilin 的真实 scan 产出（同时用作示例包的 L0 层）",
    )
    ap.add_argument(
        "--real-truck",
        default="runs/car_into_truck_hood_873/player_package.json",
        help="第二段真实 scan 产出（可选；不存在则跳过）",
    )
    ap.add_argument("--out-dir", default=str(_DESIGN))
    args = ap.parse_args()

    real_path = _REPO / args.real
    real = json.loads(real_path.read_text(encoding="utf-8"))

    out_dir = Path(args.out_dir)
    schema = contracts.player_package_schema()
    import jsonschema

    # ① 实测包（仅 L0）：复制并改写可播放路径，供原型做"数据源切换"
    real_copy = _real_copy(real, uri=VIDEO_URI)
    jsonschema.validate(real_copy, schema)
    (out_dir / "player-package-real-l0-jilin.json").write_text(
        json.dumps(real_copy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"✔ 实测包 player-package-real-l0-jilin.json"
          f"（{len(real['signals'][0]['values'])} 点曲线 / {len(real['spikes'])} 个突变，"
          f"榜首 z={max(s['strength'] for s in real['spikes']):.2f}）")

    # ② 第二段实测包
    truck_path = Path(args.real_truck)
    if truck_path.exists():
        truck = json.loads(truck_path.read_text(encoding="utf-8"))
        truck_copy = _real_copy(truck, uri=VIDEO_URI_TRUCK)
        jsonschema.validate(truck_copy, schema)
        (out_dir / "player-package-real-l0-truck.json").write_text(
            json.dumps(truck_copy, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        top = max(truck["spikes"], key=lambda s: s["strength"])
        print(f"✔ 实测包 player-package-real-l0-truck.json"
              f"（{len(truck['signals'][0]['values'])} 点曲线 / {len(truck['spikes'])} 个突变，"
              f"榜首 z={top['strength']:.2f} @ t={top['t_s']:.2f}s）")
    else:
        print(f"… 跳过第二段实测包（{truck_path} 不存在；先跑 "
              f"`panoptes scan eval/videos/car_into_truck_hood.mp4`）")

    # ③ 示例包（真实 L0 + 示例模型层）
    sample = build_sample(real)
    jsonschema.validate(sample, schema)
    (out_dir / "player-package-sample.json").write_text(
        json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"✔ 示例包 player-package-sample.json"
          f"（窗口 {len(sample['windows'])} / 候选 {len(sample['candidates'])}"
          f" / 测量 {len(sample['measurements'])} / 事件 {len(sample['events'])}）")
    print("✔ 全部通过 contracts/player-package.schema.json 校验")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
