"""像素取样的共用实现（032）。

`scan` 与 `focus` 只差"取多密、要不要裁切"，其余（调用、失败降级、载荷组织）
完全一样。放在一处，避免两个工具各自实现一遍抽帧——那正是仓库已经付过代价的
"两套真相"。

**没有视觉模型时**：照样把帧取出来，但 summary 明确写"未做语义解读"，
`fields.interpreted=False`。这是"看了像素但没有理解"，不是"没看"，也不是"看懂了"。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import eyes
from ..loop.ports import PortResult


def sample(path: str | Path, *, kind: str, span: dict[str, float], frames: int,
           fps: float, lang: str = "zh", roi: dict[str, float] | None = None,
           describer: Any = None, question: str = "") -> PortResult:
    """`kind` = scan | focus。有判读器时给出**描述**，没有时只报取样事实。"""
    zh = lang != "en"
    doubt = eyes.Doubt(kind="scan" if kind == "scan" else "small_object",
                       t_start=float(span.get("t_start") or 0.0),
                       t_end=float(span.get("t_end") or 0.0),
                       max_frames=max(1, int(frames or 0)),
                       fps=max(0.0, float(fps or 0.0)))
    if roi:
        try:
            x, y, w, h = (float(roi.get("x", 0)), float(roi.get("y", 0)),
                          float(roi.get("w", 0)), float(roi.get("h", 0)))
            if w > 1 and h > 1:
                doubt = eyes.Doubt(kind="small_object", t_start=doubt.t_start,
                                   t_end=doubt.t_end, bbox=(int(x), int(y), int(w), int(h)),
                                   max_frames=doubt.max_frames, fps=doubt.fps)
        except (TypeError, ValueError):
            pass
    evidence = eyes.run(path, doubt) if kind == "scan" else eyes.run(path, doubt)
    if evidence.unavailable:
        return PortResult.unavailable(
            "unavailable", zh=f"{kind} 取样失败：{evidence.unavailable}",
            en=f"{kind} sampling failed: {evidence.unavailable}",
            lang=lang, source_kind="vision")
    count = len(evidence.frames_b64)
    if count <= 0:
        return PortResult.unavailable(
            "unavailable", zh=f"{kind} 没有解出任何帧", en=f"{kind} decoded no frames",
            lang=lang, source_kind="vision")
    stamps = list(evidence.timestamps or [])
    span_txt = f"{stamps[0]:.1f}–{stamps[-1]:.1f}s" if stamps else "—"

    # 有判读器：让它描述这几帧（唯一允许产出语义的地方）。
    if describer is not None and getattr(describer, "available", False):
        reading = describer.describe(evidence.frames_b64,
                                     question=question or "画面里有什么值得注意的地方",
                                     span=span)
        if not reading.ok:
            return PortResult.unavailable(
                "model_error" if reading.error != "no_frames" else "unavailable",
                zh=f"{kind} 取样成功但判读失败：{reading.error}",
                en=f"{kind} sampled frames but interpretation failed: {reading.error}",
                lang=lang, source_kind="vision")
        return PortResult(
            ok=True, summary=reading.text, quotes=[reading.text[:400]], lang=lang,
            source_kind="vision", source_ref=f"{kind}:{evidence.tool}",
            frames=count,
            fields={"frames": count, "fps": evidence.meta.get("fps"),
                    "timestamps": [round(float(t), 3) for t in stamps[:24]],
                    "interpreted": True, "tool": evidence.tool, "model": reading.model,
                    "summary_zh": reading.text_zh or reading.text,
                    "summary_en": reading.text_en,
                    "bilingual": bool(reading.text_en)},
            cost={"tokens": reading.input_tokens + reading.output_tokens,
                  "wall_ms": 0.0, "cpu_s": 0.0, "frames": count},
            coverage_delta={"inspected": [{"t_start": float(span.get("t_start") or 0.0),
                                           "t_end": float(span.get("t_end") or 0.0),
                                           "precision": "coarse" if kind == "scan" else "fine",
                                           **({"fps": float(evidence.meta.get("fps") or 0.0)}
                                              if evidence.meta.get("fps") else {})}]},
        )

    summary = (
        f"在 {span_txt} 采样 {count} 帧（{evidence.meta.get('fps') or '—'}fps）。"
        "**未做语义解读**：这些是像素，不是结论。" if zh else
        f"Sampled {count} frames over {span_txt} ({evidence.meta.get('fps') or '-'}fps). "
        "**Not interpreted**: these are pixels, not conclusions."
    )
    return PortResult(
        ok=True, summary=summary, lang=lang, source_kind="vision",
        source_ref=f"{kind}:{evidence.tool}", frames=count,
        fields={"frames": count, "fps": evidence.meta.get("fps"),
                "timestamps": [round(float(t), 3) for t in stamps[:24]],
                "interpreted": False, "tool": evidence.tool},
        cost={"tokens": 0, "wall_ms": 0.0, "cpu_s": 0.0, "frames": count},
        coverage_delta={"inspected": [{"t_start": float(span.get("t_start") or 0.0),
                                       "t_end": float(span.get("t_end") or 0.0),
                                       "precision": "coarse" if kind == "scan" else "fine",
                                       **({"fps": float(evidence.meta.get("fps") or 0.0)}
                                          if evidence.meta.get("fps") else {})}]},
    )


__all__ = ["sample"]
