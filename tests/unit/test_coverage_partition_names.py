"""T134：六分区规范名（unseen/not_watched 只是 unknown 的别名）。"""

from __future__ import annotations

from panoptes.agent.loop import coverage


def test_six_canonical_partitions() -> None:
    assert coverage.PARTITIONS == ("inspected", "measured", "sampled",
                                   "indexed", "failed", "unknown")
    assert set(coverage.LANES) == set(coverage.PARTITIONS) - {"unknown"}


def test_aliases_point_to_canonical_names() -> None:
    for alias, canonical in coverage.PARTITION_ALIASES.items():
        assert canonical in coverage.PARTITIONS, alias
    assert coverage.PARTITION_ALIASES["unseen"] == "unknown"
    assert coverage.PARTITION_ALIASES["not_watched"] == "unknown"


def test_partition_outputs_all_six_lanes() -> None:
    cov = coverage.empty(10.0)
    parts = coverage.partition(cov)
    assert set(parts) == set(coverage.PARTITIONS)
    assert parts["unknown"] == 10.0
