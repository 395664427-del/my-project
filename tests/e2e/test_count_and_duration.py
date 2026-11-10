"""P2 计数/时长 e2e（033 · T054 · **机制级合成，不是真实视频**）。

用**合成实例台账**走「抽几支 / 摔倒几次 → 清单」「等了多久 → 上下界」：

```
InstanceLedger(测量判据 + 证据帧) → count_answer / duration_answer → trace_answer
```

**边界（必须如实）**：不读真实视频、不调用检测/跟踪/模型、没有 GT；台账是测试里手工构造的。
验证的是 P2 的**口径与措辞**：无判据不计数（只给候选）、计数必须带实例清单、
时长给至少/最多 ±3s、中断必须声明"不连续"。不是真实计数准确率或真实时长误差。
"""

from __future__ import annotations

from panoptes.agent.loop.ledger import InstanceLedger, Measurement
from panoptes.agent.loop.object_answers import count_answer, duration_answer
from panoptes.agent.loop.trace_answer import MIN_CAUSAL_CANDIDATES, trace_answer


def _measurement(validity: str = "valid") -> Measurement:
    return Measurement(value=1.0, unit="count", method="detector.v1", validity=validity)


def _smoke_ledger() -> InstanceLedger:
    ledger = InstanceLedger(kind="smoke")
    ledger.add(30.0, 45.0, method="detector", measurement=_measurement(),
               evidence=["frame:900", "frame:1080"])
    ledger.add(300.0, 315.0, method="detector", measurement=_measurement(),
               evidence=["frame:9000", "frame:9180"])
    ledger.add(600.0, 612.0, method="detector", measurement=_measurement(),
               evidence=["frame:18000", "frame:18360"])
    return ledger


def _wait_ledger() -> InstanceLedger:
    ledger = InstanceLedger(kind="wait")
    ledger.add(0.0, 2.0, method="detector", measurement=_measurement(),
               evidence=["frame:0", "frame:60"])
    ledger.add(10.0, 12.0, method="detector", measurement=_measurement(),
               evidence=["frame:600", "frame:720"])
    return ledger


# -- 计数：抽几支 ------------------------------------------------------

def test_smoking_count_lists_every_instance() -> None:
    ledger = _smoke_ledger()
    answer = count_answer(ledger, kind="smoke", lang="zh")
    assert answer["count"] == 3 and answer["candidates"] == 3
    assert answer["countable"] is True and answer["reason_code"] == ""
    assert len(answer["instances"]) == 3  # FR-044：必须给清单，不能只给数字
    assert len(answer["ordinal_map"]) == 3
    assert answer["ordinal_map"][0]["ordinal"] == 1
    assert answer["ordinal_map"][0]["instance_id"] == ledger.list()[0].instance_id
    assert "观察到 3 次" in answer["wording_zh"]
    assert "observed 3" in answer["wording_en"]
    # 每个实例都带起止、方法、测量判据与证据帧
    for instance in answer["instances"]:
        assert instance["t_end"] > instance["t_start"]
        assert instance["method"] == "detector"
        assert instance["measurement"]["validity"] == "valid"
        assert instance["evidence"]
    # 合成"等待/抽烟"追问：追溯回答里保留清单与并列因果候选
    trace = trace_answer(question="抽了几支烟？", count=answer,
                         unseen=[{"t_start": 45.0, "t_end": 300.0,
                                  "reason_zh": "未回看", "reason_en": "not reviewed"}])
    assert trace["available"] is True
    assert trace["count"]["count"] == 3
    assert len(trace["causal_candidates"]) >= MIN_CAUSAL_CANDIDATES
    assert trace["single_cause_claim"] is False
    assert "观察到 3 次" in trace["wording_zh"]
    assert "未看/未覆盖" in trace["wording_zh"]


