"""055 US4 墙钟时间线投影（T037 · FR-016/017 · 宪法 V/XI）。

把 N 路源的本机位时间投影到墙钟时间线，**逐源唯一 TimeBase**：每路的窗口只用
该源自己的时基（`SourceSpec.to_shared_window` 对混用时基直接拒绝），不跨源借用
彼此时基。对齐三态 `shared/measured/unknown`（注册表三态，无第四态）：

- `shared`：用户声明共享时基（偏移按 0 语义，但状态是 shared 不是 unknown）；
- `measured`：V35 时钟标定给出偏移与不确定度（人工登记或锚点实测）；
- `unknown`：缺拍摄时间、缺标定或标定本身未知 —— **未知偏移绝不写 0**，
  `t_start/t_end/wall_start/wall_end` 一律 null，只按不确定度（默认 ±60s）
  给 lower/upper 扩窗，并显式声明「未做墙钟对齐」（i18n region.declaration.unaligned）。

本模块是**纯函数投影**：不读视频、不调模型、不写库、不声明第二权威 Writer；
时钟语义复用 `session/multisource.SourceSpec.to_shared_window` 与
`loop/camera_topology` 的既有契约，不另造第二套时钟逻辑。元数据修正后的重算
只是再次调用本投影（零重解码，FR-019）。

输出 `items` 对齐 contracts/region-dossier.schema.json 的 timeline 字段
（source_camera_id/alignment 必填，墙钟 ISO8601 tz-aware）；`unaligned_sources`
显式列出未对齐源与原因码，供 API 层与案卷如实声明。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ...i18n.strings import t
from ..loop.camera_topology import DEFAULT_UNKNOWN_OFFSET_WINDOW_MS
from .contracts import Window
from .multisource import SourceSpec

METHOD = "region_timeline.v1"

#: 未知偏移的默认不确定度（秒）：±60s，与 camera_topology 默认窗口同源。
DEFAULT_UNCERTAINTY_S = DEFAULT_UNKNOWN_OFFSET_WINDOW_MS / 1000.0

ALIGNMENTS: tuple[str, ...] = ("shared", "measured", "unknown")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result


def _wall_anchor(raw: Any, timezone: str) -> tuple[datetime | None, str]:
    """解析拍摄时间为 tz-aware 锚点；返回 (锚点, 问题码)。

    缺失/不可解析/时区非法都不伪造锚点（诚实降级）：问题码进 unaligned_sources，
    墙钟投影保持 null。naive 时间按该源声明的时区解释（缺省 UTC）。
    """
    text = str(raw or "").strip()
    if not text:
        return None, "missing_capture_time"
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return None, "invalid_timezone"
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None, "invalid_capture_time"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone)
    return parsed.astimezone(zone), ""


def _clock_state(
    source: Mapping[str, Any],
    calibration: Mapping[str, Any] | None,
    anchor: datetime | None,
    anchor_problem: str,
    default_uncertainty_s: float,
) -> tuple[str, float | None, float, str]:
    """对齐三态判定：返回 (alignment, offset_s, uncertainty_s, reason_code)。

    缺拍摄时间 ⇒ 无论标定如何都 unknown（没有墙钟锚点就不能声称对齐，US4-AS2）。
    unknown 的 offset 恒 None —— 绝不写 0（FR-016）。
    """
    cal_uncertainty = _number((calibration or {}).get("uncertainty_s"))
    uncertainty = cal_uncertainty if cal_uncertainty is not None else default_uncertainty_s
    if anchor is None:
        return "unknown", None, uncertainty, anchor_problem or "missing_capture_time"
    alignment = str((calibration or {}).get("alignment") or "unknown")
    if alignment == "shared":
        # 共享时基：偏移按 0 语义；不确定度缺省 0（声明共享即声明同钟）。
        shared_uncertainty = cal_uncertainty if cal_uncertainty is not None else 0.0
        return "shared", None, shared_uncertainty, ""
    offset = _number((calibration or {}).get("offset_s"))
    if alignment == "measured" and offset is not None and cal_uncertainty is not None:
        return "measured", offset, cal_uncertainty, ""
    return "unknown", None, uncertainty, "clock_offset_unknown"


def _declaration(alignment: str) -> tuple[str, str]:
    if alignment == "unknown":
        return t("region.declaration.unaligned", "zh"), t("region.declaration.unaligned", "en")
    key = f"region.alignment.{alignment}"
    return t(key, "zh"), t(key, "en")


def build_region_timeline(
    sources: Sequence[Mapping[str, Any]],
    calibrations: Mapping[str, Mapping[str, Any]] | None = None,
    *,
    default_uncertainty_s: float = DEFAULT_UNCERTAINTY_S,
) -> dict[str, Any]:
    """构建墙钟对齐的区域时间线（纯函数，零模型调用、零重解码）。

    参数:
        sources: 逐源元数据映射。必填 ``source_id``；可选 ``camera_id``（缺则
            source_id 兜底并标 ``camera_id_fallback``）、``capture_time``（ISO8601）、
            ``timezone``（IANA，缺省 UTC）、``duration_s``、``local_t_start/local_t_end``
            （缺省 0–duration）、``timebase_id/timebase_version``（缺则逐源唯一
            ``tb_<source_id>``/``unverified@1``，如实标未验证）、``content_hash``、
            ``independence_group_id``、``shared_timebase_id``。
        calibrations: ``source_id -> 最新时钟标定行``（V35 camera_clock_calibrations
            投影：alignment/offset_s/uncertainty_s）。缺省按未知处理。
        default_uncertainty_s: 未知偏移的默认扩窗（±60s）。

    返回:
        ``{method, items, unaligned_sources, count}``。items 对齐
        region-dossier.schema.json 的 timeline 条目；unknown 条目墙钟/共享时刻
        恒 null，只给 lower/upper 扩窗与双语「未做墙钟对齐」声明。

    异常:
        ValueError: source_id 缺失等结构性非法（API 层转 422）。时基混用由
        ``SourceSpec.to_shared_window`` 的 source_timebase_mismatch 拒绝。
    """
    if default_uncertainty_s < 0:
        raise ValueError("default_uncertainty_s 不能为负")
    calibrations = calibrations or {}
    items: list[dict[str, Any]] = []
    unaligned: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in sources or ():
        if not isinstance(raw, Mapping):
            raise ValueError("timeline_source_invalid")
        source_id = str(raw.get("source_id") or "").strip()
        if not source_id:
            raise ValueError("timeline_source_invalid")
        if source_id in seen:
            continue
        seen.add(source_id)
        camera_id = str(raw.get("camera_id") or "").strip() or source_id
        camera_fallback = not str(raw.get("camera_id") or "").strip()
        timezone = str(raw.get("timezone") or "").strip() or "UTC"
        anchor, anchor_problem = _wall_anchor(raw.get("capture_time"), timezone)
        alignment, offset, uncertainty, reason = _clock_state(
            raw, calibrations.get(source_id), anchor, anchor_problem,
            default_uncertainty_s,
        )
        declaration_zh, declaration_en = _declaration(alignment)
        local_start = _number(raw.get("local_t_start")) or 0.0
        local_end = _number(raw.get("local_t_end"))
        if local_end is None:
            local_end = _number(raw.get("duration_s"))
        timebase_id = str(raw.get("timebase_id") or "").strip() or f"tb_{source_id}"
        timebase_version = str(raw.get("timebase_version") or "").strip() or "unverified@1"
        base = {
            "source_camera_id": camera_id,
            "source_video_id": source_id,
            "alignment": alignment,
            "uncertainty_s": round(float(uncertainty), 6),
            "timebase_id": timebase_id,
            "timebase_version": timebase_version,
            "camera_id_fallback": camera_fallback,
            "declaration_zh": declaration_zh,
            "declaration_en": declaration_en,
        }
        if local_end is None or local_end <= local_start or local_end <= 0:
            # 时长未知：不伪造窗口。能投影的只有锚点+偏移的起点（unknown 则全 null）。
            wall_start = None
            if alignment != "unknown" and anchor is not None:
                shift = local_start + (offset or 0.0)
                wall_start = _iso(anchor + timedelta(seconds=shift))
            items.append({
                **base,
                "local_t_start": None,
                "local_t_end": None,
                "shared_t_start": None,
                "shared_t_end": None,
                "lower_t_start": None,
                "upper_t_end": None,
                "wall_start": wall_start,
                "wall_end": None,
            })
        else:
            spec = SourceSpec(
                source_id=source_id,
                content_hash=str(raw.get("content_hash") or f"unhashed:{source_id}"),
                timebase_id=timebase_id,
                timebase_version=timebase_version,
                media_kind=str(raw.get("media_kind") or "video"),
                duplicate_of=None,
                independence_group_id=str(raw.get("independence_group_id") or source_id),
                camera_id=camera_id,
                timezone=timezone,
                time_semantics="shared" if alignment == "shared" else "camera_relative",
                clock_offset_s=offset if alignment == "measured" else None,
                clock_uncertainty_s=float(uncertainty),
                topology_ref=str(raw.get("topology_ref") or "") or None,
                shared_timebase_id=str(raw.get("shared_timebase_id") or "") or None,
                shared_timebase_version=str(raw.get("shared_timebase_version") or "") or None,
                media_start_wall_time=anchor,
            )
            # 逐源唯一 TimeBase：窗口必须用该源自己的时基（混用即拒绝）。
            window = Window(
                t_start=local_start,
                t_end=local_end,
                timebase_id=spec.timebase_id,
                timebase_version=spec.timebase_version,
            )
            shared = spec.to_shared_window(window)
            items.append({
                **base,
                "local_t_start": shared.camera_window.t_start,
                "local_t_end": shared.camera_window.t_end,
                "shared_t_start": shared.t_start,
                "shared_t_end": shared.t_end,
                "lower_t_start": shared.lower_t_start,
                "upper_t_end": shared.upper_t_end,
                "wall_start": _iso(shared.wall_start),
                "wall_end": _iso(shared.wall_end),
            })
        if alignment == "unknown":
            unaligned.append({
                "source_id": source_id,
                "camera_id": camera_id,
                "reason_code": reason or "clock_offset_unknown",
                "uncertainty_s": round(float(uncertainty), 6),
                "declaration_zh": declaration_zh,
                "declaration_en": declaration_en,
            })
    return {"method": METHOD, "items": items, "unaligned_sources": unaligned,
            "count": len(items)}


__all__ = [
    "ALIGNMENTS",
    "DEFAULT_UNCERTAINTY_S",
    "METHOD",
    "build_region_timeline",
]
