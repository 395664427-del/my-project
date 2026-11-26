"""`catalog` 原语（032 · T035）：读全片镜头目录。

**降级版**：本规格不新建离线建库，所以目录来自既有的分段索引
（`retrieval/segment_repo`，`free_segment_v1` 帧差分段）。它与"镜头级字幕"不是
一回事——只有时间窗与变更分数，**没有任何语义标签**。因此这里返回的 summary 必须
说清"这是索引，不是看过画面"，否则模型会把"索引里有"当成"我看见过"。

目录缺失/过期时如实返回 `unavailable`，绝不用空列表冒充"这段视频没事"。
"""

from __future__ import annotations


from ...platform.db import Database
from ...retrieval import segment_repo
from ..loop.ports import PortResult


def build(db: Database | None, *, tenant_id: str, user_id: str, video_id: str,
          span: dict[str, float], lang: str = "zh") -> PortResult:
    zh = lang != "en"
    if db is None or not tenant_id or not user_id or not video_id:
        return PortResult.unavailable(
            "unavailable",
            zh="目录需要数据库与视频上下文；本次没有（CLI 或未登录场景）",
            en="catalog needs a database and a video context; neither is available here",
            lang=lang, source_kind="catalog")
    try:
        status = segment_repo.index_status(db, tenant_id, user_id, video_id)
        segments = segment_repo.list_segments(db, tenant_id, user_id, video_id,
                                              start_s=float(span.get("t_start") or 0.0),
                                              end_s=float(span.get("t_end") or None),
                                              limit=500)
    except Exception as exc:  # noqa: BLE001 - 读不到就是读不到，不猜
        return PortResult.unavailable(
            "unavailable", zh=f"读取分段索引失败：{type(exc).__name__}",
            en=f"failed to read the segment index: {type(exc).__name__}",
            lang=lang, source_kind="catalog")
    state = str((status or {}).get("status") or "missing")
    if state in ("missing", "none") or not segments:
        return PortResult.unavailable(
            "index_stale",
            zh="这条视频还没有分段索引（未建档）；不能据此说“没有异常”",
            en="this video has no segment index yet; that is not evidence of 'nothing happened'",
            lang=lang, source_kind="catalog")

    total = 0.0
    for seg in segments:
        total += max(0.0, float(seg.get("t_end") or 0) - float(seg.get("t_start") or 0))
    summary = (
        f"索引 {len(segments)} 段，覆盖 {total:.1f}s（来源 {status.get('version') or state}）。"
        "这是**索引**不是看过画面：只能说“索引显示这一段有变化”，不能说“我看到…”"
        if zh else
        f"{len(segments)} segments, {total:.1f}s covered (version {status.get('version') or state}). "
        "This is an INDEX, not inspected pixels: say 'the index suggests', never 'I saw'."
    )
    return PortResult(
        ok=True, summary=summary, lang=lang, source_kind="catalog",
        source_ref=f"segments:{status.get('version') or state}",
        fields={"segments": len(segments), "covered_s": round(total, 3),
                "index_status": state, "interpreted": False},
        coverage_delta={"indexed": [{"t_start": float(seg.get("t_start") or 0.0),
                                     "t_end": float(seg.get("t_end") or 0.0),
                                     "source": f"segments:{state}"}
                                    for seg in segments]},
    )


__all__ = ["build"]
