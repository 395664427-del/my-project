"""回放一致性：确定性 worker 同输入同版本产出同一证据集。"""

from __future__ import annotations

import json

from panoptes.agent.superpod.artifacts import RunArtifacts


def _result(rid: str, *, deterministic: bool) -> dict:
    return {
        "schema_version": 1, "result_id": rid, "run_id": "spr_abcdef",
        "node_id": f"L1.segment:{rid}", "worker_id": "perception.segment_scan",
        "worker_version": "1.0.0", "worker_kind": "perception", "status": "ok",
        "scope": {"t0": 0.0, "t1": 4.0}, "camera_id": "default",
        "entities": [], "measurement": None, "model_quotes": [], "confidence": None,
        "observations": [], "claims": [], "cache": None,
        "cost": {"calls": 0, "input_tokens": None, "output_tokens": None, "frames": 4,
                 "duration_ms": 3, "amount": 0.0, "amount_status": "exact"},
        "notes_zh": None, "notes_en": None,
        "started_at": "2026-10-29T00:00:00+00:00",
        "finished_at": "2026-10-29T00:00:01+00:00",
        "deterministic": deterministic, "prompt_version": None,
        "source_frames": [0.0, 1.0, 2.0, 3.0],
    }


def test_replay_returns_same_deterministic_evidence(tmp_path):
    artifacts = RunArtifacts(tmp_path, "spr_abcdef")
    artifacts.prepare()
    artifacts.append_result(_result("r_det", deterministic=True))
    artifacts.append_result({**_result("r_vis", deterministic=False),
                             "worker_id": "vision.window_observe",
                             "worker_kind": "vision", "model_quotes": [
                                 {"text": "模型原话", "lang": "zh", "model": "stub"}],
                             "prompt_version": "superpod.window@1.0.0",
                             "claims": []})
    first = artifacts.replay()
    second = artifacts.replay()
    assert first["evidence_ids"] == second["evidence_ids"] == ["r_det"]
    assert first["nondeterministic_ids"] == ["r_vis"]
    assert first["plan_hash"] is None
    assert not first["complete"]


def test_load_reads_jsonl_and_json(tmp_path):
    artifacts = RunArtifacts(tmp_path, "spr_abcdef")
    artifacts.prepare()
    artifacts.write_json("claims.json", {"claims": [{"claim_id": "c1"}]})
    artifacts.append_result(_result("r_det", deterministic=True))
    data = artifacts.load()
    assert data["claims"]["claims"][0]["claim_id"] == "c1"
    assert data["results"][0]["result_id"] == "r_det"
    assert json.loads((tmp_path / "superpod" / "results.jsonl").read_text())["result_id"] == "r_det"
