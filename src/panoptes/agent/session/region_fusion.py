"""055 US5（T042–T046）：确定性区域融合归约器 + 区域案卷只读投影。

与 ``session/reducer.py``（WorkingSetReducer）同范式：**纯函数、零模型调用**
（``model_calls=0``，FR-020/宪法 X）。消费两轨输入——

* **测量轨**：逐源确定性 artifact（zone ``ledger.json`` / station ``station.json`` /
  run_log summary），零 token 全程覆盖（宪法 II/III）；
* **语义轨**：子勘查**有界** claim 视图（``build_dossier_view`` 投影，非原始
  ToolMessage；宪法 XI/FR-026）。

融合语义（data-model §3/§4.1，research R5）：

1. **机位内去重**（017 FR-017）：同 ``(camera_id, subject_key, event_type)`` +
   活动窗重叠 → 1 个机位事件；ledger ``event_id`` 无源前缀，归约器补 ``camera_id``。
2. **跨机位融合**：按 ``(subject_key, event_type)`` 分组，合并需**墙钟重叠
   （对齐感知，按不确定度扩窗）** + ``reachability ∈ {possible, unknown-带声明}``；
   ``rejected`` → 独立事件不合并；``alignment=unknown`` → 仅候选重叠陈述，禁 confirmed。
3. **subject_key 可比性**：``track_local`` 仅机位内可比（跨源需 appearance_candidate
   链接）；``zone_region`` 共享 zone 键的机位间可比；``appearance_candidate`` 恒候选级。
4. **独立性计数**（FR-022）：content_hash/independence_group/duplicate_of 去重；
   副本/同独立组只作非独立佐证（``independent=False`` + ``non_independent_reason``）。
5. **confirmed 门**（FR-023/宪法 I）：（测量 OR ≥2 独立佐证）+ 模型原话 + 证据三元组；
   缺三元组 ``body_eligible=False`` 只进局限；出生恒非 confirmed。
6. **测量轨红线**（R5）：跨机位 occupancy **不求和**、level **不跨机位比较**；
   逐源 basis（tile_grid/本机位分位数）声明，测量值按源并列。
7. **跨源候选**（FR-025）：复用 ``camera_topology.reid_candidates``，恒
   ``candidate_only=True / identity_claim=False / calibrated=False``，禁身份结论。

时钟投影语义与 ``multisource.SourceSpec.to_shared_window`` 一致：shared→shared；
offset+uncertainty 齐全→measured；缺任一→unknown（墙钟 None，**绝不写偏移 0**，
默认 ±60s 不确定度）。拓扑门控复用 033 ``CameraTopology.reachability``：墙钟已对齐，
残差偏移按 0 + 两源不确定度之和传入；双向评估，任一方向 rejected → 不合并。

持久化（T045）：仅当传入 ``db`` 时经**既有** ``platform/repo.py`` 助手落 V35
（``create_fused_event`` / ``add_event_corroboration``，tenant+user 双收窄）；
不声明第二权威 Writer/RunStore。``db=None`` 时纯返回 dict，可确定性单测
（同输入同输出；融合事件 id 由规范化内容 SHA-256 派生，不含随机/时钟成分）。

输出对齐 ``specs/055-region-multisource-investigation/contracts/region-fusion.schema.json``
的 ``output`` 段（本函数返回 output；契约校验用 ``{"inputs": inputs, "output": result}``）。
案卷对齐 ``region-dossier.schema.json``（``build_region_dossier``，只读投影，
不建第二事实源；时间线由 US4 ``region_timeline`` 作为参数注入，本模块不实现时间线）。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from ...i18n.strings import event_type_name, t
from ..loop.camera_topology import (
    DEFAULT_UNKNOWN_OFFSET_WINDOW_MS,
    CameraTopology,
    measured_offset,
    reid_candidates,
)

#: 归约器零模型调用（FR-020）。输出恒携带该计数。
MODEL_CALLS = 0

#: 未知对齐默认不确定度（±60s，与 camera_topology/multisource 一致）。
DEFAULT_UNCERTAINTY_S = DEFAULT_UNKNOWN_OFFSET_WINDOW_MS / 1000.0

_SUBJECT_KEY_KINDS = ("track_local", "zone_region", "appearance_candidate")
_ALIGNMENTS = ("shared", "measured", "unknown")
_STATUSES = ("confirmed", "suspected", "unreviewed")
_VERDICTS = ("possible", "rejected", "unknown")

#: 测量 artifact 缺省事件类型标签 = 产出包的注册 id（溯源标签，非新领域词汇；
#: 调用方/场景包可用 artifact 级 ``event_type`` 覆盖）。阈值/提示词/zone 语义留在包内。
_DEFAULT_EVENT_TYPES = {"zone_ledger": "zone_intrusion", "station_scan": "station_congestion"}

#: station 分级中视为"拥挤及以上"的本机位 level（仅用于切段，不跨机位比较）。
_BUSY_LEVELS = frozenset({"busy", "crowded"})

_COST_DIMS = ("model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
              "decoded_frames", "storage_bytes")


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Mapping/对象双形态读取（SourceSpec 实例或 JSON dict 均可消费）。"""
    if obj is None:
        return default
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _num(value: Any, default: float | None = None) -> float | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number


def _text(value: Any) -> str:
    return str(value or "").strip()