def test_fall_count_without_measurement_is_candidates_only() -> None:
    ledger = InstanceLedger(kind="fall")
    first = ledger.add(10.0, 12.0, method="detector", measurement=_measurement(),
                       evidence=["frame:600", "frame:720"])
    missing = ledger.add(40.0, 42.0, method="detector", evidence=["frame:2400"])
    answer = count_answer(ledger, kind="fall", lang="zh")
    assert answer["count"] is None  # I10：缺一条判据就不许给总数
    assert answer["candidates"] == 2
    assert answer["countable"] is False
    assert answer["missing_measurement"] == [missing.instance_id]
    assert {item["instance_id"] for item in answer["candidate_instances"]} == {
        missing.instance_id}
    assert len(answer["instances"]) == 2  # 候选也要给清单
    assert "不计数" in answer["wording_zh"] and "not counted" in answer["wording_en"]
    assert answer["reason_code"] == "count_criteria_missing"
    trace = trace_answer(question="摔倒了几次？", count=answer)
    assert trace["count"]["count"] is None
    assert "不计数" in trace["wording_zh"]
    assert "not counted" in trace["wording_en"]
    assert len(trace["causal_candidates"]) >= MIN_CAUSAL_CANDIDATES
    assert trace["single_cause_claim"] is False
    # 有判据的那条仍然在清单里，不许因为混入无判据实例就整批丢掉
    assert first.instance_id in {item["instance_id"] for item in trace["count"]["instances"]}


# -- 时长：等了多久 ----------------------------------------------------

def test_wait_duration_bounds_and_discontinuity() -> None:
    ledger = _wait_ledger()
    duration = duration_answer(ledger, kind="wait", lang="zh")
    assert duration["contiguous"] is False
    assert duration["reason_code"] == "duration_discontinuous"
    assert duration["segments"] == [{"t_start": 0.0, "t_end": 2.0},
                                    {"t_start": 10.0, "t_end": 12.0}]
    assert duration["gaps_s"] == [8.0]
    assert duration["at_least_s"] == 1.0 and duration["at_most_s"] == 7.0
    assert duration["uncertainty_s"] == 3.0
    assert "不连续" in duration["wording_zh"]
    assert "discontinuous" in duration["wording_en"]
    trace = trace_answer(question="等了多久？", duration=duration)
    assert trace["duration"]["at_least_s"] == 1.0
    assert trace["duration"]["at_most_s"] == 7.0
    assert trace["duration"]["contiguous"] is False
    assert "不连续" in trace["wording_zh"]
    assert "discontinuous" in trace["wording_en"]
    assert len(trace["causal_candidates"]) >= MIN_CAUSAL_CANDIDATES


def test_continuous_wait_duration_bounds() -> None:
    ledger = InstanceLedger(kind="wait")
    ledger.add(100.0, 130.0, method="detector", measurement=_measurement(),
               evidence=["frame:6000", "frame:7800"])
    duration = duration_answer(ledger, kind="wait", lang="en")
    assert duration["contiguous"] is True
    assert duration["reason_code"] == ""
    assert duration["at_least_s"] == 27.0 and duration["at_most_s"] == 33.0
    assert duration["uncertainty_s"] == 3.0
    assert "at least 27.0s" in duration["wording_en"]
    assert "at most 33.0s" in duration["wording_en"]
    assert duration["wording"] == duration["wording_en"]


def test_count_and_duration_bilingual_selection() -> None:
    count = count_answer(_smoke_ledger(), kind="smoke", lang="en")
    assert count["wording"] == count["wording_en"]
    assert count["wording_zh"] and count["wording_en"]
    duration = duration_answer(_wait_ledger(), kind="wait", lang="zh")
    assert duration["wording"] == duration["wording_zh"]
    zh_trace = trace_answer(question="抽了几支？等了多久？", count=count, duration=duration,
                            lang="zh")
    en_trace = trace_answer(question="how many? how long?", count=count, duration=duration,
                            lang="en")
    assert zh_trace["wording"] == zh_trace["wording_zh"]
    assert en_trace["wording"] == en_trace["wording_en"]
    assert zh_trace["wording_zh"] != en_trace["wording_en"]
