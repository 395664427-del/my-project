"""`skim` 原语（032 · T036）：在区间内找**候选时刻**，不是返回帧。

复用的是 `reasoning/locate.py` 的打分器（语义/事件命中/运动/先验四路加权），
但入口变了：以前是代码自己调它决定看哪里，现在**把候选交给模型选**。
这正是勘察报告里点名的那处"决策权还给模型"。

没有索引时 `locate` 会退化成固定窗并标 `degraded=index_missing`；这里**原样透传**
该降级，不让模型以为候选是"定位到的"。
"""

from __future__ import annotations


from ..loop.ports import PortResult
from ..reasoning import locate as locate_mod
from ..reasoning.ports import IndexPort


def build(index: IndexPort | None, *, video_id: str, duration_s: float,
          span: dict[str, float], cue: str, max_candidates: int = 5,
          lang: str = "zh") -> PortResult:
    zh = lang != "en"
    if index is None:
        return PortResult.unavailable(
            "unavailable", zh="没有检索索引端口；无法做候选检索，只能整段粗看",
            en="no retrieval index port; cannot skim, only a coarse pass is possible",
            lang=lang, source_kind="retrieval")
    top_k = max(1, min(int(max_candidates or 5), 10))
    try:
        result = locate_mod.locate(
            index, video_id=video_id, duration_s=float(duration_s or 0.0),
            question=str(cue or ""), top_k=top_k, radius_s=4.0)
    except Exception as exc:  # noqa: BLE001 - 检索失败要说清
        return PortResult.unavailable(
            "unavailable", zh=f"候选检索失败：{type(exc).__name__}",
            en=f"skim failed: {type(exc).__name__}", lang=lang, source_kind="retrieval")

    windows = list(result.windows or [])
    if not windows:
        return PortResult.unavailable(
            "unavailable", zh="检索没有返回候选窗口（不等于没有事件）",
            en="no candidate windows returned (which is not evidence of absence)",
            lang=lang, source_kind="retrieval")

    lines = []
    for i, w in enumerate(windows[:top_k], 1):
        t0 = float(w.get("t_start") or 0.0)
        t1 = float(w.get("t_end") or 0.0)
        score = w.get("score")
        lines.append(f"{i}. {t0:.1f}–{t1:.1f}s" + (f"（分 {float(score):.2f}）" if score else ""))
    degraded = str(result.degraded or "")
    head = ("候选窗口（来自分段索引打分，未看画面）：" if zh else
            "Candidate windows (scored from the segment index; pixels not inspected):")
    tail = ""
    if degraded == "index_missing":
        tail = ("\n注意：没有可用索引，这些只是固定窗，不是定位结果。" if zh else
                "\nNote: no usable index; these are fixed windows, not localised clips.")
    return PortResult(
        ok=True, summary=head + "\n" + "\n".join(lines) + tail, lang=lang,
        source_kind="retrieval", source_ref=f"locate:{degraded or 'ok'}",
        fields={"candidates": len(windows), "degraded": degraded, "interpreted": False,
                "windows": [{"t_start": float(w.get("t_start") or 0.0),
                             "t_end": float(w.get("t_end") or 0.0),
                             "score": float(w.get("score") or 0.0)} for w in windows[:top_k]]},
        coverage_delta={"indexed": [{"t_start": float(w.get("t_start") or 0.0),
                                     "t_end": float(w.get("t_end") or 0.0),
                                     "source": "locate"} for w in windows[:top_k]]},
    )


__all__ = ["build"]
