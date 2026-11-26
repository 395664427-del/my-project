"""P0-3 覆盖六分区：平账 / 互斥 / 优先级 / 失败不朽（确定性随机属性测试）。

不引入 hypothesis：用固定 seed 的 random 生成 1000 组随机覆盖序列，
每次 merge 后断言六条不变量。这样测试可复现、无新依赖。
"""

from __future__ import annotations

import random

from panoptes.agent.loop import coverage as cov_mod


def _span(rng: random.Random, duration: float) -> dict[str, float]:
    a = round(rng.uniform(0, duration * 0.9), 3)
    b = round(min(duration, a + rng.uniform(0.1, duration * 0.4)), 3)
    return {"t_start": a, "t_end": b}


def _delta(rng: random.Random, duration: float) -> dict[str, list[dict]]:
    laned: dict[str, list[dict]] = {}
    for lane in cov_mod.LANES:
        if rng.random() < 0.5:
            continue
        item = _span(rng, duration)
        if lane == "inspected":
            item["precision"] = rng.choice(["coarse", "fine"])
        elif lane == "measured":
            item.update(metric="gap", method="bbox_gap_pixel", validity="valid")
        elif lane == "sampled":
            item["density"] = {"count": rng.randint(1, 12), "fps": rng.uniform(0.2, 4)}
        elif lane == "indexed":
            item["source"] = "catalog"
        else:
            item["reason_code"] = "unavailable"
        laned[lane] = [item]
    return laned


def _assert_invariants(cov: dict, duration: float) -> None:
    parts = cov_mod.partition(cov)
    # 1) 平账：六分区之和 == 时长
    assert abs(sum(parts.values()) - duration) < 1e-3, parts
    # 2) 互斥：任意两区交集为空
    lanes = list(cov_mod.LANES) + ["unknown"]
    for i, a in enumerate(lanes):
        for b in lanes[i + 1:]:
            overlap = cov_mod.normalize(
                [*cov_mod._bucket_spans(cov, a)], duration)
            cut = cov_mod.subtract(overlap, cov_mod._bucket_spans(cov, b), duration)
            assert abs(cov_mod.total_seconds(overlap) - cov_mod.total_seconds(cut)) < 1e-6, (a, b, parts)
    # 3) unknown 是其余五区的补集
    covered = []
    for lane in cov_mod.LANES:
        covered.extend(cov_mod._bucket_spans(cov, lane))
    expected_unknown = cov_mod.complement(cov_mod.normalize(covered, duration), duration)
    assert cov_mod.total_seconds(cov_mod.normalize(cov_mod._bucket_spans(cov, "unknown"), duration)) == \
        cov_mod.total_seconds(expected_unknown), parts
    # 4) 五区都有自己的条目
    for lane in cov_mod.LANES:
        assert lane in cov, lane
    # 5) 失败历史只增不减：历史覆盖的秒数不少于当前失败分区
    history = cov.get("failed_history") or []
    assert cov_mod.total_seconds(cov_mod.normalize(
        [(float(h["t_start"]), float(h["t_end"])) for h in history], duration)) + 1e-6 >= parts["failed"]


def test_random_sequences_keep_six_partition_balance() -> None:
    rng = random.Random(20261110)
    for _case in range(1000):
        duration = round(rng.uniform(5.0, 600.0), 3)
        state = cov_mod.empty(duration)
        for _step in range(rng.randint(1, 8)):
            state = cov_mod.merge(state, _delta(rng, duration))
            _assert_invariants(state, duration)


def test_scan_is_sampled_not_inspected() -> None:
    state = cov_mod.empty(90.0)
    state = cov_mod.merge(state, {"sampled": [{"t_start": 0, "t_end": 90,
                                               "density": {"count": 12, "fps": 0.13}}]})
    parts = cov_mod.partition(state)
    assert parts["sampled"] == 90.0
    assert parts["inspected"] == 0.0
    assert cov_mod.is_full(state) is True          # 分区平账
    assert cov_mod.is_negative_ready(state) is False  # 但不能支撑"没有"
    assert cov_mod.evidence_ratio(state) == 0.0


