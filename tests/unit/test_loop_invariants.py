"""032 内核：六条不变量的性质测试（T020 / T030 / SC-010）。

两类用例：
1. **性质**：随机状态序列（固定种子）跑完，每一步之后六条都必须成立——覆盖
   "第 7 步和第 12 步组合起来才错"这类单测覆盖不到的问题；
2. **定向**：人为制造六类违约，确认**每条都能被抓到**。没有这一类，"全绿"可能
   只是因为断言写空了。
"""

from __future__ import annotations

import random

import pytest

from panoptes.agent.loop import coverage as cov_mod
from panoptes.agent.loop import execute as execute_mod
from panoptes.agent.loop import invariants as inv
from panoptes.agent.loop.ports import PortResult
from panoptes.agent.loop.state import InvestigationState

DURATION = 120.0


class FakePorts:
    """确定性假端口：返回成功观察，覆盖随区间推进。"""

    def __init__(self, seed: int = 7) -> None:
        self.rng = random.Random(seed)

    def _ok(self, *, span, kind="vision", frames=6) -> PortResult:
        return PortResult(
            ok=True, summary=f"fake observation {span['t_start']:.1f}-{span['t_end']:.1f}",
            quotes=["看起来像是一辆车"], fields={"count": 1},
            frames=frames, cost={"tokens": frames * 40, "wall_ms": 12.0, "cpu_s": 0.1, "frames": frames},
            coverage_delta={"inspected": [{"t_start": span["t_start"], "t_end": span["t_end"],
                                          "precision": "fine"}]},
            source_kind=kind, source_ref="fake",
        )

    def catalog(self, *, span, lang="zh"):
        return self._ok(span=span, kind="catalog", frames=0)

    def skim(self, *, span, cue="", max_candidates=5, lang="zh"):
        return self._ok(span=span, kind="retrieval", frames=0)

    def scan(self, *, span, frames=0, fps=0.0, lang="zh"):
        return self._ok(span=span)

    def focus(self, *, span, frames=0, fps=0.0, roi=None, question="", lang="zh"):
        return self._ok(span=span)

    def track(self, *, span, entity_id="", classes=None, lang="zh"):
        return self._ok(span=span, kind="measure", frames=0)

    def measure(self, *, span, metric="gap", entities=None, lang="zh"):
        return self._ok(span=span, kind="measure", frames=0)

    def read_text(self, *, span, frames=1, roi=None, lang="zh"):
        return self._ok(span=span, kind="ocr", frames=1)

    def search_speech(self, *, span, query="", max_hits=5, lang="zh"):
        return self._ok(span=span, kind="speech", frames=0)

    def revisit(self, *, span, note="", previous_observation_id="", lang="zh"):
        return self._ok(span=span)

    def ascend(self, *, from_span, parent_span, reason_code="", lang="zh"):
        return self._ok(span=from_span, kind="catalog", frames=0)

    def review(self, *, finding_id="", evidence_ids=None, question="", lang="zh"):
        return self._ok(span={"t_start": 0.0, "t_end": 1.0}, frames=0)


def _state() -> InvestigationState:
    return InvestigationState.new(
        question="有没有值得看的事", lang="zh", video_id="v1",
        duration_s=DURATION, fps_measured=10.0).start(first_op="catalog", coverage_ratio=1.0)


def _action(op: str, t0: float, t1: float, purpose: str = "explore") -> dict:
    args: dict = {"span": {"t_start": t0, "t_end": t1}}
    if op == "focus":
        args["fps"] = 4
    if op == "skim":
        args["cue"] = {"text": "车", "lang": "zh"}
        args["max_candidates"] = 3
    if op == "measure":
        args["metric"] = "gap"
        args["entities"] = ["car"]
    if op == "read_text":
        args["frames"] = 1
    if op == "review":
        args = {"finding_id": "fnd_x", "evidence_ids": ["obs_x"]}
    if op == "ascend":
        args = {"from_span": {"t_start": t0, "t_end": t1},
                "parent_span": {"t_start": 0.0, "t_end": DURATION},
                "reason_code": "no_new_evidence"}
    return {"op": op, "args": args,
            "why": {"text": "测试步骤", "lang": "zh"},
            "expect": {"text": "得到证据", "lang": "zh"},
            "purpose": purpose}


OPS = ("focus", "scan", "measure", "read_text", "skim")


