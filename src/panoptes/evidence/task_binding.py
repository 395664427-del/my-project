"""任务完成时把 Event 绑成 Claim（012 T012）。

**为什么需要这一步**：011 已经定义了 Observation/Claim/Citation 与
`build_event_claim`，但生产路径从未调用它——`claim_ids` 永远是空列表，
报告页上的“证据链”只有卡片，没有可审计的 Claim。这里在任务落盘后补上绑定。

规则不变：
- 测量优先；`build_event_claim` 会在测量与口供冲突时保持“疑似”；
- 每帧一条 Observation（独立证据按帧/能力去重），测量单独一条；
- 幂等：Claim/Observation id 由任务与事件稳定派生，重复执行不会写两份。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from ..media.frames import frame_time_from_name
from ..models.event import Event
from ..models.evidence import Evidence
from ..platform.db import Database
from . import store as evidence_store
from .binder import build_event_claim
from .models import LocalizedText, Observation


def _stable_id(prefix: str, seed: str) -> str:
    return prefix + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]


def _summary_text(event: dict) -> LocalizedText:
    zh = str(event.get("observation_zh") or event.get("rationale") or
             event.get("name_zh") or "").strip()
    en = str(event.get("observation_en") or event.get("rationale") or
             event.get("name_en") or "").strip()
    if not zh and not en:
        return LocalizedText(zh="事件候选的证据帧", en="Evidence frame for a candidate event")
    return LocalizedText(zh=zh or en, en=en or zh)


def _resolve_frame(run_dir: Path | None, raw: str) -> Path | None:
    if not raw:
        return None
    candidate = Path(str(raw))
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None
    if run_dir is None:
        return None
    path = (run_dir / candidate).resolve()
    return path if path.is_file() else None


def _as_observation(row: dict) -> Observation:
    """把落库读模型还原成 Observation（`build_event_claim` 只接受模型对象）。"""
    return Observation.model_validate({
        "observation_id": row["observation_id"],
        "tenant_id": row["tenant_id"],
        "user_id": row["user_id"],
        "source": row["source"],
        "time": row["time"],
        "modality": row["modality"],
        "content": row["content"],
        "method": row["method"],
        "confidence": row["confidence"],
        "evidence_ref": row.get("evidence_ref") or None,
        "region": row.get("region") or None,
        "created_at": row["created_at"],
    })


def _existing(db: Database, tenant_id: str, user_id: str, obs_id: str) -> Observation | None:
    row = evidence_store.get_observation(db, tenant_id, user_id, obs_id)
    if not row:
        return None
    try:
        return _as_observation(row)
    except Exception:  # noqa: BLE001 - 坏记录不得阻断其它证据
        return None


def _event_observations(db: Database, *, tenant_id: str, user_id: str, task_id: str,
                        video_id: str, event: dict, run_dir: Path | None,
                        index: int) -> tuple[list[Observation], list[str]]:
    limits: list[str] = []
    evidence = event.get("evidence") or {}
    frames = [str(f) for f in (evidence.get("frames") or []) if str(f)][:6]
    summary = _summary_text(event)
    confidence = float(event.get("confidence") or 0.0)
    t_start = float(event.get("t_start") or 0.0)
    t_contact = event.get("t_contact_est")
    observations: list[Observation] = []
    for frame_index, raw in enumerate(frames):
        path = _resolve_frame(run_dir, raw)
        if path is None:
            limits.append(f"frame_missing:{raw}")
            continue
        t = frame_time_from_name(path)
        if t is None:
            t = float(t_contact if t_contact is not None else t_start)
            limits.append(f"frame_time_unknown:{raw}")
        obs_id = _stable_id(
            "obs_", f"task:{task_id}:event:{event.get('event_id')}:frame:{frame_index}")
        existing = _existing(db, tenant_id, user_id, obs_id)
        if existing is not None:
            observations.append(existing)
            continue
        obs = evidence_store.make_observation(
            observation_id=obs_id, tenant_id=tenant_id, user_id=user_id,
            source_type="frame", source_id=f"{video_id}:{t:.2f}", modality="visual",
            summary=summary,
            capability_id="pipeline.event_evidence", version="event-v3",
            score=max(0.0, min(1.0, confidence)), calibrated=False,
            confidence_source="fusion", start_s=t, end_s=t,
            frame_path=str(path), label="event_evidence_frame",
            attributes={"event_id": event.get("event_id"), "frame_index": index},
        )
        observations.append(_as_observation(evidence_store.create_observation(
            db, obs, task_id=task_id, video_id=video_id)))
    measurement = evidence.get("measurement")
    if isinstance(measurement, dict) and measurement:
        verdict = str(measurement.get("verdict") or measurement.get("method") or "unknown")
        obs_id = _stable_id(
            "obs_", f"task:{task_id}:event:{event.get('event_id')}:measurement")
        existing = _existing(db, tenant_id, user_id, obs_id)
        if existing is not None:
            observations.append(existing)
        else:
            obs = evidence_store.make_observation(
                observation_id=obs_id, tenant_id=tenant_id, user_id=user_id,
                source_type="task", source_id=f"{task_id}:{event.get('event_id')}:measurement",
                modality="structured",
                summary=LocalizedText(
                    zh=f"L4 测量结论：{verdict}",
                    en=f"L4 measurement verdict: {verdict}"),
                capability_id="measurement.l4", version="1.0.0",
                score=max(0.0, min(1.0, float(measurement.get("confidence") or confidence))),
                calibrated=False, confidence_source="measurement",
                start_s=t_start,
                end_s=float(event.get("t_end") or t_start),
                label="measurement", value=measurement,
                attributes={"event_id": event.get("event_id")},
            )
            observations.append(_as_observation(evidence_store.create_observation(
                db, obs, task_id=task_id, video_id=video_id)))
    return observations, limits


def _event_model(event: dict, *, video_id: str) -> Event | None:
    """把观影包事件转成 Event；字段不合法时返回 None（不伪造证据）。"""
    from ..models.evidence import Measurement

    evidence = event.get("evidence") if isinstance(event.get("evidence"), dict) else {}
    state = str(event.get("state") or "suspected")
    measurement = None
    raw_measurement = evidence.get("measurement")
    if isinstance(raw_measurement, dict) and raw_measurement:
        payload = dict(raw_measurement)
        payload.setdefault("method", "gap_scan")
        payload.setdefault("verdict", "unknown")
        try:
            measurement = Measurement.model_validate(payload)
        except Exception:  # noqa: BLE001 - 测量字段不合法时不能升级为 confirmed
            measurement = None
    if state == "confirmed" and measurement is None:
        # 产物自称 confirmed 却没有可解析测量：按疑似处理，不替它补测量。
        state = "suspected"
    payload = {
        "schema_version": str(event.get("schema_version") or "3.0"),
        "event_id": str(event.get("event_id") or "ev_missing"),
        "video_id": str(event.get("video_id") or video_id),
        "type": str(event.get("type") or "collision"),
        "severity": str(event.get("severity") or "low"),
        "label": str(event.get("label") or "event"),
        "t_start": float(event.get("t_start") or 0.0),
        "t_end": max(float(event.get("t_start") or 0.0) + 0.001,
                     float(event.get("t_end") or 0.0)),
        "t_contact_est": event.get("t_contact_est"),
        "confidence": max(0.0, min(1.0, float(event.get("confidence") or 0.0))),
        "state": state,
        "rationale": str(event.get("rationale") or ""),
        "name_zh": str(event.get("name_zh") or event.get("type") or "事件"),
        "name_en": str(event.get("name_en") or event.get("type") or "Event"),
        "guidance_zh": str(event.get("guidance_zh") or ""),
        "guidance_en": str(event.get("guidance_en") or ""),
        "limitations": [str(x) for x in (event.get("limitations") or []) if str(x)],
        "evidence": Evidence(
            frames=[str(f) for f in (evidence.get("frames") or []) if str(f)],
            measurement=measurement,
            model_quotes=[str(q) for q in (evidence.get("model_quotes") or []) if str(q)],
        ),
    }
    try:
        return Event.model_validate(payload)
    except Exception:  # noqa: BLE001 - 不合法事件不得进入 Claim 绑定
        return None


def bind_task_events(db: Database, *, tenant_id: str, user_id: str, task_id: str,
                     video_id: str, pkg: dict | None,
                     run_dir: Path | None = None) -> dict:
    """把任务事件绑成 Claim；返回 `claim_ids/observation_ids/limitations`。"""
    events = list((pkg or {}).get("events") or [])
    claim_ids: list[str] = []
    observation_ids: list[str] = []
    limitations: list[str] = []
    pack_id = str((pkg or {}).get("pack_id") or (pkg or {}).get("pack") or "")
    for index, raw in enumerate(events):
        event_id = str(raw.get("event_id") or f"ev_{index}")
        claim_id = _stable_id("claim_", f"{task_id}:{event_id}")
        if evidence_store.get_claim(db, tenant_id, user_id, claim_id):
            claim_ids.append(claim_id)
            continue
        model = _event_model(raw, video_id=video_id)
        if model is None:
            limitations.append(f"event_invalid:{event_id}")
            continue
        observations, limits = _event_observations(
            db, tenant_id=tenant_id, user_id=user_id, task_id=task_id,
            video_id=video_id, event=raw, run_dir=run_dir, index=index)
        limitations.extend(limits)
        observation_ids.extend(o.observation_id for o in observations)
        if not observations:
            limitations.append(f"event_without_evidence:{event_id}")
            continue
        claim, claim_limits = build_event_claim(
            model, observations, claim_id=claim_id, tenant_id=tenant_id,
            user_id=user_id, pack_id=pack_id)
        evidence_store.create_claim(
            db, claim, task_id=task_id, pack_id=pack_id,
            high_risk=str(raw.get("severity") or "") == "high")
        claim_ids.append(claim_id)
        limitations.extend(str(x) for x in claim_limits if str(x))
    return {
        "claim_ids": list(dict.fromkeys(claim_ids)),
        "observation_ids": list(dict.fromkeys(observation_ids)),
        "limitations": list(dict.fromkeys(limitations)),
    }


def claim_summary(claim: dict) -> dict:
    """给任务详情/报告页用的 Claim 摘要（不含 prompt 或密钥）。"""
    return {
        "claim_id": claim.get("claim_id"),
        "state": claim.get("state"),
        "statement": claim.get("statement"),
        "evidence_ids": claim.get("evidence_ids") or [],
        "counter_evidence_ids": claim.get("counter_evidence_ids") or [],
        "citations": claim.get("citations") or [],
        "value": claim.get("value"),
    }
