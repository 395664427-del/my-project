"""多视频 for-each 的真实子执行器（T-20261110-03 / 033 FR-076a）。

外层控制面仍是 `core.handle_turn`：多视频自然语言目标不再只生成一张 A4
待确认计划，而是对每个视频调用**与单视频相同的 Video Agent Loop**（`observe_agent`
/ ReAct），再由 `investigation.investigate` 做三态合并、统一时间线与 dossier 输出。

本模块只做两件事：

1. 把一次单视频 `Reply` 落成 A4 child view（覆盖图、工具轨迹、未看区间、成本、
   未知态 claim、观察窗口）；不产生身份或事件定性。
2. 用平台运行时构造 `run_child`（HTTP A4 确认 / `/api/agent/investigate` 使用），
   保证和聊天主路径是同一个循环。

边界：

- child claim 由实际证据产生 suspected/unreviewed；跨视频身份仍不得仅凭外观确认。失败与未读范围分别保留。
- 覆盖图来自工具逐次写入；未看/未细看区间由确定性代码给出，不依赖模型记忆。
- 失败 child 保留双语原因；父级不拿其它 child 的成功抵消它。
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from .loop import coverage as coverage_mod
from .loop import runtime as loop_runtime
from .session.multisource import MultiSourceCoordinator, investigate_source_descriptor

#: 子勘查 claim 的公共键：同一条目标在每段视频上各提交一条未知态观察。
CLAIM_KEY = "cross_video_observation"
CLAIM_STATE = "unknown"

#: 真实执行器名字（与 `investigation.EXECUTOR_AGENT_LOOP` 对齐，避免循环导入）。
EXECUTOR_AGENT_LOOP = "video_agent_loop"

_REASON_ZH = {
    "no_model": "没有可用模型，本轮没有执行真实子勘查",
    "timeout": "取证循环超时，本轮没有完成真实子勘查",
    "budget_exceeded": "取证预算耗尽，本轮没有完成真实子勘查",
    "sdk_unavailable": "ReAct 运行时不可用，本轮没有执行真实子勘查",
    "disabled": "Agent 运行时已关闭，本轮没有执行真实子勘查",
    "failed": "取证循环失败，本轮没有完成真实子勘查",
}
_REASON_EN = {
    "no_model": "no usable model; the real child investigation did not run",
    "timeout": "the evidence loop timed out; the real child investigation did not finish",
    "budget_exceeded": "the evidence budget was exhausted; the child investigation did not finish",
    "sdk_unavailable": "the ReAct runtime is unavailable; no real child investigation ran",
    "disabled": "the agent runtime is disabled; no real child investigation ran",
    "failed": "the evidence loop failed; the child investigation did not finish",
}


def child_goal(query: str, video: Mapping[str, Any], *, lang: str = "zh") -> str:
    """给单个 child 的目标：保留用户原话，但明确只看这一段。"""
    video_id = str(video.get("id") or "")
    duration = float(video.get("duration_s") or 0.0)
    ordinal = int(video.get("source_ordinal") or 0)
    if str(lang).lower().startswith("en"):
        seg = f"segment {ordinal} (attachment order), " if ordinal else ""
        return (
            "Multi-video joint investigation. Overall goal: "
            f"{query or '(not stated)'}\n"
            f"You are responsible ONLY for {seg}video {video_id} ({duration:.1f}s). "
            "First scan the whole video (motion_map/scan), then locate and closely inspect "
            "suspicious windows (zoom/dense_frames). Your answer must state the seconds you "
            "inspected and the spans you did NOT inspect/see closely. Do not infer what "
            "another video shows and do not confirm identity."
        )
    seg = f"第 {ordinal} 段（按用户附件顺序），" if ordinal else ""
    return (
        "多视频联合调查。总目标："
        f"{query or '（未说明）'}\n"
        f"你只负责{seg}视频 {video_id}（{duration:.1f}s）。先粗看全片（motion_map/scan），"
        "再定位并精看可疑窗口（zoom/dense_frames）。"
        "回答必须写出你看过的秒数区间，以及没有看/没有细看的区间；"
        "不要推断其它视频的内容，也不要确认身份。"
    )


def _span_list(cov: Mapping[str, Any], *lanes: str) -> list[dict[str, float]]:
    spans: list[dict[str, float]] = []
    for lane in lanes:
        for item in cov.get(lane) or []:
            try:
                start = float(item.get("t_start") or 0.0)
                end = float(item.get("t_end") or 0.0)
            except (TypeError, ValueError):
                continue
            if end > start:
                spans.append({"t_start": round(start, 3), "t_end": round(end, 3)})
    spans.sort(key=lambda row: (row["t_start"], row["t_end"]))
    merged: list[dict[str, float]] = []
    for row in spans:
        if merged and row["t_start"] <= merged[-1]["t_end"] + 1e-6:
            merged[-1]["t_end"] = max(merged[-1]["t_end"], row["t_end"])
        else:
            merged.append(dict(row))
    return merged


def _observation_events(video: Mapping[str, Any], cov: Mapping[str, Any]) -> list[dict]:
    """把实际取证窗口落成时间线条目：它们是“看过哪里”，不是“发生了什么”。

    只用 `inspected/measured`（真的看了/量了）；没有时退回 `sampled`，避免把
    一次全片 scan 说成“全片都看过了”。
    """
    video_id = str(video.get("id") or "")
    windows = _span_list(cov, "inspected", "measured") or _span_list(cov, "sampled")
    events: list[dict] = []
    for index, window in enumerate(windows):
        events.append({
            "event_id": f"obs_{video_id}_{index + 1}",
            "type": "observation",
            "name_zh": "取证窗口（未定性）",
            "name_en": "Evidence window (no determination)",
            "severity": "info",
            "state": "observed",
            "t_start": window["t_start"],
            "t_end": window["t_end"],
        })
    return events


def claim_state_for_reply(reply: Any, fine_spans: list[dict[str, float]]) -> str:
    """Evidence-backed child state; cross-source identity is handled separately."""
    explicit = str(getattr(reply, "claim_state", "") or "").strip().lower()
    if explicit in {"confirmed", "suspected", "unreviewed"}:
        return explicit
    if not getattr(reply, "ok", False):
        return "unreviewed"
    return "suspected" if fine_spans and str(getattr(reply, "text", "") or "").strip() else "unreviewed"


def _detector_measurement(reply: Any) -> dict | None:
    """055 T069：把子勘查真实执行的判别式测量（detect_window/count_instances/
    measure_gap_window）搬进 claim.measurement，供区域融合证据三元组使用。

    只搬真实成功调用的测量记录（宪法 III 判别式测量），不伪造数值；无测量返回
    None（融合三元组缺测量时诚实进局限，不绕过 confirmed 门）。摘要为检测器原始
    输出记录，跨机位 occupancy 不求和（R5 红线由融合层 per_source 保证）。
    """
    trace = list(getattr(reply, "tool_trace", []) or [])
    measures: list[dict] = []
    for entry in trace:
        if not isinstance(entry, Mapping):
            continue
        tool = str(entry.get("tool") or "")
        if tool not in ("detect_window", "count_instances", "measure_gap_window"):
            continue
        if not entry.get("ok"):
            continue
        summary = str(entry.get("summary") or "").strip()
        if not summary:
            continue
        measures.append({
            "tool": tool,
            "summary": summary[:300],
            "cost_kind": str(entry.get("cost_kind") or "zero_token"),
        })
    if not measures:
        return None
    return {
        "kind": "detector_window",
        "aggregation": "none_cross_camera",
        "tools": measures[:12],
        "tool_count": len(measures),
    }


#: claim 状态中需要证据引用的集合（与 loop.multisource.normalize_claim 的库层门一致）。
_EVIDENCE_REQUIRED_STATES = ("confirmed", "rejected", "suspected", "unreviewed")


def _claim(video: Mapping[str, Any], reply: Any, *, goal: str,
           fine_spans: list[dict[str, float]], lang: str,
           sampled_spans: list[dict[str, float]] | None = None) -> dict:
    video_id = str(video.get("id") or "")
    answer = str(getattr(reply, "text", "") or "").strip()
    span_zh = "、".join(f"{s['t_start']:.1f}–{s['t_end']:.1f}s" for s in fine_spans[:6]) or "无细看窗口"
    # 证据优先用细看/测量窗口；没有细看时退回真实抽样窗口（kind 如实标 sampled_window，
    # 不冒充细看）。两者都没有时，claim 不得带 confirmed/suspected 等需证据态——
    # 诚实降为 unknown（"不知道"的落点），避免库层 normalize_claim 拒收导致整轮 500。
    evidence = [
        {"video_id": video_id, "t_start": s["t_start"], "t_end": s["t_end"],
         "tool": "video_agent_loop", "kind": "observed_window"}
        for s in fine_spans[:6]
    ]
    if not evidence and sampled_spans:
        evidence = [
            {"video_id": video_id, "t_start": s["t_start"], "t_end": s["t_end"],
             "tool": "video_agent_loop", "kind": "sampled_window"}
            for s in sampled_spans[:6]
        ]
    state = claim_state_for_reply(reply, fine_spans)
    downgrade_zh = downgrade_en = ""
    if state in _EVIDENCE_REQUIRED_STATES and not evidence:
        state = "unknown"
        downgrade_zh = "（本子勘查有文字回答但没有可引用的取证窗口，结论按未知处理，不作疑似/确认。）"
        downgrade_en = (" (this child produced text but no citable evidence window; the claim is "
                        "downgraded to unknown, not suspected/confirmed.)")
    statement_zh = (
        f"视频 {video_id} 的独立观察：{answer[:500] or '（模型未返回文字）'}"
        " 仅凭本段不能确认跨视频同一对象。" + downgrade_zh
    )
    statement_en = (
        f"Independent observation on video {video_id}: {len(fine_spans)} fine-inspected "
        f"window(s) ({span_zh}); the original model wording is in Chinese. This does not "
        "confirm that an object in another video is the same one." + downgrade_en
    )
    claim: dict[str, Any] = {
        "claim_id": f"claim_{video_id}_obs",
        "claim_key": CLAIM_KEY,
        "state": state,
        "statement_zh": statement_zh,
        "statement_en": statement_en,
        "evidence": evidence,
        "quote_zh": answer[:500],
        "quote_en": "",
        "t_start": (fine_spans[0]["t_start"] if fine_spans else None),
        "t_end": (fine_spans[-1]["t_end"] if fine_spans else None),
        "goal": str(goal or ""),
    }
    if downgrade_zh:
        claim["downgrade_reason_zh"] = downgrade_zh
        claim["downgrade_reason_en"] = downgrade_en
    measurement = _detector_measurement(reply)
    if measurement is not None:
        claim["measurement"] = measurement
    return claim


def child_view_from_reply(reply: Any, video: Mapping[str, Any], *,
                          goal: str = "", lang: str = "zh") -> dict:
    """把一次单视频循环的结果落成 `investigation.investigate` 的 child view。"""
    video_id = str(video.get("id") or "")
    duration = float(video.get("duration_s") or 0.0)
    trace = list(getattr(reply, "tool_trace", []) or [])
    text = str(getattr(reply, "text", "") or "").strip()
    ok = bool(getattr(reply, "ok", False)) and bool(text)
    cov = dict(getattr(reply, "coverage", {}) or {})
    if not cov and duration > 0:
        cov = coverage_mod.empty(duration)
    unseen = list(getattr(reply, "unseen", []) or []) or (
        loop_runtime.unseen(cov) if cov else [])
    not_fine = loop_runtime.not_fine(cov) if cov else []
    fine_spans = _span_list(cov, "inspected", "measured")
    sampled_spans = _span_list(cov, "sampled")
    reason = str(getattr(reply, "reason", "") or "")
    error_zh = "" if ok else _REASON_ZH.get(reason, _REASON_ZH["failed"])
    error_en = "" if ok else _REASON_EN.get(reason, _REASON_EN["failed"])
    view: dict[str, Any] = {
        "video_id": video_id,
        "status": "completed" if ok else "failed",
        "duration_s": duration,
        "coverage": cov,
        "unseen": unseen,
        "not_fine": not_fine,
        "observed_windows": [*fine_spans, *sampled_spans],
        "fine_windows": fine_spans,
        "claims": ([_claim(video, reply, goal=goal, fine_spans=fine_spans, lang=lang,
                           sampled_spans=sampled_spans)]
                   if ok else []),
        "cost": {
            "calls": len(trace) + 1 if ok else len(trace),
            "input_tokens": getattr(reply, "input_tokens", None),
            "output_tokens": getattr(reply, "output_tokens", None),
            "amount": None,
            "wall_ms": getattr(reply, "latency_ms", None),
        },
        "events": _observation_events(video, cov),
        "reason_code": "" if ok else reason,
        "error_zh": error_zh,
        "error_en": error_en,
        "answer_zh": text,
        "answer_en": ("" if not text else
                      f"Original answer (Chinese) from the child run; {len(trace)} tool "
                      f"call(s), {len(fine_spans)} fine-inspected window(s)."),
        "tool_trace": trace,
        "engine": str(getattr(reply, "engine", "") or ""),
        "model": str(getattr(reply, "model", "") or ""),
        "evidence_budget": dict(getattr(reply, "evidence_budget", {}) or {}),
        "note_zh": "同一 Video Agent Loop 的真实子勘查；只声明本段看过的窗口。",
        "note_en": ("A real child investigation in the same Video Agent Loop; only the "
                    "windows actually inspected in this video are declared."),
    }
    return view


def runtime_child_runner(
    runtime: Any,
    db: Any,
    settings: Any,
    box: Any,
    *,
    tenant_id: str,
    user_id: str,
    conversation_id: str,
    profile_id: str = "",
    lang: str = "zh",
    query: str = "",
    tier: str = "standard",
) -> Callable[[Mapping[str, Any], Any], Mapping[str, Any]]:
    """构造 HTTP/CLI A4 使用的真实 child 执行器（同一个 ReAct 运行时）。"""

    def run_child(video: Mapping[str, Any], tasks: Any = None) -> Mapping[str, Any]:
        video_id = str(video.get("id") or "")
        goal = child_goal(query, video, lang=lang)
        context = {
            "reasoning": "auto",
            "requested_mode": "auto",
            "video_ids": [video_id],
            "video_id": video_id,
            "video_duration_s": float(video.get("duration_s") or 0.0),
            "budget_tier": tier,
            "goal": goal,
            "allow_open_exploration": True,
        }
        try:
            reply = runtime.run(
                db, settings, box,
                tenant_id=tenant_id, user_id=user_id, profile_id=profile_id,
                lang=lang, text=goal, history=[], context=context,
                conversation_id=conversation_id,
            )
        except Exception as exc:  # noqa: BLE001 - 单路异常不能拖垮整个 A4 请求
            duration = float(video.get("duration_s") or 0.0)
            return {
                "video_id": video_id,
                "status": "failed",
                "duration_s": duration,
                "coverage": coverage_mod.empty(duration),
                "events": [], "claims": [],
                "error_zh": f"取证循环异常：{type(exc).__name__}",
                "error_en": f"evidence loop error: {type(exc).__name__}",
                "reason_code": "exception",
                "note_zh": "真实子勘查未完成。",
                "note_en": "The real child investigation did not finish.",
            }
        return child_view_from_reply(reply, video, goal=query, lang=lang)

    return run_child


def child_view_from_session_result(result: Mapping[str, Any], video: Mapping[str, Any], *,
                                   goal: str = "", lang: str = "zh") -> dict:
    """058 P0-D：把合规子会话结果（_make_child_investigation_provider 输出）落成 child view。

    从 observation_envelopes 的真实窗口重建覆盖图（复用 loop_runtime.note_coverage canonical
    口径），构造 Reply shim 复用 child_view_from_reply/_claim/_detector_measurement，不造第二套
    转换。partial/failed 诚实进 failed + 双语原因，不拿其它 child 成功抵消。
    """
    from types import SimpleNamespace

    duration = float(video.get("duration_s") or 0.0)
    envelopes = list(result.get("observation_envelopes") or [])
    cov = coverage_mod.empty(duration)
    tool_trace: list[dict] = []
    for env in envelopes:
        if not isinstance(env, Mapping):
            continue
        typed = env.get("typed_payload") if isinstance(env.get("typed_payload"), Mapping) else {}
        win = typed.get("window") if isinstance(typed.get("window"), Mapping) else {}
        params = typed.get("parameters") if isinstance(typed.get("parameters"), Mapping) else {}
        ts = [float(t) for t in (typed.get("timestamps") or ()) if isinstance(t, (int, float))]
        t0 = float(win.get("t_start") or params.get("start_s") or (min(ts) if ts else 0.0))
        t1 = float(win.get("t_end") or params.get("end_s") or (max(ts) if ts else t0))
        tool = str(typed.get("tool") or "inspect_video_window")
        if t1 > t0:
            cov = loop_runtime.note_coverage(
                cov, tool=tool, start_s=t0, end_s=t1, frames=len(ts), fps=0.0)
        summary = str(typed.get("observation") or typed.get("summary") or "").strip()
        tool_trace.append({"tool": tool, "ok": True, "summary": summary[:300],
                           "cost_kind": "zero_token"})
    status = str(result.get("child_status") or "failed")
    text = str(result.get("answer_text") or "").strip()
    if not text:
        # partial 子会话可能无最终答文但有真实观察；从观察摘要构造答文，使证据可进 claim/融合。
        _parts = []
        for env in envelopes:
            typed = env.get("typed_payload") if isinstance(env.get("typed_payload"), Mapping) else {}
            s = str(typed.get("observation") or typed.get("summary") or "").strip()
            if s:
                _parts.append(s)
        text = "\n".join(_parts)[:1500]
    has_evidence = bool(text) or bool(envelopes)
    # 058 P0-D：partial 子会话仍产真实证据（观察/claim），应流进融合（suspected/unreviewed），
    # 不当 failed 丢弃（否则 all_children_failed 案卷空）；completed/partial+证据=ok，
    # failed/无证据=诚实 failed。claim 恒 suspected，confirmed 仍需融合三元组+独立证据。
    ok = status in ("completed", "partial") and has_evidence
    usage = result.get("usage") if isinstance(result.get("usage"), Mapping) else {}
    reason = "" if ok else ("child_no_evidence" if status == "failed" else f"child_{status}")
    shim = SimpleNamespace(
        text=text, ok=ok and bool(text), coverage=cov, unseen=[], tool_trace=tool_trace,
        input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"),
        latency_ms=None, reason=reason, engine="panoptes.InvestigationSession.child",
        model="", claim_state=("suspected" if ok else "unreviewed"), evidence_budget={},
    )
    view = child_view_from_reply(shim, video, goal=goal, lang=lang)
    view["child_investigation_id"] = str(result.get("child_investigation_id") or "")
    view["child_trace_ref"] = dict(result.get("child_trace_ref") or {})
    view["engine"] = "panoptes.InvestigationSession.child"
    view["child_status"] = status
    failure_reason = result.get("failure_reason") if isinstance(result.get("failure_reason"), Mapping) else {}
    if not ok and failure_reason:
        view["error_zh"] = str(failure_reason.get("zh") or view.get("error_zh") or "")
        view["error_en"] = str(failure_reason.get("en") or view.get("error_en") or "")
        view["reason_code"] = reason or "child_failed"
    elif ok and status == "partial" and failure_reason:
        view["partial_note_zh"] = str(failure_reason.get("zh") or "")
        view["partial_note_en"] = str(failure_reason.get("en") or "")
    return view


def session_child_runner(
    runtime: Any, db: Any, settings: Any, box: Any, *,
    tenant_id: str, user_id: str, conversation_id: str,
    profile_id: str = "", lang: str = "zh", query: str = "", tier: str = "standard",
) -> Callable[[Mapping[str, Any], Any], Mapping[str, Any]]:
    """058 P0-D：HTTP A4 的合规子执行器——复用 T018 _make_child_investigation_provider。

    与聊天 investigate_source 同一 InvestigationSession 内核 + VWM 折叠 + 成本隔离，
    **不再走 legacy runtime_child_runner 的 plain ReAct（绕过 VWM→1M token 400 崩溃）**。
    provider 仅读 request.window/request.why，用 SimpleNamespace shim 构造全片窗口请求；
    子预算按 effort profile（tier×时长）缩放。每子独立 transport，用完即停。
    """
    import uuid
    from types import SimpleNamespace

    from . import agent_runtime, effort as effort_mod

    provider = agent_runtime._make_child_investigation_provider(  # noqa: SLF001
        runtime, db, settings, box,
        tenant_id=tenant_id, user_id=user_id, profile_id=profile_id, lang=lang,
        conversation_id=conversation_id, parent_context={"effort": tier, "_child_depth": 0},
    )

    def run_child(video: Mapping[str, Any], tasks: Any = None) -> Mapping[str, Any]:
        video_id = str(video.get("id") or "")
        duration = float(video.get("duration_s") or 0.0)
        goal_zh = child_goal(query, video, lang="zh")
        goal_en = child_goal(query, video, lang="en")
        prof = effort_mod.project_effort_profile(tier, duration, settings=settings)
        lease = {
            "subagent_invocation_id": "a4child_" + uuid.uuid4().hex[:16],
            "allocated_budget": {
                "max_model_calls": int(prof.max_model_calls),
                "max_wall_s": float(prof.max_wall_s),
            },
        }
        request = SimpleNamespace(
            window=SimpleNamespace(t_start=0.0, t_end=duration),
            why=SimpleNamespace(zh=goal_zh, en=goal_en),
        )
        try:
            result = provider(
                lease=lease, request=request, video=video,
                # 058 P0-D：A4 子勘查是顶层 root 调查，无父会话；传空 parent 避免
                # store.create_session 对不存在的伪造 parent 抛 SessionNotFound(not_found)。
                parent_investigation_id="",
                question_zh=goal_zh, question_en=goal_en,
            )
        except Exception as exc:  # noqa: BLE001 - 单路异常不拖垮整个 A4，诚实 failed
            return {
                "video_id": video_id, "status": "failed", "duration_s": duration,
                "coverage": coverage_mod.empty(duration), "events": [], "claims": [],
                "error_zh": f"子勘查会话异常：{type(exc).__name__}",
                "error_en": f"child session error: {type(exc).__name__}",
                "reason_code": "exception",
                "note_zh": "真实子勘查未完成。",
                "note_en": "The real child investigation did not finish.",
            }
        return child_view_from_session_result(result, video, goal=query, lang=lang)

    return run_child


__all__ = [
    "CLAIM_KEY",
    "EXECUTOR_AGENT_LOOP",
    "MultiSourceCoordinator",
    "child_goal",
    "child_view_from_reply",
    "child_view_from_session_result",
    "claim_state_for_reply",
    "investigate_source_descriptor",
    "runtime_child_runner",
    "session_child_runner",
]
