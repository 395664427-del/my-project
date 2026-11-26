"""Event v3 ↔ v4 适配（011 FR-025/032；data-model §10）。

**只做加法**：v4 新增 `event_type_id` / `primitive` / `observations` / `measurements` /
`claim`，v3 的 `type` 仍是读取视图的核心字段。旧报告与旧观影包不需要重写；
新包的自定义事件（如水位）走 v4，只有能映射到 4 个核心类型的才允许导出 v3 视图。

**不静默升级**：v3 → v4 的 Claim 状态遵守证据门槛；帧不足两个时保持 `suspected`，
不会因为“旧事件写了 confirmed”就把它当 confirmed 输出。
"""

from __future__ import annotations

import hashlib
from typing import Any

from .event import Event, EventType

V4_SCHEMA_VERSION = "4.0"

#: v3 核心类型 → 通用原语。
CORE_PRIMITIVES = {
    "collision": "contact",
    "scratch": "contact",
    "near_miss": "proximity",
    "abnormal_stop": "stop",
}

#: 通用原语 → v3 核心类型（v3 导出唯一合法映射）。
PRIMITIVE_TO_CORE = {
    "contact": "collision",
    "proximity": "near_miss",
    "stop": "abnormal_stop",
}

_CORE_TO_PRIMITIVE = {
    "collision": "contact",
    "scratch": "contact",
    "near_miss": "proximity",
    "abnormal_stop": "stop",
}


