"""T058/T059：预算余额投影 + 连续 3 轮追问（机制级，synthetic）。

两块：

1. **T058 预算投影**：只继承余额（`total-used`，按 preset 从 settings 重算），
   不继承用量/推理链；预算耗尽的轴必须显式标"已用尽"，不能当成不限额度。
2. **T059 三轮追问**：第 1 轮看 A、第 2/3 轮只增量——用 `project_inherited`
   继承覆盖/观察，用 `interval_invalidation` 证明"无需重看"，再断言
   重复取证窗口 ≤20%、"第 3 次"能命中 `instance_id` 与证据帧（SC-003/023 的机制级证据）。

**不是真实视频评测**：这里没有解码、没有模型、没有检测器；只证明账本与投影能让
追问"不重看、且能回答第 N 次"。真实效果仍需网关与标注集。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import cost as cost_mod
from panoptes.agent.loop import coverage as coverage_mod
from panoptes.agent.loop import fingerprint as fp
from panoptes.agent.loop import inherit
from panoptes.agent.loop import ledger as ledger_mod
from panoptes.agent.loop import service as service_mod
from panoptes.agent.loop import store as investigation_store
from panoptes.agent.loop.state import InvestigationState
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

DURATION = 30.0
VIDEO = {"id": "v1", "duration_s": DURATION, "fps": 25.0, "sha256": "01" * 32}
SETTINGS = PlatformSettings()


def _cur(**overrides) -> dict:
    base = fp.build(video=VIDEO, has_index=True, model="fast@1",
                    index_generation="gen_test_v1", timebase_version="pts-v1")
    base.update(overrides)
    return base


def _tracked_state(*, preset: str = "standard", used: dict | None = None,
                   budget_patch: dict | None = None) -> InvestigationState:
    """按 settings 的真实预设起一份预算被跟踪的账本。"""
    dims = service_mod.budget_dims(SETTINGS, preset)
    for axis, value in (used or {}).items():
        dims[axis] = {**dims.get(axis, {"total": 0.0}), "used": float(value)}
    state = InvestigationState.new(question="第一轮问题", lang="zh", video_id="v1",
                                   duration_s=DURATION, fps_measured=25.0, preset=preset,
                                   budget_dims=dims)
    if budget_patch:
        state = state.evolve(budget={**state.budget, **budget_patch})
    return state.evolve(fingerprint=_cur(),
                        scope={**state.raw["scope"], "conversation_id": "c1"})


def _preset(preset: str = "standard") -> dict:
    return service_mod.budget_dims(SETTINGS, preset)


def _spend(state: InvestigationState, tokens: int, output: int = 0) -> InvestigationState:
    return state.record_cost(cost_mod.new_entry(
        role="vision", input_tokens=tokens, output_tokens=output))


# ---------------------------------------------------------------------------
# T058：预算余额投影
# ---------------------------------------------------------------------------
def test_project_budget_only_carries_balance() -> None:
    prev = _tracked_state(used={"tokens": 400, "wall_s": 30, "frames": 400})
    result = inherit.project_budget(prev, SETTINGS)
    dims = result["dims"]
    preset = _preset()

    assert result["preset"] == "standard"
    # 只带余额：total 就是上一轮的 total-used，used 归零
    assert dims["tokens"]["previous_total"] == pytest.approx(preset["tokens"]["total"])
    assert dims["tokens"]["previous_used"] == pytest.approx(400.0)
    assert dims["tokens"]["total"] == pytest.approx(preset["tokens"]["total"] - 400.0)
    assert dims["tokens"]["balance"] == pytest.approx(dims["tokens"]["total"])
    assert result["budget"]["dims"]["tokens"] == {
        "total": pytest.approx(preset["tokens"]["total"] - 400.0), "used": 0.0,
    }
    assert dims["wall_s"]["total"] == pytest.approx(preset["wall_s"]["total"] - 30.0)
    # frames 上一轮刚好用尽 → 余额 0，必须显式标已耗尽
    assert dims["frames"]["total"] == pytest.approx(0.0)
    assert result["exhausted_axes"] == ["frames"]
    assert result["budget"]["stopped_by_budget"] is True

    assert result["budget"]["used_ratio"] == pytest.approx(0.0)
    assert result["budget"]["extension_locked"] is False
    assert result["budget"]["expansions"] == []
    assert result["budget"]["acknowledgement"] is None
    assert result["budget"]["threshold"] == pytest.approx(SETTINGS.investigation_budget_warn_ratio)

    assert result["declarations_zh"] and result["declarations_en"]
    assert any("余额" in item for item in result["declarations_zh"])
    assert any("balance" in item for item in result["declarations_en"])
    assert any("已用尽" in item for item in result["declarations_zh"])
    assert "预算投影" in result["summary_zh"]
    assert "budget projection" in result["summary_en"]


def test_project_budget_recomputes_preset_and_resets_run_state() -> None:
    prev = _tracked_state(preset="thorough", used={"tokens": 1000},
                          budget_patch={"extension_locked": True,
                                        "expansions": [{"expansion_id": "e1"}],
                                        "acknowledgement": {"approved": True},
                                        "stopped_by_budget": True,
                                        "used_ratio": 0.99})
    result = inherit.project_budget(prev, SETTINGS)
    thorough = _preset("thorough")

    assert result["preset"] == "thorough"
    assert result["preset_total"]["tokens"] == pytest.approx(thorough["tokens"]["total"])
    assert result["dims"]["tokens"]["total"] == pytest.approx(thorough["tokens"]["total"] - 1000.0)
    # 上一轮的运行状态不是余额：全部重置
    assert result["budget"]["extension_locked"] is False
    assert result["budget"]["expansions"] == []
    assert result["budget"]["acknowledgement"] is None
    assert result["budget"]["stopped_by_budget"] is False
    assert result["budget"]["used_ratio"] == pytest.approx(0.0)


def test_project_budget_untracked_axes_start_at_preset_total() -> None:
    prev = InvestigationState.new(question="q", lang="zh", video_id="v1",
                                  duration_s=DURATION, fps_measured=25.0)
    prev = prev.evolve(fingerprint=_cur())
    result = inherit.project_budget(prev, SETTINGS)
    preset = _preset()

    assert result["inherited_axes"] == []
    for axis in inherit.BUDGET_AXES:
        assert result["dims"][axis]["total"] == pytest.approx(preset[axis]["total"])
        assert result["dims"][axis]["balance"] is None
    assert result["exhausted"] is False
    assert result["budget"]["stopped_by_budget"] is False
    assert any("未跟踪" in item for item in result["declarations_zh"])
    assert any("untracked" in item for item in result["declarations_en"])


def test_project_budget_zero_balance_is_exhausted_not_unlimited() -> None:
    prev = _tracked_state(used={"tokens": 220000})
    result = inherit.project_budget(prev, SETTINGS)

    assert result["dims"]["tokens"]["total"] == pytest.approx(0.0)
    assert "tokens" in result["exhausted_axes"]
    assert result["budget"]["stopped_by_budget"] is True
    assert any("不得当成不限额度" in item for item in result["declarations_zh"])
    assert any("not unlimited" in item for item in result["declarations_en"])


def test_projection_uses_projected_budget_and_drops_reasoning_chain() -> None:
    prev = _tracked_state(used={"tokens": 400})
    prev = prev.add_step(phase="decide", op="catalog", decision="accepted")
    prev = _spend(prev, 100, 20)
    projected = inherit.project_inherited(
        prev, question="下一轮", lang="zh", video=VIDEO,
        settings=SETTINGS, conversation_id="c1")
    state, meta = projected

    assert state.budget["dims"]["tokens"] == {
        "total": pytest.approx(_preset()["tokens"]["total"] - 520.0), "used": 0.0,
    }
    assert state.budget["stopped_by_budget"] is False
    assert state.steps == [] and state.cost_entries == [], "不继承推理链与旧成本"

    budget_meta = meta["budget"]
    assert budget_meta["dims"]["tokens"]["previous_used"] == pytest.approx(520.0)
    assert budget_meta["declarations_zh"] and budget_meta["declarations_en"]
    inherited = {item["field"]: item for item in meta["inherited"]}
    assert inherited["budget_balance"]["count"] == len(budget_meta["inherited_axes"])
    assert "预算投影" in meta["summary_zh"]
    assert "budget projection" in meta["summary_en"]
    dropped = {item["field"]: item for item in meta["dropped"]}
    assert dropped["steps"]["reason_code"] == "reasoning_chain"
    assert dropped["budget"]["reason_code"] == "budget_usage_not_inherited"


def test_projected_budget_accumulates_across_rounds() -> None:
    preset_tokens = _preset()["tokens"]["total"]
    state = _tracked_state()
    state = _spend(state, 500)
    state = state.record_cost(cost_mod.new_entry(role="vision", input_tokens=100))
    round2 = inherit.project_inherited(state, question="第二轮", lang="zh", video=VIDEO,
                                       settings=SETTINGS, conversation_id="c1").state
    assert round2.budget["dims"]["tokens"]["total"] == pytest.approx(preset_tokens - 600.0)

    round2 = _spend(round2, 200)          # 第二轮已用 200
    round3 = inherit.project_inherited(round2, question="第三轮", lang="zh", video=VIDEO,
                                       settings=SETTINGS, conversation_id="c1").state
    # 余额继续累减：不是每轮重置回满额
    assert round3.budget["dims"]["tokens"]["total"] == pytest.approx(preset_tokens - 800.0)
    assert round3.budget["dims"]["tokens"]["used"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# T059：连续 3 轮追问（synthetic）
# ---------------------------------------------------------------------------
def _watch(state: InvestigationState, spans: list[tuple[float, float]]) -> InvestigationState:
    delta = {"inspected": [{"t_start": start, "t_end": end, "precision": "fine"}
                           for start, end in spans]}
    observations = list(state.observations)
    for start, end in spans:
        observations.append({"observation_id": f"obs_{len(observations) + 1}", "op": "focus",
                             "span": {"t_start": start, "t_end": end}})
    return state.evolve(coverage=coverage_mod.merge(state.coverage, delta),
                        observations=observations)


def _covered(state: InvestigationState) -> list[tuple[float, float]]:
    cov = state.coverage
    spans: list[tuple[float, float]] = []
    for lane in ("inspected", "measured", "sampled", "indexed"):
        for item in cov.get(lane) or []:
            spans.append((float(item.get("t_start") or 0.0), float(item.get("t_end") or 0.0)))
    return coverage_mod.normalize(spans, float(cov.get("duration_s") or DURATION))


def _overlap(span_a: list[tuple[float, float]],
             span_b: list[tuple[float, float]]) -> float:
    total = 0.0
    for a0, a1 in span_a:
        for b0, b1 in span_b:
            total += max(0.0, min(a1, b1) - max(a0, b0))
    return round(total, 6)


def _round_plan(prev: InvestigationState, requested: list[tuple[float, float]]) -> dict:
    """本轮"只增量"的取证计划：对照上一轮已看区间，算出新看与重复比例。"""
    normalized = coverage_mod.normalize(requested, DURATION)
    watched = coverage_mod.total_seconds(normalized)
    previous = _covered(prev)
    repeated = _overlap(normalized, previous)
    return {
        "requested": normalized,
        "new_total_s": watched,
        "repeated_s": repeated,
        "repeat_ratio": round(repeated / watched, 6) if watched > 0 else 0.0,
        "new_spans": coverage_mod.subtract(normalized, previous, DURATION),
        "coverage_before": coverage_mod.ratio(prev.coverage),
    }


def test_three_round_followups_are_incremental_and_hit_third_ordinal() -> None:
    settings = SETTINGS
    # 第 1 轮从空覆盖起步：看 A（6–8s），并花掉一部分预算
    state = _tracked_state()
    state = _spend(state, 500)
    ledger = ledger_mod.InstanceLedger(kind="pickup")

    rounds: list[dict] = []
    for index, question in enumerate(("第一轮", "第二轮", "第三轮"), start=1):
        if index > 1:
            # 每轮先读账本 → 指纹一致 → 只做增量
            assert inherit.interval_invalidation(_cur(), _cur(), spans=[(6.0, 8.0)])["verdict"] == "match"
            state = inherit.project_inherited(
                state, question=question, lang="zh", video=VIDEO,
                settings=settings, conversation_id="c1").state
            assert state.observations, "继承的观测必须还在（否则等于重看）"
            assert state.budget["dims"]["tokens"]["used"] == pytest.approx(0.0)
            assert state.steps == [], "不继承上一轮推理链"

        requested = {2: [(10.0, 12.0), (7.9, 8.1)], 3: [(14.0, 16.0), (11.9, 12.1)]}.get(
            index, [(6.0, 8.0)])
        plan = _round_plan(state, requested)
        assert plan["new_spans"], "每轮必须列出本轮新看区间"
        assert plan["new_total_s"] > 0
        if index > 1:
            assert 0.0 < plan["repeat_ratio"] <= 0.20, plan   # SC-003：≤20%
        rounds.append({"round": index, "question": question, **plan,
                       "coverage_before": state.coverage})
        state = _watch(state, requested)
        state = _spend(state, 300)
        # 每轮各自新增"一次发生"：第 1 次在 A，第 2/3 次在后续增量窗口
        ledger.add({1: 6.5, 2: 10.5, 3: 14.5}[index],
                   {1: 6.9, 2: 10.9, 3: 14.9}[index],
                   method="bbox_gap_pixel_heuristic",
                   measurement=ledger_mod.Measurement(
                       value=0.0, unit="px", method="bbox_gap_pixel_heuristic"),
                   evidence=({1: "frame_0156", 2: "frame_0262", 3: "frame_0362"}[index],),
                   instance_id=f"inst_{index}")

    # 三轮累计看过的区间严格变多；每轮都有新看区间（回答可列出）
    assert rounds[0]["coverage_before"] != rounds[2]["coverage_before"]
    assert all(round_item["new_spans"] for round_item in rounds)
    assert len({tuple(round_item["requested"]) for round_item in rounds}) == 3
    # 重复取证窗口 ≤20%（第 2/3 轮）
    assert rounds[1]["repeat_ratio"] <= 0.20
    assert rounds[2]["repeat_ratio"] <= 0.20

    # 三轮累计 3 次发生；"第 3 次"必须能定位到 instance_id 与证据帧
    ordinal_map = ledger.ordinal_map("pickup")
    assert [row["ordinal"] for row in ordinal_map] == [1, 2, 3]
    third_row = ordinal_map[2]
    instance = ledger.get(third_row["instance_id"])
    assert instance is not None
    # 机制级回答载荷："第 3 次"必须命中 instance_id + 证据帧，而不是一句自然语言
    answer = {"ordinal": third_row["ordinal"],
              "instance_id": third_row["instance_id"],
              "at": third_row["at"],
              "evidence": list(instance.evidence)}
    assert answer["instance_id"] == "inst_3"
    assert answer["at"] == pytest.approx(14.5)
    assert answer["evidence"] == ["frame_0362"]
    assert ledger.count("pickup")["count"] == 3


def test_fingerprint_mismatch_blocks_reuse_before_watching(tmp_path) -> None:
    db = Database(tmp_path / "multi_turn.db")
    state = _tracked_state()
    state = _watch(state, [(6.0, 8.0)])
    investigation_store.save(db, state, tenant_id="t1", user_id="u1", conversation_id="c1")

    result = inherit.resume_projection(
        db, tenant_id="t1", user_id="u1", video_id="v1", conversation_id="c1",
        current_fingerprint=_cur(content_sha256="changed"), settings=SETTINGS)
    assert result.status == "refused"
    assert result.reason_code == "content_changed"
    assert result.state is None and result.projection is None
    assert "作废" in result.reason_zh and result.reason_en


def test_budget_keeps_accumulating_when_reusing_each_round() -> None:
    state = _tracked_state()
    previous_remaining = state.budget["dims"]["tokens"]["total"]
    for index in range(3):
        state = _spend(state, 100)
        if index == 2:
            break
        state = inherit.project_inherited(
            state, question=f"第{index + 2}轮", lang="zh", video=VIDEO,
            settings=SETTINGS, conversation_id="c1").state
        assert state.budget["dims"]["tokens"]["used"] == pytest.approx(0.0)
        current = state.budget["dims"]["tokens"]["total"]
        assert current == pytest.approx(previous_remaining - 100.0)
        previous_remaining = current