def test_indexed_only_is_not_negative_ready() -> None:
    state = cov_mod.merge(cov_mod.empty(60.0), {"indexed": [{"t_start": 0, "t_end": 60,
                                                             "source": "catalog"}]})
    assert cov_mod.is_full(state) is True
    assert cov_mod.is_negative_ready(state) is False
    assert cov_mod.gaps(state) == []


def test_inspected_supersedes_sampled_and_indexed() -> None:
    state = cov_mod.empty(30.0)
    state = cov_mod.merge(state, {
        "sampled": [{"t_start": 0, "t_end": 10, "density": {"count": 5, "fps": 0.5}}],
        "indexed": [{"t_start": 10, "t_end": 20, "source": "catalog"}],
    })
    state = cov_mod.merge(state, {"inspected": [{"t_start": 0, "t_end": 20,
                                                 "precision": "fine"}]})
    parts = cov_mod.partition(state)
    assert parts["inspected"] == 20.0
    assert parts["sampled"] == 0.0, "抽样段被细看后不得重复计数"
    assert parts["indexed"] == 0.0
    assert parts["unknown"] == 10.0


def test_measured_upgrades_sampled() -> None:
    state = cov_mod.merge(cov_mod.empty(20.0), {
        "sampled": [{"t_start": 2, "t_end": 8, "density": {"count": 6, "fps": 1.0}}]})
    state = cov_mod.merge(state, {"measured": [{"t_start": 2, "t_end": 8, "metric": "gap",
                                                "method": "bbox_gap_pixel", "validity": "valid"}]})
    parts = cov_mod.partition(state)
    assert parts["measured"] == 6.0
    assert parts["sampled"] == 0.0


def test_failed_retry_keeps_history() -> None:
    state = cov_mod.merge(cov_mod.empty(40.0), {"failed": [{"t_start": 10, "t_end": 16,
                                                            "reason_code": "unavailable"}]})
    state = cov_mod.merge(state, {"inspected": [{"t_start": 10, "t_end": 16,
                                                 "precision": "fine"}]})
    parts = cov_mod.partition(state)
    assert parts["failed"] == 0.0, "成功重试后资格恢复"
    assert len(state["failed_history"]) == 1, "但失败历史不得删除"
    assert parts["inspected"] == 6.0


def test_empty_delta_changes_nothing() -> None:
    state = cov_mod.merge(cov_mod.empty(60.0), {"inspected": [{"t_start": 0, "t_end": 5,
                                                               "precision": "fine"}]})
    before = cov_mod.partition(state)
    after = cov_mod.partition(cov_mod.merge(state, {}))
    assert before == after


def test_upgrade_sequence_sampled_inspected_measured() -> None:
    """T043：同一段先抽样、再细看、再测量，分区只升不降且不重复计时。"""
    duration = 10.0
    cov = cov_mod.merge(cov_mod.empty(duration), {
        "sampled": [{"t_start": 0.0, "t_end": 2.0,
                     "density": {"count": 2, "fps": 1.0}}],
        "inspected": [{"t_start": 2.0, "t_end": 4.0, "precision": "fine"}],
        "measured": [{"t_start": 4.0, "t_end": 6.0, "metric": "gap",
                      "method": "gap_scan.v1", "validity": "valid"}],
    })
    parts = cov_mod.partition(cov)
    assert parts["sampled"] == 2.0
    assert parts["inspected"] == 2.0
    assert parts["measured"] == 2.0
    assert parts["unknown"] == 4.0
    assert abs(sum(parts.values()) - duration) < 1e-6

    # 同一段重复上报：只保留最高档，不重复计时。
    again = cov_mod.merge(cov, {
        "sampled": [{"t_start": 2.0, "t_end": 4.0,
                     "density": {"count": 4, "fps": 2.0}}],
        "inspected": [{"t_start": 4.0, "t_end": 6.0, "precision": "frame"}],
    })
    parts2 = cov_mod.partition(again)
    assert parts2["inspected"] == 4.0 and parts2["sampled"] == 2.0
    assert abs(sum(parts2.values()) - duration) < 1e-6