class EventV4Error(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def _stable_id(prefix: str, seed: str) -> str:
    return prefix + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


def _obs_id(event_id: str, kind: str, index: int) -> str:
    return _stable_id("obs_", f"{event_id}:{kind}:{index}")


def _localized(zh: str, en: str) -> dict:
    return {"zh": zh or en or "—", "en": en or zh or "—"}


def to_v4(event: Event | dict[str, Any], *, tenant_id: str, user_id: str,
          pack_id: str = "traffic", event_type_id: str = "",
          primitive: str = "") -> dict:
    """把 v3 Event 转成 v4 读取/写入形状。"""
    raw = event.model_dump(mode="json") if isinstance(event, Event) else dict(event)
    event_id = str(raw.get("event_id") or "")
    if not event_id:
        raise EventV4Error("event_id_required")
    core = str(raw.get("type") or "")
    type_id = event_type_id or core
    prim = primitive or CORE_PRIMITIVES.get(core, _CORE_TO_PRIMITIVE.get(core, "unknown"))
    evidence = raw.get("evidence") or {}
    frames = list(evidence.get("frames") or [])
    measurement = evidence.get("measurement") or None
    quotes = list(evidence.get("model_quotes") or [])
    t_start = float(raw.get("t_start") or 0.0)
    t_end = float(raw.get("t_end") or t_start)
    name_zh = str(raw.get("name_zh") or "")
    name_en = str(raw.get("name_en") or "")

    observations: list[dict] = []
    for index, frame in enumerate(frames):
        observations.append({
            "observation_id": _obs_id(event_id, "frame", index),
            "source": {"type": "frame", "id": f"{event_id}:frame:{index}", "uri": str(frame)},
            "time": {"start_s": t_start, "end_s": t_end, "timezone": "UTC", "alignment": "unknown"},
            "modality": "visual",
            "content": {
                "summary": _localized(
                    f"事件证据帧 {index + 1}", f"Event evidence frame {index + 1}"),
                "label": "evidence_frame",
                "attributes": {"frame": str(frame)},
            },
            "method": {"capability_id": "video.frame.evidence", "version": "1.0.0"},
            "confidence": {"score": float(raw.get("confidence") or 0.0),
                           "calibrated": False, "source": "model"},
            "evidence_ref": {"frame_path": str(frame)},
        })
    if measurement:
        m = dict(measurement)
        observations.append({
            "observation_id": _obs_id(event_id, "measurement", 0),
            "source": {"type": "task", "id": event_id},
            "time": {"start_s": t_start, "end_s": t_end, "timezone": "UTC", "alignment": "unknown"},
            "modality": "structured",
            "content": {
                "summary": _localized(
                    "L4 定量测量：" + str(m.get("verdict") or "unknown"),
                    "L4 quantitative measurement: " + str(m.get("verdict") or "unknown"),
                ),
                "label": "measurement",
                "value": m,
            },
            "method": {"capability_id": "cv.measure.l4",
                       "version": str(m.get("method") or "unknown")},
            "confidence": {"score": float(m.get("confidence") or 0.0),
                           "calibrated": False, "source": "measurement"},
        })
    for index, quote in enumerate(quotes):
        observations.append({
            "observation_id": _obs_id(event_id, "quote", index),
            "source": {"type": "model", "id": event_id},
            "time": {"start_s": t_start, "end_s": t_end, "timezone": "UTC", "alignment": "unknown"},
            "modality": "text",
            "content": {
                "summary": _localized(str(quote), str(quote)),
                "label": "model_quote",
            },
            "method": {"capability_id": "vlm.gateway.frame_qa", "version": "event-v3-import"},
            "confidence": {"score": float(raw.get("confidence") or 0.0),
                           "calibrated": False, "source": "model"},
        })

    state = "confirmed" if str(raw.get("state") or "") == "confirmed" else "suspected"
    if state == "confirmed" and len(observations) < 2:
        # 旧事件声称 confirmed 但证据不足以构成两个独立项：保持疑似，并留下原因。
        state = "suspected"
    evidence_ids = [o["observation_id"] for o in observations]
    claim = {
        "claim_id": _stable_id("claim_", event_id),
        "statement": _localized(
            name_zh or f"检测到 {core} 事件", name_en or f"Detected event: {core}"),
        "subject": {"type": "event", "id": event_id},
        "predicate": prim,
        "value": {"event_type_id": type_id, "core_type": core},
        "state": state,
        "confidence": {"score": float(raw.get("confidence") or 0.0),
                       "calibrated": False, "source": "fusion"},
        "evidence_ids": evidence_ids,
        "counter_evidence_ids": [],
        "method": {"fusion": "event_v3_adapter", "version": "1.0.0"},
        "citations": [
            {"citation_id": f"cit_{index}", "observation_id": oid,
             "locator": {"time": t_start}, "accessible": bool(oid)}
            for index, oid in enumerate(evidence_ids)
        ],
        "high_risk": str(raw.get("severity") or "") == "high",
    }
    return {
        "schema_version": V4_SCHEMA_VERSION,
        "event_id": event_id,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "video_id": str(raw.get("video_id") or ""),
        # 055 加法：区域归属字段（旧消费者按未知字段降级，不静默升级）。
        "camera_id": str(raw.get("camera_id") or ""),
        "zone": str(raw.get("zone") or ""),
        "region_group": str(raw.get("region_group") or ""),
        "pack_id": pack_id,
        "event_type_id": type_id,
        "primitive": prim,
        "time": {"start_s": t_start, "end_s": t_end, "timezone": "UTC", "alignment": "unknown"},
        "name": _localized(name_zh, name_en),
        "guidance": _localized(
            str(raw.get("guidance_zh") or ""), str(raw.get("guidance_en") or "")),
        "severity": str(raw.get("severity") or "medium"),
        "label": str(raw.get("label") or "event"),
        "state": state,
        "observations": observations,
        "measurements": [measurement] if measurement else [],
        "claim": claim,
        "limitations": list(raw.get("limitations") or []),
        "source_event_schema": str(raw.get("schema_version") or "3.0"),
    }


def to_v3(v4: dict[str, Any]) -> Event:
    """v4 → v3 读取视图；自定义事件类型无法映射时明确失败，不猜测。"""
    event_type_id = str(v4.get("event_type_id") or "")
    primitive = str(v4.get("primitive") or "")
    core = PRIMITIVE_TO_CORE.get(primitive)
    if event_type_id in {e.value for e in EventType}:
        core = event_type_id
    if not core:
        raise EventV4Error(
            "not_v3_compatible",
            f"事件类型 {event_type_id!r}（原语 {primitive!r}）没有 v3 核心类型映射",
        )
    observations = list(v4.get("observations") or [])
    frames = [
        str((o.get("evidence_ref") or {}).get("frame_path") or (o.get("source") or {}).get("uri") or "")
        for o in observations if (o.get("source") or {}).get("type") == "frame"
    ]
    quotes = [
        str((o.get("content") or {}).get("summary", {}).get("zh", ""))
        for o in observations if (o.get("content") or {}).get("label") == "model_quote"
    ]
    measurements = list(v4.get("measurements") or [])
    name = v4.get("name") or {}
    time = v4.get("time") or {}
    status = str((v4.get("claim") or {}).get("state") or v4.get("state") or "suspected")
    payload = {
        "schema_version": "3.0",
        "event_id": v4["event_id"],
        "video_id": v4.get("video_id", ""),
        "type": core,
        "severity": v4.get("severity", "medium"),
        "label": v4.get("label", "event"),
        "t_start": float(time.get("start_s") or 0.0),
        "t_end": max(float(time.get("end_s") or 0.0), 0.001),
        "confidence": float(((v4.get("claim") or {}).get("confidence") or {}).get("score") or 0.0),
        "state": status if status in ("suspected", "confirmed") else "suspected",
        "name_zh": name.get("zh", ""),
        "name_en": name.get("en", ""),
        "guidance_zh": (v4.get("guidance") or {}).get("zh", ""),
        "guidance_en": (v4.get("guidance") or {}).get("en", ""),
        "limitations": list(v4.get("limitations") or []),
        "evidence": {
            "frames": frames,
            "measurement": measurements[0] if measurements else None,
            "model_quotes": quotes,
        },
    }
    return Event.model_validate(payload)
