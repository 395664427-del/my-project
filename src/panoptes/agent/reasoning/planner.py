"""Question-driven, domain-neutral task graph construction."""
from __future__ import annotations

import hashlib
import json
import re


def build_task_graph(contract: dict, video_ids: list[str]) -> dict:
    question = str(contract.get("question") or "")
    rules = list(contract.get("rules") or [])
    tags = set(contract.get("evaluation_tags") or [])
    needs_tracks = bool(rules or tags.intersection({"T3", "T4"}) or re.search(
        r"区域|边界|入侵|进入|停留|停车|轨迹|track|intrud|dwell|region", question, re.I))
    needs_hypotheses = "T5" in tags or bool(re.search(r"原因|推断|可能|故障|why|infer|cause", question, re.I))
    nodes = [{"node_id": "node_ingest", "use": "video.ingest", "depends_on": [],
              "inputs": {"video_ids": video_ids}, "status": "pending"}]
    if needs_tracks:
        nodes.extend([
            {"node_id": "node_detect", "use": "video.detect", "depends_on": ["node_ingest"],
             "inputs": {"classes": "question_entities"}, "status": "pending"},
            {"node_id": "node_track", "use": "video.track", "depends_on": ["node_detect"],
             "inputs": {"identity": "track_local_not_real_world"}, "status": "pending"},
        ])
    for index, rule in enumerate(rules, 1):
        nodes.append({"node_id": f"node_measure_{index}", "use": f"measure.{rule['kind']}",
                      "depends_on": ["node_track"] if needs_tracks else ["node_ingest"],
                      "inputs": dict(rule), "status": "pending"})
    if re.search(r"区域|边界|入侵|进入|region|intrud", question, re.I):
        nodes.append({"node_id": "node_measure_roi", "use": "measure.roi",
                      "depends_on": ["node_track"] if needs_tracks else ["node_ingest"],
                      "inputs": {"roi": "user_or_pack", "boundary_sampling": "report_uncertainty"},
                      "status": "pending"})
    nodes.append({"node_id": "node_observe", "use": "vlm.observe", "depends_on": ["node_ingest"],
                  "inputs": {"target": "question_slots", "raw_prompt_in_trace": False}, "status": "pending"})
    if needs_hypotheses:
        dependencies = [node["node_id"] for node in nodes if node["use"].startswith("measure.")]
        nodes.append({"node_id": "node_hypotheses", "use": "hypothesis.rank",
                      "depends_on": dependencies + ["node_observe"],
                      "inputs": {"mode": "inferred", "require_counterevidence": True}, "status": "pending"})
    nodes.append({"node_id": "node_answer", "use": "answer.gate",
                  "depends_on": [node["node_id"] for node in nodes if node["node_id"] != "node_ingest"],
                  "inputs": {"coverage_required": True, "citations_required": True}, "status": "pending"})
    seed = json.dumps({"question": question, "rules": rules, "videos": video_ids},
                      ensure_ascii=False, sort_keys=True)
    return {"schema_version": "reasoning.plan@1",
            "plan_version": "plan_" + hashlib.sha1(seed.encode()).hexdigest()[:16],
            "nodes": nodes}
