"""T083：`run_pipeline` 规划器（033 P8 · S2 · FR-005/007/008/009）。

只测库层规划与拒绝语义，不建任务、不跑管线：

1. 合法输入 → `task_spec`（含 pack/mode/preset/预算） + 启发式 `cost_estimate` + 确认要求；
2. 包不存在/外部包无实现/film 包不属管线 → `capability_gap` 且给可用替代；
3. 预算不够（套餐门禁）→ `budget_insufficient`，不硬跑；
4. monitoring 缺 zones → 明确拒绝（不得静默用默认区域）；
5. 任务关联只校验形状（task_id/video task 一致），DB 归属由平台校验；
6. 模型/视觉能力声明缺失或不通过 → 具体缺口；未声明则如实标"未校验"。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import pipeline_tool as pt
from panoptes.agent.loop import service
from panoptes.platform.config import PlatformSettings

SETTINGS = PlatformSettings()
VIDEO = {"id": "v_0123456789abcdef", "duration_s": 42.58, "fps": 25.0}


def estimate(preset: str = "standard") -> dict:
    return service.estimate(settings=SETTINGS, video=VIDEO, preset=preset)


def tight_budget(frames: int = 5, tokens: int = 100) -> dict:
    return {"preset": "fast", "dims": {
        "tokens": {"total": float(tokens)}, "wall_s": {"total": 10.0},
        "cpu_s": {"total": 10.0}, "frames": {"total": float(frames)},
    }}


def plan(**overrides) -> dict:
    args = {"video": VIDEO, "pack": "traffic", "question": "有没有发生交通事故？",
            "budget": estimate(), "settings": SETTINGS}
    args.update(overrides)
    return pt.plan_pipeline(**args)


# ---------------------------------------------------------------------------
# 合法规划
# ---------------------------------------------------------------------------
def test_valid_plan_builds_task_spec_and_estimate() -> None:
    result = plan()
    assert result["ok"] is True
    spec = result["task_spec"]
    assert spec["video_id"] == VIDEO["id"]
    assert spec["pack"] == "traffic"
    assert spec["mode"] == "analyze"
    assert spec["analysis_mode"] == "collision"
    assert spec["concern"] == "有没有发生交通事故？"
    assert spec["preset"] == "standard"
    assert spec["budget_totals"]["tokens"] == pytest.approx(220000.0)
    assert spec["association"] == "new"
    assert spec["requires_acknowledgement"] is False

    estimate_body = result["cost_estimate"]
    assert estimate_body["is_estimate"] is True
    assert estimate_body["required"]["frames"] >= 8
    assert estimate_body["required"]["tokens"] == estimate_body["required"]["frames"] * pt.TOKENS_PER_FRAME
    assert estimate_body["required"]["calls"] == pt.ESTIMATED_CALLS
    assert "不是报价" in estimate_body["basis_zh"]
    assert "not a quote" in estimate_body["basis_en"]
    assert "currency" not in estimate_body and "price" not in estimate_body
    assert result["cost_hint"] is result["cost_estimate"]

    assert result["requires_confirmation"] is True
    codes = [item["code"] for item in result["reasons"]]
    assert "pipeline_billable" in codes
    assert "cost_is_estimate" in codes
    assert "capabilities_unverified" in codes


def test_statistics_pack_maps_to_statistics_mode() -> None:
    result = plan(pack="flow_stats", question="统计一下车流量")
    assert result["ok"] is True
    assert result["task_spec"]["mode"] == "statistics"
    assert result["task_spec"]["analysis_mode"] == "statistics"


def test_unlimited_budget_still_executable_but_requires_ack() -> None:
    result = plan(budget="unlimited")
    assert result["ok"] is True
    assert result["requires_confirmation"] is True
    assert result["task_spec"]["requires_acknowledgement"] is True
    codes = [item["code"] for item in result["confirmation_reasons"]]
    assert "unlimited_requires_ack" in codes
    assert "预估" in result["confirmation_reasons"][-1]["zh"]


def test_plan_is_deterministic_for_same_inputs() -> None:
    first = plan()
    second = plan()
    assert first == second


# ---------------------------------------------------------------------------
# 场景包 / 能力缺口
# ---------------------------------------------------------------------------
def test_missing_pack_returns_capability_gap_with_alternatives() -> None:
    result = plan(pack="not_a_pack")
    assert result["ok"] is False
    gap = result["capability_gap"]
    assert gap["reason_code"] == "pack_not_found"
    assert gap["missing_port"] == "scenario_pack"
    assert gap["detail_zh"] and gap["detail_en"]
    alternatives = {item["action"]: item for item in gap["alternatives"]}
    assert alternatives["pick_pack"]["available"] is True
    assert "traffic" in alternatives["pick_pack"]["packs"]
    assert alternatives["observe_only"]["available"] is True
    assert result["reason_zh"] == gap["detail_zh"]
    assert result["requires_confirmation"] is False
    assert result["cost_estimate"] is None


def test_empty_pack_name_is_a_gap_not_a_crash() -> None:
    result = plan(pack="")
    assert result["ok"] is False
    assert result["capability_gap"]["reason_code"] == "pack_missing"
    assert result["capability_gap"]["alternatives"][0]["packs"]


def test_declarative_pack_without_implementation_is_reported(monkeypatch) -> None:
    from panoptes.packs.loader import PackError

    def _raise(*args, **kwargs):
        raise PackError("pack_no_implementation", "declarative only")

    monkeypatch.setattr(pt.packs_loader, "load_execution", _raise)
    result = plan(pack="external_pack")
    gap = result["capability_gap"]
    assert gap["reason_code"] == "pack_no_implementation"
    assert "只有声明" in gap["detail_zh"]
    assert "no Python implementation" in gap["detail_en"]
    assert any(item["action"] == "observe_only" for item in gap["alternatives"])


def test_film_pack_is_not_a_pipeline_target() -> None:
    result = plan(pack="film_index", question="刘三姐有哪些场景？")
    gap = result["capability_gap"]
    assert gap["reason_code"] == "pack_not_pipeline"
    assert "film" in gap["detail_zh"]
    assert any(item["action"] == "use_dedicated_entry" for item in gap["alternatives"])


def test_monitoring_pack_requires_explicit_zones() -> None:
    missing = plan(pack="zone_intrusion", question="有人闯入区域吗？")
    assert missing["ok"] is False
    assert missing["capability_gap"]["reason_code"] == "params_missing"
    assert "zones" in missing["capability_gap"]["detail_zh"]

    bad_zones = plan(pack="zone_intrusion", question="有人闯入区域吗？",
                     params={"zones": [{"polygon": [[10, 10], [100, 10]]}]})
    assert bad_zones["ok"] is False
    assert bad_zones["capability_gap"]["reason_code"] == "params_invalid"
    assert "3" in bad_zones["capability_gap"]["detail_zh"]

    zones = [{"polygon": [[10, 10], [100, 10], [100, 100], [10, 100]]}]
    ok = plan(pack="zone_intrusion", question="有人闯入区域吗？", params={"zones": zones})
    assert ok["ok"] is True
    assert ok["task_spec"]["mode"] == "monitoring"
    assert ok["task_spec"]["params"]["zones"] == zones


def test_model_and_vision_capability_gaps() -> None:
    no_model = plan(capabilities={"model_configured": False})
    assert no_model["ok"] is False
    assert no_model["capability_gap"]["reason_code"] == "model_not_configured"

    no_vision = plan(capabilities={"model_configured": True, "vision_ok": False})
    assert no_vision["ok"] is False
    assert no_vision["capability_gap"]["reason_code"] == "model_not_verified"
    assert any(item["action"] == "scan_only" for item in no_vision["capability_gap"]["alternatives"])

    unverified = plan(capabilities=None)
    assert unverified["ok"] is True
    assert "capabilities_unverified" in [item["code"] for item in unverified["reasons"]]


def test_investigation_disabled_blocks_pipeline() -> None:
    settings = PlatformSettings()
    settings.investigation_enabled = False
    result = plan(settings=settings)
    assert result["ok"] is False
    assert result["capability_gap"]["reason_code"] == "investigation_disabled"


# ---------------------------------------------------------------------------
# 预算（套餐门禁）
# ---------------------------------------------------------------------------
def test_budget_insufficient_is_a_gap_with_alternatives() -> None:
    result = plan(budget=tight_budget())
    assert result["ok"] is False
    gap = result["capability_gap"]
    assert gap["reason_code"] == "budget_insufficient"
    assert "frames" in gap["detail_zh"] and "tokens" in gap["detail_zh"]
    actions = {item["action"] for item in gap["alternatives"]}
    assert {"raise_preset", "narrow_scope", "observe_only"} <= actions


def test_invalid_preset_is_rejected() -> None:
    result = plan(budget="cheap")
    gap = result["capability_gap"]
    assert gap["reason_code"] == "preset_invalid"
    assert "fast" in gap["detail_zh"] and "unlimited" in gap["detail_en"]


def test_malformed_budget_is_rejected_instead_of_silently_defaulted() -> None:
    result = plan(budget={"preset": "fast", "dims": {"frames": {"total": 10.0}}})
    assert result["ok"] is False
    assert result["capability_gap"]["reason_code"] == "budget_malformed"
    assert "静默" in result["capability_gap"]["detail_zh"]


def test_missing_budget_defaults_to_standard_and_declares_it() -> None:
    result = plan(budget=None)
    assert result["ok"] is True
    assert result["task_spec"]["preset"] == "standard"
    assert "budget_defaulted" in [item["code"] for item in result["reasons"]]


# ---------------------------------------------------------------------------
# 任务关联 / 输入校验
# ---------------------------------------------------------------------------
def test_task_association_shape_and_video_mismatch() -> None:
    linked = plan(task_id="task_0123456789")
    assert linked["ok"] is True
    assert linked["task_spec"]["association"] == "attach_existing"
    assert linked["task_spec"]["task_id"] == "task_0123456789"
    assert "task_association_unverified" in [item["code"] for item in linked["reasons"]]

    invalid = plan(task_id="bad id!")
    assert invalid["ok"] is False
    assert invalid["capability_gap"]["reason_code"] == "task_id_invalid"

    mismatch = plan(task_id="task_other", video={**VIDEO, "task_id": "task_self"})
    assert mismatch["ok"] is False
    assert mismatch["capability_gap"]["reason_code"] == "task_video_mismatch"


def test_question_and_video_validation() -> None:
    assert plan(question="   ")["capability_gap"]["reason_code"] == "question_missing"
    assert plan(video={})["capability_gap"]["reason_code"] == "video_missing"
    assert plan(video={"duration_s": 10.0})["capability_gap"]["reason_code"] == "video_id_missing"
    assert plan(video={"id": "v1"})["capability_gap"]["reason_code"] == "video_duration_unknown"

    truncated = plan(question="查" * (pt.QUESTION_MAX_CHARS + 50))
    assert truncated["ok"] is True
    assert len(truncated["task_spec"]["concern"]) == pt.QUESTION_MAX_CHARS
    assert "question_truncated" in [item["code"] for item in truncated["reasons"]]
