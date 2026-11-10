"""复合原语 `trace`（033 T051 / FR-052）：粗找 → 跟踪 → 测量 → 细看 → 时间线草稿。

**不做第二套实现**：每一步都调用既有端口；本模块只负责编排、记录每一步的
成功/失败与覆盖增量，并把结果拼成一份可审计的 `trace` 载荷。三条纪律：

1. **每一步都留痕**：`steps[]` 记录 op/ok/degraded/耗时/覆盖；某一步失败不会
   被写成"没发现"，也不会阻断其它能跑的步骤。
2. **不引入分发分支**：`loop/execute` 只多一个 `op == "trace"` 的端口转发；
   选路仍由模型/内核决定（FR-052 的红线）。
3. **时间线只是草稿**：只从本次跟踪框生成 `segments`，标 `no_identity_claim=True`；
   跨镜头身份、遮挡/离画恢复必须由 `loop/timeline` 的六态状态机另行判定。

无端口/端口全失败时返回 `PortResult.unavailable("trace_failed")`，绝不空结果冒充
"没有目标"。
"""

from __future__ import annotations

from typing import Any

from ..loop.ports import PortResult

#: 复合原语内部步骤（顺序即执行顺序）。
STEPS = ("skim", "track", "measure", "focus")


def _panes(result: PortResult) -> dict[str, list[dict[str, Any]]]:
    delta = result.coverage_delta or {}
    return {lane: list(delta.get(lane) or [])
            for lane in ("inspected", "measured", "sampled", "indexed", "failed")}


def _timeline_draft(track: PortResult) -> dict[str, Any]:
    """只从本次跟踪结果生成草稿；不做身份声明。"""
    fields = dict(track.fields or {})
    tracks = fields.get("tracks") or fields.get("boxes") or []
    segments: list[dict[str, Any]] = []
    for item in tracks if isinstance(tracks, list) else []:
        if not isinstance(item, dict):
            continue
        segments.append({
            "entity_id": str(item.get("entity_id") or item.get("track_id") or ""),
            "t_start": float(item.get("t_start") or 0.0),
            "t_end": float(item.get("t_end") or 0.0),
            "frames": int(item.get("frames") or item.get("count") or 0),
            "state": "visible",
            "source": "observed",
        })
    return {"segments": segments, "no_identity_claim": True,
            "note_zh": "时间线草稿只来自本次跟踪窗口；跨镜头身份未判定",
            "note_en": "draft timeline from this track window only; "
                       "cross-shot identity was not determined"}


def _window_from_candidates(skim: PortResult, span: dict[str, float]) -> dict[str, float]:
    fields = dict(skim.fields or {})
    for item in fields.get("candidates") or []:
        if not isinstance(item, dict):
            continue
        t0 = float(item.get("t_start") or 0.0)
        t1 = float(item.get("t_end") or 0.0)
        if t1 > t0:
            return {"t_start": round(max(t0, span["t_start"]), 6),
                    "t_end": round(min(t1, span["t_end"]), 6)}
    return dict(span)


def run_trace(ports: Any, *, span: dict[str, float], cue: str = "",
              classes: list[str] | None = None, metric: str = "gap",
              entities: list[str] | None = None, max_candidates: int = 5,
              lang: str = "zh") -> PortResult:
    """执行复合原语；返回可落 `observation.payload.fields.trace` 的结果。"""
    zh = str(lang).lower() != "en"
    steps: list[dict[str, Any]] = []
    panes: dict[str, list[dict[str, Any]]] = {lane: [] for lane in
                                              ("inspected", "measured", "sampled",
                                               "indexed", "failed")}
    frames = 0
    took_tokens = 0

    def _record(name: str, result: PortResult) -> PortResult:
        nonlocal frames, took_tokens
        for lane, spans in _panes(result).items():
            panes[lane].extend(spans)
        frames += int(result.frames or 0)
        took_tokens += int((result.cost or {}).get("tokens") or 0)
        steps.append({
            "op": name,
            "ok": bool(result.ok) and not result.failed,
            "frames": int(result.frames or 0),
            "degraded": dict(result.degraded) if result.failed else None,
        })
        return result

    def _skip(name: str, reason: str) -> None:
        steps.append({"op": name, "ok": False, "frames": 0,
                      "skipped": True, "reason_code": reason,
                      "degraded": None})

    skim = _record("skim", ports.skim(span=span, cue=cue or "target",
                                       max_candidates=max_candidates, lang=lang))
    track = _record("track", ports.track(span=span, entity_id="",
                                          classes=list(classes or []), lang=lang))
    entity_ids = [str(item) for item in (entities or []) if str(item)]
    if len(entity_ids) >= 2:
        measure = _record("measure", ports.measure(span=span, metric=metric,
                                                   entities=entity_ids, lang=lang))
    else:
        _skip("measure", "need_two_entities")
        measure = None
    focus_span = _window_from_candidates(skim, span)
    focus = _record("focus", ports.focus(span=focus_span, frames=0, fps=4.0,
                                          roi=None, question="", lang=lang))

    timeline = _timeline_draft(track) if track.ok else {"segments": [],
                                                        "no_identity_claim": True,
                                                        "note_zh": "跟踪失败，未生成时间线草稿",
                                                        "note_en": "track failed; no draft timeline"}
    ok_steps = [step for step in steps if step.get("ok")]
    failed = [step for step in steps if step.get("degraded")]
    if not ok_steps:
        return PortResult.unavailable(
            "trace_failed",
            zh="复合取证全部步骤失败（skim/track/measure/focus）；不能据此说没有目标",
            en="all trace steps failed (skim/track/measure/focus); not evidence of absence",
            lang=lang)

    degraded = None
    if failed:
        first = failed[0]["degraded"]
        degraded = {
            "reason_code": "trace_partial",
            "message_zh": f"复合取证部分失败：{len(failed)} 步失败（{first.get('reason_code')}）；"
                          f"已成功的步骤仍按各自范围生效",
            "message_en": f"trace partially failed: {len(failed)} step(s) failed "
                          f"({first.get('reason_code')}); successful steps remain valid",
        }
    summary = ("复合取证：" + " → ".join(step["op"] for step in steps) +
               f"（成功 {len(ok_steps)}/{len(steps)}）") if zh else (
        "trace: " + " -> ".join(step["op"] for step in steps) +
        f" ({len(ok_steps)}/{len(steps)} ok)")
    return PortResult(
        ok=True,
        summary=summary,
        frames=frames,
        cost={"tokens": took_tokens},
        fields={"trace": {"steps": steps, "timeline": timeline,
                          "candidates": list((skim.fields or {}).get("candidates") or [])
                          if skim.ok else [],
                          "measure": dict(measure.fields or {}) if measure and measure.ok else None,
                          "focus": dict(focus.fields or {}) if focus.ok else None,
                          "coverage_scope": "window_only"}},
        coverage_delta=panes,
        degraded=degraded,
        source_kind="vision",
        source_ref="trace",
        lang=lang,
    )


__all__ = ["STEPS", "run_trace"]