def test_random_sequences_keep_all_invariants() -> None:
    """固定种子的随机勘查：每步并入后六条不变量都必须成立。"""
    rng = random.Random(20261109)
    ports = FakePorts()
    for trial in range(20):
        state = _state()
        for _ in range(6):
            op = rng.choice(OPS)
            t0 = rng.uniform(0, DURATION - 10)
            t1 = t0 + rng.uniform(2, 9)
            action = _action(op, t0, t1)
            executed = execute_mod.execute(action, state, ports)
            state = execute_mod.merge_observation(state, executed, action)
            issues = inv.check_all(state)
            assert issues == [], f"trial={trial} op={op} span={t0:.1f}-{t1:.1f}: {issues}"


def test_coverage_partition_never_loses_time() -> None:
    """I1 的直接验证：任意并入序列后，已计 + 未看 == 时长。"""
    state = _state()
    ports = FakePorts()
    for t0 in (0.0, 30.0, 60.0, 90.0):
        action = _action("focus", t0, t0 + 25.0)
        state = execute_mod.merge_observation(state, execute_mod.execute(action, state, ports), action)
        cov = state.coverage
        unknown = cov_mod.total_seconds(cov_mod._bucket_spans(cov, "unknown"))
        assert abs(float(cov["accounted_s"]) + unknown - DURATION) < 1e-6


# ---------------------------------------------------------------------------
# 定向：每条不变量都能被抓到
# ---------------------------------------------------------------------------

def test_i1_detects_broken_partition() -> None:
    state = _state()
    data = state.to_dict()
    data["coverage"]["accounted_s"] = 5.0  # 人为破坏
    issues = inv.check_all(InvestigationState(data))
    assert any(i["code"].startswith("I1") for i in issues)


def test_i2_detects_dangling_evidence() -> None:
    state = _state()
    data = state.to_dict()
    data["findings"].append({
        "finding_id": "fnd_1", "statement_zh": "有车", "statement_en": "a car",
        "kind": "conclusion", "t_start": 1.0, "t_end": 2.0, "status": "confirmed",
        "evidence": [{"observation_id": "obs_missing"}], "revision": 1,
    })
    issues = inv.check_all(InvestigationState(data))
    assert any(i["code"] == "I2_dangling_pointer" for i in issues)


def test_i3_detects_budget_drift() -> None:
    state = _state()
    ports = FakePorts()
    action = _action("focus", 0.0, 6.0)
    state = execute_mod.merge_observation(state, execute_mod.execute(action, state, ports), action)
    data = state.to_dict()
    data["budget"]["dims"]["tokens"]["used"] = 999999.0
    issues = inv.check_all(InvestigationState(data))
    assert any(i["code"] == "I3_budget_mismatch" for i in issues)


def test_i4_detects_observation_without_footprint() -> None:
    state = _state()
    data = state.to_dict()
    data["observations"].append({
        "observation_id": "obs_handmade", "op": "focus", "tool": "focus",
        "span": {"t_start": 0.0, "t_end": 1.0},
        "frames": {"start": 0, "end": 10, "count": 1},
        "source": {"kind": "vision", "ref": "x"},
        "payload": {"summary": {"text": "x", "lang": "zh"}, "quotes": [], "fields": {}},
        "cost": {"tokens": 0, "wall_ms": 0, "cpu_s": 0, "frames": 1},
        "budget_left": {"tokens": -1, "wall_s": -1, "cpu_s": -1, "frames": -1},
        "coverage_delta": {"inspected": [], "indexed": [], "failed": []},
        "purpose": "explore", "degraded": None, "ts": "2026-11-09T00:00:00Z",
    })
    issues = inv.check_all(InvestigationState(data))
    assert any(i["code"] == "I4_observation_without_footprint" for i in issues)


def test_i5_detects_refutation_without_evidence() -> None:
    state = _state()
    data = state.to_dict()
    data["falsified"].append({"hypothesis_id": "hyp_1", "statement_zh": "有人倒地",
                              "status": "refuted", "evidence_ids": []})
    issues = inv.check_all(InvestigationState(data))
    assert any(i["code"] == "I5_falsified_without_evidence" for i in issues)


def test_i6_detects_answer_claiming_more_coverage() -> None:
    state = _state()
    ports = FakePorts()
    action = _action("focus", 0.0, 6.0)
    state = execute_mod.merge_observation(state, execute_mod.execute(action, state, ports), action)
    full_gaps = cov_mod.gaps(state.coverage)
    answer = {"gaps": full_gaps[:-1] if len(full_gaps) > 1 else []}
    issues = inv.check_all(state, answer)
    assert any(i["code"].startswith("I6") for i in issues)


def test_assert_invariants_raises_with_codes() -> None:
    state = _state()
    data = state.to_dict()
    data["coverage"]["accounted_s"] = -1.0
    with pytest.raises(inv.InvariantError) as exc:
        inv.assert_invariants(InvestigationState(data))
    assert exc.value.issues
