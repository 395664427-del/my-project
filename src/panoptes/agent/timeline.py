"""多视频统一时间线（011 FR-046）。

**不伪造墙钟**：只有视频带 `capture_time` 时才给墙钟估计；否则写
`alignment=unknown`，并在结果中说明“按上传时间/视频内秒排序”。这是多视频调查
最容易出错的地方——把两个未知时钟硬对齐会制造看似精确的假结论。
"""

from __future__ import annotations



def _text(zh: str, en: str) -> dict:
    return {"zh": zh, "en": en}


def build_timeline(videos: list[dict], events_by_video: dict[str, list[dict]], *,
                   timezone: str = "UTC") -> dict:
    entries: list[dict] = []
    assumptions: list[dict] = []
    for video in videos:
        video_id = str(video.get("id") or "")
        capture = str(video.get("capture_time") or "")
        tz = str(video.get("timezone") or timezone or "UTC")
        alignment = "exact" if capture else "unknown"
        assumptions.append({
            "video_id": video_id,
            "timezone": tz,
            "capture_time": capture,
            "alignment": alignment,
            "note": _text(
                "使用视频元数据中的拍摄时间" if capture else "没有拍摄时间，按视频内秒与上传顺序排列，未与其它视频做墙钟对齐",
                "Uses the capture time from metadata" if capture else
                "No capture time; ordered by in-video seconds and upload order, not wall-clock aligned",
            ),
        })
        for event in events_by_video.get(video_id, []):
            t_start = float(event.get("t_start") or 0.0)
            entries.append({
                "video_id": video_id,
                "video_name": video.get("name", ""),
                "source_ordinal": int(video.get("source_ordinal") or 0),
                "event_id": event.get("event_id", ""),
                "label": {
                    "zh": event.get("name_zh") or event.get("type") or "事件",
                    "en": event.get("name_en") or event.get("type") or "event",
                },
                "severity": event.get("severity", "medium"),
                "state": event.get("state", "suspected"),
                "t_start": t_start,
                "t_end": float(event.get("t_end") or t_start),
                "wall_clock": (capture + f"+{t_start:.0f}s") if capture else "",
                "alignment": alignment,
                "camera_id": str(video.get("camera_id") or ""),
                "site_id": str(video.get("site_id") or ""),
            })
    # 有稳定段号（附件顺序）时按段号排；无段号的旧调用方退回 video_id 顺序（行为不变）。
    entries.sort(key=lambda item: (
        item.get("wall_clock") or "",
        0 if int(item.get("source_ordinal") or 0) else 1,
        int(item.get("source_ordinal") or 0),
        item.get("video_id", ""), item.get("t_start", 0.0)))
    return {
        "timezone": timezone,
        "alignment": "exact" if any(a["alignment"] == "exact" for a in assumptions) else "unknown",
        "assumptions": assumptions,
        "entries": entries,
        "counts": {
            "videos": len(videos),
            "events": len(entries),
            "unaligned_videos": sum(1 for a in assumptions if a["alignment"] != "exact"),
        },
    }


def coverage_gaps(videos: list[dict], events_by_video: dict[str, list[dict]],
                  *, min_gap_s: float = 30.0, max_items: int = 12) -> tuple[list[dict], list[dict]]:
    """返回 `(coverage_gaps, unexplained_periods)`。

    - coverage_gap：该视频没有分析产物/没有事件；
    - unexplained_period：事件窗口之外、长度超过 `min_gap_s` 的时段（只表示“未被事件覆盖”）。
    """
    gaps: list[dict] = []
    unexplained: list[dict] = []
    for video in videos:
        video_id = str(video.get("id") or "")
        duration = float(video.get("duration_s") or 0.0)
        events = events_by_video.get(video_id, [])
        if not events:
            gaps.append({
                "video_id": video_id,
                "video_name": video.get("name", ""),
                "reason": "no_analyzed_events",
                "start_s": 0.0, "end_s": duration,
                "note": _text("该视频没有已分析事件；不是“无异常”结论。",
                              "No analyzed events for this video; this is not a 'no anomaly' conclusion."),
            })
            continue
        windows = sorted((float(e.get("t_start") or 0.0), float(e.get("t_end") or 0.0))
                         for e in events)
        cursor = 0.0
        for start, end in windows:
            if start - cursor >= min_gap_s:
                unexplained.append({
                    "video_id": video_id, "start_s": round(cursor, 2),
                    "end_s": round(start, 2), "duration_s": round(start - cursor, 2),
                    "note": _text("未被事件覆盖的时段；不代表异常，也不代表无异常。",
                                  "Period not covered by an event; neither anomaly nor clearance."),
                })
            cursor = max(cursor, end)
        if duration > 0 and duration - cursor >= min_gap_s:
            unexplained.append({
                "video_id": video_id, "start_s": round(cursor, 2),
                "end_s": round(duration, 2), "duration_s": round(duration - cursor, 2),
                "note": _text("未被事件覆盖的片尾时段。", "Uncovered tail period."),
            })
        if not str(video.get("camera_id") or ""):
            gaps.append({
                "video_id": video_id, "video_name": video.get("name", ""),
                "reason": "no_camera_metadata",
                "start_s": 0.0, "end_s": 0.0,
                "note": _text("没有摄像头/点位元数据；不显示空白地图。",
                              "No camera/site metadata; no blank map is shown."),
            })
    return gaps[:max_items], unexplained[:max_items]
