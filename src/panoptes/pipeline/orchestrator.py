"""P0→P6 编排：阶段顺序固定，阶段内决策与降级交配置与账簿。

两条设计约束（设计文档 §3「设计原则」）：
- **管线骨架确定、分支决策交给 Agent**：本模块只保证"阶段顺序 + 预算检查点 + 并行关系"，
  不在编排层做任何事件判定；
- **P3 ∥ P4**：连续性校验（网络型）与定量验证（本地 CPU）**同时发起**（FR-026）。
  用两个线程实现：网络等待与 numpy/cv2 计算都会释放 GIL，因此线程并行是真实收益，
  不是障眼法。

**降级生效**：预算检查点触发降级后，必须把降级**真正作用到后续阶段**的参数上
（降 fps / 加大窗长 / 砍 P3），否则"降级"只是账面上的一行字——那是静默降级的另一种形态。
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from ..config import RunConfig
from ..i18n import strings as i18n
from ..llm.cache import ResultCache
from ..llm.client import LLMClient
from ..llm.credentials import CredentialError, get_gateway
from ..media.probe import VideoProbeError
from ..models.budget import DEGRADE_ORDER, BudgetLedger, DegradeStep
from ..models.event import Event
from ..models.evidence import MeasurementVerdict
from ..models.profile import AnalysisPlan, VideoProfile
from ..models.report import Report, RunStats
from ..prompts.registry import PromptRegistry, build_default_registry
from ..scenario import loader as scenario_loader
from ..scenario.schema import ScenarioPack
from . import (
    agent_stage,
    p0_profile,
    p1_sweep,
    p2_focus,
    p3_continuity,
    p4_measure,
    p5_annotate,
    p6_report,
)
from . import player_package, progress

# 退出码（契约见 specs/001-pipeline-engine/contracts/cli.md）
EXIT_OK = 0
EXIT_USAGE = 1
EXIT_UNREADABLE = 2
EXIT_BUDGET_EXHAUSTED = 3
EXIT_ALL_PARSE_FAILED = 4
EXIT_NO_CREDENTIALS = 5
EXIT_REDLINE = 6
EXIT_RENDER_PARTIAL = 7


@dataclass
class RunResult:
    out_dir: Path
    profile: VideoProfile | None = None
    plan: AnalysisPlan | None = None
    report: Report | None = None
    events: list[Event] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    exit_code: int = EXIT_OK
    error: str = ""
    agent: dict = field(default_factory=dict)


def _progress(cfg: RunConfig, stage: str, state: str, note: str = "", **extra) -> None:
    """阶段进度：实现见 `pipeline/progress.py`（scan 与本模块共用同一条落点）。"""
    progress.emit(cfg, stage, state, note, **extra)


def run_analysis(
    video_path: str,
    cfg: RunConfig | None = None,
    *,
    pack: ScenarioPack | None = None,
    client: LLMClient | None = None,
    count_frames: bool = True,
) -> RunResult:
    """执行一次完整分析。"""
    cfg = cfg or RunConfig()
    # 注入 client 的调用方（测试/自定义网关）自己控制模型行为；此时不额外发起
    # P2 agent 调用，避免测试或离线脚本意外打到真实网关。
    client_injected = client is not None
    t_all = time.time()
    notes: list[str] = []
    warnings: list[str] = []
    _progress(cfg, "start", "running")

    # ---- 装配（凭证在此单点读取）----
    try:
        pack = pack or scenario_loader.load(cfg.pack, cfg.scenario_pack_path)
        pack = scenario_loader.apply_overrides(pack, cfg.pack_overrides)
    except Exception as exc:
        _progress(cfg, "end", "failed", str(exc))
        return RunResult(out_dir=Path(cfg.out_dir), exit_code=EXIT_USAGE, error=str(exc))

    if client is None:
        try:
            client = LLMClient(get_gateway(), cfg)
        except CredentialError as exc:
            _progress(cfg, "end", "failed", "凭证不可用")
            return RunResult(out_dir=Path(cfg.out_dir), exit_code=EXIT_NO_CREDENTIALS, error=str(exc))

    registry = build_default_registry()
    cache = ResultCache(cfg.cache_dir)

    # ---- P0 ----
    _progress(cfg, "P0", "running")
    try:
        profile, plan = p0_profile.build(video_path, cfg, pack, count_frames=count_frames)
    except VideoProbeError as exc:
        _progress(cfg, "P0", "failed", str(exc))
        return RunResult(out_dir=Path(cfg.out_dir), exit_code=EXIT_UNREADABLE, error=str(exc))
    _progress(
        cfg, "P0", "done", "",
        plan=plan.model_dump(),
        pipeline={
            "window_s": plan.window_s,
            "stride_s": plan.stride_s,
            "fps": plan.fps,
            "width": plan.width,
            "focus_fps": pack.thresholds.get("focus_fps"),
            "focus_width": pack.thresholds.get("focus_width"),
            "continuity_fps": pack.thresholds.get("continuity_fps"),
            "continuity_max_frames": pack.thresholds.get("continuity_max_frames"),
            "measurement_fps": plan.fps,
            "concurrency": cfg.concurrency,
            "parallel": ["P3", "P4"],
        },
        facts={
            "width": profile.width,
            "height": profile.height,
            "frames": profile.n_frames,
            "duration_s": round(profile.duration_s, 3),
            "fps": profile.fps,
            "window_s": plan.window_s,
            "stride_s": plan.stride_s,
        },
    )
    notes.append(f"P0 {plan.rationale}")
    if profile.notes:
        warnings.extend(profile.notes)

    ledger = BudgetLedger(
        video_duration_s=profile.duration_s,
        max_calls_per_minute=cfg.max_calls_per_minute,
        max_input_tokens_per_minute=cfg.max_input_tokens_per_minute,
        min_call_budget=cfg.min_call_budget,
        min_token_budget=cfg.min_token_budget,
    )
    if ledger.floor_applied:
        warnings.append(ledger.floor_note)

    stats = RunStats()
    # 场景包阈值作为降级前的初始值
    cfg.focus_fps = int(pack.thresholds.get("focus_fps", 13.0))
    cfg.focus_width = int(pack.thresholds.get("focus_width", 704))
    cfg.window_s = plan.window_s

    # ---- 前置预算闸门：按 P0 的预算估计**先降档再花钱** ----
    _preflight_budget(plan, ledger, cfg, notes=notes, warnings=warnings)

    # ---- P1 ----
    t0 = time.time()
    _progress(cfg, "P1", "running")
    sweep = p1_sweep.run(video_path, profile, plan, cfg, pack, registry, client, cache, ledger)
    stats.register_stage("P1", time.time() - t0)
    _progress(cfg, "P1", "done", f"{len(sweep.windows)} 个窗口",
              facts={
                  "windows": len(sweep.windows),
                  "candidates": len(sweep.candidates),
                  "spikes": len(sweep.l0.spikes),
                  "parse_failures": sweep.parse_failures,
                  "cached": sweep.cache_hits,
              })
    notes.extend(sweep.notes)
    warnings.extend(sweep.control.notes)

    if sweep.first_call_offset_s is not None and sweep.first_call_offset_s > 0:
        warnings.append("免费信号先行被违反：首次模型调用早于 L0 完成（应为空）")

    if not sweep.windows:
        _progress(cfg, "end", "failed", "初筛未产生任何窗口")
        return RunResult(
            out_dir=Path(cfg.out_dir), profile=profile, plan=plan, notes=notes,
            exit_code=EXIT_UNREADABLE, error="初筛未产生任何窗口",
        )
    if sweep.parse_failures == len(sweep.windows):
        _progress(cfg, "end", "failed", i18n.t("err.parse_failed_all", cfg.lang))
        return RunResult(
            out_dir=Path(cfg.out_dir), profile=profile, plan=plan, notes=notes,
            warnings=warnings, exit_code=EXIT_ALL_PARSE_FAILED,
            error=i18n.t("err.parse_failed_all", cfg.lang),
        )

    # ---- 预算检查点：进入高成本阶段前 ----
    _budget_checkpoint(ledger, cfg, at_stage="before_P2", notes=notes, warnings=warnings)

    # ---- P2 ----
    t0 = time.time()
    _progress(cfg, "P2", "running")
    decision_hook = None
    if (not client_injected
            and (getattr(cfg, "agent_decisions", "auto") or "auto").lower() != "off"):
        def _p2_decision_hook(records, _cfg=cfg, _pack=pack, _ledger=ledger,
                              _sweep=sweep, _profile=profile):
            l0 = {
                "coverage_s": round(_sweep.l0.coverage_s, 3),
                "full_coverage": _sweep.l0.is_full_coverage(_profile.duration_s),
                "motion_energy": _sweep.l0.motion_energy,
                "spikes": [
                    {"t_s": s.t_s, "strength": round(s.strength, 4)}
                    for s in sorted(_sweep.l0.spikes, key=lambda x: -x.strength)[:8]
                ],
            }
            return agent_stage.decide_p2(
                records, cfg=_cfg, pack=_pack, ledger=_ledger,
                run_dir=Path(_cfg.out_dir), l0_summary=l0,
            ).payload()
        decision_hook = _p2_decision_hook
    focus = p2_focus.run(
        video_path, profile, plan, sweep.candidates, cfg, pack, registry, client, cache,
        ledger, decision_hook=decision_hook,
    )
    agent_info = {
        "p2_engine_path": focus.decision_source,
        "p2_run_id": focus.agent_run_id,
        "p2_error": focus.agent_error,
    }
    stats.register_stage("P2", time.time() - t0)
    _progress(cfg, "P2", "done", f"升档 {len(focus.escalate)} 个",
              facts={
                  "candidates": len(focus.candidates),
                  "escalated": len(focus.escalate),
                  "near_miss": len(focus.near_miss),
                  "rejected": len(focus.rejected),
                  "parse_failures": focus.parse_failures,
                  "decision_source": focus.decision_source,
                  "agent_run_id": focus.agent_run_id,
                  "agent_error": focus.agent_error,
              })
    notes.extend(focus.notes)
    if focus.agent_error and focus.decision_source.startswith("openjiuwen"):
        warnings.append(f"P2 agent 裁决部分回退：{focus.agent_error}")
    if focus.illegal_upgrades:
        warnings.append(
            f"{len(focus.illegal_upgrades)} 个候选的升档目标与 Gap 触发器不一致（实现缺陷）"
        )

    _budget_checkpoint(ledger, cfg, at_stage="before_P3P4", notes=notes, warnings=warnings)

    # ---- P3 ∥ P4 ----
    targets = focus.escalate
    t0 = time.time()
    _progress(cfg, "P3P4", "running", "连续校验与定量验证并行")
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_cont = pool.submit(
            p3_continuity.run, video_path, profile, plan, targets, cfg, pack,
            registry, client, cache, ledger,
        )
        f_meas = pool.submit(
            p4_measure.run, video_path, profile, plan, targets, cfg, pack
        )
        continuity = f_cont.result()
        measure = f_meas.result()
    stats.register_stage("P3P4_parallel", time.time() - t0)
    _progress(cfg, "P3P4", "done", "",
              facts={
                  "escalated": len(targets),
                  "continuity_cases": len(continuity.cases),
                  "measured": len(measure.decided),
                  "measure_available": measure.available,
                  "downgrades": len(continuity.downgrades),
              })
    notes.extend(continuity.notes)
    notes.extend(measure.notes)
    if not measure.available:
        warnings.extend(measure.notes)

    # ---- P5 事件定型 ----
    t0 = time.time()
    _progress(cfg, "P5", "running")
    out_dir = Path(cfg.out_dir) / f"{profile.video_id}_{profile.n_frames}"
    out_dir.mkdir(parents=True, exist_ok=True)

    solid_inputs = _assemble_solid_inputs(focus, continuity, measure, sweep, plan, pack)
    # 证据帧落盘：三元组的第一元必须是**可打开的文件**，否则人工复核者看不到判定依据
    for item in solid_inputs:
        item.frames_for_evidence = p5_annotate.evidence_frames(
            video_path, out_dir, item.candidate.t_start, item.candidate.t_end,
            fps=profile.fps, duration_s=profile.duration_s,
        )
    solidified = p5_annotate.solidify(solid_inputs, profile, pack, lang=cfg.lang)
    notes.extend(solidified.notes)
    stats.register_stage("P5", time.time() - t0)
    _progress(cfg, "P5", "done", f"{len(solidified.events)} 起事件",
              facts={"events": len(solidified.events),
                     "reportable": len([e for e in solidified.events if e.reportable])})

    # ---- P5 渲染（标记为独立阶段，便于时延归因）----
    t0 = time.time()
    _progress(cfg, "P5_render", "running", "标注视频与 contact sheet")
    box_tracks = {}
    for o in measure.outcomes:
        for bt in o.boxes:
            box_tracks.setdefault(bt.role, []).append(bt)
    ann_ok, ann_notes = p5_annotate.render_annotated_video(
        video_path, out_dir / "video_annotated.mp4", solidified.events,
        profile=profile, box_tracks=box_tracks,
    )
    sheet_ok, sheet_notes = p5_annotate.render_contact_sheet(
        video_path, out_dir / "contact_sheet.jpg", solidified.events, profile=profile
    )
    stats.register_stage("P5_render", time.time() - t0)
    _progress(cfg, "P5_render", "done" if (ann_ok and sheet_ok) else "failed",
              "" if (ann_ok and sheet_ok) else "；".join(ann_notes + sheet_notes),
              facts={"annotated": ann_ok, "contact_sheet": sheet_ok})
    notes.extend(ann_notes + sheet_notes)
    render_failures = []
    if not ann_ok:
        render_failures.append("标注视频渲染失败：" + "；".join(ann_notes))
    if not sheet_ok:
        render_failures.append("contact sheet 生成失败：" + "；".join(sheet_notes))
    warnings.extend(render_failures)

    # ---- P6 报告 ----
    t0 = time.time()
    _progress(cfg, "P6", "running", "报告与产物落盘")
    report = _build_report(
        profile, plan, solidified.events, ledger, sweep, measure, stats,
        pack, cfg, registry=registry, notes=notes, warnings=warnings, out_dir=out_dir,
    )
    md = ""
    html = ""
    try:
        md = p6_report.render_markdown(report, lang=cfg.lang)
        html = p6_report.render_html(md, lang=cfg.lang)
    except p6_report.RedlineViolation as exc:
        _progress(cfg, "end", "failed", str(exc))
        return RunResult(
            out_dir=out_dir, profile=profile, plan=plan, report=report,
            events=solidified.events, notes=notes, warnings=warnings,
            exit_code=EXIT_REDLINE, error=str(exc),
        )
    stats.register_stage("P6", time.time() - t0)

    # 重新渲一次（stats 已更新，报告里的耗时/成本才准确）
    report.stats = stats
    md = p6_report.render_markdown(report, lang=cfg.lang)
    html = p6_report.render_html(md, lang=cfg.lang)

    # ---- 落盘 ----
    _write_outputs(
        out_dir, report, solidified.events, profile, plan, sweep, measure, ledger, cfg,
        focus=focus, video_path=video_path, agent=agent_info,
    )
    (out_dir / "report.md").write_text(md, encoding="utf-8")
    (out_dir / "report.html").write_text(html, encoding="utf-8")
    # 双语言报告：同一 `Report`、同一 `cfg` 事实，再渲染一份另一种语言。
    # `report.md/html` 仍等于"请求语言"版本（旧消费方不变）；`report.zh.*` / `report.en.*`
    # 是加法产物。渲染失败不会篡改已成功的请求语言版本，只会留下可读的降级说明。
    for alt_lang in ("zh", "en"):
        try:
            alt_md = p6_report.render_markdown(report, lang=alt_lang)
            (out_dir / f"report.{alt_lang}.md").write_text(alt_md, encoding="utf-8")
            (out_dir / f"report.{alt_lang}.html").write_text(
                p6_report.render_html(alt_md, lang=alt_lang), encoding="utf-8")
        except p6_report.RedlineViolation as exc:
            warnings.append(f"report.{alt_lang} 未生成（措辞红线）：{exc}")
        except Exception as exc:  # noqa: BLE001 - 附加语言失败不应让主报告失败
            warnings.append(f"report.{alt_lang} 渲染失败：{type(exc).__name__}")

    exit_code = EXIT_OK
    if render_failures:
        exit_code = EXIT_RENDER_PARTIAL
    if ledger.exhausted:
        exit_code = EXIT_BUDGET_EXHAUSTED
    notes.append(f"总耗时 {time.time() - t_all:.1f}s")
    _progress(cfg, "P6", "done", "报告与产物落盘",
              facts={
                  "report": True,
                  "events": len(solidified.events),
                  "report_langs": len([lang for lang in ("zh", "en")
                                       if (out_dir / f"report.{lang}.md").exists()]),
              })
    _progress(cfg, "end", "done", f"exit={exit_code}", exit_code=exit_code,
              events=len(solidified.events),
              facts={
                  "exit_code": exit_code,
                  "events": len(solidified.events),
                  "elapsed_s": round(time.time() - t_all, 1),
                  "calls": ledger.calls,
                  "cached": ledger.cached_windows,
                  "input_tokens": ledger.input_tokens,
                  "output_tokens": ledger.output_tokens,
              })

    return RunResult(
        out_dir=out_dir, profile=profile, plan=plan, report=report,
        events=solidified.events, notes=notes, warnings=warnings, exit_code=exit_code,
        agent=agent_info,
    )


# ---------------------------------------------------------------------------
def _preflight_budget(
    plan: AnalysisPlan,
    ledger: BudgetLedger,
    cfg: RunConfig,
    *,
    notes: list[str],
    warnings: list[str],
) -> None:
    """前置预算闸门：用 P0 的预算估计判断"这一趟要花多少"，超了就**先降档再花钱**。

    为什么要有它：若只在花超之后补救，第一次超支已经发生（钱花了、也没省下）。
    前置闸门让降级在 P1 开跑之前生效，这才符合"预算断路器"的本意。
    """
    est = max(1, plan.budget_calls_est)
    guard = 0
    while est > ledger.call_budget and guard < len(DEGRADE_ORDER) + 1:
        guard += 1
        ev = ledger.apply_next_degrade(at_stage="preflight_P1")
        if ev is None:
            _progress(
                cfg, "budget", "decision", "前置降档链已用尽",
                decision={"phase": "preflight", "action": "exhausted",
                          "stage": "preflight_P1"},
                facts={"estimated_calls": est, "call_budget": ledger.call_budget,
                       "duration_s": round(ledger.video_duration_s, 1)},
            )
            warnings.append(
                f"预算估计（{est} 次调用）超出额度（{ledger.call_budget} 次），"
                f"降级链已用尽：本次将按最小配置运行，成本可能仍超预算——已如实登记"
            )
            break
        _progress(
            cfg, "budget", "decision", f"前置降档：{ev.step.value}",
            decision={"phase": "preflight", "action": "degrade",
                      "step": ev.step.value, "before": ev.before, "after": ev.after,
                      "reason": ev.reason, "stage": ev.at_stage},
            facts={"estimated_calls": est, "call_budget": ledger.call_budget},
        )
        _apply_degrade_to_config(ev, cfg, notes)
        est = _reestimate_calls(plan, cfg, ledger.video_duration_s)
        notes.append(f"前置降档后重估调用数 ≈{est}")
    if ledger.call_budget < max(1, plan.budget_calls_est):
        warnings.append(
            f"额度（{ledger.call_budget} 次）低于 P0 预算估计（{plan.budget_calls_est} 次）："
            f"已按降级链下调参数，成本下降但召回可能受损——报告已记录"
        )


def _reestimate_calls(plan: AnalysisPlan, cfg: RunConfig, duration_s: float) -> int:
    """按降档后的参数重估调用数（窗口数 × 连续性系数）。"""
    from .p0_profile import window_starts

    n_windows = len(window_starts(duration_s, cfg.window_s or plan.window_s, plan.stride_s))
    factor = 1.0 if cfg.drop_continuity else 1.5
    return int(round(n_windows * factor))


def _apply_degrade_to_config(ev, cfg: RunConfig, notes: list[str]) -> None:
    """让降级**真正作用到后续阶段参数**——只记账不生效等同静默降级。"""
    if ev.step is DegradeStep.REDUCE_FPS:
        cfg.focus_fps = max(4, int(cfg.focus_fps * 0.6))
        notes.append(f"降级生效：聚焦 fps → {cfg.focus_fps}")
    elif ev.step is DegradeStep.GROW_WINDOW:
        cfg.window_s = round((cfg.window_s or 5.0) * 1.6, 2)
        notes.append(f"降级生效：窗口长度 → {cfg.window_s}s")
    elif ev.step is DegradeStep.DROP_CONTINUITY:
        cfg.drop_continuity = True
        notes.append("降级生效：跳过 P3 连续校验（只保留 P2 聚焦审问）")
    notes.append(f"降级：{ev.describe_zh()}")


def _budget_checkpoint(
    ledger: BudgetLedger, cfg: RunConfig, *, at_stage: str, notes: list[str], warnings: list[str]
) -> None:
    """阶段前预算检查点：已超限则推进降级链并让降级生效。"""
    over_calls, over_tokens = ledger.over_budget()
    if not (over_calls or over_tokens):
        return
    ev = ledger.apply_next_degrade(at_stage=at_stage)
    if ev is None:
        _progress(
            cfg, "budget", "decision", f"预算已耗尽且降级链用尽：{at_stage}",
            decision={"phase": "checkpoint", "action": "exhausted", "stage": at_stage},
            facts={"calls": ledger.calls, "input_tokens": ledger.input_tokens,
                   "call_budget": ledger.call_budget, "token_budget": ledger.token_budget,
                   "over_calls": over_calls, "over_tokens": over_tokens},
        )
        warnings.append(
            f"预算已耗尽且降级链用尽（{at_stage}）：后续阶段按最小配置继续，"
            f"结果可靠性下降——已如实登记"
        )
        return
    _progress(
        cfg, "budget", "decision", f"预算检查点降档：{at_stage}",
        decision={"phase": "checkpoint", "action": "degrade", "step": ev.step.value,
                  "before": ev.before, "after": ev.after, "reason": ev.reason,
                  "stage": at_stage},
        facts={"calls": ledger.calls, "input_tokens": ledger.input_tokens,
               "call_budget": ledger.call_budget, "token_budget": ledger.token_budget,
               "over_calls": over_calls, "over_tokens": over_tokens},
    )
    _apply_degrade_to_config(ev, cfg, notes)


def _assemble_solid_inputs(
    focus: p2_focus.FocusResult,
    continuity: p3_continuity.ContinuityResult,
    measure: p4_measure.MeasureResult,
    sweep: p1_sweep.SweepResult,
    plan: AnalysisPlan,
    pack: ScenarioPack,
) -> list[p5_annotate.SolidifyInput]:
    """把 P2/P3/P4 的产物拼成定型输入。"""
    inputs: list[p5_annotate.SolidifyInput] = []
    for cand in focus.escalate:
        cont = continuity.case_for(cand)
        meas = measure.for_candidate(cand)
        limitations: list[str] = []
        if cont is not None and cont.parse_failed:
            limitations.append("P3 连续校验解析失败，未能取得全过程描述")
        if meas is not None and meas.measurement is None and measure.available:
            limitations.append("P4 定量测量未取得结论")
        if (
            meas is not None and meas.measurement is not None
            and meas.measurement.verdict is MeasurementVerdict.NORMAL
            and cont is not None and cont.verdict in ("contact", "near_miss")
        ):
            limitations.append(
                "P4 测量判为正常，但 P3 连续描述判定接触/险情——两者矛盾；"
                "按测量优先，最高只以「险情（疑似）」登记，不升级为碰撞"
            )
        inputs.append(
            p5_annotate.SolidifyInput(
                candidate=cand,
                measurement=(meas.measurement if meas else None),
                boxes=(meas.boxes if meas else []),
                measurement_fps=float(plan.fps),
                gap_zero_tol=pack.measure_criteria.gap_zero_tol,
                biography=(cont.biography if cont else ""),
                model_quote=(cont.model_quote if cont else ""),
                prompt_versions=(
                    [cont.prompt_version] if cont and cont.prompt_version else []
                ),
                frames_for_evidence=[],
                contradictions=(list(cont.contradictions) if cont else []),
                limitations=limitations,
                entities_raw=(list(cont.entities) if cont else []),
                source_type_id=_infer_type_id(cand, meas, cont),
                confidence=(cont.confidence if cont and cont.confidence is not None else cand.confidence),
            )
        )
    return inputs


def _infer_type_id(cand, meas: p4_measure.MeasureOutcome | None,
                   cont: p3_continuity.ContinuityCase | None = None) -> str:
    """按测量结论决定事件类型（测量优先于模型口供，宪法 Principle I）。

    关键门禁：测量判为 `normal` 时**不构造事件**。以前把它映射成 `abnormal_stop`，
    导致"P3 解析失败 + 间隙 202px + 无冲击"的 9s 片段仍被报成异常停车，
    事件时间也只能退化成整个候选窗——这正是用户看到的"险情标错位置"。
    模型单方面说有接触但测量说正常时，以测量为准；反过来，没有测量时只有 P3
    明确给出 contact/near_miss 才允许以"险情"疑似登记，解析失败不得冒充事件。
    """
    if meas is not None and meas.measurement is not None:
        v = meas.measurement.verdict
        if v is MeasurementVerdict.COLLISION:
            return "collision"
        if v is MeasurementVerdict.NEAR_MISS:
            return "near_miss"
        if v is MeasurementVerdict.NORMAL:
            # 测量说正常：只有 P3 成功解析并明确说接触/险情时，才降级为"险情疑似"；
            # P3 解析失败/判正常则不出事件（不再把整段候选窗冒充异常停车）。
            verdict = getattr(cont, "verdict", None) if cont is not None else None
            if (
                cont is not None and not getattr(cont, "parse_failed", False)
                and verdict in ("contact", "near_miss")
            ):
                return "near_miss"
            return ""
        return ""

    verdict = getattr(cont, "verdict", None) if cont is not None else None
    if verdict in ("contact", "near_miss"):
        # 没有可用的定量测量：只能按险情疑似登记，绝不冒充碰撞
        return "near_miss"
    return ""


def _build_report(
    profile: VideoProfile,
    plan: AnalysisPlan,
    events: list[Event],
    ledger: BudgetLedger,
    sweep: p1_sweep.SweepResult,
    measure: p4_measure.MeasureResult,
    stats: RunStats,
    pack: ScenarioPack,
    cfg: RunConfig,
    *,
    registry: PromptRegistry,
    notes: list[str],
    warnings: list[str],
    out_dir: Path,
) -> Report:
    from datetime import datetime

    limitations: list[str] = []
    # 伪影嫌疑
    for a in sweep.l0.spikes:
        if abs(a.strength) >= 4.5:  # 极高突变往往是遮挡/镜头剧变而非事件本身
            limitations.append(
                i18n.t("limitations.artifact", cfg.lang, desc=f"t={a.t_s:.1f}s 极强帧间突变（z={a.strength:.1f}），可能是镜头被遮挡或剧变")
            )
            break
    if profile.is_below_720p:
        limitations.append(
            i18n.t("limitations.low_resolution", cfg.lang, res=f"{profile.width}x{profile.height}")
        )
    if not measure.available:
        limitations.append(
            "L4 定量测量不可用：所有涉接触候选保持「疑似」，未做任何碰撞定型"
        )
    for d in ledger.payload_degradations:
        limitations.append(f"载荷封顶降档：{d.describe_zh()}")
    limitations.extend(warnings)

    # 提示词版本以**注册表实际取用记录**为准（宪法 Principle VI：报告必须记录所用版本）
    stats.prompt_versions_used = registry.used_versions
    stats.models_used = sorted({cfg.fast_model, cfg.strong_model})
    stats.l0_first_call_delta_s = sweep.first_call_offset_s

    report = Report(
        lang=cfg.lang,
        profile=profile,
        plan=plan,
        events=events,
        ledger=ledger,
        limitations=limitations,
        control=sweep.control,
        human_review_suggestions=p5_annotate.review_suggestions(events, lang=cfg.lang),
        stats=stats,
        scenario_pack=f"{pack.id}@{pack.version}",
        generated_at=datetime.now().isoformat(timespec="seconds"),
    )
    return report


def _write_outputs(
    out_dir: Path,
    report: Report,
    events: list[Event],
    profile: VideoProfile,
    plan: AnalysisPlan,
    sweep: p1_sweep.SweepResult,
    measure: p4_measure.MeasureResult,
    ledger: BudgetLedger,
    cfg: RunConfig,
    *,
    focus: p2_focus.FocusResult | None = None,
    video_path: str = "",
    agent: dict | None = None,
) -> None:
    """落盘事件 JSON、运行记录与观影包。"""
    events_payload = {
        "video_id": profile.video_id,
        "scenario_pack": report.scenario_pack,
        "lang": cfg.lang,
        "events": [e.model_dump(mode="json") for e in events],
    }
    (out_dir / "events.json").write_text(
        json.dumps(events_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    run_log = {
        "video": {
            "id": profile.video_id,
            "n_frames": profile.n_frames,
            "fps": profile.fps,
            "resolution": f"{profile.width}x{profile.height}",
            "duration_s": round(profile.duration_s, 3),
            "container_duration_s": profile.container_duration_s,
            "duration_mismatch_s": profile.container_mismatch_s,
            "notes": profile.notes,
        },
        "plan": plan.model_dump(mode="json"),
        "l0": {
            "seconds": round(sweep.l0_seconds, 3),
            "coverage_s": sweep.l0.coverage_s,
            "full_coverage": sweep.l0.is_full_coverage(profile.duration_s),
            "motion_energy": sweep.l0.motion_energy,
            "spikes": [
                {"t_s": s.t_s, "frame_index": s.frame_index, "strength": s.strength}
                for s in sorted(sweep.l0.spikes, key=lambda x: -x.strength)
            ],
        },
        "first_model_call_offset_s": sweep.first_call_offset_s,
        "windows": [
            {
                "t_start": w.t_start, "t_end": w.t_end, "kind": w.kind.value,
                "verdict": w.verdict, "parse_failed": w.parse_failed,
                "from_cache": w.from_cache, "latency_s": round(w.latency_s, 2),
                "prompt_version": w.prompt_version, "text": w.text[:200],
            }
            for w in sweep.windows
        ],
        "control": sweep.control.model_dump(mode="json"),
        "measure": {
            "available": measure.available,
            "elapsed_s": round(measure.elapsed_s, 3),
            "outcomes": [
                {
                    "t_start": o.candidate.t_start, "t_end": o.candidate.t_end,
                    "verdict": o.measurement.verdict.value if o.measurement else None,
                    "impact": o.measurement.impact_detected if o.measurement else None,
                    "gap_px_end": o.measurement.gap_px_end if o.measurement else None,
                    "notes": o.notes,
                }
                for o in measure.outcomes
            ],
        },
        "budget": ledger.summary(),
        "stats": report.stats.model_dump(mode="json"),
        "agent": agent or {},
    }
    (out_dir / "run_log.json").write_text(
        json.dumps(run_log, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # ---- 观影包：前端播放器（播放+AR HUD / 逐帧 / 扫描）的单一产物 ----
    package = player_package.build(
        profile=profile,
        plan=plan,
        video_uri=video_path,
        cfg=cfg,
        sweep=sweep,
        focus=focus,
        measure=measure,
        events=events,
        ledger=ledger,
        report=report,
        scenario_pack=f"{report.scenario_pack}",
        lang=cfg.lang,
    )
    player_package.write(out_dir, package)