def _parse_wall(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    text = _text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _wall_iso(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _epoch(wall: str | None) -> float | None:
    moment = _parse_wall(wall)
    return None if moment is None else moment.timestamp()


def _triplet_ok(event: Mapping[str, Any]) -> bool:
    evidence = event.get("evidence") or {}
    return bool(evidence.get("frames")) and bool(evidence.get("measurement")) and bool(evidence.get("model_quotes"))


# ---------------------------------------------------------------------------
# 源归一 + 墙钟投影（语义同 SourceSpec.to_shared_window；未知绝不写 0）
# ---------------------------------------------------------------------------

def _source_view(raw: Any) -> dict[str, Any]:
    source_id = _text(_get(raw, "source_id"))
    camera_id = _text(_get(raw, "camera_id")) or source_id
    semantics = _text(_get(raw, "time_semantics")) or "camera_relative"
    offset = _num(_get(raw, "clock_offset_s"))
    uncertainty = _num(_get(raw, "clock_uncertainty_s"))
    if semantics == "shared":
        alignment = "shared"
        uncertainty = uncertainty if uncertainty is not None else 0.0
    elif offset is not None and uncertainty is not None:
        alignment = "measured"
    else:
        alignment = "unknown"
        uncertainty = uncertainty if uncertainty is not None else DEFAULT_UNCERTAINTY_S
    return {
        "source_id": source_id,
        "camera_id": camera_id,
        "content_hash": _text(_get(raw, "content_hash")),
        "independence_group_id": _text(_get(raw, "independence_group_id")),
        "duplicate_of": _text(_get(raw, "duplicate_of")) or None,
        "alignment": alignment,
        "uncertainty_s": max(0.0, float(uncertainty)),
        "clock_offset_s": offset,
        "media_start_wall_time": _parse_wall(_get(raw, "media_start_wall_time")),
        "camera_fallback": not _text(_get(raw, "camera_id")),
    }


def _wall_window(source: Mapping[str, Any], t_start: float | None,
                 t_end: float | None) -> tuple[str | None, str | None]:
    """本路秒 → 墙钟 ISO（shared/measured）；unknown 或缺拍摄时间 → (None, None)。"""
    if source["alignment"] == "unknown" or t_start is None or t_end is None:
        return None, None
    start_wall = source["media_start_wall_time"]
    if start_wall is None:
        return None, None
    offset = 0.0 if source["alignment"] == "shared" else float(source["clock_offset_s"] or 0.0)
    begin = start_wall + timedelta(seconds=float(t_start) + offset)
    finish = start_wall + timedelta(seconds=float(t_end) + offset)
    return _wall_iso(begin), _wall_iso(finish)


# ---------------------------------------------------------------------------
# 两轨输入 → 源事件
# ---------------------------------------------------------------------------

def _frame_ref(source: Mapping[str, Any], t_start: float | None, t_end: float | None,
               extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    ref = {
        "source_video_id": source["source_id"],
        "source_camera_id": source["camera_id"],
        "t_start": t_start,
        "t_end": t_end,
    }
    if extra:
        ref.update(extra)
    return ref


def _base_event(source: Mapping[str, Any], *, track: str, event_ref: str,
                subject_key: str, subject_key_kind: str, event_type: str,
                t_start: float | None, t_end: float | None) -> dict[str, Any]:
    wall_start, wall_end = _wall_window(source, t_start, t_end)
    return {
        "source_id": source["source_id"],
        "camera_id": source["camera_id"],
        "track": track,
        "event_ref": event_ref,
        "subject_key": subject_key,
        "subject_key_kind": subject_key_kind,
        "event_type": event_type,
        "t_start": t_start,
        "t_end": t_end,
        "wall_start": wall_start,
        "wall_end": wall_end,
        "alignment": source["alignment"],
        "uncertainty_s": source["uncertainty_s"],
        "measurement": None,
        "frames": [],
        "quotes": [],
        "claim_status": None,
        "track_id": "",
        "content_hash": source["content_hash"],
        "independence_group_id": source["independence_group_id"],
        "duplicate_of": source["duplicate_of"],
        "child_investigation_id": "",
    }


def _zone_ledger_events(artifact: Mapping[str, Any], source: Mapping[str, Any],
                        zone_aliases: Mapping[str, Any]) -> list[dict[str, Any]]:
    payload = artifact.get("payload") or {}
    event_type = _text(artifact.get("event_type")) or _DEFAULT_EVENT_TYPES["zone_ledger"]
    tile_grid = int(_num(artifact.get("tile_grid"), 6) or 6)
    events: list[dict[str, Any]] = []
    for row in payload.get("events") or ():
        if not isinstance(row, Mapping):
            continue
        t_enter = _num(row.get("t_enter"))
        t_exit = _num(row.get("t_exit"))
        if t_enter is None or t_exit is None:
            continue
        zone = _text(row.get("zone")) or "default"
        # zone 注册映射：共享 zone 键的机位间可比（data-model §3）；缺映射用原键。
        subject_key = _text(zone_aliases.get(f"{source['camera_id']}:{zone}")) or zone
        raw_id = _text(row.get("event_id")) or f"{zone}_{row.get('track_id')}_{len(events) + 1}"
        track_id = _text(row.get("track_id"))
        event = _base_event(
            source, track="measurement",
            event_ref=f"{source['camera_id']}:{raw_id}",  # ledger event_id 无源前缀，补 camera_id
            subject_key=subject_key, subject_key_kind="zone_region",
            event_type=event_type, t_start=t_enter, t_end=t_exit,
        )
        event["track_id"] = track_id
        event["measurement"] = {
            "kind": "zone_ledger",
            "event_id": raw_id,
            "zone": zone,
            "track_id": track_id,
            "dwell_s": _num(row.get("dwell_s"), round(t_exit - t_enter, 3)),
            "max_h_px": _num(row.get("max_h_px")),
            "max_conf": _num(row.get("max_conf")),
            "train_state": _text(row.get("train_state")),
            "tile_grid": tile_grid,
        }
        event["frames"] = [_frame_ref(source, t_enter, t_exit, {
            "kind": "zone_event_interval",
            "track_id": track_id,
            "crop": _text(row.get("crop")) or None,
            "context_frame": _text(row.get("context_frame")) or None,
        })]
        events.append(event)
    return events


def _station_scan_events(artifact: Mapping[str, Any], source: Mapping[str, Any]) -> list[dict[str, Any]]:
    """station bins → 本机位拥挤段（track_local：分级是本机位分位数，跨机位不可比）。

    红线（R5）：occupancy 是估计值、不求和；level 只相对本机位分布。复核窗口
    （windows）带模型原话时作为语义轨佐证并入同段（同媒体 → 非独立佐证）。
    """
    payload = artifact.get("payload") or {}
    event_type = _text(artifact.get("event_type")) or _DEFAULT_EVENT_TYPES["station_scan"]
    tile_grid = int(_num(artifact.get("tile_grid"), 1) or 1)
    level_basis = _text(artifact.get("level_basis")) or "per-camera percentiles (p40/p85/p97)"
    subject_key = _text(payload.get("station_key")) or f"station:{source['camera_id']}"
    bins = [b for b in (payload.get("bins") or ()) if isinstance(b, Mapping)]
    bins.sort(key=lambda b: (_num(b.get("t_s"), 0.0) or 0.0, _num(b.get("t_end"), 0.0) or 0.0))
    windows = [w for w in (payload.get("windows") or ()) if isinstance(w, Mapping)]

    episodes: list[tuple[float, float, list[Mapping[str, Any]]]] = []
    current: list[Mapping[str, Any]] = []
    for bin_row in bins:
        if _text(bin_row.get("level")) in _BUSY_LEVELS:
            current.append(bin_row)
        elif current:
            episodes.append((_num(current[0].get("t_s"), 0.0) or 0.0,
                             _num(current[-1].get("t_end"), 0.0) or 0.0, current))
            current = []
    if current:
        episodes.append((_num(current[0].get("t_s"), 0.0) or 0.0,
                         _num(current[-1].get("t_end"), 0.0) or 0.0, current))

    events: list[dict[str, Any]] = []
    for index, (t_start, t_end, rows) in enumerate(episodes, 1):
        event = _base_event(
            source, track="measurement",
            event_ref=f"{source['camera_id']}:station_episode_{index}",
            subject_key=subject_key, subject_key_kind="track_local",
            event_type=event_type, t_start=t_start, t_end=t_end,
        )
        occ_peaks = [int(_num(r.get("occ_peak"), 0) or 0) for r in rows]
        occ_means = [_num(r.get("occ_mean"), 0.0) or 0.0 for r in rows]
        event["measurement"] = {
            "kind": "station_scan",
            "episode": index,
            "occ_peak": max(occ_peaks) if occ_peaks else 0,
            "occ_mean": round(sum(occ_means) / len(occ_means), 3) if occ_means else 0.0,
            "levels": [_text(r.get("level")) for r in rows],
            "level_basis": level_basis,
            "tile_grid": tile_grid,
            "percentiles": payload.get("percentiles") or {},
            "occupancy_semantics": _text(payload.get("occupancy_semantics")) or "estimated_person_boxes_in_frame",
            "bin_count": len(rows),
        }
        event["frames"] = [_frame_ref(source, t_start, t_end, {"kind": "station_bin_interval", "bin_count": len(rows)})]
        events.append(event)
        # 复核窗口（有原话才成语义佐证；unsure/unreviewed 保持未复核态）。
        for window in windows:
            w_start = _num(window.get("t_s"))
            w_end = _num(window.get("t_end"))
            quote = _text(window.get("quote"))
            if w_start is None or w_end is None or not quote:
                continue
            if w_start > t_end or w_end < t_start:
                continue
            verdict = _text(window.get("verdict")) or "unreviewed"
            semantic = _base_event(
                source, track="semantic",
                event_ref=f"{source['camera_id']}:station_window_{w_start}_{w_end}",
                subject_key=subject_key, subject_key_kind="track_local",
                event_type=event_type, t_start=w_start, t_end=w_end,
            )
            semantic["quotes"] = [quote]
            semantic["claim_status"] = "unreviewed" if verdict in {"unreviewed", "unsure"} else "suspected"
            semantic["frames"] = [_frame_ref(source, w_start, w_end, {"kind": "station_review_window"})]
            semantic["measurement"] = {"kind": "station_review", "verdict": verdict,
                                       "occ_before": _num(window.get("occ_before")),
                                       "occ_after": _num(window.get("occ_after"))}
            events.append(semantic)
    return events


def _run_log_events(artifact: Mapping[str, Any], source: Mapping[str, Any]) -> list[dict[str, Any]]:
    payload = artifact.get("payload") or {}
    events: list[dict[str, Any]] = []
    for index, row in enumerate(payload.get("events") or (), 1):
        if not isinstance(row, Mapping):
            continue
        event_type = _text(row.get("event_type"))
        subject_key = _text(row.get("subject_key"))
        t_start = _num(row.get("t_start"))
        t_end = _num(row.get("t_end"))
        if not event_type or not subject_key or t_start is None or t_end is None:
            continue
        kind = _text(row.get("subject_key_kind"))
        if kind not in _SUBJECT_KEY_KINDS:
            kind = "track_local"
        raw_id = _text(row.get("event_id")) or f"runlog_{index}"
        event = _base_event(
            source, track="measurement", event_ref=f"{source['camera_id']}:{raw_id}",
            subject_key=subject_key, subject_key_kind=kind,
            event_type=event_type, t_start=t_start, t_end=t_end,
        )
        measurement = row.get("measurement")
        event["measurement"] = dict(measurement) if isinstance(measurement, Mapping) else {"kind": "run_log_summary"}
        event["frames"] = [_frame_ref(source, t_start, t_end, {"kind": "run_log_interval"})]
        event["quotes"] = [_text(q) for q in (row.get("quotes") or ()) if _text(q)]
        events.append(event)
    return events


def _measurement_events(inputs: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]],
                        zone_aliases: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    declarations: list[dict[str, Any]] = []
    for artifact in inputs.get("measurement_track") or ():
        if not isinstance(artifact, Mapping):
            continue
        source = sources.get(_text(artifact.get("source_id")))
        if source is None:
            continue
        kind = _text(artifact.get("kind"))
        if kind == "zone_ledger":
            events.extend(_zone_ledger_events(artifact, source, zone_aliases))
        elif kind == "station_scan":
            events.extend(_station_scan_events(artifact, source))
        elif kind == "run_log_summary":
            events.extend(_run_log_events(artifact, source))
        else:
            continue
        declarations.append({
            "source_id": source["source_id"],
            "camera_id": source["camera_id"],
            "kind": kind,
            "tile_grid": int(_num(artifact.get("tile_grid"), 1 if kind == "station_scan" else 6) or 0),
            "level_basis": _text(artifact.get("level_basis")) or (
                "per-camera percentiles (p40/p85/p97)" if kind == "station_scan" else ""),
        })
    return events, declarations


def _semantic_events(inputs: Mapping[str, Any],
                     sources: Mapping[str, Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    events: list[dict[str, Any]] = []
    unsupported: list[str] = []
    for view in inputs.get("semantic_track") or ():
        if not isinstance(view, Mapping):
            continue
        source = sources.get(_text(view.get("source_id")))
        if source is None:
            continue
        child_id = _text(view.get("child_investigation_id"))
        for claim in view.get("claims") or ():
            if not isinstance(claim, Mapping):
                continue
            claim_id = _text(claim.get("claim_id"))
            event_type = _text(claim.get("event_type"))
            if not claim_id or not event_type:
                continue
            status = _text(claim.get("status"))
            if status not in _STATUSES:
                status = "unreviewed"
            subject_key = _text(claim.get("subject_key")) or claim_id
            kind = _text(claim.get("subject_key_kind"))
            if kind not in _SUBJECT_KEY_KINDS:
                kind = "track_local"
            window = claim.get("window") if isinstance(claim.get("window"), Mapping) else {}
            t_start = _num(claim.get("t_start"), _num(window.get("t_start")))
            t_end = _num(claim.get("t_end"), _num(window.get("t_end")))
            event = _base_event(
                source, track="semantic", event_ref=claim_id,
                subject_key=subject_key, subject_key_kind=kind,
                event_type=event_type, t_start=t_start, t_end=t_end,
            )
            event["claim_status"] = status
            event["child_investigation_id"] = child_id
            event["track_id"] = _text(claim.get("track_id")) or subject_key
            quotes = claim.get("model_quotes") or claim.get("quotes") or ()
            if isinstance(quotes, str):
                quotes = [quotes]
            event["quotes"] = [_text(q) for q in quotes if _text(q)]
            if _text(claim.get("quote")):
                event["quotes"].append(_text(claim.get("quote")))
            measurement = claim.get("measurement")
            event["measurement"] = dict(measurement) if isinstance(measurement, Mapping) and measurement else None
            frames = claim.get("frames") or claim.get("evidence_frames") or ()
            normalized_frames: list[dict[str, Any]] = []
            for frame in frames:
                if not isinstance(frame, Mapping):
                    continue
                ref = dict(frame)
                ref.setdefault("source_video_id", source["source_id"])
                ref.setdefault("source_camera_id", source["camera_id"])
                ref.setdefault("t_start", t_start)
                ref.setdefault("t_end", t_end)
                normalized_frames.append(ref)
            if not normalized_frames and t_start is not None and t_end is not None:
                normalized_frames = [_frame_ref(source, t_start, t_end, {"kind": "claim_window"})]
            event["frames"] = normalized_frames
            # 无原话且无测量的 claim 不构成可核验佐证（宪法 I）：排除并显式声明，
            # 不得凭裸断言抬高独立佐证计数、绕过 confirmed 证据门。
            if not event["quotes"] and not event["measurement"]:
                unsupported.append(claim_id)
                continue
            events.append(event)
    return events, unsupported


# ---------------------------------------------------------------------------
# 机位内去重（017 FR-017）
# ---------------------------------------------------------------------------

def _local_overlap(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    if a["t_start"] is None or a["t_end"] is None or b["t_start"] is None or b["t_end"] is None:
        return False
    return a["t_start"] < b["t_end"] and b["t_start"] < a["t_end"]


def _merge_camera_events(members: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    ordered = sorted(members, key=lambda m: (m["t_start"] if m["t_start"] is not None else 0.0,
                                             m["event_ref"], m["track"]))
    first = ordered[0]
    starts = [m["t_start"] for m in ordered if m["t_start"] is not None]
    ends = [m["t_end"] for m in ordered if m["t_end"] is not None]
    alignments = {m["alignment"] for m in ordered}
    alignment = "unknown" if "unknown" in alignments else ("measured" if "measured" in alignments else "shared")
    wall_starts = [m["wall_start"] for m in ordered if m["wall_start"]]
    wall_ends = [m["wall_end"] for m in ordered if m["wall_end"]]
    kinds = {m["subject_key_kind"] for m in ordered}
    kind = "zone_region" if "zone_region" in kinds else (
        "appearance_candidate" if "appearance_candidate" in kinds else "track_local")
    frames: list[dict[str, Any]] = []
    seen_frames: set[str] = set()
    quotes: list[str] = []
    measurements: list[dict[str, Any]] = []
    for member in ordered:
        for frame in member["frames"]:
            key = _canonical(frame)
            if key not in seen_frames:
                seen_frames.add(key)
                frames.append(dict(frame))
        for quote in member["quotes"]:
            if quote not in quotes:
                quotes.append(quote)
        if member["measurement"]:
            measurements.append({
                "source_id": member["source_id"],
                "camera_id": member["camera_id"],
                "track": member["track"],
                "event_ref": member["event_ref"],
                "values": dict(member["measurement"]),
            })
    return {
        "camera_id": first["camera_id"],
        "subject_key": first["subject_key"],
        "subject_key_kind": kind,
        "event_type": first["event_type"],
        "t_start": min(starts) if starts else None,
        "t_end": max(ends) if ends else None,
        "wall_start": min(wall_starts) if wall_starts and alignment != "unknown" else None,
        "wall_end": max(wall_ends) if wall_ends and alignment != "unknown" else None,
        "alignment": alignment,
        "uncertainty_s": max(m["uncertainty_s"] for m in ordered),
        "members": [dict(m) for m in ordered],
        "frames": frames,
        "quotes": quotes,
        # 测量值按源并列：跨机位 occupancy 不求和、level 不比较（R5 红线）。
        "measurement": {"per_source": measurements, "aggregation": "none_cross_camera"} if measurements else None,
    }


def _dedupe_within_camera(events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for event in events:
        key = (event["camera_id"], event["subject_key"], event["event_type"])
        groups.setdefault(key, []).append(dict(event))
    camera_events: list[dict[str, Any]] = []
    for key in sorted(groups):
        members = sorted(groups[key], key=lambda m: (m["t_start"] if m["t_start"] is not None else 0.0,
                                                     m["event_ref"], m["track"]))
        clusters: list[list[dict[str, Any]]] = []
        for member in members:
            placed = False
            for cluster in clusters:
                if any(_local_overlap(member, other) for other in cluster):
                    cluster.append(member)
                    placed = True
                    break
            if not placed:
                clusters.append([member])
        camera_events.extend(_merge_camera_events(cluster) for cluster in clusters)
    camera_events.sort(key=lambda e: (e["subject_key"], e["event_type"],
                                      e["wall_start"] or "", e["camera_id"],
                                      e["members"][0]["event_ref"]))
    return camera_events


# ---------------------------------------------------------------------------
# 跨源候选（复用 033 reid_candidates；恒候选非身份）
# ---------------------------------------------------------------------------

def _clock_offsets(sources: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """appearance 局部秒的 from→to 偏移：off_from - off_to（墙钟一致式推导）。"""
    offsets: dict[str, Any] = {}
    cams = sorted({s["camera_id"] for s in sources.values()})
    for left in cams:
        for right in cams:
            if left == right:
                continue
            src_a = next(s for s in sources.values() if s["camera_id"] == left)
            src_b = next(s for s in sources.values() if s["camera_id"] == right)
            if src_a["alignment"] == "unknown" or src_b["alignment"] == "unknown":
                continue
            off_a = 0.0 if src_a["alignment"] == "shared" else float(src_a["clock_offset_s"] or 0.0)
            off_b = 0.0 if src_b["alignment"] == "shared" else float(src_b["clock_offset_s"] or 0.0)
            uncertainty = (src_a["uncertainty_s"] + src_b["uncertainty_s"]) * 1000.0
            offsets[f"{left}->{right}"] = measured_offset(
                0.0, (off_a - off_b) * 1000.0, confidence=0.8,
                window_ms=max(uncertainty, 1.0), basis=("region_fusion_wall_projection",))
    return offsets


def _cross_source_candidates(inputs: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]],
                             topology: CameraTopology | None) -> tuple[list[dict[str, Any]], set[frozenset]]:
    appearances = inputs.get("appearances") or ()
    if not appearances:
        return [], set()
    result = reid_candidates(appearances, topology=topology, offsets=_clock_offsets(sources))
    candidates: list[dict[str, Any]] = []
    links: set[frozenset] = set()

    def _project(pair: Mapping[str, Any], *, similarity: float | None,
                 verdict: str, skipped_reason: str | None) -> dict[str, Any]:
        left = pair.get("from") or {}
        right = pair.get("to") or {}
        row: dict[str, Any] = {
            "score_kind": "cosine_similarity",
            "candidate_only": True,
            "identity_claim": False,
            "requires_human_review": True,
            "calibrated": False,
            "reachability_verdict": verdict if verdict in _VERDICTS else "unknown",
            "skipped_reason": skipped_reason,
        }
        if isinstance(left, Mapping) and left.get("camera_id"):
            row["from_camera"] = left["camera_id"]
            row["from_track_id"] = _text(left.get("track_id"))
        if isinstance(right, Mapping) and right.get("camera_id"):
            row["to_camera"] = right["camera_id"]
            row["to_track_id"] = _text(right.get("track_id"))
        if similarity is not None:
            row["similarity"] = similarity
        return row

    for cand in result.get("candidates") or ():
        verdict = ((cand.get("reachability") or {}).get("verdict")) or "unknown"
        candidates.append(_project(cand, similarity=cand.get("similarity"), verdict=verdict, skipped_reason=None))
        links.add(frozenset({(cand["from"]["camera_id"], cand["from"]["track_id"]),
                             (cand["to"]["camera_id"], cand["to"]["track_id"])}))
    for excluded in result.get("excluded") or ():
        pair = excluded.get("pair") or [{}, {}]
        candidates.append(_project({"from": pair[0], "to": pair[1]}, similarity=excluded.get("similarity"),
                                   verdict="rejected", skipped_reason=None))
    for skipped in result.get("skipped") or ():
        pair = skipped.get("pair")
        reason = _text(skipped.get("reason_code"))
        mapped = {"missing_embedding": "embedding_unusable"}.get(reason, reason)
        if mapped not in {"embedding_unusable", "below_similarity_floor", "no_appearance_embeddings"}:
            mapped = "embedding_unusable"
        if isinstance(pair, list) and len(pair) == 2:
            candidates.append(_project({"from": pair[0], "to": pair[1]}, similarity=skipped.get("similarity"),
                                       verdict="unknown", skipped_reason=mapped))
        else:
            candidates.append(_project({}, similarity=None, verdict="unknown", skipped_reason=mapped))
    if not result.get("available") and not candidates:
        candidates.append(_project({}, similarity=None, verdict="unknown",
                                   skipped_reason="no_appearance_embeddings"))
    # 确定性序（相似度降序 + 机位/轨迹键），与输入排列无关。
    candidates.sort(key=lambda c: (-(c.get("similarity") if c.get("skipped_reason") is None else -1.0),
                                   c.get("from_camera") or "", c.get("to_camera") or "",
                                   c.get("from_track_id") or "", c.get("to_track_id") or "",
                                   c.get("skipped_reason") or ""))
    return candidates, links


# ---------------------------------------------------------------------------
# 拓扑门控 + 跨机位聚类
# ---------------------------------------------------------------------------

def _pair_reachability(topology: CameraTopology | None, a: Mapping[str, Any],
                       b: Mapping[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """双向评估（墙钟已对齐 → 残差偏移 0 + 两源不确定度之和）；任一 rejected → rejected。"""
    if topology is None:
        return "unknown", []
    start_a, start_b = _epoch(a["wall_start"]), _epoch(b["wall_start"])
    if start_a is None or start_b is None:
        return "unknown", []
    uncertainty_ms = (a["uncertainty_s"] + b["uncertainty_s"]) * 1000.0
    residual = measured_offset(0.0, 0.0, confidence=0.8, window_ms=max(uncertainty_ms, 0.0),
                               basis=("region_fusion_wall_aligned",))
    traces: list[dict[str, Any]] = []
    verdicts: list[str] = []
    for left, right, t_left, t_right in ((a, b, start_a, start_b), (b, a, start_b, start_a)):
        verdict = topology.reachability(left["camera_id"], right["camera_id"],
                                        t_from_s=t_left, t_to_s=t_right, offset=residual)
        verdicts.append(verdict["verdict"])
        traces.append({
            "from_camera": left["camera_id"], "to_camera": right["camera_id"],
            "verdict": verdict["verdict"], "reason_code": verdict.get("reason_code"),
            "trace": list(verdict.get("trace") or ()),
        })
    if "rejected" in verdicts:
        return "rejected", traces
    if "possible" in verdicts:
        return "possible", traces
    return "unknown", traces


def _wall_overlap(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """对齐感知墙钟重叠：按各源不确定度扩窗后区间相交。"""
    a_start, a_end = _epoch(a["wall_start"]), _epoch(a["wall_end"])
    b_start, b_end = _epoch(b["wall_start"]), _epoch(b["wall_end"])
    if a_start is None or a_end is None or b_start is None or b_end is None:
        return False
    return (a_start - a["uncertainty_s"] <= b_end + b["uncertainty_s"]
            and b_start - b["uncertainty_s"] <= a_end + a["uncertainty_s"])


def _comparable(a: Mapping[str, Any], b: Mapping[str, Any], links: set[frozenset]) -> bool:
    if a["camera_id"] == b["camera_id"]:
        return True
    kind_a, kind_b = a["subject_key_kind"], b["subject_key_kind"]
    if kind_a == "zone_region" or kind_b == "zone_region":
        return True  # 共享 zone 注册键（同键即同 zone；别名映射在输入侧完成）
    if kind_a == "appearance_candidate" or kind_b == "appearance_candidate":
        return True  # 候选级可比（合并后恒候选态，禁身份结论）
    # track_local：仅机位内可比；跨源需 appearance_candidate 链接（data-model §3）。
    for member_a in a["members"]:
        for member_b in b["members"]:
            if not member_a["track_id"] or not member_b["track_id"]:
                continue
            link = frozenset({(a["camera_id"], member_a["track_id"]),
                              (b["camera_id"], member_b["track_id"])})
            if link in links:
                return True
    return False


def _cluster_verdict(members: Sequence[Mapping[str, Any]], topology: CameraTopology | None,
                     traces: list[dict[str, Any]]) -> str:
    verdict = "unknown"
    for i in range(len(members)):
        for j in range(i + 1, len(members)):
            if members[i]["camera_id"] == members[j]["camera_id"]:
                continue
            pair_verdict, pair_traces = _pair_reachability(topology, members[i], members[j])
            traces.extend(pair_traces)
            if pair_verdict == "rejected":
                return "rejected"
            if pair_verdict == "possible":
                verdict = "possible"
    return verdict


def _cross_camera_clusters(camera_events: Sequence[Mapping[str, Any]],
                           topology: CameraTopology | None, links: set[frozenset],
                           ) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]], list[dict[str, Any]]]:
    """贪心聚类（确定性序）：键匹配 + 可比 + 墙钟重叠 + 拓扑非 rejected 才合并。

    返回 (clusters, reachability_traces, kept_independent_pairs)。
    """
    traces: list[dict[str, Any]] = []
    independent_pairs: list[dict[str, Any]] = []
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for event in camera_events:
        groups.setdefault((event["subject_key"], event["event_type"]), []).append(event)
    clusters: list[list[dict[str, Any]]] = []
    for key in sorted(groups):
        members = groups[key]
        local_clusters: list[list[dict[str, Any]]] = []
        for event in members:
            placed = False
            for cluster in local_clusters:
                if not all(_comparable(event, other, links) for other in cluster):
                    continue
                if not all(other["wall_start"] and other["wall_end"] for other in cluster):
                    continue
                if not event["wall_start"] or not event["wall_end"]:
                    continue
                if not all(_wall_overlap(event, other) for other in cluster):
                    continue
                trial = [*cluster, event]
                verdict = _cluster_verdict(trial, topology, traces)
                if verdict == "rejected":
                    continue
                cluster.append(event)
                placed = True
                break
            if not placed:
                local_clusters.append([event])
                # 记录"键匹配但未合并"的源对（rejected / 未知对齐 / 无墙钟重叠），供局限声明。
                for other in members:
                    if other is event or other["camera_id"] == event["camera_id"]:
                        continue
                    if not _comparable(event, other, links):
                        continue
                    pair_verdict, pair_traces = _pair_reachability(topology, event, other)
                    traces.extend(pair_traces)
                    reason = "reachability_rejected" if pair_verdict == "rejected" else (
                        "alignment_unknown" if (event["alignment"] == "unknown" or other["alignment"] == "unknown")
                        else "no_wall_overlap")
                    independent_pairs.append({
                        "a_camera": event["camera_id"], "b_camera": other["camera_id"],
                        "a_ref": event["members"][0]["event_ref"], "b_ref": other["members"][0]["event_ref"],
                        "reason": reason, "reachability_verdict": pair_verdict,
                    })
        clusters.extend(local_clusters)
    return clusters, traces, independent_pairs


# ---------------------------------------------------------------------------
# 独立性计数 + 证据门 + 融合事件组装
# ---------------------------------------------------------------------------

def _corroborations(cluster: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    members = sorted((m for event in cluster for m in event["members"]),
                     key=lambda m: (m["source_id"], m["event_ref"], m["track"]))
    source_ids = {m["source_id"] for m in members}
    seen_sources: set[str] = set()
    seen_hashes: set[str] = set()
    seen_groups: set[str] = set()
    rows: list[dict[str, Any]] = []
    independent_count = 0
    for member in members:
        content_hash = member["content_hash"]
        group = member["independence_group_id"] or content_hash or member["source_id"]
        reason: str | None = None
        if member["source_id"] in seen_sources:
            reason = "same_group"  # 同源两轨（测量+语义）：同一独立组，非独立佐证。
        elif member["duplicate_of"] and member["duplicate_of"] in source_ids:
            reason = "duplicate_of"
        elif content_hash and content_hash in seen_hashes:
            reason = "duplicate_of"
        elif group in seen_groups:
            reason = "same_group"
        independent = reason is None
        if independent:
            independent_count += 1
            if content_hash:
                seen_hashes.add(content_hash)
            seen_groups.add(group)
        seen_sources.add(member["source_id"])
        rows.append({
            "source_video_id": member["source_id"],
            "source_camera_id": member["camera_id"],
            "source_event_ref": member["event_ref"],
            "track": member["track"],
            "independent": independent,
            "independence_group_id": member["independence_group_id"],
            "content_hash": content_hash,
            "non_independent_reason": reason,
        })
    return rows, independent_count


def _status_gate(cluster: Sequence[Mapping[str, Any]], *, triplet_ok: bool,
                 independent_count: int, alignment: str, kind: str) -> str:
    semantic = [m for event in cluster for m in event["members"] if m["track"] == "semantic"]
    has_measurement = any(event["measurement"] for event in cluster)
    quotes = [q for event in cluster for q in event["quotes"]]
    if not semantic:
        return "unreviewed"  # 仅测量轨：测量层不得输出语义结论（宪法 III），保持未复核。
    if all(m["claim_status"] == "unreviewed" for m in semantic):
        return "unreviewed"
    if (triplet_ok and quotes and (has_measurement or independent_count >= 2)
            and alignment != "unknown" and kind != "appearance_candidate"):
        return "confirmed"
    return "suspected"


def _fused_event_id(cluster: Sequence[Mapping[str, Any]], wall_start: str | None,
                    wall_end: str | None) -> str:
    payload = {
        "subject_key": cluster[0]["subject_key"],
        "event_type": cluster[0]["event_type"],
        "camera_ids": sorted({e["camera_id"] for e in cluster}),
        "refs": sorted(m["event_ref"] for e in cluster for m in e["members"]),
        "wall_start": wall_start,
        "wall_end": wall_end,
    }
    return "fevt_" + hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()[:16]


def _assemble_fused(cluster: Sequence[Mapping[str, Any]], *, investigation_id: str,
                    group_id: str, reachability_verdict: str) -> tuple[dict[str, Any], list[str], list[str]]:
    first = cluster[0]
    alignments = {e["alignment"] for e in cluster}
    alignment = "unknown" if "unknown" in alignments else ("measured" if "measured" in alignments else "shared")
    wall_starts = [e["wall_start"] for e in cluster if e["wall_start"]]
    wall_ends = [e["wall_end"] for e in cluster if e["wall_end"]]
    wall_start = min(wall_starts) if wall_starts and alignment != "unknown" else None
    wall_end = max(wall_ends) if wall_ends and alignment != "unknown" else None
    kinds = {e["subject_key_kind"] for e in cluster}
    linked = any(a["camera_id"] != b["camera_id"] and a["subject_key_kind"] == "track_local"
                 and b["subject_key_kind"] == "track_local" for a in cluster for b in cluster)
    kind = "zone_region" if "zone_region" in kinds else (
        "appearance_candidate" if ("appearance_candidate" in kinds or linked) else "track_local")

    corroborations, independent_count = _corroborations(cluster)
    frames: list[dict[str, Any]] = []
    seen: set[str] = set()
    quotes: list[str] = []
    per_source: list[dict[str, Any]] = []
    for event in cluster:
        for frame in event["frames"]:
            key = _canonical(frame)
            if key not in seen:
                seen.add(key)
                frames.append(dict(frame))
        for quote in event["quotes"]:
            if quote not in quotes:
                quotes.append(quote)
        if event["measurement"]:
            per_source.extend(event["measurement"]["per_source"])
    measurement = {"per_source": per_source, "aggregation": "none_cross_camera"} if per_source else None
    evidence = {"frames": frames, "measurement": measurement, "model_quotes": quotes}
    triplet_ok = bool(frames) and bool(measurement) and bool(quotes)
    status = _status_gate(cluster, triplet_ok=triplet_ok, independent_count=independent_count,
                          alignment=alignment, kind=kind)
    body_eligible = bool(triplet_ok and status == "confirmed")
    fused_id = _fused_event_id(cluster, wall_start, wall_end)
    event_type = first["event_type"]
    subject_key = first["subject_key"]
    fused = {
        "fused_event_id": fused_id,
        "investigation_id": investigation_id,
        "group_id": group_id or None,
        "subject_key": subject_key,
        "subject_key_kind": kind,
        "event_type": event_type,
        "camera_ids": sorted({e["camera_id"] for e in cluster}),
        "wall_start": wall_start,
        "wall_end": wall_end,
        "alignment": alignment,
        "uncertainty_s": max(e["uncertainty_s"] for e in cluster),
        "status": status,
        "body_eligible": body_eligible,
        "evidence": evidence,
        "independent_corroboration_count": independent_count,
        "corroborations": corroborations,
        "reachability_verdict": reachability_verdict,
        "name_zh": t("region.fusion.event_name", "zh", type=event_type_name(event_type, "zh"), subject=subject_key),
        "name_en": t("region.fusion.event_name", "en", type=event_type_name(event_type, "en"), subject=subject_key),
        "version": 1,
        "stale": False,
    }
    limitations_zh: list[str] = []
    limitations_en: list[str] = []
    if not triplet_ok:
        limitations_zh.append(t("region.fusion.missing_triplet", "zh", ref=fused_id))
        limitations_en.append(t("region.fusion.missing_triplet", "en", ref=fused_id))
    if status == "unreviewed" and not any(m["track"] == "semantic" for e in cluster for m in e["members"]):
        limitations_zh.append(t("region.fusion.measurement_only", "zh", ref=fused_id))
        limitations_en.append(t("region.fusion.measurement_only", "en", ref=fused_id))
    if kind == "appearance_candidate":
        limitations_zh.append(t("region.declaration.candidate_only", "zh"))
        limitations_en.append(t("region.declaration.candidate_only", "en"))
    if alignment == "unknown":
        limitations_zh.append(t("region.declaration.unaligned", "zh"))
        limitations_en.append(t("region.declaration.unaligned", "en"))
    return fused, limitations_zh, limitations_en


# ---------------------------------------------------------------------------
# 主归约器
# ---------------------------------------------------------------------------

def fuse_region_events(inputs: dict, *, tenant_id: str, user_id: str, db: Any = None) -> dict:
    """确定性区域融合归约器（FR-020–025，零模型调用）。

    ``inputs``：``sources``（SourceSpec 列表/dict）+ ``measurement_track``（逐源
    artifact）+ ``semantic_track``（逐源有界 claim 视图）+ ``topology``（可选）+
    ``appearances``（可选，跨源候选）+ ``investigation_id``/``group_id``（可选）+
    ``zone_aliases``（可选，``"camera:zone"→共享键``）+ ``unsubmitted_sources``/
    ``source_failures``（可选，区域缺口）。

    返回 region-fusion.schema.json 的 ``output`` 段（fused_events /
    independent_events_kept / candidates / region_coverage_gaps / limitations_zh/en /
    model_calls=0 等）。``db=None`` 纯函数确定性；传 ``db`` 时经既有 repo 助手落 V35
    （双收窄），核心输出不变，仅追加 ``persistence`` 映射。
    """
    if int(inputs.get("model_calls", MODEL_CALLS) or 0) != MODEL_CALLS:
        raise ValueError("region_fusion_model_calls_must_be_zero")
    sources: dict[str, dict[str, Any]] = {}
    for raw in inputs.get("sources") or ():
        view = _source_view(raw)
        if view["source_id"]:
            sources[view["source_id"]] = view
    investigation_id = _text(inputs.get("investigation_id"))
    group_id = _text(inputs.get("group_id"))
    zone_aliases = inputs.get("zone_aliases") or {}

    topology_raw = inputs.get("topology")
    topology: CameraTopology | None
    if isinstance(topology_raw, CameraTopology):
        topology = topology_raw
    elif isinstance(topology_raw, Mapping):
        topology = CameraTopology(topology_raw.get("cameras") or (), topology_raw.get("edges") or ())
    else:
        topology = None

    measurement, declarations = _measurement_events(inputs, sources, zone_aliases)
    semantic, unsupported_claims = _semantic_events(inputs, sources)
    camera_events = _dedupe_within_camera([*measurement, *semantic])
    candidates, links = _cross_source_candidates(inputs, sources, topology)
    clusters, traces, independent_pairs = _cross_camera_clusters(camera_events, topology, links)
    # 审计轨迹/独立对去重（聚类试探与终态评估会重复计算同一源对）。
    unique_traces: list[dict[str, Any]] = []
    seen_traces: set[str] = set()
    for trace in traces:
        key = _canonical(trace)
        if key not in seen_traces:
            seen_traces.add(key)
            unique_traces.append(trace)
    traces = unique_traces
    unique_pairs: list[dict[str, Any]] = []
    seen_pairs: set[frozenset] = set()
    for pair in independent_pairs:
        key = frozenset({pair["a_ref"], pair["b_ref"]})
        if key not in seen_pairs:
            seen_pairs.add(key)
            unique_pairs.append(pair)
    independent_pairs = unique_pairs

    fused_events: list[dict[str, Any]] = []
    independent_kept: list[str] = []
    limitations_zh: list[str] = []
    limitations_en: list[str] = []
    per_event_limitations: dict[str, tuple[list[str], list[str]]] = {}
    for cluster in clusters:
        cameras = {e["camera_id"] for e in cluster}
        verdict = "unknown"
        if len(cameras) > 1:
            verdict = _cluster_verdict(cluster, topology, traces)
        fused, lim_zh, lim_en = _assemble_fused(
            cluster, investigation_id=investigation_id, group_id=group_id, reachability_verdict=verdict)
        fused_events.append(fused)
        per_event_limitations[fused["fused_event_id"]] = (lim_zh, lim_en)
        limitations_zh.extend(lim_zh)
        limitations_en.extend(lim_en)
        if len(cameras) == 1:
            independent_kept.append(cluster[0]["members"][0]["event_ref"])

    # 全局局限声明（去重、确定性序）。
    def _declare(key: str, **fmt: Any) -> None:
        zh, en = t(key, "zh", **fmt), t(key, "en", **fmt)
        if zh not in limitations_zh:
            limitations_zh.append(zh)
        if en not in limitations_en:
            limitations_en.append(en)

    if any(not row["independent"] for event in fused_events for row in event["corroborations"]):
        _declare("region.declaration.non_independent")
    if any(c.get("skipped_reason") is None for c in candidates):
        _declare("region.declaration.candidate_only")
    if any(s["alignment"] == "unknown" for s in sources.values()):
        _declare("region.declaration.unaligned")
    if topology is None or any(tr.get("reason_code") == "no_topology_edge" for tr in traces):
        _declare("region.declaration.no_topology")
    if any(d["kind"] == "station_scan" for d in declarations):
        _declare("region.declaration.measurement_estimate")
    for pair in independent_pairs:
        if pair["reason"] == "reachability_rejected":
            _declare("region.fusion.rejected_independent", a=pair["a_camera"], b=pair["b_camera"])
        elif pair["reason"] == "alignment_unknown":
            _declare("region.fusion.overlap_candidate_only", a=pair["a_camera"], b=pair["b_camera"])
    if any(s["camera_fallback"] for s in sources.values()):
        _declare("region.fusion.camera_fallback")
    for claim_id in unsupported_claims:
        _declare("region.fusion.claim_no_evidence", ref=claim_id)

    # 区域覆盖缺口：未提交源 / 子失败 / 无产物源。
    gaps: list[dict[str, Any]] = []
    for row in inputs.get("unsubmitted_sources") or ():
        if isinstance(row, Mapping):
            source_id = _text(row.get("source_id"))
            gaps.append({"source_id": source_id, "kind": "unsubmitted",
                         "reason_zh": t("region.fusion.unsubmitted", "zh", source=source_id),
                         "reason_en": t("region.fusion.unsubmitted", "en", source=source_id)})
    for row in inputs.get("source_failures") or ():
        if isinstance(row, Mapping):
            source_id = _text(row.get("source_id"))
            gap = {"source_id": source_id, "kind": "child_failed",
                   "reason_zh": _text(row.get("reason_zh")) or t("region.dossier.source_failed", "zh", source=source_id),
                   "reason_en": _text(row.get("reason_en")) or t("region.dossier.source_failed", "en", source=source_id)}
            if row.get("t_start") is not None:
                gap["t_start"] = _num(row.get("t_start"))
            if row.get("t_end") is not None:
                gap["t_end"] = _num(row.get("t_end"))
            gaps.append(gap)
    analyzed = {m["source_id"] for m in measurement} | {s["source_id"] for s in semantic}
    for source_id in sorted(sources):
        if source_id not in analyzed:
            gaps.append({"source_id": source_id, "camera_id": sources[source_id]["camera_id"],
                         "kind": "no_artifacts",
                         "reason_zh": t("region.fusion.no_artifacts", "zh", source=source_id),
                         "reason_en": t("region.fusion.no_artifacts", "en", source=source_id)})

    output: dict[str, Any] = {
        "fused_events": fused_events,
        "independent_events_kept": sorted(set(independent_kept)),
        "candidates": candidates,
        "region_coverage_gaps": gaps,
        "limitations_zh": limitations_zh,
        "limitations_en": limitations_en,
        "model_calls": MODEL_CALLS,
        "investigation_id": investigation_id,
        "group_id": group_id,
        "measurement_declarations": sorted(declarations, key=lambda d: (d["source_id"], d["kind"])),
        "source_alignments": [
            {"source_id": s["source_id"], "camera_id": s["camera_id"],
             "alignment": s["alignment"], "uncertainty_s": s["uncertainty_s"]}
            for s in sorted(sources.values(), key=lambda x: x["source_id"])
        ],
        "reachability_traces": traces,
    }
    if db is not None:
        output["persistence"] = _persist_fused_events(
            db, tenant_id=tenant_id, user_id=user_id, investigation_id=investigation_id,
            group_id=group_id, fused_events=fused_events, per_event_limitations=per_event_limitations)
    return output


def _persist_fused_events(db: Any, *, tenant_id: str, user_id: str, investigation_id: str,
                          group_id: str, fused_events: Sequence[Mapping[str, Any]],
                          per_event_limitations: Mapping[str, tuple[list[str], list[str]]]) -> dict[str, Any]:
    """经既有 repo 助手落 V35（双收窄）；不声明第二权威 Writer/RunStore。"""
    from ...platform import repo

    id_map: dict[str, str] = {}
    corroboration_count = 0
    for event in fused_events:
        lim_zh, lim_en = per_event_limitations.get(event["fused_event_id"], ([], []))
        evidence = event.get("evidence") or {}
        row = repo.create_fused_event(
            db, tenant_id=tenant_id, user_id=user_id,
            investigation_id=investigation_id or "",
            subject_key=event["subject_key"], subject_key_kind=event["subject_key_kind"],
            event_type=event["event_type"], camera_ids=event["camera_ids"],
            name_zh=event["name_zh"], name_en=event["name_en"], group_id=group_id,
            wall_start=event["wall_start"], wall_end=event["wall_end"],
            alignment=event["alignment"], uncertainty_s=event["uncertainty_s"],
            status=event["status"], body_eligible=event["body_eligible"],
            evidence_frames=evidence.get("frames") or [],
            evidence_measurement=evidence.get("measurement"),
            evidence_quotes=evidence.get("model_quotes") or [],
            independent_corroboration_count=event["independent_corroboration_count"],
            reachability_verdict=event["reachability_verdict"],
            limitations_zh="；".join(lim_zh), limitations_en="; ".join(lim_en),
        )
        db_id = row["fused_event_id"]
        id_map[event["fused_event_id"]] = db_id
        for corroboration in event.get("corroborations") or ():
            repo.add_event_corroboration(
                db, tenant_id=tenant_id, user_id=user_id, fused_event_id=db_id,
                source_video_id=corroboration["source_video_id"],
                source_event_ref=corroboration["source_event_ref"],
                track=corroboration["track"],
                source_camera_id=corroboration.get("source_camera_id") or "",
                independent=bool(corroboration["independent"]),
                independence_group_id=corroboration.get("independence_group_id") or "",
                content_hash=corroboration.get("content_hash") or "",
                non_independent_reason=corroboration.get("non_independent_reason"),
            )
            corroboration_count += 1
    return {"fused_event_id_map": id_map, "corroborations_written": corroboration_count}


# ---------------------------------------------------------------------------
# 区域案卷只读投影（T046）
# ---------------------------------------------------------------------------

def _cost_account(raw: Any) -> dict[str, Any]:
    """成本双账：未知维度保持 null，不以 0 冒充（FR-014）。"""
    account: dict[str, Any] = {}
    source = raw if isinstance(raw, Mapping) else {}
    for dim in _COST_DIMS:
        value = source.get(dim)
        account[dim] = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    balance = _text(source.get("balance_state"))
    account["balance_state"] = balance if balance in {"within_limit", "near_limit", "exhausted", "unknown"} else "unknown"
    return account


def _normalize_timeline(timeline: Any) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for entry in timeline or ():
        if not isinstance(entry, Mapping):
            continue
        alignment = _text(entry.get("alignment"))
        if alignment not in _ALIGNMENTS:
            alignment = "unknown"
        row = {
            "source_camera_id": _text(entry.get("source_camera_id")) or _text(entry.get("camera_id")),
            "alignment": alignment,
            "uncertainty_s": _num(entry.get("uncertainty_s"),
                                  DEFAULT_UNCERTAINTY_S if alignment == "unknown" else 0.0) or 0.0,
            "wall_start": entry.get("wall_start"),
            "wall_end": entry.get("wall_end"),
        }
        if entry.get("source_video_id"):
            row["source_video_id"] = _text(entry.get("source_video_id"))
        if entry.get("local_t_start") is not None:
            row["local_t_start"] = _num(entry.get("local_t_start"))
        if entry.get("local_t_end") is not None:
            row["local_t_end"] = _num(entry.get("local_t_end"))
        if alignment == "unknown":
            row["wall_start"] = None
            row["wall_end"] = None
            row["declaration_zh"] = t("region.declaration.unaligned", "zh")
            row["declaration_en"] = t("region.declaration.unaligned", "en")
        else:
            row["declaration_zh"] = _text(entry.get("declaration_zh")) or t(f"region.alignment.{alignment}", "zh")
            row["declaration_en"] = _text(entry.get("declaration_en")) or t(f"region.alignment.{alignment}", "en")
        rows.append(row)
    return rows


def build_region_dossier(fusion_result: Mapping[str, Any], timeline: Any, coverage: Any,
                         cost: Any, *, lang: str) -> dict:
    """区域案卷只读投影（region-dossier.schema.json；不建第二事实源）。

    ``timeline`` 由 US4 ``region_timeline`` 注入（本模块不实现时间线）；
    ``coverage`` 含逐源六分区覆盖/区域缺口/未解释时段；``cost`` 为父+每子双账。
    缺三元组事件移入 ``limitations.events_missing_triplet`` 不进正文；
    全子失败 → ``status=degraded`` + ``region.declaration.empty_timeline``。
    """
    if lang not in {"zh", "en"}:
        raise ValueError("lang must be 'zh' or 'en'")
    fused = list(fusion_result.get("fused_events") or ())
    body = [event for event in fused if event.get("body_eligible")]
    missing_triplet = [event["fused_event_id"] for event in fused if not _triplet_ok(event)]
    excluded_other = [event["fused_event_id"] for event in fused
                      if not event.get("body_eligible") and _triplet_ok(event)]

    limitations_zh = list(fusion_result.get("limitations_zh") or ())
    limitations_en = list(fusion_result.get("limitations_en") or ())
    for ref in missing_triplet:
        limitations_zh.append(t("region.fusion.missing_triplet", "zh", ref=ref))
        limitations_en.append(t("region.fusion.missing_triplet", "en", ref=ref))
    for ref in excluded_other:
        limitations_zh.append(t("region.dossier.not_confirmed", "zh", ref=ref))
        limitations_en.append(t("region.dossier.not_confirmed", "en", ref=ref))
    # 融合输出已含逐事件局限声明；案卷追加时去重（保序）。
    limitations_zh = list(dict.fromkeys(limitations_zh))
    limitations_en = list(dict.fromkeys(limitations_en))

    cov = coverage if isinstance(coverage, Mapping) else {}
    per_source: list[dict[str, Any]] = []
    for entry in cov.get("per_source") or ():
        if not isinstance(entry, Mapping):
            continue
        source_id = _text(entry.get("source_id"))
        status = _text(entry.get("status"))
        if status not in {"completed", "partial", "failed"}:
            status = "partial"
        row = {
            "source_id": source_id,
            "partitions": dict(entry.get("partitions") or {}),
            "status": status,
            "failure_declaration_zh": entry.get("failure_declaration_zh"),
            "failure_declaration_en": entry.get("failure_declaration_en"),
        }
        if status == "failed" and not row["failure_declaration_zh"]:
            row["failure_declaration_zh"] = t("region.dossier.source_failed", "zh", source=source_id)
            row["failure_declaration_en"] = t("region.dossier.source_failed", "en", source=source_id)
        per_source.append(row)
    region_gaps = [dict(g) for g in (cov.get("region_gaps") or ()) if isinstance(g, Mapping)]
    seen_gaps = {_canonical(g) for g in region_gaps}
    for gap in fusion_result.get("region_coverage_gaps") or ():
        key = _canonical(gap)
        if key not in seen_gaps:
            seen_gaps.add(key)
            region_gaps.append(dict(gap))
    unexplained = [dict(p) for p in (cov.get("unexplained_periods") or ()) if isinstance(p, Mapping)]

    timeline_rows = _normalize_timeline(timeline)
    cost_map = cost if isinstance(cost, Mapping) else {}
    children = []
    for child in cost_map.get("children") or ():
        if isinstance(child, Mapping):
            children.append({"source_id": _text(child.get("source_id")),
                             "account": _cost_account(child.get("account"))})
    cost_out = {"parent": _cost_account(cost_map.get("parent")), "children": children,
                "queue_wall_s": _num(cost_map.get("queue_wall_s"))}

    all_failed = bool(per_source) and all(row["status"] == "failed" for row in per_source)
    no_artifacts = not per_source and not fused and not timeline_rows
    if all_failed or no_artifacts:
        status = "degraded"
        empty_zh, empty_en = t("region.declaration.empty_timeline", "zh"), t("region.declaration.empty_timeline", "en")
        if empty_zh not in limitations_zh:
            limitations_zh.append(empty_zh)
        if empty_en not in limitations_en:
            limitations_en.append(empty_en)
    elif (region_gaps or unexplained or missing_triplet or excluded_other
          or any(row["status"] != "completed" for row in per_source) or limitations_zh):
        status = "partial"
    else:
        status = "answered"

    dossier: dict[str, Any] = {
        "investigation_id": _text(fusion_result.get("investigation_id")),
        "group_id": _text(fusion_result.get("group_id")) or None,
        "lang": lang,
        "schema_version": "region-dossier@1",
        "timeline": timeline_rows,
        "fused_events": body,
        "cross_source_candidates": list(fusion_result.get("candidates") or ()),
        "coverage": {"per_source": per_source, "region_gaps": region_gaps,
                     "unexplained_periods": unexplained,
                     # 058 P0-E：纯阴性观察（查过未发现异常）显式声明，不冒充融合事件也不静默丢弃。
                     "negative_findings": list(cov.get("negative_findings") or ())},
        "cost": cost_out,
        "limitations": {"zh": limitations_zh, "en": limitations_en,
                        "events_missing_triplet": missing_triplet},
        "status": status,
    }
    if fusion_result.get("trace_id"):
        dossier["trace_id"] = _text(fusion_result.get("trace_id"))
    revision = fusion_result.get("working_set_revision")
    if isinstance(revision, int) and not isinstance(revision, bool):
        dossier["working_set_revision"] = revision
    return dossier


__all__ = ["MODEL_CALLS", "build_region_dossier", "fuse_region_events"]
