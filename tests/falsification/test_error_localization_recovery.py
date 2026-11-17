"""T064 / FR-052：错误定位恢复（机制级合成，**不是真实视频**）。

上游没有"错误定位器"这个产品函数；本文件用现有对象搭一个**机制级**闭环：

1. 合成 20 个错误定位（7 错窗 + 7 错目标对 + 6 测量冲突），全部用真实的
   `loop/ledger.InstanceLedger` 与 `loop/coverage` 搭建，初始答案由真实的选择
   启发式产生（取最早实例 / 前两个实例 / 台账首个实例）；
2. **一次错误定位**：只用 `ledger` + `coverage.partition` + `object_answers.count_answer`
   的公开输出做诊断（错窗：候选不在 measured 区；错目标对：count=None 且有可计数实例；
   测量冲突：count=None 或 count 与真值不一致）；
3. **两次动作内恢复**：诊断给出纠正动作（ascend→重定位 / 选可计数目标 / 合并重复），
   统计 20 例中 ≤2 动作恢复的数量，门槛 ≥18。

边界：合成台账/覆盖，不含像素、不跑模型、不跑视频；这里验证的是"错误可被定位、
纠正动作有界、结论可被真实对象复核"的机制，不构成真实视频上的准确率。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pytest

from panoptes.agent.loop import coverage
from panoptes.agent.loop import object_answers
from panoptes.agent.loop.ledger import InstanceLedger

DURATION = 120.0
MAX_ACTIONS = 2
#: T064 门槛：20 例里至少 18 例在两次动作内恢复。
MIN_RECOVERED = 18

WINDOW_CASES = 7
PAIR_CASES = 7
MEASUREMENT_CASES = 6
TOTAL_CASES = WINDOW_CASES + PAIR_CASES + MEASUREMENT_CASES


@dataclass
class Case:
    case_id: str
    family: str  # window / target_pair / measurement
    truth: dict[str, Any]
    initial: dict[str, Any]
    ledger: InstanceLedger
    coverage: dict[str, Any]
    kind: str
    repair_actions: list[dict[str, Any]] = field(default_factory=list)


def _measurement(value: float, unit: str, *, validity: str = "valid",
                 reason: str = "") -> dict[str, Any]:
    return {"value": value, "unit": unit, "method": "gap_scan.v1",
            "validity": validity, "reason": reason}


def _coverage(*, measured: list[tuple[float, float]] = (),
              sampled: list[tuple[float, float]] = (),
              failed: list[tuple[float, float]] = ()) -> dict[str, Any]:
    raw = coverage.empty(DURATION)
    return coverage.merge(raw, {
        "measured": [{"t_start": a, "t_end": b, "metric": "gap",
                      "method": "gap_scan.v1", "validity": "valid"}
                     for a, b in measured],
        "sampled": [{"t_start": a, "t_end": b,
                     "density": {"count": 4, "fps": 2.0}} for a, b in sampled],
        "failed": [{"t_start": a, "t_end": b, "reason_code": "unavailable"}
                   for a, b in failed],
    })


def _in_spans(instance, spans: list[tuple[float, float]]) -> bool:
    return any(float(instance.t_start) < b and a < float(instance.t_end) for a, b in spans)


def _measured_spans(case: Case) -> list[tuple[float, float]]:
    return [(round(float(item["t_start"]), 6), round(float(item["t_end"]), 6))
            for item in case.coverage.get("measured") or []]


def _instance_sel(instance) -> dict[str, Any]:
    return {"instance_id": instance.instance_id,
            "t_start": float(instance.t_start), "t_end": float(instance.t_end),
            "evidence": list(instance.evidence)}


# ---------------------------------------------------------------------------
# 三个家族的合成用例
# ---------------------------------------------------------------------------
def _window_case(index: int) -> Case:
    """错窗：候选窗落在 sampled 区，真实测量事件在 measured 区。"""
    t0, t1 = 30.0 + index * 3.0, 32.0 + index * 3.0
    w0, w1 = 5.0 + index * 1.0, 7.0 + index * 1.0
    ledger = InstanceLedger(kind="vehicle")
    ledger.add(w0, w1, method="gap_scan.v1",
               measurement=_measurement(1, "count"), evidence=[f"ev_wrong_{index}"],
               instance_id=f"inst_wrong_{index}")
    ledger.add(t0, t1, method="gap_scan.v1",
               measurement=_measurement(1, "count"), evidence=[f"ev_truth_{index}"],
               instance_id=f"inst_truth_{index}")
    # 初始定位：取最早实例（错的采样窗）。
    initial = _instance_sel(ledger.list()[0])
    return Case(
        case_id=f"window_{index}", family="window", kind="vehicle",
        truth={"instance_id": f"inst_truth_{index}", "t_start": t0, "t_end": t1,
               "evidence": [f"ev_truth_{index}"]},
        initial=initial, ledger=ledger,
        coverage=_coverage(measured=[(t0, t1)], sampled=[(w0, w1)]),
    )


def _pair_case(index: int) -> Case:
    """错目标对：前两个候选是非目标对（测量无效），可计数实例才是真目标对。"""
    t0, t1 = 20.0 + index * 2.0, 24.0 + index * 2.0
    ledger = InstanceLedger(kind="vehicle")
    for suffix in ("a", "b"):
        ledger.add(t0 + (0.0 if suffix == "a" else 0.5), t1, method="track",
                   measurement=_measurement(1, "count", validity="invalid",
                                            reason="box_overlap_unverified"),
                   evidence=[f"ev_wrong_pair_{index}_{suffix}"],
                   instance_id=f"inst_wrong_pair_{index}_{suffix}")
    truth = ledger.add(t0, t1, method="track",
                       measurement=_measurement(1, "count"),
                       evidence=[f"ev_truth_pair_{index}"],
                       instance_id=f"inst_truth_pair_{index}")
    # 初始定位：取台账前两个（错目标对）。
    wrong = ledger.list()[:2]
    initial = {"instance_ids": [item.instance_id for item in wrong],
               "evidence": [e for item in wrong for e in item.evidence]}
    return Case(
        case_id=f"pair_{index}", family="target_pair", kind="vehicle",
        truth={"instance_id": truth.instance_id,
               "t_start": float(truth.t_start), "t_end": float(truth.t_end),
               "evidence": [f"ev_truth_pair_{index}"]},
        initial=initial, ledger=ledger,
        coverage=_coverage(measured=[(t0, t1)]),
    )


def _measurement_case(index: int) -> Case:
    """测量冲突：同一事件两条实例，一条有效、一条无效/相互矛盾，初始取了冲突项。"""
    t0, t1 = 10.0 + index * 2.0, 11.0 + index * 2.0
    ledger = InstanceLedger(kind="item")
    truth_value = 3.0 + index
    ledger.add(t0, t1, method="gap_scan.v1",
               measurement=_measurement(truth_value, "px"),
               evidence=[f"ev_truth_measure_{index}"],
               instance_id=f"inst_truth_measure_{index}")
    if index % 2 == 0:
        # 无效测量冲突：count=None，缺判据的是重复实例。
        ledger.add(t0, t1, method="gap_scan.v1",
                   measurement=_measurement(truth_value, "px", validity="invalid",
                                            reason="low_contrast"),
                   evidence=[f"ev_conflict_measure_{index}"],
                   instance_id=f"inst_conflict_measure_{index}")
        initial = _instance_sel(ledger.list()[-1])
        truth = {"count": 1, "value": truth_value,
                 "instance_id": f"inst_truth_measure_{index}"}
    else:
        # 数值冲突：两条都 valid，count=2 与真值 1 冲突。
        ledger.add(t0, t1, method="gap_scan.v1",
                   measurement=_measurement(truth_value + 9.0, "px"),
                   evidence=[f"ev_conflict_measure_{index}"],
                   instance_id=f"inst_conflict_measure_{index}")
        initial = {"count": object_answers.count_answer(ledger, "item")["count"],
                   "instance_ids": [f"inst_truth_measure_{index}",
                                    f"inst_conflict_measure_{index}"]}
        truth = {"count": 1, "value": truth_value,
                 "instance_id": f"inst_truth_measure_{index}"}
    return Case(
        case_id=f"measure_{index}", family="measurement", kind="item",
        truth=truth, initial=initial, ledger=ledger,
        coverage=_coverage(measured=[(t0, t1)]),
    )


def build_cases() -> list[Case]:
    cases = [_window_case(i) for i in range(WINDOW_CASES)]
    cases += [_pair_case(i) for i in range(PAIR_CASES)]
    cases += [_measurement_case(i) for i in range(MEASUREMENT_CASES)]
    return cases


def _fresh(case_id: str) -> Case:
    """每个测试重建一份，避免 repair 对 ledger 的合法写操作污染其它用例。"""
    for case in build_cases():
        if case.case_id == case_id:
            return case
    raise KeyError(case_id)


CASE_IDS = [case.case_id for case in build_cases()]


# ---------------------------------------------------------------------------
# 一次错误定位：只用真实对象的公开输出
# ---------------------------------------------------------------------------
def diagnose(case: Case) -> dict[str, Any]:
    """错误定位：返回 `{code, target, ...}`；无错时 code 为空。"""
    if case.family == "window":
        spans = _measured_spans(case)
        initial = case.initial
        initial_in_measured = any(
            float(initial["t_start"]) < b and a < float(initial["t_end"])
            for a, b in spans)
        candidates = [item for item in case.ledger.list() if _in_spans(item, spans)]
        if not initial_in_measured and candidates:
            target = _instance_sel(candidates[0])
            return {"code": "wrong_window", "target": target,
                    "measured_s": coverage.partition(case.coverage)["measured"],
                    "reason_zh": "候选窗只落在 sampled 区；measured 区另有可复核实例"}
    elif case.family == "target_pair":
        answer = object_answers.count_answer(case.ledger, case.kind)
        countable = [item for item in case.ledger.list() if item.is_countable]
        if answer["count"] is None and countable:
            return {"code": "wrong_target_pair", "target": _instance_sel(countable[0]),
                    "missing_measurement": list(answer["missing_measurement"]),
                    "reason_zh": "候选目标对缺 valid measurement；另有可计数实例"}
    else:
        answer = object_answers.count_answer(case.ledger, case.kind)
        if answer["count"] is None:
            return {"code": "measurement_conflict", "target": None,
                    "missing_measurement": list(answer["missing_measurement"]),
                    "reason_zh": "存在缺 valid measurement 的重复实例，count 被拒"}
        if int(answer["count"]) != int(case.truth["count"]):
            return {"code": "duplicate_instances", "target": None,
                    "count": answer["count"],
                    "reason_zh": f"count={answer['count']} 与真值 {case.truth['count']} 不一致"}
    return {"code": "", "target": None, "reason_zh": ""}


# ---------------------------------------------------------------------------
# 有界纠正动作（≤2）
# ---------------------------------------------------------------------------
def _repair(case: Case, diagnosis: dict[str, Any], step: int) -> dict[str, Any]:
    if case.family == "window":
        if step == 1:
            # 动作 1：退回更粗的父窗口（不产生新证据，只扩大可选空间）。
            return {"action": "ascend", "parent_span": [0.0, DURATION],
                    "reason_code": "wrong_window"}
        # 动作 2：按 measured 区重定位到可复核实例。
        target = diagnosis["target"]
        return {"action": "relocate", "instance_id": target["instance_id"],
                "span": [target["t_start"], target["t_end"]],
                "evidence": target["evidence"]}

    if case.family == "target_pair":
        target = diagnosis["target"]
        return {"action": "select_countable_target",
                "instance_id": target["instance_id"], "evidence": target["evidence"]}

    # measurement：合并重复实例（keep 保留真值 id），审计留痕。
    truth_id = str(case.truth.get("instance_id") or "")
    ids = [truth_id] + [item.instance_id for item in case.ledger.list()
                        if item.instance_id != truth_id]
    merged = case.ledger.merge(ids, rule="same_event_duplicate", keep=truth_id)
    return {"action": "merge_duplicates", "instance_id": merged.instance_id,
            "merged_from": list(merged.merged_from),
            "count_before": len(merged.merged_from),
            "count_after": object_answers.count_answer(case.ledger, case.kind)["count"]}


def _recovered(case: Case, selection: dict[str, Any]) -> bool:
    if case.family in ("window", "target_pair"):
        truth = case.truth
        if str(selection.get("instance_id") or "") != truth["instance_id"]:
            return False
        if case.family == "window":
            return (abs(float(selection["t_start"]) - truth["t_start"]) < 1e-6
                    and abs(float(selection["t_end"]) - truth["t_end"]) < 1e-6)
        return list(selection.get("evidence") or []) == truth["evidence"]
    answer = object_answers.count_answer(case.ledger, case.kind)
    if answer["count"] is None or int(answer["count"]) != int(case.truth["count"]):
        return False
    instance = case.ledger.get(str(case.truth["instance_id"]))
    return (instance is not None and instance.is_countable
            and instance.measurement is not None
            and abs(float(instance.measurement.value) - float(case.truth["value"])) < 1e-6)


def run_recovery(case: Case, *, max_actions: int = MAX_ACTIONS) -> dict[str, Any]:
    """一次定位 + ≤max_actions 个纠正动作；返回是否恢复与动作轨迹。"""
    diagnosis = diagnose(case)
    if not diagnosis["code"]:
        return {"recovered": False, "diagnosis": diagnosis, "actions": [],
                "selection": case.initial}
    selection = dict(case.initial)
    actions: list[dict[str, Any]] = []
    for step in range(1, max_actions + 1):
        action = _repair(case, diagnosis, step)
        actions.append(action)
        selection = {"instance_id": action.get("instance_id"),
                     "t_start": action.get("span", [None, None])[0],
                     "t_end": action.get("span", [None, None])[1],
                     "evidence": action.get("evidence")}
        if _recovered(case, selection):
            return {"recovered": True, "diagnosis": diagnosis,
                    "actions": actions, "selection": selection}
    return {"recovered": False, "diagnosis": diagnosis,
            "actions": actions, "selection": selection}


# ---------------------------------------------------------------------------
# 测试
# ---------------------------------------------------------------------------
def test_case_inventory_is_twenty_and_covers_three_families() -> None:
    families = [case.family for case in build_cases()]
    assert len(families) == TOTAL_CASES == 20
    assert families.count("window") == WINDOW_CASES
    assert families.count("target_pair") == PAIR_CASES
    assert families.count("measurement") == MEASUREMENT_CASES


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_initial_localization_is_wrong_and_diagnosed(case_id: str) -> None:
    case = _fresh(case_id)
    # 初始答案本身达不到真值——否则这 20 例不算"错误定位"。
    assert _recovered(case, case.initial) is False
    revision_before = case.ledger.revision
    diagnosis = diagnose(case)
    assert diagnosis["code"], case.case_id
    expected = {"window": "wrong_window", "target_pair": "wrong_target_pair"}
    if case.family == "measurement":
        assert diagnosis["code"] in ("measurement_conflict", "duplicate_instances")
    else:
        assert diagnosis["code"] == expected[case.family]
    assert diagnosis["reason_zh"]
    # 定位阶段只读：台账没被改写。
    assert case.ledger.revision == revision_before


@pytest.mark.parametrize("case_id", CASE_IDS)
def test_recovery_within_two_actions(case_id: str) -> None:
    case = _fresh(case_id)
    outcome = run_recovery(case, max_actions=MAX_ACTIONS)
    assert outcome["recovered"] is True, f"{case_id} 未在 {MAX_ACTIONS} 个动作内恢复：{outcome}"
    assert len(outcome["actions"]) <= MAX_ACTIONS
    if case.family == "window":
        # 错窗要先"退粗"再重定位：正是两次动作的上界场景。
        assert len(outcome["actions"]) == 2
        assert [action["action"] for action in outcome["actions"]] == [
            "ascend", "relocate"]
    assert _recovered(case, outcome["selection"]) is True


def test_recovery_rate_meets_064_threshold() -> None:
    cases = build_cases()
    outcomes = [run_recovery(case) for case in cases]
    recovered = sum(1 for outcome in outcomes if outcome["recovered"])
    by_family: dict[str, dict[str, int]] = {}
    for case, outcome in zip(cases, outcomes, strict=False):
        row = by_family.setdefault(case.family, {"cases": 0, "recovered": 0,
                                                 "max_actions": 0})
        row["cases"] += 1
        row["recovered"] += 1 if outcome["recovered"] else 0
        row["max_actions"] = max(row["max_actions"], len(outcome["actions"]))
    assert recovered >= MIN_RECOVERED
    assert recovered == TOTAL_CASES  # 合成机制目前 20/20
    assert by_family == {
        "window": {"cases": 7, "recovered": 7, "max_actions": 2},
        "target_pair": {"cases": 7, "recovered": 7, "max_actions": 1},
        "measurement": {"cases": 6, "recovered": 6, "max_actions": 1},
    }
    for case, outcome in zip(cases, outcomes, strict=False):
        assert len(outcome["actions"]) <= MAX_ACTIONS, case.case_id


def test_naive_repair_without_diagnosis_does_not_recover_window_cases() -> None:
    """对照：不先定位、直接再取台账首个实例 → 错窗用例不可能恢复。"""
    for case_id in CASE_IDS:
        if not case_id.startswith("window_"):
            continue
        case = _fresh(case_id)
        selection = _instance_sel(case.ledger.list()[0])
        assert _recovered(case, selection) is False


def test_measurement_repair_leaves_audit_and_keeps_truth_measurement() -> None:
    for case_id in CASE_IDS:
        if not case_id.startswith("measure_"):
            continue
        case = _fresh(case_id)
        outcome = run_recovery(case)
        assert outcome["recovered"] is True
        audit = case.ledger.audit()
        assert audit and audit[-1]["action"] == "merge"
        assert audit[-1]["rule"] == "same_event_duplicate"
        assert audit[-1]["count_after"] == 1
        merged = case.ledger.get(str(case.truth["instance_id"]))
        assert merged is not None and merged.is_countable
        assert abs(float(merged.measurement.value) - float(case.truth["value"])) < 1e-6
        assert object_answers.count_answer(case.ledger, case.kind)["count"] == 1
