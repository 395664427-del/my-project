"""端到端编排：S0 元数据 → S1 契约 → S2 计划 → S3 建图 → S4 调度 → S5 粗扫 →
S6 协调 → S7 细看 → S8 合并 → S9 汇总 → S10 收尾。

**产物是唯一事实源**：本模块只写 `out/superpod/`，不碰 DB。
平台在任务收尾时读 `summary.json` 回填索引（引擎子进程没有 DB 凭证）。
"""

from __future__ import annotations

import base64
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ...geo.raster import RasterError, RasterReader
from ...i18n import strings
from ...media.probe import probe, video_hash
from ...platform.db import now_iso
from ...scenario.packs.superpod_prompts import pack_version, prompts_for
from . import merge as merge_mod
from . import sat
from .artifacts import ProgressWriter, RunArtifacts
from .cache import ContentCache
from .contracts import RunBudget
from .coordinator import Coordinator, candidates_from, window_for
from .costs import WorkerCostLedger
from .coverage import CoverageBook
from .graph import TaskNode
from .merge import build_negative_finding
from .plan import (CapabilityGap, PlanBudget, PlanInputs, build_graph, load_latency_profile,
                   plan_digest, update_latency_profile)
from .pools import Pools
from .scheduler import Scheduler, admit
from .workers.base import WorkerContext
from .workers.registry import default_registry
from .workers.window import PROMPT_VERSION as WINDOW_PROMPT_VERSION
from .workers.frame_verify import PROMPT_VERSION as FRAME_PROMPT_VERSION

PIPELINE_STAGES = ("l0", "scan", "focus", "verify", "merge", "report")


@dataclass
class RunOptions:
    media_path: str
    out_dir: Path
    run_id: str
    tenant_id: str
    user_id: str
    media_id: str
    media_kind: str = "video"
    mode: str = "scan"
    granularity: str = "segment"
    question: str = "扫描全片，列出值得进一步细看的候选片段"
    lang: str = "zh"
    pack_id: str = "generic"
    budget: PlanBudget = field(default_factory=lambda: PlanBudget(max_calls=240))
    camera_id: str = "default"
    frame_justification: dict[str, Any] | None = None
    index_manifest: dict | None = None
    vision: Callable[..., dict] | None = None
    detector: Callable[..., list] | None = None
    detector_meta: dict[str, Any] | None = None
    cache_dir: Path | None = None
    progress_path: Path | None = None
    call_log_path: Path | None = None
    models: dict[str, str] = field(default_factory=dict)
    task_id: str | None = None
    cancel_file: Path | None = None
    pool_sizes: dict[str, int] | None = None
    max_mp: float = 200.0


def _degradation(code: str) -> dict:
    key = f"superpod.degrade.{code}"
    try:
        zh, en = strings.t(key, "zh"), strings.t(key, "en")
    except KeyError:
        zh = en = code
    return {"code": code, "detail_zh": zh, "detail_en": en, "at": now_iso()}


