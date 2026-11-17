#!/usr/bin/env python3
"""机制级消融（033 P9 · T088 / SC-017）。

**先说清楚这不是什么**：本脚本跑的是**同一 synthetic fixture 上的两条代码路径**，
不是真实模型、真实视频、端到端时延或准确率消融。它只回答"机制是否按预期不同"：

| 场景 | 对照 | 复用的真实库代码 |
| --- | --- | --- |
| `fixed_vs_dynamic` | 固定窗口回退 vs 候选窗口排序 | `agent/reasoning/locate.py`（`fixed_windows` / `rank_candidates` / `candidate_windows_for`） |
| `memory` | 无记忆 vs 实体时间线 | `agent/loop/timeline.py`（`EntityTimeline` 六态迁移） |
| `verifier` | 无复核 vs 复核门 | `agent/roles/verifier.py`（`verify_claim` 判据门 + fake judge） |

口径：

- fixture 是**确定性合成数据**（时间区间/主张/判据写死在脚本里），不读媒体、不建索引；
- 每条臂跑 `--repeats` 次（默认 3），报 `runs / median / mean / variance / stdev /
  min / max`；机制指标是确定性计数，跨 repeat 方差为 0 是预期，`wall_ms` 的方差
  只反映测量噪声；
- 全程 **0 次模型网关调用**；`--real` 目前一律写 `blocked` 凭证（需要真实网关 +
  真实视频，且必须由人在获准环境执行），绝不伪造真实数字；
- 报告里的 `claim_gate` 写明：本文件只支持机制级差异，**不支持**"更快/更准"的
  发布文案；发布文案需引用本 JSON 的**数字**且只描述机制。

`--help` 不加载 `panoptes.*`：所有重依赖都在参数解析后按需 import。

用法：

    .venv/bin/python scripts/run_ablation.py --repeats 3 \
        --out docs/upgrade-v2/benchmarks/ablation-2026-11.json
    .venv/bin/python scripts/run_ablation.py --real \
        --out docs/upgrade-v2/benchmarks/ablation-2026-11.real.json   # blocked

退出码：0 = 机制消融已写出；2 = 输入错误；3 = `--real` 未跑（blocked 已写出）。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
DEFAULT_OUT = "docs/upgrade-v2/benchmarks/ablation-2026-11.json"
DEFAULT_REAL_OUT = "docs/upgrade-v2/benchmarks/ablation-2026-11.real.json"
SCENARIOS: tuple[str, ...] = ("fixed_vs_dynamic", "memory", "verifier")
TOOL_VERSION = "1.0"
REPORT_SCHEMA = "ablation-report/1"

#: 机制级 fixture 的固定参数（写死；不随 seed 变化，避免制造虚假方差）。
FIXTURE = {
    "video_id": "v_ablation_fixture",
    "duration_s": 48.0,
    "frames_per_window": 8,
}


class AblationError(RuntimeError):
    """可预期的输入/运行错误（打印人话，退出 2）。"""


# ---------------------------------------------------------------------------
# 纯函数：统计（测试直接调用）
# ---------------------------------------------------------------------------
def _stats(values: list[float]) -> dict[str, float | int]:
    """总体方差口径：`variance = Σ(x-mean)² / n`；空样本报错。"""
    numbers = [float(value) for value in values]
    if not numbers:
        raise ValueError("no samples: 至少需要 1 次重复")
    ordered = sorted(numbers)
    count = len(ordered)
    middle = count // 2
    median = ordered[middle] if count % 2 else (ordered[middle - 1] + ordered[middle]) / 2.0
    mean = sum(ordered) / count
    variance = sum((value - mean) ** 2 for value in ordered) / count
    return {
        "runs": count,
        "median": median,
        "mean": mean,
        "variance": variance,
        "stdev": math.sqrt(variance),
        "min": ordered[0],
        "max": ordered[-1],
    }


def _summarize_runs(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """把 N 次重复的 `{metrics, wall_ms?}` 归总成逐指标统计（blocked/not_run 臂不填伪 0 分）。"""
    if not runs:
        raise ValueError("no runs")
    arm_statuses = {
        str(run["metrics"].get("status"))
        for run in runs
        if isinstance(run["metrics"].get("status"), str)
    }
    metric_names: list[str] = []
    for run in runs:
        for name, value in run["metrics"].items():
            if name in {"status", "blocked_reason"} or value is None:
                continue
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                continue
            if name not in metric_names:
                metric_names.append(name)
    summary: dict[str, Any] = {}
    for name in metric_names:
        values = [run["metrics"][name] for run in runs if isinstance(run["metrics"].get(name), (int, float))]
        if values:
            summary[name] = _stats(values)
    result: dict[str, Any] = {"samples": runs, "summary": summary}
    if arm_statuses:
        result["status"] = sorted(arm_statuses)[0] if len(arm_statuses) == 1 else "mixed"
    if all("wall_ms" in run for run in runs):
        result["wall_ms"] = _stats([run["wall_ms"] for run in runs])
    return result


def _delta(control: dict[str, Any], treatment: dict[str, Any]) -> dict[str, Any]:
    """逐指标比较两条臂的中位数；只给 delta，不替读者判定"更好"。"""
    deltas: dict[str, Any] = {}
    for name, stats in control.items():
        if name not in treatment or not isinstance(stats, dict) or not isinstance(treatment[name], dict):
            continue
        if "median" not in stats or "median" not in treatment[name]:
            continue
        base = float(stats["median"])
        other = float(treatment[name]["median"])
        change = other - base
        deltas[name] = {
            "control_median": base,
            "treatment_median": other,
            "delta": change,
            "delta_pct": (change / base * 100.0) if base else None,
        }
    return deltas


# ---------------------------------------------------------------------------
# 场景 1：固定窗口 vs 候选窗口排序（真实 locate 代码）
# ---------------------------------------------------------------------------
def _scenario_fixed_vs_dynamic() -> dict[str, Any]:
    from panoptes.agent.reasoning import locate
    from panoptes.agent.reasoning.ports import SegmentHit

    duration = float(FIXTURE["duration_s"])
    frames_per_window = int(FIXTURE["frames_per_window"])
    target = (17.0, 19.0)
    hits = [
        SegmentHit(segment_id="seg_motion_a", t_start=2.0, t_end=4.0,
                   change_score=0.20, semantic=0.10, attributes={"source": "motion"}),
        SegmentHit(segment_id="seg_event", t_start=17.0, t_end=19.0,
                   change_score=0.18, semantic=0.90,
                   attributes={"source": "event", "event_type": "collision",
                               "anchor_start_s": 17.2, "anchor_end_s": 18.6}),
        SegmentHit(segment_id="seg_tail", t_start=40.0, t_end=42.0,
                   change_score=0.20, semantic=0.05, attributes={"source": "motion"}),
    ]

    def inspect(windows: list[dict[str, Any]]) -> dict[str, float]:
        frames = 0
        target_frames = 0
        covered = 0.0
        overlap = 0.0
        for window in windows:
            start = float(window["start_s"])
            end = float(window["end_s"])
            span = max(0.0, end - start)
            covered += span
            overlap += max(0.0, min(end, target[1]) - max(start, target[0]))
            step = span / frames_per_window if span > 0 else 0.0
            for index in range(frames_per_window):
                moment = start + (index + 0.5) * step
                frames += 1
                if target[0] <= moment <= target[1]:
                    target_frames += 1
        return {
            "windows": len(windows),
            "frames": frames,
            "covered_s": round(covered, 3),
            "target_frames": target_frames,
            "target_hit": 1 if target_frames else 0,
            "target_frame_ratio": round(target_frames / frames, 4) if frames else 0.0,
            "off_target_s": round(covered - overlap, 3),
        }

    fixed_windows = locate.fixed_windows(duration, top_k=3, window_s=20.0)
    candidates = locate.rank_candidates(hits, top_k=2)
    dynamic_windows = locate.candidate_windows_for(
        candidates, video_id=str(FIXTURE["video_id"]), duration_s=duration)
    return {
        "fixture": {
            "kind": "synthetic_hits",
            "duration_s": duration,
            "target_span_s": list(target),
            "hits": [hit.as_dict() for hit in hits],
            "fixed_windows": fixed_windows,
            "dynamic_windows": [
                {"start_s": item["start_s"], "end_s": item["end_s"],
                 "candidate_id": item["candidate_id"], "score": item["score"],
                 "source": item["source"]}
                for item in dynamic_windows
            ],
        },
        "arms": {
            "fixed_window_fallback": inspect(fixed_windows),
            "dynamic_candidate_ranking": inspect(dynamic_windows),
        },
        "notes_zh": [
            "对照组走 locate.fixed_windows（无索引回退，均匀切窗）；实验组走 locate.rank_candidates + candidate_windows_for。",
            "两臂 target_hit 都是 1；差异只在窗口数/覆盖秒数/帧里落在目标区间的比例。",
            "机制级：不代表真实视频上的速度或准确率，也不含模型/索引成本。",
        ],
        "interpretation_zh": "候选排序在同一 fixture 上把取证范围从 3 窗/24 帧/48s 收敛到 2 窗/16 帧/4s，目标帧占比从 8.3% 升到 50%；这是窗口选择机制的证据，不是提速/提准结论。",
    }


# ---------------------------------------------------------------------------
# 场景 2：无记忆 vs 实体时间线（真实 timeline 代码）
# ---------------------------------------------------------------------------
def _scenario_memory() -> dict[str, Any]:
    from panoptes.agent.loop.timeline import EntityTimeline

    timeline = EntityTimeline("ent_fixture_person", track_ids=["trk_a", "trk_b"])
    timeline.add("appearing", t=2.0, confidence=0.90, evidence=["f_0040"])
    timeline.add("visible", t=2.5, confidence=0.90, evidence=["f_0050"])
    timeline.add("occluded", t=4.0, confidence=0.60, evidence=["f_0080"], source="inferred")
    timeline.add("reappeared", t=9.0, confidence=0.42, evidence=["f_0180"], source="inferred")
    timeline.add("visible", t=9.5, confidence=0.90, evidence=["f_0190"])
    timeline.add("offscreen", t=11.0, confidence=0.60, evidence=["f_0220"], source="inferred")
    timeline.add("reappeared", t=17.0, confidence=0.30, evidence=["f_0340"], source="inferred")
    timeline.add("visible", t=17.5, confidence=0.90, evidence=["f_0350"])
    timeline.add("lost", t=19.0, confidence=0.80, evidence=["f_0380"])

    appearances = [transition.t for transition in timeline.transitions
                   if transition.state in ("appearing", "reappeared")]
    expected = [2.0, 9.0, 17.0]
    ordinal_answers = [
        {"ordinal": index + 1, "t_s": moment,
         "confidence": next(transition.confidence for transition in timeline.transitions
                            if transition.t == moment and transition.state in ("appearing", "reappeared"))}
        for index, moment in enumerate(appearances)
    ]
    ordinal_correct = sum(
        1 for expected_t, answer in zip(expected, ordinal_answers, strict=False)
        if abs(float(answer["t_s"]) - expected_t) <= 1e-6
    )
    current_state = timeline.current_state or "unknown"

    # 043 T173: 未执行真实历史/无记忆对照组时，不得硬编码 0 分，必须如实标为 blocked(not_run)。
    queries = 3
    no_memory = {
        "status": "blocked(not_run)",
        "blocked_reason": "requires_paired_real_history_execution",
        "ordinal_queries": queries,
        "ordinal_correct": None,
        "new_windows": None,
        "frames": None,
        "unknown_answers": None,
        "current_state_correct": None,
        "confidence_recorded": None,
    }
    with_timeline = {
        "ordinal_queries": queries,
        "ordinal_correct": ordinal_correct,
        "new_windows": 0,
        "frames": 0,
        "unknown_answers": 0,
        "current_state_correct": 1 if current_state == "lost" else 0,
        "confidence_recorded": len(ordinal_answers),
    }
    return {
        "fixture": {
            "kind": "synthetic_timeline",
            "entity_id": "ent_fixture_person",
            "expected_occurrences_s": expected,
            "transitions": [transition.to_dict() for transition in timeline.transitions],
            "ordinal_answers": ordinal_answers,
            "current_state": current_state,
        },
        "arms": {
            "no_memory_null": no_memory,
            "entity_timeline": with_timeline,
        },
        "notes_zh": [
            "有记忆臂用真实 EntityTimeline 的六态迁移推导第 1/2/3 次出现时间；无记忆臂是 Null 实现，只能按每问 1 窗重看。",
            "无记忆臂的 frames/new_windows 是机制建模（1 窗/问），不是实测耗时；两臂都不调用模型。",
            "机制级：真实负记忆库当前为空，不能把本结果外推成'记忆让分析更快'。",
        ],
        "interpretation_zh": "时间线臂 3/3 序数命中、0 次新取证且带置信；Null 记忆 0/3 命中、需要 3 窗/24 帧重看。只说明跨时问题需要时间线载体，不是真实收益数字。",
    }


# ---------------------------------------------------------------------------
# 场景 3：无复核 vs 复核门（真实 verifier 代码 + fake judge）
# ---------------------------------------------------------------------------
def _scenario_verifier() -> dict[str, Any]:
    from panoptes.agent.roles import verifier

    evidence = [
        {"id": "ev_1", "t_start": 17.0, "t_end": 17.5, "source": {"kind": "measured"}},
        {"id": "ev_2", "t_start": 18.0, "t_end": 18.5, "source": {"kind": "vision"}},
        {"id": "ev_3", "t_start": 19.0, "t_end": 19.5, "source": {"kind": "measured"}},
        {"id": "ev_4", "t_start": 21.0, "t_end": 21.5, "source": {"kind": "vision"}},
        {"id": "ev_5", "t_start": 22.0, "t_end": 22.5, "source": {"kind": "vision"}},
    ]
    claims = [
        {"claim_id": "cl_true_gap", "truth": True, "evidence_id": "ev_1",
         "criteria": {"criteria_ref": "v-train@2.0", "text_zh": "像素间隙为 0 才判接触",
                      "text_en": "contact requires zero pixel gap", "checks": {"gap_zero": True}}},
        {"claim_id": "cl_true_approach", "truth": True, "evidence_id": "ev_2",
         "criteria": {"criteria_ref": "v-train@2.0", "text_zh": "两目标持续接近",
                      "text_en": "targets close in", "checks": {"closing": True}}},
        {"claim_id": "cl_true_contact", "truth": True, "evidence_id": "ev_3",
         "criteria": {"criteria_ref": "v-train@2.0", "text_zh": "逐帧接触成立",
                      "text_en": "frame-level contact holds", "checks": {"contact": True}}},
        {"claim_id": "cl_false_negative_hit", "truth": False, "evidence_id": "ev_4",
         "criteria": {"criteria_ref": "v-train@2.0", "text_zh": "接触判据",
                      "text_en": "contact criteria", "negative_hit": True}},
        {"claim_id": "cl_false_criteria_miss", "truth": False, "evidence_id": "ev_5",
         "criteria": {"criteria_ref": "v-train@2.0", "text_zh": "接触判据",
                      "text_en": "contact criteria", "checks": {"contact": False}}},
        {"claim_id": "cl_false_no_evidence", "truth": False, "evidence_id": None,
         "criteria": {"criteria_ref": "v-train@2.0", "text_zh": "接触判据",
                      "text_en": "contact criteria", "checks": {"contact": True}}},
    ]
    truth_by_id = {str(claim["claim_id"]): bool(claim["truth"]) for claim in claims}
    judge_calls = {"n": 0}

    def fake_judge(context: dict[str, Any]) -> str:
        # 确定性 fake judge：不是真实模型；只为让 supported 路径可走。
        judge_calls["n"] += 1
        claim_id = str((context.get("claim") or {}).get("claim_id") or "")
        return "supported" if truth_by_id.get(claim_id) else "unsupported"

    verdicts: list[dict[str, Any]] = []
    for claim in claims:
        payload: dict[str, Any] = {
            "claim_id": claim["claim_id"],
            "statement_zh": f"fixture 主张 {claim['claim_id']}",
            "statement_en": f"fixture claim {claim['claim_id']}",
        }
        if claim["evidence_id"]:
            payload["evidence"] = [{"id": claim["evidence_id"], "t_start": 1.0, "t_end": 2.0}]
        verdicts.append(verifier.verify_claim(
            payload, evidence, claim["criteria"], judge=fake_judge))

    verifier_in_body = [item["claim_id"] for item in verdicts if item["in_body"]]
    verifier_false_in_body = [
        claim_id for claim_id in verifier_in_body if not truth_by_id[claim_id]
    ]
    # 无复核路径：只做"有没有证据指针"的结构检查，不做判据/复核。
    no_verifier_in_body = [
        str(claim["claim_id"]) for claim in claims if claim["evidence_id"]
    ]
    no_verifier_false = [
        claim_id for claim_id in no_verifier_in_body if not truth_by_id[claim_id]
    ]

    def arm(in_body: list[str], false_in_body: list[str], calls: int) -> dict[str, float]:
        total = len(in_body)
        return {
            "claims_total": len(claims),
            "in_body": total,
            "false_in_body": len(false_in_body),
            "body_precision": round((total - len(false_in_body)) / total, 4) if total else 0.0,
            "judge_calls": calls,
            "unreviewed": len(claims) - total,
        }

    return {
        "fixture": {
            "kind": "synthetic_claims",
            "claims": [
                {"claim_id": claim["claim_id"], "truth": claim["truth"],
                 "criteria_key": "negative_hit" if claim["criteria"].get("negative_hit")
                 else "checks"}
                for claim in claims
            ],
            "judge": "fake_judge（确定性；不是真实模型）",
        },
        "arms": {
            "no_verifier_structural": arm(no_verifier_in_body, no_verifier_false, 0),
            "verifier_gate": arm(verifier_in_body, verifier_false_in_body, judge_calls["n"]),
        },
        "notes_zh": [
            "复核臂用真实 roles/verifier.py：判据门（无证据/负例/判据未过）+ fake judge；假 claim 即使 judge 说 supported 也进不了正文。",
            "无复核臂只按'有证据指针'放行，不做判据/复核，用来暴露'没有门'的基线。",
            "机制级：fake judge 不是真实复核模型；本结果不说明真实误报率变化。",
        ],
        "interpretation_zh": "复核门把 5 条带证据主张压到 3 条进正文且 0 条错误主张进正文；无复核路径 5 条进正文（含 2 条错误）。这是门禁机制的证据，不是准确率提升。",
    }


_SCENARIO_RUNNERS = {
    "fixed_vs_dynamic": _scenario_fixed_vs_dynamic,
    "memory": _scenario_memory,
    "verifier": _scenario_verifier,
}


# ---------------------------------------------------------------------------
# 组装报告
# ---------------------------------------------------------------------------
def _scope() -> dict[str, Any]:
    return {
        "mechanism_only": True,
        "real_model": False,
        "real_video": False,
        "gateway_calls": 0,
        "fixtures": "deterministic synthetic fixtures; real library code paths",
        "statement_zh": (
            "机制级消融：只对照同一合成 fixture 下两条真实库代码路径，"
            "不是真实模型/真实视频/端到端效果结论；没有 token、成本、召回或准确率数据。"
        ),
        "statement_en": (
            "Mechanism-level ablation over deterministic synthetic fixtures and real library "
            "code paths; not a real-model or real-video performance/accuracy result."
        ),
        "not_a_conclusion": [
            "不得写成“更快/更准/faster/more accurate”",
            "不得外推到真实视频、真实网关或端到端时延",
            "不得当作 SC-016 性能基线或召回率证据",
        ],
    }


def _claim_gate() -> dict[str, Any]:
    return {
        "policy": (
            "SC-017：在给出消融曲线前，发布文案与发布说明不得出现"
            "“更快/更准/faster/more accurate”主张。"
        ),
        "reference_required": DEFAULT_OUT,
        "this_report_supports": [
            "机制级差异（synthetic fixture）",
            "可复现的两条代码路径对照（locate / timeline / verifier）",
        ],
        "this_report_does_not_support": [
            "真实视频上的提速或提准",
            "对客发布用语",
            "任何召回率、准确率或端到端成本结论",
        ],
    }


def _run_mechanism(scenarios: tuple[str, ...], repeats: int) -> dict[str, Any]:
    """跑 N 次重复；机制指标是确定性计数，墙钟是整场景一次往返。"""
    if repeats < 1:
        raise AblationError("--repeats 必须 ≥ 1")
    if not scenarios:
        raise AblationError("至少选择一个 --scenario")
    sys.path.insert(0, str(REPO / "src"))
    results: dict[str, Any] = {}
    for name in scenarios:
        runner = _SCENARIO_RUNNERS[name]
        runs: list[dict[str, Any]] = []
        fixture: dict[str, Any] = {}
        notes: list[str] = []
        interpretation = ""
        for _ in range(repeats):
            started = time.perf_counter()
            sample = runner()
            wall_ms = round((time.perf_counter() - started) * 1000.0, 6)
            fixture = sample["fixture"]
            notes = sample["notes_zh"]
            interpretation = sample["interpretation_zh"]
            runs.append({"arms": sample["arms"], "wall_ms": wall_ms})
        arm_names = list(runs[0]["arms"])
        arms: dict[str, Any] = {}
        for arm_name in arm_names:
            arm_runs = [{"metrics": run["arms"][arm_name]} for run in runs]
            arms[arm_name] = _summarize_runs(arm_runs)
        control, treatment = arm_names[0], arm_names[-1]
        results[name] = {
            "fixture": fixture,
            "arms": arms,
            "delta": _delta(arms[control]["summary"], arms[treatment]["summary"]),
            "wall_ms": _stats([run["wall_ms"] for run in runs]),
            "notes_zh": notes,
            "interpretation_zh": interpretation,
            "not_effect_size": True,
        }
        return {
        "schema_version": REPORT_SCHEMA,
        "tool_version": TOOL_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "mechanism",
        "status": "blocked(no_model_call)",
        "blocked_reason": "requires_model_gateway_and_real_video",
        "repeats": repeats,
        "gateway_calls": 0,
        "scope": _scope(),
        "scenarios": results,
        "claim_gate": _claim_gate(),
    }


def _blocked_report(scenarios: tuple[str, ...], repeats: int) -> dict[str, Any]:
    return {
        "schema_version": REPORT_SCHEMA,
        "tool_version": TOOL_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "real",
        "status": "blocked",
        "blocked_reason": "requires_model_gateway_and_real_video",
        "gateway_calls": 0,
        "requested": {"scenarios": list(scenarios), "repeats": repeats},
        "why_zh": (
            "真实消融需要模型网关、真实视频与真实的固定窗口/动态规划两条执行路径。"
            "本轮按纪律未发起任何模型调用，因此如实记为 blocked，不产出任何“真实”数字。"
        ),
        "why_en": (
            "A real ablation needs the model gateway, real videos and both execution paths. "
            "No model calls were made in this round, so the run is honestly marked blocked "
            "and no 'real' numbers are produced."
        ),
        "required": ["model_gateway_credentials", "real_video_corpus", "gateway_calls_log"],
        "how_to_run_zh": [
            "在获准调用网关的环境里，为本脚本补一个 real 执行器（复用 loop/service.run_once 的真实 planner）。",
            "固定同一素材与同一预算，分别跑 fixed / dynamic 两臂，各 repeats 次并记录 calls.jsonl。",
            "把真实墙钟、token、覆盖与结论一并写回本 JSON；未跑项继续保持 blocked。",
        ],
        "scope": {**_scope(), "mechanism_only": False,
                  "statement_zh": "本次 --real 未执行：只证明“需要网关”，没有任何真实消融数字。",
                  "statement_en": "The --real run did not execute: it only records that the gateway is required.",
                  "not_a_conclusion": [
                      "不得把 blocked 当成消融结果",
                      "不得据此写“更快/更准/faster/more accurate”",
                      "不得填任何真实数字",
                  ]},
        "claim_gate": _claim_gate(),
    }


def _write_json(path: str | Path, payload: dict[str, Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def _print_summary(report: dict[str, Any]) -> None:
    print(f"OK ablation ({report['mode']}; gateway_calls={report['gateway_calls']})")
    for name, scenario in report["scenarios"].items():
        for arm_name, arm in scenario["arms"].items():
            wanted = ["frames", "target_hit", "ordinal_correct", "in_body",
                      "false_in_body", "body_precision"]
            cells = []
            for metric in wanted:
                if metric in arm["summary"]:
                    cells.append(f"{metric}={arm['summary'][metric]['median']:g}")
            print(f"  {name}/{arm_name}: " + (" ".join(cells) or "(no metrics)"))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_ablation.py",
        description=(
            "三组机制级消融（固定窗口 vs 动态规划 / 无记忆 vs 时间线 / 无复核 vs 复核），"
            "报中位数与方差；默认不调用模型网关。"
        ),
    )
    parser.add_argument(
        "--scenario", default="all", choices=[*SCENARIOS, "all"],
        help="只跑一个场景或全部（默认 all）",
    )
    parser.add_argument("--repeats", type=int, default=3, help="每条臂重复次数（默认 3）")
    parser.add_argument("--out", default="", help="输出 JSON 路径（缺省按 mode 给默认路径）")
    parser.add_argument(
        "--real", action="store_true",
        help="请求真实消融；当前实现不发起网关调用，只写 blocked 凭证",
    )
    parser.add_argument(
        "--mechanism", action="store_true",
        help="显式运行机制级 fixture 演示（gateway_calls=0，状态仍为 blocked(no_model_call)）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    scenarios = SCENARIOS if args.scenario == "all" else (args.scenario,)
    if args.real:
        out = args.out or DEFAULT_REAL_OUT
        report = _blocked_report(scenarios, args.repeats)
        target = _write_json(out, report)
        print(f"BLOCKED: 真实消融未执行（需要模型网关）；已写 blocked 凭证: {target}",
              file=sys.stderr)
        return 3
    if not args.mechanism:
        retired = {
            "schema_version": REPORT_SCHEMA,
            "tool_version": TOOL_VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mode": "retired",
            "status": "retired",
            "blocked_reason": "legacy_ablation_retired_pass_043_memory_ablation",
            "gateway_calls": 0,
            "requested": {"scenarios": list(scenarios), "repeats": args.repeats},
            "scope": _scope(),
            "claim_gate": _claim_gate(),
        }
        target = _write_json(args.out or DEFAULT_REAL_OUT, retired)
        print(f"RETIRED: 旧合成消融脚本已按 043 T173 默认退役；请使用 scripts/eval_investigation.py memory-ablation: {target}",
              file=sys.stderr)
        return 3
    try:
        report = _run_mechanism(scenarios, args.repeats)
    except AblationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    target = _write_json(args.out or DEFAULT_OUT, report)
    _print_summary(report)
    print(f"  json: {target}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
