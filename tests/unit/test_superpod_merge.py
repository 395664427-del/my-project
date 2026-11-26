"""合并与 Claim：去重、冲突双方保留、confirmed 门槛。"""

from __future__ import annotations

from panoptes.agent.superpod.merge import dedupe, dedupe_key, merge


def _result(rid: str, t0: float, t1: float, quote: str, *, kind: str = "vision",
            measurement=None, cache_hit: bool = False, version: str = "1.0.0") -> dict:
    return {
        "result_id": rid, "node_id": f"L2.window:{rid}", "worker_id": "vision.window_observe",
        "worker_version": version, "worker_kind": kind, "status": "ok",
        "scope": {"t0": t0, "t1": t1}, "camera_id": "default",
        "entities": [], "measurement": measurement,
        "model_quotes": [{"text": quote, "lang": "zh", "model": "stub"}],
        "observations": [{"kind": "note", "t0": t0, "text_zh": quote,
                          "text_en": quote, "score": 1.0}],
        "confidence": None, "claims": [],
        "cache": {"hit": cache_hit, "key": "k" * 8} if cache_hit else None,
        "cost": {"calls": 1, "input_tokens": 10, "output_tokens": 5, "frames": 12,
                 "duration_ms": 100, "amount": 0.01, "amount_status": "exact"},
        "started_at": "2026-10-29T00:00:00+00:00",
        "finished_at": "2026-10-29T00:00:01+00:00",
        "deterministic": False, "prompt_version": "superpod.window@1.0.0",
        "source_frames": [t0, t1],
    }


FINE_COVERAGE = [{"scope_kind": "window", "scope_id": "w", "t0": 0.0, "t1": 6.0,
                  "camera_id": "default", "level": "fine", "frames_seen": 12,
                  "frames_dedup": 12, "max_gap_s": 0.25, "sources": []}]


def test_single_evidence_without_measurement_is_suspected():
    merged = merge(run_id="spr_abcdef",
                   results=[_result("r1", 0.0, 4.0, "目标向右移动")],
                   coverage_entries=FINE_COVERAGE)
    assert merged["claims"][0]["status"] == "suspected"
    assert merged["claims"][0]["evidence_result_ids"] == ["r1"]


def test_two_independent_evidences_with_fine_coverage_confirm():
    merged = merge(run_id="spr_abcdef",
                   results=[_result("r1", 0.0, 4.0, "目标向右移动"),
                            _result("r2", 1.0, 5.0, "目标向右移动")],
                   coverage_entries=FINE_COVERAGE)
    assert merged["claims"][0]["status"] == "confirmed"


def test_measurement_can_confirm_with_single_evidence():
    measured = _result("r3", 0.0, 4.0, "两个目标间距缩小", kind="measure",
                       measurement={"name": "visible_separation_px", "value": 12.0,
                                    "unit": "px", "method": "bbox_edge_gap_v1"})
    merged = merge(run_id="spr_abcdef",
                   results=[_result("r1", 0.0, 4.0, "目标向右移动"), measured],
                   coverage_entries=FINE_COVERAGE)
    assert merged["claims"][0]["status"] == "confirmed"


def test_without_fine_coverage_never_confirms():
    merged = merge(run_id="spr_abcdef",
                   results=[_result("r1", 0.0, 4.0, "目标向右移动"),
                            _result("r2", 1.0, 5.0, "目标向右移动")],
                   coverage_entries=[{"level": "index_only", "t0": 0.0, "t1": 6.0}])
    assert merged["claims"][0]["status"] == "suspected"
    assert merged["claims"][0]["coverage_level"] == "index_only"


def test_verdict_conflict_is_kept_and_caps_at_suspected():
    merged = merge(run_id="spr_abcdef",
                   results=[_result("r1", 0.0, 4.0, "本窗口未见异常"),
                            _result("r2", 1.0, 5.0, "画面中有一个移动目标")],
                   coverage_entries=FINE_COVERAGE)
    assert len(merged["conflicts"]) == 1
    conflict = merged["conflicts"][0]
    assert conflict["resolution"] == "unresolved"
    assert all(claim["status"] != "confirmed" for claim in merged["claims"])


def test_dedupe_uses_worker_version_and_quote():
    a = _result("r1", 0.0, 4.0, "同一句话")
    b = _result("r1", 0.0, 4.0, "同一句话")
    kept, duplicates = dedupe([a, b])
    assert len(kept) == 1 and duplicates == 1
    assert dedupe_key(a) != dedupe_key(_result("r1", 0.0, 4.0, "同一句话", version="2.0.0"))


def test_cache_hit_is_not_counted_as_independent_evidence():
    merged = merge(run_id="spr_abcdef",
                   results=[_result("r1", 0.0, 4.0, "目标移动"),
                            _result("r2", 0.0, 4.0, "目标移动", cache_hit=True)],
                   coverage_entries=FINE_COVERAGE)
    claim = merged["claims"][0]
    assert claim["status"] == "suspected"
    assert claim["evidence_result_ids"] == ["r1"]
