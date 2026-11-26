"""030 最小执行器：拓扑执行、失败三态、Claim 上限、分支/checkpoint/取消/缓存。

覆盖 T022（真实 handler 拓扑执行的基础语义）、T031（when 分支 / checkpoint / 取消 /
失败处置）、T033（内容寻址缓存 / 模型节点非确定性）。
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest

from panoptes.agent.playbook import compile as playbook_compile
from panoptes.agent.playbook.execute import execute_flow
from panoptes.capabilities import node_adapters
from panoptes.scenario.playbooks.schema import PackFlow

from playbook_helpers import flow, node, payload


def handlers(claim_status: str = "confirmed") -> dict[str, Any]:
    def boom(_node, _inputs):
        raise RuntimeError("pipeline down")

    return {
        "video.input": lambda n, i: {"video": "v1"},
        "time.scope": lambda n, i: {"video": i.get("video"), "window": {"t0": 0, "t1": 10}},
        "skill.traffic": lambda n, i: {
            "events": [{"id": "e1"}],
            "coverage": {"duration_ratio": 1.0},
        },
        "evidence.bind": lambda n, i: {
            "evidence": {"frame": [1], "measurement": 1.0, "quote": "collision"},
        },
        "claim.emit": lambda n, i: {"claims": [{"id": "c1", "status": claim_status}]},
        "report.compose": lambda n, i: {"report": {"zh": "报告", "en": "report"}},
        "_boom": boom,
    }


def _result(trace, node_id: str):
    return next(item for item in trace.results if item.node_id == node_id)


# ---------------------------------------------------------------------------
# 拓扑 / 失败三态
# ---------------------------------------------------------------------------


def test_execute_linear_flow():
    trace = execute_flow(flow(), handlers(), {"video": "v1"})
    assert trace.status == "ok"
    assert [item.node_id for item in trace.results] == [
        "input", "scope", "skill", "evidence", "claim", "report",
    ]
    assert all(item.status == "ok" for item in trace.results)
    assert trace.claims == [{"id": "c1", "status": "confirmed"}]
    assert trace.coverage["duration_ratio"] == 1.0
    assert trace.as_dict()["status"] == "ok"


def test_claim_ceiling_exceeded_is_rejected():
    data = payload()
    data["claim_ceiling"] = "suspected"
    data["evidence_contract"]["min_coverage"] = "index_only"
    data["evidence_contract"]["fine_coverage_for_confirmed"] = False
    source = PackFlow.model_validate(data)
    trace = execute_flow(source, handlers("confirmed"), {"video": "v1"})
    assert trace.status == "failed"
    assert any("claim_ceiling_exceeded" in item.error for item in trace.results)


def test_claim_ceiling_rejection_is_atomic_and_recorded():
    data = payload()
    data["claim_ceiling"] = "suspected"
    data["evidence_contract"]["min_coverage"] = "index_only"
    data["evidence_contract"]["fine_coverage_for_confirmed"] = False
    source = PackFlow.model_validate(data)
    h = handlers()
    h["claim.emit"] = lambda n, i: {
        "claims": [
            {"id": "c_ok", "status": "suspected"},
            {"id": "c_bad", "status": "confirmed"},
        ]
    }
    trace = execute_flow(source, h, {"video": "v1"})
    # 越级 Claim 一条都不入 trace，且能定位到具体 Claim / 节点
    assert trace.claims == []
    assert trace.claim_rejections and trace.claim_rejections[0]["claim_id"] == "c_bad"
    assert trace.claim_rejections[0]["claim_ceiling"] == "suspected"
    assert _result(trace, "claim").code == "claim_ceiling_exceeded"


def test_missing_handler_degrades_honestly(monkeypatch):
    h = handlers()
    h.pop("skill.traffic")
    # T017 之后 6 个 skill.* 有内置适配器；本用例测的是“全都没有 handler”的路径，
    # 因此显式屏蔽适配器查找（否则命中真实管线适配器，测的就不是 handler_missing）。
    monkeypatch.setattr(node_adapters, "get_handler", lambda node_type: None)
    trace = execute_flow(flow(), h, {"video": "v1"})
    assert trace.status == "degraded"
    result = _result(trace, "skill")
    assert result.status == "degraded"
    assert "handler_missing" in result.error
    assert "skill:handler_missing" in trace.degradations


def test_handler_error_respects_degrade_policy():
    h = handlers()
    h["skill.traffic"] = h["_boom"]
    trace = execute_flow(flow(), h, {"video": "v1"})
    assert trace.status == "degraded"
    result = _result(trace, "skill")
    assert result.status == "degraded"
    assert "handler_error" in result.error


def test_when_false_skips_node():
    data = payload()
    node(data, "claim")["when"] = "never"
    source = PackFlow.model_validate(data)
    trace = execute_flow(source, handlers(), {"video": "v1", "vars": {"never": False}})
    result = _result(trace, "claim")
    assert result.status == "skipped"
    assert result.error == "when_false:never"


def test_stop_policy_skips_downstream():
    data = payload()
    node(data, "claim")["on_failure"] = {"action": "stop", "report_to": "report"}
    source = PackFlow.model_validate(data)
    h = handlers()
    h["claim.emit"] = h["_boom"]
    trace = execute_flow(source, h, {"video": "v1"})
    assert trace.status == "failed"
    report = _result(trace, "report")
    assert report.status == "skipped"


def test_structured_unavailable_is_never_ok():
    """handler 返回结构化失败时不得当成 ok，也不得凭空给出 events。"""
    h = handlers()
    h["skill.traffic"] = lambda n, i: {
        "status": "unavailable",
        "reason": "model_missing",
        "detail_zh": "模型权重缺失",
        "detail_en": "model weights missing",
    }
    h["claim.emit"] = lambda n, i: {
        "claims": [] if i.get("events") is None else [{"id": "c1", "status": "suspected"}]
    }
    trace = execute_flow(flow(), h, {"video": "v1"})
    result = _result(trace, "skill")
    assert result.status == "degraded"
    assert result.code == "unavailable"
    assert "events" not in result.output
    assert trace.claims == []  # 上游没数据时不得凭空产出 Claim
    assert trace.status == "degraded"


def test_unknown_status_code_is_not_silently_ok():
    h = handlers()
    h["skill.traffic"] = lambda n, i: {"status": "confirmed"}
    trace = execute_flow(flow(), h, {"video": "v1"})
    result = _result(trace, "skill")
    assert result.status == "degraded"
    assert "unknown_status:confirmed" in result.error


def test_source_node_binds_flow_inputs_by_default():
    seen: dict[str, Any] = {}

    def video_input(n, i):
        seen.update(i)
        return {"video": "v1"}

    h = handlers()
    h["video.input"] = video_input
    execute_flow(flow(), h, {"video": "v1"})
    assert seen == {"video": "v1"}


# ---------------------------------------------------------------------------
# T031 分支 / checkpoint / 取消 / 失败处置
# ---------------------------------------------------------------------------


def test_when_negation_expresses_a_two_way_branch():
    data = payload()
    node(data, "claim")["when"] = "!flag"
    source = PackFlow.model_validate(data)
    trace = execute_flow(source, handlers(), {"video": "v1", "vars": {"flag": True}})
    claim = _result(trace, "claim")
    assert claim.status == "skipped"
    assert claim.error == "when_false:!flag"
    assert trace.status == "ok"


def test_unknown_when_passes_but_is_traced():
    data = payload()
    node(data, "claim")["when"] = "undeclared_flag"
    source = PackFlow.model_validate(data)
    trace = execute_flow(source, handlers(), {"video": "v1"})
    assert _result(trace, "claim").status == "ok"
    assert "when_unknown:undeclared_flag" in trace.warnings


def test_ir_cannot_express_loops_or_subflows():
    """IR 没有 loop/subflow 字段（extra=forbid）：不允许凭空造语法。"""
    from pydantic import ValidationError

    data = payload()
    data["nodes"][2]["loop"] = {"max_iterations": 3}
    with pytest.raises(ValidationError):
        PackFlow.model_validate(data)


def test_checkpoint_without_handler_follows_on_failure():
    data = payload()
    node(data, "claim")["checkpoint"] = True
    node(data, "claim")["on_failure"] = {"action": "degrade", "report_to": "report"}
    source = PackFlow.model_validate(data)
    trace = execute_flow(source, handlers(), {"video": "v1"})
    claim = _result(trace, "claim")
    assert claim.status == "degraded"
    assert "checkpoint_no_handler" in claim.error
    assert "claim:checkpoint_no_handler" in trace.degradations
    # 未经人工确认，节点本身没有被执行
    assert claim.output == {}
    assert trace.status == "degraded"


def test_checkpoint_with_handler_waits_for_decision():
    data = payload()
    node(data, "claim")["checkpoint"] = True
    source = PackFlow.model_validate(data)
    seen: list[str] = []

    def confirm(n, i):
        seen.append(n.id)
        return {"decision": "approve"}

    trace = execute_flow(source, handlers(), {"video": "v1", "confirm": confirm})
    claim = _result(trace, "claim")
    assert claim.status == "ok"
    assert claim.checkpoint["approved"] is True
    assert seen == ["claim"]
    assert trace.status == "ok"


def test_checkpoint_reject_stops_downstream():
    data = payload()
    node(data, "claim")["checkpoint"] = True
    source = PackFlow.model_validate(data)
    trace = execute_flow(
        source, handlers(), {"video": "v1", "confirm": lambda n, i: {"approved": False}}
    )
    claim = _result(trace, "claim")
    assert claim.status == "failed"
    assert claim.code == "checkpoint_rejected"
    assert _result(trace, "report").status == "skipped"
    assert trace.status == "failed"


def test_checkpoint_timeout_degrades():
    data = payload()
    node(data, "claim")["checkpoint"] = True
    source = PackFlow.model_validate(data)

    def slow(n, i):
        time.sleep(0.3)
        return {"decision": "approve"}

    trace = execute_flow(
        source,
        handlers(),
        {"video": "v1", "confirm": slow, "confirm_timeout_s": 0.05},
    )
    claim = _result(trace, "claim")
    assert claim.status == "degraded"
    assert claim.code == "timeout"
    assert "checkpoint_timeout" in claim.error
    assert "claim:timeout" in trace.degradations


def test_human_confirm_node_uses_handler_decision():
    data = payload()
    node(data, "claim")["type"] = "human.confirm"
    node(data, "claim")["inputs"] = {}
    source = PackFlow.model_validate(data)
    h = handlers()
    h["human.confirm"] = lambda n, i: {"decision": {"verdict": "approved"}}
    trace = execute_flow(source, h, {"video": "v1"})
    claim = _result(trace, "claim")
    assert claim.status == "ok"
    assert claim.output["approved"] is True
    assert trace.status == "ok"


def test_cancel_event_stops_new_nodes_and_keeps_finished_results():
    data = payload()
    source = PackFlow.model_validate(data)
    event = threading.Event()
    h = handlers()

    def skill(n, i):
        event.set()
        return {"events": [{"id": "e1"}], "coverage": {"duration_ratio": 1.0}}

    h["skill.traffic"] = skill
    trace = execute_flow(source, h, {"video": "v1"}, cancel_event=event)
    statuses = {item.node_id: item.status for item in trace.results}
    assert statuses["input"] == "ok"
    assert statuses["skill"] == "ok"
    assert statuses["evidence"] == "cancelled"
    assert statuses["claim"] == "cancelled"
    assert trace.cancelled is True
    assert trace.status == "cancelled"
    # 已完成结果保留（不是清空重来）
    assert _result(trace, "skill").output["events"] == [{"id": "e1"}]


def test_cancel_callable_before_start_marks_everything_cancelled():
    trace = execute_flow(flow(), handlers(), {"video": "v1"}, cancel=lambda: True)
    assert trace.status == "cancelled"
    assert all(item.status == "cancelled" for item in trace.results)
    assert all(item.error == "cancelled_before_start" for item in trace.results)


def test_retry_action_retries_then_succeeds():
    data = payload()
    node(data, "skill")["on_failure"] = {"action": "retry", "max_retries": 2, "report_to": "report"}
    source = PackFlow.model_validate(data)
    calls = {"n": 0}

    def flaky(n, i):
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("transient")
        return {"events": [{"id": "e1"}], "coverage": {"duration_ratio": 1.0}}

    h = handlers()
    h["skill.traffic"] = flaky
    trace = execute_flow(source, h, {"video": "v1"})
    skill = _result(trace, "skill")
    assert skill.status == "ok"
    assert skill.attempts == 3
    assert calls["n"] == 3


def test_retry_exhausted_degrades_with_explicit_code():
    data = payload()
    node(data, "skill")["on_failure"] = {"action": "retry", "max_retries": 1, "report_to": "report"}
    source = PackFlow.model_validate(data)

    def always_down(n, i):
        raise RuntimeError("still down")

    h = handlers()
    h["skill.traffic"] = always_down
    trace = execute_flow(source, h, {"video": "v1"})
    skill = _result(trace, "skill")
    assert skill.status == "degraded"
    assert "retry_exhausted(2)" in skill.error
    assert _result(trace, "skill").attempts == 2
    assert "skill:retry_exhausted" in trace.degradations


def test_replan_action_is_explicitly_not_implemented():
    data = payload()
    node(data, "skill")["on_failure"] = {"action": "replan", "report_to": "report"}
    source = PackFlow.model_validate(data)
    h = handlers()
    h["skill.traffic"] = h["_boom"]
    trace = execute_flow(source, h, {"video": "v1"})
    skill = _result(trace, "skill")
    assert skill.status == "degraded"
    assert skill.code == "not_implemented"
    assert "not_implemented:replan" in skill.error
    assert "skill:not_implemented" in trace.degradations


def test_ask_user_action_fails_and_stops():
    data = payload()
    node(data, "skill")["on_failure"] = {"action": "ask_user", "report_to": "report"}
    source = PackFlow.model_validate(data)
    h = handlers()
    h["skill.traffic"] = h["_boom"]
    trace = execute_flow(source, h, {"video": "v1"})
    skill = _result(trace, "skill")
    assert skill.status == "failed"
    assert "awaiting_user:" in skill.error
    assert _result(trace, "claim").status == "skipped"


def test_conflicts_are_kept_side_by_side():
    h = handlers()
    h["claim.emit"] = lambda n, i: {
        "claims": [{"id": "c1", "status": "suspected"}],
        "conflicts": [{"event_id": "e1", "kind": "measurement_vs_model"}],
    }
    trace = execute_flow(flow(), h, {"video": "v1"})
    assert trace.conflicts == [{"event_id": "e1", "kind": "measurement_vs_model"}]
    assert trace.claims[0]["status"] == "suspected"


# ---------------------------------------------------------------------------
# T033 内容寻址缓存
# ---------------------------------------------------------------------------


def test_content_key_is_deterministic_and_content_addressed():
    source = flow()
    skill = source.node("skill")
    key = playbook_compile.content_key(source, skill, {"video": "v1"})
    assert len(key) == 64
    assert key == playbook_compile.content_key(source, skill, {"video": "v1"})
    assert key != playbook_compile.content_key(source, skill, {"video": "v2"})
    data = payload()
    node(data, "skill")["params"] = {"lang": "en"}
    other = PackFlow.model_validate(data)
    assert playbook_compile.content_key(other, other.node("skill"), {"video": "v1"}) != key


def test_cache_returns_cached_output_and_marks_hit():
    cache: dict[str, Any] = {}
    calls = {"n": 0}

    def counted(n, i):
        calls["n"] += 1
        return {"events": [{"id": "e1"}], "coverage": {"duration_ratio": 1.0}}

    h = handlers()
    h["skill.traffic"] = counted
    source = flow()
    first = execute_flow(source, h, {"video": "v1"}, cache=cache)
    second = execute_flow(source, h, {"video": "v1"}, cache=cache)
    assert calls["n"] == 1  # 第二次全部命中缓存
    assert first.cache["hits"] == 0
    assert second.cache["hits"] >= 1
    assert any(item.cache_hit for item in second.results)
    assert second.claims == first.claims
    assert second.status == first.status == "ok"


def test_degraded_output_is_not_cached():
    cache: dict[str, Any] = {}
    h = handlers()
    h["skill.traffic"] = lambda n, i: {
        "status": "unavailable",
        "reason": "model_missing",
        "detail_zh": "缺模型",
        "detail_en": "missing model",
    }
    execute_flow(flow(), h, {"video": "v1"}, cache=cache)
    # 故障不写成永久事实：缓存里不能出现 unavailable 结果
    assert all(
        not (isinstance(value, dict) and value.get("status") == "unavailable")
        for value in cache.values()
    )


def test_model_node_is_not_cached_and_marked_nondeterministic():
    data = payload()
    node(data, "skill")["operator"] = "agent"
    node(data, "skill")["model"] = {"tier": "fast", "deterministic": False, "max_calls": 2}
    source = PackFlow.model_validate(data)
    calls = {"n": 0}

    def counted(n, i):
        calls["n"] += 1
        return {"events": [{"id": "e1"}], "coverage": {"duration_ratio": 1.0}}

    h = handlers()
    h["skill.traffic"] = counted
    cache: dict[str, Any] = {}
    execute_flow(source, h, {"video": "v1"}, cache=cache)
    trace = execute_flow(source, h, {"video": "v1"}, cache=cache)
    skill = _result(trace, "skill")
    assert calls["n"] == 2  # 模型节点不参与缓存
    assert skill.deterministic is False
    assert skill.cache_hit is False
    assert skill.cache_key == ""
    assert skill.model["model"] is None
    assert skill.model["prompt_version"] is None
    assert skill.model["seed"] is None
    assert trace.cache["non_deterministic"] >= 1
    assert skill.as_dict()["deterministic"] is False


# ---------------------------------------------------------------------------
# dry-run（零 token）
# ---------------------------------------------------------------------------


def test_dry_run_is_zero_token_and_lists_handlers():
    info = playbook_compile.dry_run(flow(), handlers=handlers())
    assert info["zero_token"] is True
    assert info["params_validated"] is False
    assert info["blocked_by_missing_handler"] == []
    assert info["plan"]["ir_hash"] == flow().semantic_hash()
    assert [item["node_id"] for item in info["nodes"]] == [
        item.id for item in flow().nodes
    ]


def test_dry_run_previews_when_branch_and_missing_handler():
    data = payload()
    node(data, "claim")["when"] = "flag"
    source = PackFlow.model_validate(data)
    info = playbook_compile.dry_run(
        source, context={"vars": {"flag": False}}, handlers=handlers()
    )
    assert "claim" in info["skipped_by_when"]

    bare = playbook_compile.dry_run(flow(), handlers={"_boom": lambda n, i: {}})
    # node_adapters 内置 handler 仍会被识别（T017 之后不应误报 blocked）
    assert bare["blocked_by_missing_handler"] == []
    assert {item["handler"] for item in bare["nodes"]} == {"registered"}


def test_declared_deterministic_node_with_observed_model_calls_is_not_cached():
    """IR 声明确定性、但输出显示真的调了模型：不缓存，并把实际调用数写进 trace。"""
    cache: dict[str, Any] = {}
    calls = {"n": 0}

    def priced(n, i):
        calls["n"] += 1
        return {
            "events": [{"id": "e1"}],
            "coverage": {"duration_ratio": 1.0},
            "usage": {"calls": 3, "input_tokens": 900},
        }

    h = handlers()
    h["skill.traffic"] = priced
    source = flow()
    execute_flow(source, h, {"video": "v1"}, cache=cache)
    trace = execute_flow(source, h, {"video": "v1"}, cache=cache)
    skill = _result(trace, "skill")
    assert calls["n"] == 2  # 没有因“声明确定性”而被缓存
    assert skill.cache_hit is False
    assert skill.model_calls == 3
    assert "model_calls_observed:skill:3" in trace.warnings
    assert trace.cache["skipped_model_calls"] >= 1
