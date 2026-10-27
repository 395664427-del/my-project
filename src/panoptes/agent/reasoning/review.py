"""Immutable reports, derived artifacts, feedback and gated improvement releases.

All publishable facts come from one fixed AnswerSnapshot. User feedback is review input,
never ground truth and never a direct production-asset mutation.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from ...evidence import store as evidence_store
from ...platform.db import Database, now_iso
from ...platform.security import gen_id
from .. import run_events, run_record
from . import execution

TEMPLATES = {"general_investigation": "general.report@1", "traffic_professional": "traffic.report@1"}


def _localized(value: Any, fallback_zh: str, fallback_en: str) -> dict:
    if isinstance(value, dict) and value.get("zh") and value.get("en"):
        return {"zh": str(value["zh"]), "en": str(value["en"])}
    text = str(value or "")
    return {"zh": text or fallback_zh, "en": text or fallback_en}


def _verification(trace: dict) -> str:
    status = str(trace.get("evidence_status") or "insufficient")
    if status == "contradicted":
        return "contradicted"
    return "partially_verified" if status == "sufficient" else "insufficient"


def create_report(db: Database, settings, *, tenant_id: str, user_id: str, run_id: str,
                  body: dict) -> dict:
    source = run_record.get(db, tenant_id, user_id, run_id)
    if not source:
        raise LookupError("not_found")
    template_id = str(body.get("template_id") or "general_investigation")
    if template_id not in TEMPLATES:
        raise ValueError("report_source_invalid")
    source_version = int(body.get("source_answer_version") or 0)
    snapshot = execution.latest_snapshot(db, tenant_id, user_id, run_id, source_version)
    if not snapshot:
        raise ValueError("report_source_invalid")
    report_id = str(body.get("report_id") or "") or gen_id("rpt_")
    latest = get_report(db, tenant_id, user_id, report_id)
    if latest and latest["run_id"] != run_id:
        raise ValueError("report_source_invalid")
    expected = body.get("expected_report_version")
    current_version = int((latest or {}).get("report_version") or 0)
    if latest and (expected is None or int(expected) != current_version):
        raise ValueError("report_changed")
    if not latest and body.get("report_id") and expected is not None:
        raise ValueError("report_changed")
    version = current_version + 1
    trace = snapshot["trace"]
    answer = snapshot["answer"]
    claims = {str(c.get("claim_id")): c for c in answer.get("claims") or []}
    trace_claims = {str(c.get("claim_id")): c for c in trace.get("claims") or []}
    statements = []
    for claim_id, claim in claims.items():
        linked = trace_claims.get(claim_id) or {}
        citation_ids = list(linked.get("citation_ids") or [])
        if not citation_ids:
            continue
        state = str(claim.get("state") or "unverified")
        mode = "refuted" if state in {"refuted", "contradicted"} else "observed" if state in {"verified", "observed", "supported"} else "inferred"
        statements.append({
            "statement_id": "stmt_" + hashlib.sha256(claim_id.encode()).hexdigest()[:12],
            "section_id": "sec_evidence", "text": _localized(claim.get("statement"), "来源结论", "Source claim"),
            "mode": mode, "claim_ids": [claim_id], "citation_ids": citation_ids, "artifact_ids": [],
        })
    if not statements:
        statements.append({
            "statement_id": "stmt_unknown", "section_id": "sec_summary",
            "text": _localized(answer.get("text"), "现有证据不足，无法形成确定结论。",
                               "The available evidence is insufficient for a definitive conclusion."),
            "mode": "unknown", "claim_ids": [], "citation_ids": [], "artifact_ids": [],
        })
    evidence_ids = [item["statement_id"] for item in statements if item["section_id"] == "sec_evidence"]
    summary_ids = [item["statement_id"] for item in statements if item["section_id"] == "sec_summary"]
    limitations = [_localized(item.get("reason"), "存在分析降级，请人工复核。",
                              "Analysis was degraded; human review is required.")
                   for item in trace.get("degradations") or []]
    if not limitations:
        limitations = [{"zh": "本报告仅用于初步线索与人工复核，不构成责任认定。",
                        "en": "This report provides preliminary leads for human review, not a determination of liability."}]
    report = {
        "schema_version": "reasoning.report@1", "report_id": report_id, "report_version": version,
        "supersedes_report_version": current_version or None, "run_id": run_id,
        "plan_version": str(trace.get("plan_version") or (source.get("plan") or {}).get("plan_version") or "legacy"),
        "source_answer_version": source_version, "template_id": template_id,
        "template_version": TEMPLATES[template_id], "pack_id": "traffic" if template_id == "traffic_professional" else None,
        "verification_status": _verification(trace), "exploratory": template_id != "traffic_professional",
        "title": {"zh": "视频深度分析报告" if template_id == "general_investigation" else "交通事故专业核查报告",
                  "en": "Video deep-analysis report" if template_id == "general_investigation" else "Traffic incident professional review"},
        "sections": [
            {"section_id": "sec_summary", "kind": "executive_summary",
             "title": {"zh": "结论摘要", "en": "Executive summary"}, "statement_ids": summary_ids},
            {"section_id": "sec_evidence", "kind": "evidence",
             "title": {"zh": "证据与推断", "en": "Evidence and inference"}, "statement_ids": evidence_ids},
            {"section_id": "sec_coverage", "kind": "analysis",
             "title": {"zh": "覆盖与方法", "en": "Coverage and method"}, "statement_ids": []},
            {"section_id": "sec_limits", "kind": "limitations",
             "title": {"zh": "已知局限", "en": "Known limitations"}, "statement_ids": []},
        ],
        "statements": statements,
        "coverage_notes": {"zh": "覆盖范围、采样缺口和否定资格以来源回答快照为准。",
                           "en": "Coverage, sampling gaps and negation eligibility follow the source answer snapshot."},
        "limitations": limitations, "created_at": now_iso(),
    }
    report_run_id = gen_id("run_")
    record = run_record.build_record(
        run_id=report_run_id, tenant_id=tenant_id, user_id=user_id,
        intent={"intent": "report", "slots": {"source_run_id": run_id}},
        plan={"plan_id": gen_id("plan_"), "level": "A2", "status": "completed",
              "plan_version": report["plan_version"], "source_answer_version": source_version},
        steps=[], versions={"pack": report["pack_id"] or "generic", "recipe": "report@1",
                           "model": "deterministic", "prompt": "none", "capability": "report.compose@1"},
        conversation_id=str(source.get("conversation_id") or ""))
    run_record.write(db, record, var_dir=settings.var_dir)
    with db.tx() as cur:
        cur.execute("INSERT INTO reasoning_reports (report_id, report_version, report_run_id, run_id,"
                    " tenant_id, user_id, answer_version, snapshot_id, template_id, report_json, status,"
                    " created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (report_id, version, report_run_id, run_id, tenant_id, user_id, source_version,
                     snapshot["snapshot_id"], template_id, json.dumps(report, ensure_ascii=False), "ready", report["created_at"]))
    run_events.append(db, tenant_id=tenant_id, user_id=user_id, run_id=report_run_id,
                      event_type="report_ready", payload={"report_id": report_id, "status": "ready",
                                                          "source_answer_version": source_version})
    return report


def get_report(db: Database, tenant_id: str, user_id: str, report_id: str,
               version: int | None = None) -> dict | None:
    if version is None:
        row = db.one("SELECT report_json FROM reasoning_reports WHERE report_id = ? AND tenant_id = ?"
                     " AND user_id = ? ORDER BY report_version DESC LIMIT 1", (report_id, tenant_id, user_id))
    else:
        row = db.one("SELECT report_json FROM reasoning_reports WHERE report_id = ? AND tenant_id = ?"
                     " AND user_id = ? AND report_version = ?", (report_id, tenant_id, user_id, version))
    return json.loads(dict(row)["report_json"]) if row else None


def _normalize_geometry(region: dict | None, attrs: dict | None) -> dict | None:
    """Extract real normalized geometry [0..1] from observation region or attributes; never fabricate."""
    candidate = None
    if isinstance(region, dict) and region.get("type") in {"bbox", "polygon", "point"}:
        rtype = region["type"]
        frame_size = region.get("frame_size") or [1, 1]
        fw = float(frame_size[0]) if len(frame_size) >= 2 and float(frame_size[0] or 0) > 0 else 1.0
        fh = float(frame_size[1]) if len(frame_size) >= 2 and float(frame_size[1] or 0) > 0 else 1.0
        if rtype == "bbox" and isinstance(region.get("xyxy"), list) and len(region["xyxy"]) == 4:
            x1, y1, x2, y2 = [float(v) for v in region["xyxy"]]
            if max(x1, y1, x2, y2) > 1.0 and (fw > 1.0 or fh > 1.0):
                x1, x2 = x1 / fw, x2 / fw
                y1, y2 = y1 / fh, y2 / fh
            x = max(0.0, min(1.0, min(x1, x2)))
            y = max(0.0, min(1.0, min(y1, y2)))
            w = max(0.0, min(1.0 - x, abs(x2 - x1)))
            h = max(0.0, min(1.0 - y, abs(y2 - y1)))
            if w > 0.0 and h > 0.0:
                candidate = {"shape": "bbox", "coordinates": [round(x, 4), round(y, 4), round(w, 4), round(h, 4)]}
        elif rtype == "polygon" and isinstance(region.get("polygon"), list) and len(region["polygon"]) >= 3:
            coords: list[float] = []
            for pt in region["polygon"]:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                    px, py = float(pt[0]), float(pt[1])
                    if (px > 1.0 or py > 1.0) and (fw > 1.0 or fh > 1.0):
                        px, py = px / fw, py / fh
                    coords.extend([round(max(0.0, min(1.0, px)), 4), round(max(0.0, min(1.0, py)), 4)])
            if len(coords) >= 6:
                candidate = {"shape": "polygon", "coordinates": coords}
        elif rtype == "point" and isinstance(region.get("xyxy"), list) and len(region["xyxy"]) >= 2:
            px, py = float(region["xyxy"][0]), float(region["xyxy"][1])
            if (px > 1.0 or py > 1.0) and (fw > 1.0 or fh > 1.0):
                px, py = px / fw, py / fh
            candidate = {"shape": "point", "coordinates": [round(max(0.0, min(1.0, px)), 4), round(max(0.0, min(1.0, py)), 4)]}
    if candidate is None and isinstance(attrs, dict):
        geom = attrs.get("geometry")
        if isinstance(geom, dict) and geom.get("shape") in {"bbox", "point", "polyline", "polygon"}:
            coords = [float(v) for v in (geom.get("coordinates") or []) if isinstance(v, (int, float))]
            if len(coords) >= 2 and all(0.0 <= v <= 1.0 for v in coords):
                if geom["shape"] != "bbox" or (len(coords) == 4 and coords[2] > 0 and coords[3] > 0):
                    candidate = {"shape": geom["shape"], "coordinates": [round(v, 4) for v in coords]}
        elif isinstance(attrs.get("bbox"), list) and len(attrs["bbox"]) == 4:
            coords = [float(v) for v in attrs["bbox"] if isinstance(v, (int, float))]
            if len(coords) == 4 and all(0.0 <= v <= 1.0 for v in coords) and coords[2] > 0 and coords[3] > 0:
                candidate = {"shape": "bbox", "coordinates": [round(v, 4) for v in coords]}
    return candidate


def ensure_artifacts(db: Database, *, tenant_id: str, user_id: str, run_id: str,
                     answer_version: int) -> list[dict]:
    source = run_record.get(db, tenant_id, user_id, run_id)
    snapshot = execution.latest_snapshot(db, tenant_id, user_id, run_id, answer_version)
    if not source or not snapshot:
        return []
    trace = snapshot["trace"]
    citations = list(trace.get("citations") or [])
    if not citations:
        return []
    plan_version = str(trace.get("plan_version") or (source.get("plan") or {}).get("plan_version") or "legacy")
    artifact_id = "art_data_" + hashlib.sha256(f"{run_id}:{answer_version}".encode()).hexdigest()[:16]
    existing = get_artifact(db, tenant_id, user_id, artifact_id, 1)
    created_items: list[dict] = []
    if existing:
        created_items.append(existing)
    else:
        rows = [{"citation_id": str(c.get("citation_id")), "observation_id": str(c.get("observation_id")),
                 "video_id": str(c.get("video_id")), "time_s": c.get("time_s"), "time_end_s": c.get("time_end_s")}
                for c in citations]
        columns = [
            {"key": "citation_id", "label": {"zh": "引用 ID", "en": "Citation ID"}},
            {"key": "observation_id", "label": {"zh": "观察 ID", "en": "Observation ID"}},
            {"key": "video_id", "label": {"zh": "视频", "en": "Video"}},
            {"key": "time_s", "label": {"zh": "起始秒", "en": "Start (s)"}},
            {"key": "time_end_s", "label": {"zh": "结束秒", "en": "End (s)"}},
        ]
        canonical = json.dumps(rows, ensure_ascii=False, sort_keys=True).encode()
        metadata = {
            "schema_version": "reasoning.evidence_artifact@1", "artifact_id": artifact_id,
            "artifact_version": 1, "supersedes_artifact_version": None, "run_id": run_id,
            "plan_version": plan_version,
            "source_answer_version": answer_version, "kind": "data_table",
            "video_id": str(citations[0].get("video_id")), "source_frame_id": None,
            "time_s": float(citations[0].get("time_s") or 0), "time_end_s": citations[0].get("time_end_s"),
            "source_observation_ids": list(dict.fromkeys(str(c.get("observation_id")) for c in citations)),
            "citation_ids": [str(c.get("citation_id")) for c in citations], "track_ids": [], "measurement_ids": [],
            "content_url": f"/api/agent/artifacts/{artifact_id}/content?artifact_version=1",
            "source_frame_url": None, "overlays": [], "created_at": now_iso(),
        }
        stored = {"metadata": metadata, "columns": columns, "rows": rows}
        with db.tx() as cur:
            cur.execute("INSERT INTO evidence_artifacts (artifact_id, artifact_version, run_id, tenant_id,"
                        " user_id, answer_version, observation_id, kind, source_hash, overlay_json, object_key,"
                        " created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (artifact_id, 1, run_id, tenant_id, user_id, answer_version,
                         metadata["source_observation_ids"][0], "data_table", "sha256:" + hashlib.sha256(canonical).hexdigest(),
                         json.dumps(stored, ensure_ascii=False), "inline-json", metadata["created_at"]))
        run_events.append(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id, event_type="artifact_ready",
                          payload={"artifact_id": artifact_id, "source_answer_version": answer_version, "status": "ready"})
        created_items.append(metadata)

    # Generate annotated_frame artifacts ONLY when real geometry provenance exists on cited observations.
    claims = list(trace.get("claims") or [])
    for c in citations:
        obs_id = str(c.get("observation_id") or "")
        if not obs_id:
            continue
        obs = evidence_store.get_observation(db, tenant_id, user_id, obs_id)
        if not obs:
            continue
        attrs = (obs.get("content") or {}).get("attributes") or {}
        geom = _normalize_geometry(obs.get("region"), attrs)
        if not geom:
            continue
        frame_art_id = "art_frame_" + hashlib.sha256(f"{run_id}:{answer_version}:{obs_id}".encode()).hexdigest()[:16]
        existing_frame = get_artifact(db, tenant_id, user_id, frame_art_id, 1)
        if existing_frame:
            created_items.append(existing_frame)
            continue
        linked_claims = [str(cl.get("claim_id")) for cl in claims if str(c.get("citation_id")) in (cl.get("citation_ids") or [])]
        mode = str(attrs.get("overlay_mode") or ("observed" if obs_id else "unknown"))
        if mode not in {"observed", "inferred", "unknown"}:
            mode = "observed"
        if mode == "inferred" and not linked_claims:
            mode = "observed"
        summary = (obs.get("content") or {}).get("summary") or {}
        label = _localized(attrs.get("overlay_label") or summary, "几何取证区域", "Geometric evidence region")
        overlay = {
            "overlay_id": "ov_" + hashlib.sha256(f"{frame_art_id}:1".encode()).hexdigest()[:12],
            "target_id": str(attrs.get("track_id") or attrs.get("target_id") or obs_id),
            "label": label,
            "mode": mode,
            "geometry": geom,
            "source_observation_ids": [obs_id],
            "claim_ids": linked_claims,
        }
        frame_url = str(c.get("frame_url") or f"/api/agent/observations/{obs_id}/frame")
        if not frame_url.startswith("/"):
            frame_url = f"/api/agent/observations/{obs_id}/frame"
        track_ids = [str(attrs["track_id"])] if attrs.get("track_id") else []
        measurement_ids = [str(attrs["measurement_id"])] if attrs.get("measurement_id") else []
        frame_meta = {
            "schema_version": "reasoning.evidence_artifact@1",
            "artifact_id": frame_art_id,
            "artifact_version": 1,
            "supersedes_artifact_version": None,
            "run_id": run_id,
            "plan_version": plan_version,
            "source_answer_version": answer_version,
            "kind": "annotated_frame",
            "video_id": str(c.get("video_id") or obs.get("video_id") or "unknown"),
            "source_frame_id": str(attrs.get("frame_id") or f"frame_{obs_id}"),
            "time_s": float(c.get("time_s") or (obs.get("time") or {}).get("start_s") or 0.0),
            "time_end_s": None,
            "source_observation_ids": [obs_id],
            "citation_ids": [str(c.get("citation_id"))],
            "track_ids": track_ids,
            "measurement_ids": measurement_ids,
            "content_url": f"/api/agent/artifacts/{frame_art_id}/content?artifact_version=1",
            "source_frame_url": frame_url,
            "overlays": [overlay],
            "created_at": now_iso(),
        }
        canonical_frame = json.dumps(frame_meta["overlays"], ensure_ascii=False, sort_keys=True).encode()
        stored_frame = {"metadata": frame_meta, "overlays": [overlay]}
        with db.tx() as cur:
            cur.execute("INSERT INTO evidence_artifacts (artifact_id, artifact_version, run_id, tenant_id,"
                        " user_id, answer_version, observation_id, kind, source_hash, overlay_json, object_key,"
                        " created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (frame_art_id, 1, run_id, tenant_id, user_id, answer_version,
                         obs_id, "annotated_frame", "sha256:" + hashlib.sha256(canonical_frame).hexdigest(),
                         json.dumps(stored_frame, ensure_ascii=False), "inline-json", frame_meta["created_at"]))
        run_events.append(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id, event_type="artifact_ready",
                          payload={"artifact_id": frame_art_id, "source_answer_version": answer_version, "status": "ready"})
        created_items.append(frame_meta)
    return created_items


def list_artifacts(db: Database, tenant_id: str, user_id: str, run_id: str) -> list[dict]:
    snapshot = execution.latest_snapshot(db, tenant_id, user_id, run_id)
    if snapshot:
        ensure_artifacts(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id,
                         answer_version=int(snapshot["answer_version"]))
    rows = db.query("SELECT overlay_json FROM evidence_artifacts WHERE run_id = ? AND tenant_id = ?"
                    " AND user_id = ? ORDER BY artifact_id, artifact_version DESC", (run_id, tenant_id, user_id))
    output = []
    seen = set()
    for row in rows:
        stored = json.loads(dict(row)["overlay_json"])
        item = stored["metadata"]
        if item["artifact_id"] not in seen:
            seen.add(item["artifact_id"])
            output.append(item)
    return output


def get_artifact(db: Database, tenant_id: str, user_id: str, artifact_id: str,
                 version: int | None = None) -> dict | None:
    if version is None:
        row = db.one("SELECT overlay_json FROM evidence_artifacts WHERE artifact_id = ? AND tenant_id = ?"
                     " AND user_id = ? ORDER BY artifact_version DESC LIMIT 1", (artifact_id, tenant_id, user_id))
    else:
        row = db.one("SELECT overlay_json FROM evidence_artifacts WHERE artifact_id = ? AND tenant_id = ?"
                     " AND user_id = ? AND artifact_version = ?", (artifact_id, tenant_id, user_id, version))
    return json.loads(dict(row)["overlay_json"])["metadata"] if row else None


def artifact_content(db: Database, tenant_id: str, user_id: str, artifact_id: str,
                     version: int) -> dict | None:
    row = db.one("SELECT overlay_json FROM evidence_artifacts WHERE artifact_id = ? AND artifact_version = ?"
                 " AND tenant_id = ? AND user_id = ?", (artifact_id, version, tenant_id, user_id))
    if not row:
        return None
    stored = json.loads(dict(row)["overlay_json"])
    meta = stored.get("metadata") or {}
    if meta.get("kind") == "annotated_frame":
        return {
            "schema_version": "reasoning.evidence_frame@1",
            "artifact_id": artifact_id,
            "artifact_version": version,
            "source_frame_id": meta.get("source_frame_id"),
            "source_frame_url": meta.get("source_frame_url"),
            "overlays": meta.get("overlays") or stored.get("overlays") or [],
        }
    return {
        "schema_version": "reasoning.evidence_table@1",
        "artifact_id": artifact_id,
        "artifact_version": version,
        "columns": stored.get("columns") or [
            {"key": "citation_id", "label": {"zh": "引用 ID", "en": "Citation ID"}},
            {"key": "observation_id", "label": {"zh": "观察 ID", "en": "Observation ID"}},
            {"key": "video_id", "label": {"zh": "视频", "en": "Video"}},
            {"key": "time_s", "label": {"zh": "起始秒", "en": "Start (s)"}},
            {"key": "time_end_s", "label": {"zh": "结束秒", "en": "End (s)"}},
        ],
        "rows": stored.get("rows") or [],
    }


def record_feedback(db: Database, *, tenant_id: str, user_id: str, run_id: str, body: dict) -> dict:
    record = run_record.get(db, tenant_id, user_id, run_id)
    if not record:
        raise LookupError("not_found")
    target_type = str(body.get("target_type") or "run")
    target_id = str(body.get("target_id") or "")
    text = str(body.get("text") or "").strip()
    rating = body.get("rating")
    if target_type not in {"run", "answer", "report"} or not text or len(text) > 4000:
        raise ValueError("feedback_target_invalid")
    if rating is not None and (not isinstance(rating, int) or isinstance(rating, bool) or not 1 <= rating <= 5):
        raise ValueError("feedback_target_invalid")
    if target_type == "run" and target_id != run_id:
        raise ValueError("feedback_target_invalid")
    answer_version = 0
    if target_type == "answer":
        latest = execution.latest_snapshot(db, tenant_id, user_id, run_id)
        if not latest or target_id not in {latest["snapshot_id"], str(execution._context(record).get("assistant_message_id") or "")}:
            raise ValueError("feedback_target_invalid")
        answer_version = int(latest["answer_version"])
    if target_type == "report" and not get_report(db, tenant_id, user_id, target_id):
        raise ValueError("feedback_target_invalid")
    feedback = {"feedback_id": gen_id("fdb_"), "run_id": run_id, "target_type": target_type,
                "target_id": target_id, "rating": rating, "text": text,
                "allow_eval_use": bool(body.get("allow_eval_use", False)),
                "review_status": "pending", "created_at": now_iso()}
    with db.tx() as cur:
        cur.execute("INSERT INTO reasoning_feedback (feedback_id, run_id, tenant_id, user_id, answer_version,"
                    " claim_id, rating, comment, feedback_json, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (feedback["feedback_id"], run_id, tenant_id, user_id, answer_version, "",
                     "" if rating is None else str(rating), text, json.dumps(feedback, ensure_ascii=False),
                     "pending", feedback["created_at"]))
    run_events.append(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id, event_type="feedback_recorded",
                      payload={"feedback_id": feedback["feedback_id"], "status": "pending"})
    return feedback


def create_release(db: Database, *, tenant_id: str, user_id: str, body: dict) -> dict:
    evaluation = body.get("evaluation") if isinstance(body.get("evaluation"), dict) else {}
    required = ("frozen_baseline", "candidate_metrics", "critical_slices", "approved_by", "rollback_version")
    if any(key not in evaluation for key in required) or evaluation.get("critical_regression", True):
        raise ValueError("improvement_release_gate_failed")
    if not str(evaluation.get("approved_by") or "").strip() or not str(evaluation.get("rollback_version") or "").strip():
        raise ValueError("improvement_release_gate_failed")
    kind = str(body.get("kind") or "")
    version = str(body.get("version") or "")
    if kind not in {"prompt", "model", "policy", "pack", "calibration", "template"} or not version:
        raise ValueError("improvement_release_gate_failed")
    rollout = int(body.get("rollout_percent") or 0)
    if rollout not in {0, 1, 5, 10, 25, 50, 100}:
        raise ValueError("improvement_release_gate_failed")
    release_id = gen_id("rel_")
    ts = now_iso()
    asset = {
        "reference_only": True,
        "active_version": version if rollout > 0 else str(evaluation.get("rollback_version") or ""),
        "rollback_version": str(evaluation.get("rollback_version") or ""),
    }
    with db.tx() as cur:
        cur.execute("INSERT INTO improvement_releases (release_id, tenant_id, user_id, kind, version, status,"
                    " rollout_percent, evaluation_json, asset_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (release_id, tenant_id, user_id, kind, version, "canary" if rollout < 100 else "released",
                     rollout, json.dumps(evaluation, ensure_ascii=False), json.dumps(asset, ensure_ascii=False), ts, ts))
    return {"release_id": release_id, "kind": kind, "version": version,
            "status": "canary" if rollout < 100 else "released", "rollout_percent": rollout,
            "rollback_version": asset["rollback_version"], "active_version": asset["active_version"],
            "created_at": ts, "updated_at": ts}


def get_release(db: Database, *, tenant_id: str, release_id: str) -> dict | None:
    row = db.one("SELECT * FROM improvement_releases WHERE release_id = ? AND tenant_id = ?",
                 (release_id, tenant_id))
    if not row:
        return None
    data = dict(row)
    evaluation = json.loads(data.get("evaluation_json") or "{}")
    asset = json.loads(data.get("asset_json") or "{}")
    return {
        "release_id": data["release_id"],
        "kind": data["kind"],
        "version": data["version"],
        "status": data["status"],
        "rollout_percent": int(data["rollout_percent"]),
        "rollback_version": str(asset.get("rollback_version") or evaluation.get("rollback_version") or ""),
        "active_version": str(asset.get("active_version") or data["version"]),
        "rollback_reason": asset.get("rollback_reason"),
        "evaluation": evaluation,
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
    }


def list_releases(db: Database, *, tenant_id: str, limit: int = 50) -> list[dict]:
    rows = db.query("SELECT release_id FROM improvement_releases WHERE tenant_id = ?"
                    " ORDER BY created_at DESC LIMIT ?", (tenant_id, max(1, min(limit, 200))))
    return [item for r in rows if (item := get_release(db, tenant_id=tenant_id, release_id=dict(r)["release_id"]))]


def rollback_release(db: Database, *, tenant_id: str, user_id: str, release_id: str,
                     reason: str = "manual_rollback") -> dict:
    current = get_release(db, tenant_id=tenant_id, release_id=release_id)
    if not current:
        raise LookupError("not_found")
    rollback_ver = current["rollback_version"]
    if not rollback_ver:
        raise ValueError("improvement_release_gate_failed")
    ts = now_iso()
    asset = {
        "reference_only": True,
        "active_version": rollback_ver,
        "rollback_version": rollback_ver,
        "rollback_reason": reason,
        "rolled_back_by": user_id,
        "rolled_back_at": ts,
    }
    with db.tx() as cur:
        cur.execute(
            "UPDATE improvement_releases SET status = 'rolled_back', rollout_percent = 0,"
            " asset_json = ?, updated_at = ? WHERE release_id = ? AND tenant_id = ?",
            (json.dumps(asset, ensure_ascii=False), ts, release_id, tenant_id),
        )
    updated = get_release(db, tenant_id=tenant_id, release_id=release_id)
    assert updated is not None
    return updated


def update_release_rollout(db: Database, *, tenant_id: str, user_id: str, release_id: str,
                           body: dict) -> dict:
    current = get_release(db, tenant_id=tenant_id, release_id=release_id)
    if not current:
        raise LookupError("not_found")
    if current["status"] == "rolled_back":
        raise ValueError("improvement_release_gate_failed")
    canary = body.get("canary_metrics") if isinstance(body.get("canary_metrics"), dict) else {}
    if (canary.get("critical_regression") or canary.get("error_rate_spike")
            or canary.get("anomaly_detected") or body.get("anomaly_detected")):
        return rollback_release(
            db, tenant_id=tenant_id, user_id=user_id, release_id=release_id,
            reason=str(body.get("reason") or "canary_anomaly_auto_rollback"),
        )
    rollout = int(body.get("rollout_percent") if body.get("rollout_percent") is not None else current["rollout_percent"])
    if rollout not in {0, 1, 5, 10, 25, 50, 100}:
        raise ValueError("improvement_release_gate_failed")
    status = "released" if rollout == 100 else "canary"
    ts = now_iso()
    asset = {
        "reference_only": True,
        "active_version": current["version"] if rollout > 0 else current["rollback_version"],
        "rollback_version": current["rollback_version"],
        "updated_by": user_id,
    }
    with db.tx() as cur:
        cur.execute(
            "UPDATE improvement_releases SET status = ?, rollout_percent = ?, asset_json = ?, updated_at = ?"
            " WHERE release_id = ? AND tenant_id = ?",
            (status, rollout, json.dumps(asset, ensure_ascii=False), ts, release_id, tenant_id),
        )
    updated = get_release(db, tenant_id=tenant_id, release_id=release_id)
    assert updated is not None
    return updated
