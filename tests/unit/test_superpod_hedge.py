"""hedge 条件与去重键：p95 + 空闲 ≥50%，饱和区间不克隆。"""

from __future__ import annotations

from panoptes.agent.superpod.merge import dedupe_key
from panoptes.agent.superpod.scheduler import should_hedge


def test_hedge_requires_p95_and_half_idle():
    assert should_hedge(elapsed_s=2.0, p95_s=1.0, idle_slots=4, total_slots=8,
                        already_hedged=False)
    assert not should_hedge(elapsed_s=0.9, p95_s=1.0, idle_slots=8, total_slots=8,
                            already_hedged=False)
    assert not should_hedge(elapsed_s=5.0, p95_s=1.0, idle_slots=3, total_slots=8,
                            already_hedged=False)


def test_only_one_clone_per_node():
    assert not should_hedge(elapsed_s=9.0, p95_s=1.0, idle_slots=8, total_slots=8,
                            already_hedged=True)


def test_dedupe_key_includes_worker_version_and_input_summary():
    base = {"worker_id": "vision.window_observe", "worker_version": "1.0.0",
            "scope": {"t0": 0.0, "t1": 4.0},
            "model_quotes": [{"text": "同一段结论"}]}
    same = dict(base)
    other_version = {**base, "worker_version": "2.0.0"}
    other_input = {**base, "scope": {"t0": 4.0, "t1": 8.0}}
    assert dedupe_key(base) == dedupe_key(same)
    assert dedupe_key(base) != dedupe_key(other_version)
    assert dedupe_key(base) != dedupe_key(other_input)