def _dedupe_degradations(rows: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for row in rows:
        code = str(row.get("code"))
        if code in seen:
            continue
        seen.add(code)
        out.append(row)
    return out


class _RunState:
    """一次运行的可变状态（线程安全地累加）。"""

    def __init__(self, run_id: str, duration_s: float | None) -> None:
        self.run_id = run_id
        self.book = CoverageBook(run_id, duration_s)
        self.costs = WorkerCostLedger(run_id)
        self.results: list[dict] = []
        self.latencies: list[float] = []
        self.first_evidence_at: str | None = None
        self.lock = threading.Lock()
        self.seen_observations: set[str] = set()

    def record(self, node: TaskNode, result: dict) -> None:
        with self.lock:
            self.results.append(result)
            cost = result.get("cost") or {}
            self.costs.add_call(
                node_id=node.node_id, worker_id=str(result.get("worker_id") or ""),
                kind="model" if result.get("worker_kind") == "vision" else "perception",
                calls=int(cost.get("calls") or 0), input_tokens=cost.get("input_tokens"),
                output_tokens=cost.get("output_tokens"), frames=cost.get("frames"),
                duration_ms=int(cost.get("duration_ms") or 0),
                amount=cost.get("amount"), amount_status=str(cost.get("amount_status") or "unavailable"),
            )
            if self.first_evidence_at is None and result.get("status") == "ok":
                for obs in result.get("observations") or []:
                    if obs.get("kind") in {"change_point", "note"} or result.get("model_quotes"):
                        self.first_evidence_at = result.get("finished_at")
                        break
            for obs in result.get("observations") or []:
                self.seen_observations.add(
                    f"{obs.get('kind')}|{obs.get('t0')}|{obs.get('text_zh')}")


def run_superpod(options: RunOptions) -> dict:
    started_iso = now_iso()
    t_start = time.monotonic()
    artifacts = RunArtifacts(options.out_dir, options.run_id)
    artifacts.prepare()
    progress = ProgressWriter(options.progress_path)
    prompts = dict(prompts_for(options.pack_id))

    if options.media_kind == "image":
        return _run_satellite(options, artifacts, progress, prompts, started_iso, t_start)

    try:
        profile = probe(options.media_path, count_frames=True)
    except Exception as exc:  # noqa: BLE001 - 元数据读不到就不猜
        return _failed(options, artifacts, progress, started_iso, t_start,
                       "media_unreadable", f"无法读取媒体元数据：{exc}",
                       f"Media metadata could not be read: {exc}")

    duration = float(profile.duration_s)
    digest = video_hash(options.media_path)
    state = _RunState(options.run_id, duration)
    registry = default_registry()
    pool_sizes = dict(options.pool_sizes or {})
    pools = Pools(
        perception_workers=int(pool_sizes.get("perception_workers") or 0),
        vision_workers=int(pool_sizes.get("vision_workers") or 4),
        queue_limit=int(pool_sizes.get("queue_limit") or 0),
    )
    cache = ContentCache(options.cache_dir)
    cancel_event = threading.Event()
    ctx = WorkerContext(
        run_id=options.run_id, media_path=options.media_path, duration_s=duration,
        fps=float(profile.fps), width=int(profile.width), height=int(profile.height),
        camera_id=options.camera_id, lang=options.lang, pack_id=options.pack_id,
        prompts={**prompts, "_question": options.question}, media_digest=digest,
        vision=options.vision, detector=options.detector, cache=cache,
        call_log=options.call_log_path, cancel_event=cancel_event,
        index_manifest=options.index_manifest,
    )
    versions = {
        "workers": registry.versions(),
        "models": dict(options.models),
        "prompts": {"window": WINDOW_PROMPT_VERSION, "frame_verify": FRAME_PROMPT_VERSION},
        "seed": None,
    }
    profile_path = ((options.cache_dir or (options.out_dir / "superpod"))
                    / "latency_profile.json")
    latency_profile = load_latency_profile(profile_path)
    plan_inputs = PlanInputs(
        run_id=options.run_id, duration_s=duration, mode=options.mode,
        granularity=options.granularity, question=options.question,
        budget=options.budget, pools={
            "perception_workers": pools.perception_workers,
            "vision_workers": pools.vision_workers, "queue_limit": pools.queue_limit,
        },
        index_reuse="reuse" if options.index_manifest else "off",
        index_reuse_reason=None if options.index_manifest else "no_index_manifest",
        frame_justification=options.frame_justification, camera_id=options.camera_id,
        latency_profile=latency_profile,
    )
    capability_gap = None
    try:
        graph, plan = build_graph(plan_inputs)
    except CapabilityGap as gap:
        capability_gap = gap.as_dict()
        artifacts.write_json("capability_gap.json", capability_gap)
        plan_inputs.granularity = "segment"
        plan_inputs.frame_justification = None
        graph, plan = build_graph(plan_inputs)
    artifacts.write_plan(plan)
    budget_contract = RunBudget(
        max_calls=max(1, options.budget.max_calls),
        max_input_tokens=options.budget.max_input_tokens,
        max_usd=options.budget.max_usd, deadline_s=max(1, options.budget.deadline_s))
    scheduler = Scheduler(run_id=options.run_id, pools=pools, budget=options.budget,
                          deadline_s=options.budget.deadline_s, cancel_event=cancel_event)

    def _record(task_node: TaskNode, result: dict) -> None:
        status = str(result.get("status") or "ok")
        task_node.state = ("done" if status == "ok"
                           else "cancelled" if status == "cancelled" else "failed")
        state.record(task_node, result)
        artifacts.append_result(result)
        artifacts.append_task(task_node.as_task(
            options.run_id, started_at=result.get("started_at"),
            finished_at=result.get("finished_at")))
        _cover(task_node, result, state)

    def execute_node(task_node: TaskNode, worker=None, context: WorkerContext | None = None) -> dict:
        if (options.cancel_file and options.cancel_file.exists()) or cancel_event.is_set():
            cancel_event.set()
        active = context or ctx
        active.result_index = {row.get("result_id"): row for row in list(state.results)}
        impl = worker or registry.get(task_node.worker_id or "")
        result = impl.run(task_node, active)
        _record(task_node, result)
        return result

    progress.emit("l0", "running", "全片免费信号扫描")
    l0 = next(n for n in graph.nodes.values() if n.kind == "L0.scan")
    l0_result = execute_node(l0, registry.get("perception.l0_scan"))
    progress.emit("l0", "done" if l0_result.get("status") == "ok" else "failed",
                  f"{len(l0_result.get('source_frames') or [])} 帧",
                  facts={"frames": len(l0_result.get("source_frames") or []),
                         "status": l0_result.get("status")})

    progress.emit("scan", "running", "片段并行粗扫")
    phase_a = [n for n in graph.topological()
               if n.kind in {"index_reuse", "L1.segment"}]
    admission = admit(phase_a, options.budget, pools={
        "perception_workers": pools.perception_workers,
        "vision_workers": pools.vision_workers})
    for node_id, reason in admission.skipped.items():
        _write_skipped(artifacts, graph.nodes[node_id], options.run_id, reason)
    scan_results = scheduler.run(admission.nodes, execute_node)
    for node_id, reason in scheduler.skipped.items():
        if node_id in admission.skipped:
            continue
        node = graph.nodes.get(node_id)
        if node is not None and node.state == "pending":
            _write_skipped(artifacts, node, options.run_id, reason)
    for result in scan_results:
        node_id = str(result.get("node_id") or "")
        if node_id and graph.nodes.get(node_id) and result not in state.results:
            _record(graph.nodes[node_id], result)
    progress.emit("scan", "done", f"{len(scan_results)} 个结果",
                  facts={"results": len(scan_results), "candidates": len(candidates_from(scan_results))})

    window_results: list[dict] = []
    verify_results: list[dict] = []
    coordinator_payload: dict = {"rounds": [], "stop_reason": "not_requested", "sampled": 0}
    if options.mode == "focus":
        progress.emit("focus", "running", "高价值窗口细看")
        coordinator = Coordinator(max_rounds=min(3, max(1, options.budget.max_calls)))
        candidates = candidates_from(scan_results)

        def run_round(candidate, index: int) -> dict:
            t0, t1 = window_for(candidate)
            node = TaskNode(
                node_id=f"L2.window:c{index:02d}", kind="L2.window", scope_kind="window",
                scope={"t0": t0, "t1": t1},
                parent_id=candidate.node_id if candidate.node_id in graph.nodes else l0.node_id,
                camera_id=options.camera_id, worker_id="vision.window_observe",
                worker_version="1.0.0", fps=4.0, frames_per_call=12, est_calls=1,
                priority=candidate.activity,
            )
            graph.add(node)
            before = set(state.seen_observations)
            rows = scheduler.run([node], execute_node)
            row = rows[0] if rows else {"status": "skipped", "new_evidence": 0}
            window_results.extend(rows)
            if options.granularity == "frame" and options.frame_justification and rows:
                verify = TaskNode(
                    node_id=f"L3.frame_verify:c{index:02d}", kind="L3.frame_verify",
                    scope_kind="frame", scope=dict(node.scope), parent_id=node.node_id,
                    camera_id=options.camera_id, worker_id="vision.frame_verify",
                    worker_version="1.0.0",
                    sub_question=str(options.frame_justification.get("sub_question")),
                    roi=dict(options.frame_justification.get("roi") or {}),
                    trigger=str(options.frame_justification.get("trigger")),
                    frames_per_call=2, est_calls=1, priority=0.5,
                )
                graph.add(verify)
                verify_results.extend(scheduler.run([verify], execute_node))
            fresh = len([o for o in row.get("observations") or []
                         if f"{o.get('kind')}|{o.get('t0')}|{o.get('text_zh')}" not in before])
            return {"status": row.get("status"), "new_evidence": fresh,
                    "cost": row.get("cost") or {}}

        outcome = coordinator.run(
            candidates, run_round, max_calls=options.budget.max_calls,
            cancelled=lambda: cancel_event.is_set())
        coordinator_payload = outcome.as_dict()
        artifacts.write_json("coordinator.json", coordinator_payload)
        progress.emit("focus", "done", f"{outcome.sampled} 个窗口",
                      facts={"sampled": outcome.sampled, "reason": outcome.stop_reason})
    else:
        progress.emit("focus", "skipped", "粗扫模式未细看（未请求）")

    progress.emit("verify", "running" if options.granularity == "frame" else "skipped",
                  "帧级验证" if options.granularity == "frame" else "未请求帧级验证",
                  facts={"verified": len(verify_results)})
    if options.granularity == "frame":
        progress.emit("verify", "done", f"{len(verify_results)} 个帧级验证",
                      facts={"verified": len(verify_results)})

    progress.emit("merge", "running", "合并证据与覆盖")
    merge_node = next((n for n in graph.nodes.values() if n.kind == "merge"), None)
    if merge_node is not None:
        merge_node.state = "done"
        artifacts.append_task(merge_node.as_task(options.run_id, now=now_iso()))
    merged = merge_mod.merge(run_id=options.run_id, results=state.results,
                            coverage_entries=state.book.entries())
    artifacts.write_json("claims.json", {"run_id": options.run_id, "claims": merged["claims"]})
    for conflict in merged["conflicts"]:
        artifacts.append_conflict(conflict)
    negative = None
    negation_reason = None
    if options.mode == "scan":
        negation_reason = "not_applicable"
    elif merged["claims"]:
        negation_reason = "no_negative_finding"
    elif options.vision is None:
        negation_reason = "model_unavailable"
    else:
        negative = build_negative_finding(
            scope_id="video", method="scan+focus",
            coverage_level="fine" if state.book.by_scope().get("segment", {}).get("fine_pct", 0) >= 95 else "index_only")
    ledger_payload = state.book.ledger(
        evidence_status="insufficient" if state.book.gaps() else "sufficient",
        negative_finding=negative, negation_reason=negation_reason)
    book_summary = state.book.summary()
    artifacts.write_coverage(ledger_payload)
    progress.emit("merge", "done", f"{len(merged['claims'])} 条结论 / {len(merged['conflicts'])} 个冲突",
                  facts={"claims": len(merged["claims"]), "conflicts": len(merged["conflicts"])})

    degradations = _dedupe_degradations([*admission.degradations, *scheduler.degradations])
    if capability_gap:
        degradations.append(_degradation("skipped_l3"))
    status = _terminal_status(options, state, admission, scheduler, cancel_event, l0_result)
    if status != "succeeded" and not degradations:
        degradations = [_degradation("unavailable")] if status == "partial" else []
    wall_s = round(time.monotonic() - t_start, 3)
    cost_summary = state.costs.summary()
    summary = {
        "schema_version": 1,
        "run_id": options.run_id,
        "tenant_id": options.tenant_id,
        "user_id": options.user_id,
        "task_id": options.task_id,
        "media_kind": options.media_kind,
        "media_id": options.media_id,
        "media_path_digest": digest[:32],
        "mode": options.mode,
        "question": options.question[:2000],
        "plan_hash": plan["plan_hash"],
        "granularity": "segment" if capability_gap else options.granularity,
        "frame_justification": options.frame_justification,
        "budget": budget_contract.model_dump(),
        "status": status,
        "started_at": started_iso,
        "finished_at": now_iso(),
        "first_evidence_at": state.first_evidence_at,
        "cost_total": cost_summary["total"],
        "cost_status": cost_summary["amount_status"],
        "coverage_summary": book_summary,
        "degradations": degradations,
        "versions": versions,
        "pack": {"id": options.pack_id, "version": pack_version(options.pack_id)},
        "index_reuse": _index_level(state.results),
        "index_reuse_reason": _index_reason(state.results),
        "estimated": plan["estimated"],
        "actual": {"calls": cost_summary["calls"],
                   "input_tokens": cost_summary["input_tokens"],
                   "usd": cost_summary["total"], "wall_s": wall_s},
        "error": None if status != "failed" else {
            "code": "no_usable_result", "message_zh": "没有可用的分析结果",
            "message_en": "No usable analysis result"},
        "created_at": started_iso,
        "updated_at": now_iso(),
    }
    samples: dict[str, float] = {}
    for result in state.results:
        worker_id = str(result.get("worker_id") or "")
        duration_s_value = float((result.get("cost") or {}).get("duration_ms") or 0) / 1000.0
        if worker_id and duration_s_value > 0:
            samples.setdefault(worker_id, duration_s_value)
    updated_profile = update_latency_profile(profile_path, samples) if samples else latency_profile
    artifacts.write_costs({**cost_summary, "entries": [e.as_dict() for e in state.costs.entries],
                           "pool_metrics": scheduler.metrics(), "cache": cache.audit(),
                           "coordinator": coordinator_payload,
                           "capability_gap": capability_gap,
                           "latency_profile": updated_profile,
                           "estimate_delta": {
                               "calls": (cost_summary["calls"]
                                         - int(plan["estimated"]["calls"])),
                               "wall_s": round(wall_s - float(plan["estimated"]["wall_s"]), 3),
                           }})
    summary = _finalize(artifacts, summary, state.costs)
    progress.emit("report", "done", status, facts={"claims": len(merged["claims"]),
                                                   "cost_status": summary["cost_status"]})
    progress.emit("end", "failed" if status == "failed" else "done", status)
    pools.shutdown()
    return summary


def _cover(node: TaskNode, result: dict, state: _RunState) -> None:
    status = result.get("status")
    level = "fine" if status == "ok" else "unscanned"
    if node.kind == "L0.scan":
        state.book.add_result(result, scope_kind="video", scope_id="video",
                              level=level, camera_id=node.camera_id)
    elif node.kind == "L1.segment":
        state.book.add_result(result, scope_kind="segment", scope_id=node.node_id,
                              level=level, camera_id=node.camera_id)
    elif node.kind == "L2.window":
        state.book.add_result(result, scope_kind="window", scope_id=node.node_id,
                              level=level, camera_id=node.camera_id)
    elif node.kind == "L3.frame_verify":
        state.book.add_result(result, scope_kind="frame", scope_id=node.node_id,
                              level=level, camera_id=node.camera_id)
    elif node.kind in {"tile.scan", "tile.detect", "tile.observe"}:
        # 图像上没有"帧时刻"；读到 tile 即视为一次真实观察（frames_seen=1）。
        state.book.add(scope_kind="tile", scope_id=f"tile:{node.scope.get('tile_id')}",
                       level=level, camera_id=node.camera_id,
                       tile_id=str(node.scope.get("tile_id") or node.node_id),
                       frames_seen=1 if status == "ok" else 0,
                       sources=[result.get("result_id", "")] if result.get("result_id") else [])


def _write_skipped(artifacts: RunArtifacts, node: TaskNode, run_id: str, reason: str) -> None:
    node.state = "skipped"
    node.skip_reason = reason
    artifacts.append_task(node.as_task(run_id, now=now_iso()))


def _terminal_status(options: RunOptions, state: _RunState, admission, scheduler,
                     cancel_event: threading.Event, l0_result: dict) -> str:
    if cancel_event.is_set():
        return "cancelled"
    if l0_result.get("status") != "ok":
        return "failed"
    if not state.results:
        return "failed"
    if admission.skipped or scheduler.degradations:
        return "partial"
    if any((r.get("status") or "ok") != "ok" for r in state.results):
        return "partial"
    return "succeeded"


def _index_level(results: list[dict]) -> str:
    for result in results:
        if result.get("worker_kind") != "index":
            continue
        for obs in result.get("observations") or []:
            level = (obs.get("payload") or {}).get("level")
            if level in ("reuse", "partial", "off"):
                return level
    return "off"


def _index_reason(results: list[dict]) -> str | None:
    if _index_level(results) != "off":
        return None
    for result in results:
        if result.get("worker_kind") != "index":
            continue
        for obs in result.get("observations") or []:
            reason = (obs.get("payload") or {}).get("reason")
            if reason:
                return str(reason)
    return "no_index_manifest"


def coverage_summary(coverage: dict) -> dict:
    return {"by_scope": coverage.get("by_scope") or {},
            "by_camera": coverage.get("by_camera") or {},
            "unscanned": coverage.get("unscanned") or []}


def _finalize(artifacts: RunArtifacts, summary: dict, costs: WorkerCostLedger) -> dict:
    payload = artifacts.write_summary(summary)
    artifacts.finalize_checks(payload, cost_ledger=costs)
    return payload


def _failed(options: RunOptions, artifacts: RunArtifacts, progress: ProgressWriter,
            started_iso: str, t_start: float, code: str, zh: str, en: str) -> dict:
    progress.emit("report", "failed", zh)
    progress.emit("end", "failed", code)
    plan_hash = "0" * 32
    summary = {
        "schema_version": 1, "run_id": options.run_id,
        "tenant_id": options.tenant_id, "user_id": options.user_id,
        "task_id": options.task_id, "media_kind": options.media_kind,
        "media_id": options.media_id, "media_path_digest": "0" * 32,
        "mode": options.mode, "question": options.question[:2000],
        "plan_hash": plan_hash, "granularity": options.granularity,
        "frame_justification": options.frame_justification,
        "budget": {"max_calls": options.budget.max_calls,
                   "max_input_tokens": options.budget.max_input_tokens,
                   "max_usd": options.budget.max_usd,
                   "deadline_s": options.budget.deadline_s},
        "status": "failed", "started_at": started_iso, "finished_at": now_iso(),
        "first_evidence_at": None, "cost_total": 0.0, "cost_status": "exact",
        "coverage_summary": {"by_scope": {}, "by_camera": {}, "unscanned": []},
        "degradations": [], "versions": {"workers": {}, "models": {}, "prompts": {}, "seed": None},
        "pack": {"id": options.pack_id, "version": pack_version(options.pack_id)},
        "index_reuse": "off", "index_reuse_reason": "media_unreadable",
        "estimated": {"calls": 0, "input_tokens": 0, "usd": None, "wall_s": 0.0,
                      "coverage_pct": 0.0},
        "actual": {"calls": 0, "input_tokens": 0, "usd": 0.0,
                   "wall_s": round(time.monotonic() - t_start, 3)},
        "error": {"code": code, "message_zh": zh, "message_en": en},
        "created_at": started_iso, "updated_at": now_iso(),
    }
    artifacts.write_costs({"total": 0.0, "amount_status": "exact", "entries": [],
                           "unavailable_count": 0})
    return _finalize(artifacts, summary, WorkerCostLedger(options.run_id))


def _run_satellite(options: RunOptions, artifacts: RunArtifacts, progress: ProgressWriter,
                   prompts: dict, started_iso: str, t_start: float) -> dict:
    try:
        specs, plan = sat.build_satellite_plan(run_id=options.run_id,
                                               image_path=options.media_path,
                                               question=options.question,
                                               max_mp=options.max_mp)
    except RasterError as exc:
        return _failed(options, artifacts, progress, started_iso, t_start,
                       exc.code, exc.detail_zh, exc.detail_en)
    plan["created_at"] = now_iso()
    plan["plan_hash"] = plan_digest({"mode": "satellite", "nodes": plan["nodes"],
                                     "tiles": [s["tile_id"] for s in specs]})
    plan["plan_id"] = f"plan_{plan['plan_hash'][:12]}"
    artifacts.write_plan(plan)
    for spec in specs:
        artifacts.append_jsonl("tiles.jsonl", spec)
    progress.emit("l0", "done", "全局概览", facts={"tiles": len(specs)})
    reader = RasterReader(options.media_path, max_mp=options.max_mp)
    overview = sat.write_overview(options.media_path,
                                  artifacts.root / "artifacts" / "overview.jpg",
                                  reader=reader)
    state = _RunState(options.run_id, None)
    state.book.tile_total = len(specs)
    registry = default_registry()
    sizes = options.pool_sizes or {}
    pools = Pools(perception_workers=int(sizes.get("perception_workers") or 4),
                  vision_workers=int(sizes.get("vision_workers") or 4),
                  queue_limit=int(sizes.get("queue_limit") or 0))
    ctx = WorkerContext(
        run_id=options.run_id, media_path=options.media_path, duration_s=0.0,
        fps=0.0, width=int(specs[0]["parent_width"]) if specs else 0,
        height=int(specs[0]["parent_height"]) if specs else 0,
        camera_id=options.camera_id, lang=options.lang, pack_id=options.pack_id,
        prompts={**prompts, "_question": options.question}, media_digest=plan["plan_hash"],
        vision=options.vision, detector=options.detector, raster=reader,
        cancel_event=threading.Event())

    record_lock = threading.Lock()

    def _record(task_node: TaskNode, result: dict) -> None:
        status = str(result.get("status") or "ok")
        task_node.state = ("done" if status == "ok"
                           else "cancelled" if status == "cancelled" else "failed")
        # 感知池/视觉池并发执行；JSONL 追加与状态累加必须串行，否则产物会交错。
        with record_lock:
            state.record(task_node, result)
            artifacts.append_result(result)
            artifacts.append_task(task_node.as_task(
                options.run_id, started_at=result.get("started_at"),
                finished_at=result.get("finished_at")))
            _cover(task_node, result, state)

    def execute_node(task_node: TaskNode, worker=None) -> dict:
        ctx.result_index = {row.get("result_id"): row for row in list(state.results)}
        impl = worker or registry.get(task_node.worker_id or "")
        result = impl.run(task_node, ctx)
        _record(task_node, result)
        return result

    progress.emit("scan", "running", "tile 批量检测")
    tile_results = sat.detect_tiles(
        specs=specs, ctx=ctx, run_node=execute_node,
        submit=lambda fn, *args: pools.submit("perception", fn, *args))
    if options.vision is not None:
        candidates = [(spec, result) for spec, result in zip(specs, tile_results, strict=False)
                      if result.get("entities")]
        if not candidates and options.detector is None:
            # 没有批量检测器时，视觉模型是唯一扫描器：按 tile 顺序抽查；
            # 有检测器但零候选时不回退全量视觉，避免绕过候选门控与成本上限。
            candidates = [(spec, None) for spec in specs]
        max_calls = int(options.budget.max_calls or 0)
        if max_calls > 0:
            candidates = candidates[:max_calls]

        def observe(item: tuple[dict, dict]):
            spec, _result = item
            b64 = _tile_b64(reader, spec)
            if not b64:
                return spec, None, "tile 编码失败", now_iso(), now_iso()
            key = "tile_zh" if options.lang == "zh" else "tile_en"
            template = str(prompts.get(key) or prompts.get(
                "window_zh" if options.lang == "zh" else "window_en") or "观察这个切片。")
            prompt = template.format(duration=0.0, t0=0.0, t1=0.0,
                                     width=spec["w"], height=spec["h"],
                                     question=options.question)
            started = now_iso()
            try:
                response = options.vision(prompt=prompt, frames_b64=[b64], max_tokens=500)
            except Exception as exc:  # noqa: BLE001 - 单个 tile 失败不推翻整幅图
                return spec, None, f"{type(exc).__name__}: {exc}", started, now_iso()
            return spec, response, None, started, now_iso()

        futures = [pools.submit("vision", observe, item) for item in candidates]
        for future in futures:
            spec, response, error, started, finished = future.result()
            node = TaskNode(node_id=f"tile.observe:{spec['tile_id']}", kind="tile.scan",
                            scope_kind="tile",
                            scope={"tile_id": spec["tile_id"], "x": spec["x"], "y": spec["y"],
                                   "w": spec["w"], "h": spec["h"]},
                            parent_id=f"tile.detect:{spec['tile_id']}",
                            worker_id="perception.tile_detect", worker_version="1.0.0")
            if error is not None or response is None:
                result_row = {
                    "schema_version": 1, "result_id": f"res_tile_obs_{spec['tile_id']}",
                    "run_id": options.run_id, "node_id": node.node_id,
                    "worker_id": "vision.tile_observe", "worker_version": "1.0.0",
                    "worker_kind": "vision", "status": "unavailable",
                    "scope": node.scope, "camera_id": options.camera_id, "entities": [],
                    "measurement": None, "model_quotes": [], "observations": [],
                    "confidence": None, "claims": [], "cache": None,
                    "cost": {"calls": 1, "input_tokens": None, "output_tokens": None,
                             "frames": 1, "duration_ms": 0, "amount": None,
                             "amount_status": "unavailable"},
                    "notes_zh": f"切片视觉调用失败：{error}",
                    "notes_en": f"Tile vision call failed: {error}",
                    "started_at": started, "finished_at": finished, "deterministic": False,
                    "prompt_version": "superpod.tile@1.0.0", "source_frames": [],
                }
                _record(node, result_row)
                continue
            text = str(response.get("text") or "")
            result_row = {
                "schema_version": 1, "result_id": f"res_tile_obs_{spec['tile_id']}",
                "run_id": options.run_id, "node_id": node.node_id,
                "worker_id": "vision.tile_observe", "worker_version": "1.0.0",
                "worker_kind": "vision", "status": "ok" if text.strip() else "parse_error",
                "scope": node.scope, "camera_id": options.camera_id, "entities": [],
                "measurement": None,
                "model_quotes": [{"text": text[:2000] or "（空响应）", "lang": options.lang,
                                  "model": str(response.get("model") or "unknown"),
                                  "version": response.get("version")}],
                "observations": [{"kind": "note", "score": 1.0,
                                  "text_zh": text[:1000] or None,
                                  "text_en": text[:1000] or None,
                                  "payload": {"tile_id": spec["tile_id"]}}],
                "confidence": None, "claims": [], "cache": None,
                "cost": {"calls": 1, "input_tokens": int(response.get("input_tokens") or 0),
                         "output_tokens": int(response.get("output_tokens") or 0),
                         "frames": 1, "duration_ms": 0,
                         "amount": None if response.get("amount") is None
                         else float(response["amount"]),
                         "amount_status": "unavailable" if response.get("amount") is None
                         else "exact"},
                "started_at": started, "finished_at": finished, "deterministic": False,
                "prompt_version": "superpod.tile@1.0.0", "source_frames": [],
            }
            _record(node, result_row)
    merged = sat.merge_tiles(specs=specs, tile_results=tile_results, run_id=options.run_id)
    merged["detections"], geo_reason = sat.attach_geo(
        merged["detections"],
        affine=(specs[0].get("affine") if specs else None),
        crs=(specs[0].get("crs") if specs else None))
    merged["geo_unavailable_reason"] = geo_reason
    artifacts.write_json("detections.json", merged)
    progress.emit("scan", "done", f"{merged['merged']} 个目标",
                  facts={"tiles": len(specs), "targets": merged["merged"],
                         "duplicate_rate": merged["duplicate_rate"]})

    ledger_payload = state.book.ledger(
        evidence_status="sufficient" if merged["raw"] else "insufficient",
        notes_zh=("无仿射/CRS：仅输出父图像素坐标，不可与其它影像比较"
                  if geo_reason else "坐标已按仿射换算为地理坐标"),
        notes_en=("No affine/CRS: parent-pixel coordinates only, not comparable across images"
                  if geo_reason else "Coordinates converted with the affine transform"))
    book_summary = state.book.summary()
    artifacts.write_coverage(ledger_payload)
    status = "succeeded" if tile_results and all(
        r.get("status") == "ok" for r in tile_results) else "partial"
    cost_summary = state.costs.summary()
    detector_meta = dict(options.detector_meta or {})
    degraded_detector = detector_meta.get("domain_match") is False
    if degraded_detector:
        # 检测器与影像域不匹配时不能把"0 命中"当作无目标，也不能标 succeeded。
        status = "partial"
    degradations = []
    if degraded_detector:
        degradations.append(_degradation("detector_unverified"))
    elif status != "succeeded":
        degradations.append(_degradation("unavailable"))
    models = dict(options.models)
    if detector_meta.get("model_id"):
        models["detector"] = str(detector_meta["model_id"])
    summary = {
        "schema_version": 1, "run_id": options.run_id,
        "tenant_id": options.tenant_id, "user_id": options.user_id,
        "task_id": options.task_id, "media_kind": "image", "media_id": options.media_id,
        "media_path_digest": plan["plan_hash"][:32], "mode": "satellite",
        "question": options.question[:2000], "plan_hash": plan["plan_hash"],
        "granularity": "segment", "frame_justification": None,
        "budget": {"max_calls": options.budget.max_calls,
                   "max_input_tokens": options.budget.max_input_tokens,
                   "max_usd": options.budget.max_usd,
                   "deadline_s": options.budget.deadline_s},
        "status": status, "started_at": started_iso, "finished_at": now_iso(),
        "first_evidence_at": state.first_evidence_at,
        "cost_total": cost_summary["total"], "cost_status": cost_summary["amount_status"],
        "coverage_summary": book_summary,
        "degradations": degradations,
        "versions": {"workers": registry.versions(), "models": models,
                     "prompts": {"window": WINDOW_PROMPT_VERSION}, "seed": None},
        "pack": {"id": options.pack_id, "version": pack_version(options.pack_id)},
        "index_reuse": "off", "index_reuse_reason": "image_has_no_temporal_index",
        "estimated": plan["estimated"],
        "actual": {"calls": cost_summary["calls"], "input_tokens": cost_summary["input_tokens"],
                   "usd": cost_summary["total"],
                   "wall_s": round(time.monotonic() - t_start, 3)},
        "error": None, "created_at": started_iso, "updated_at": now_iso(),
    }
    artifacts.write_costs({**cost_summary, "entries": [e.as_dict() for e in state.costs.entries],
                           "overview": overview, "detections": merged,
                           "cache": {"enabled": False}, "pool_metrics": pools.metrics()})
    summary = _finalize(artifacts, summary, state.costs)
    progress.emit("report", "done", status, facts={"targets": merged["merged"]})
    progress.emit("end", "done", status)
    pools.shutdown()
    reader.close()
    return summary


def _tile_b64(reader: RasterReader, spec: dict) -> str | None:
    try:
        block = reader.read_block(spec["x"], spec["y"], spec["w"], spec["h"])
    except Exception:  # noqa: BLE001
        return None
    import cv2

    ok, buf = cv2.imencode(".jpg", block[:, :, ::-1], [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    return base64.b64encode(buf.tobytes()).decode("ascii") if ok else None
