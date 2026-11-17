"""043 T184：把「子问题图 / 假设集」接进唯一主循环链的生产工具带。

三个断言方向：

* **模型提议、会话拥有身份**：调查 id、子问题 id、假设 id 与结构性样板
  （验收判据、证据政策、时间戳）都由会话派生，模型只提供意图与证据引用。
* **不得凭空造证**：引用的证据 id 必须已经在本次会话被接受的观测里，否则拒绝。
* **提议落地走同一条 revision 通道**：工具只提议，会话在自己的合并路径里
  复核并写入下一个 WorkingSet revision，不存在第二条写入路径。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    RequiredEvidence,
)
from panoptes.agent.session.object_tools import (
    ObjectToolError,
    apply_hypothesis_action,
    apply_question_action,
)
from panoptes.agent.session.state import HypothesisSet
from panoptes.agent.session.runtime import ToolObservationHook

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 17, 6, 0, tzinfo=UTC)
INV = "inv_object_tools"


def _text(zh: str = "文本", en: str = "Text") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _graph() -> QuestionGraph:
    criterion = AcceptanceCriterion(
        criterion_id="crit_answer",
        kind="answer",
        description=_text("回答判据", "Answer criterion"),
        evidence_policy_ref="policy/standard@1",
    )
    evidence = RequiredEvidence(
        claim_types=("other",),
        observation_kinds=("visual",),
        measurement_requirement="not_applicable",
        measurement_not_applicable_reason=_reason(),
        control_policy_ref=None,
        min_independent_sources=1,
    )
    node = QuestionNode(
        question_id="q_root",
        parent_id=None,
        text=_text("画面里发生了什么", "What happened"),
        requirement="required",
        acceptance_criteria=(criterion,),
        required_evidence=evidence,
        delivery_ids=("del_report",),
        allowed_terminal_states=("satisfied", "falsified"),
        status="investigating",
    )
    return QuestionGraph(
        question_graph_id="qg_object_tools",
        investigation_id=INV,
        revision=1,
        as_of=NOW,
        supersedes_graph_id=None,
        root_question_ids=("q_root",),
        questions=(node,),
        status="open",
    )


def _reason(code: str = "reason"):
    from panoptes.agent.session.contracts import Reason

    return Reason(code=code, text=_text("原因", "Reason"))


def _hypothesis_set() -> HypothesisSet:
    return HypothesisSet(
        hypothesis_set_id="hs_object_tools",
        investigation_id=INV,
        revision=1,
        as_of=NOW,
        status="open",
        hypotheses=(),
        supersedes_set_id=None,
    )


# --- 模型提议：结构样板由会话派生 ---------------------------------------------


def test_adding_a_sub_question_derives_the_structural_boilerplate() -> None:
    """模型只给意图；判据、证据政策与 id 由会话派生。"""

    graph = _graph()
    updated = apply_question_action(
        graph,
        action="add",
        text_zh="谁拿走了东西",
        text_en="who took it",
        requirement="required",
    )
    assert updated.revision == graph.revision + 1
    child = next(node for node in updated.questions if node.parent_id == "q_root")
    assert child.requirement == "required"
    assert child.status == "investigating"
    assert child.acceptance_criteria[0].criterion_id == f"{child.question_id}_ac1"
    assert child.acceptance_criteria[0].evidence_policy_ref == "investigation-session-claim-policy@1.0"
    assert child.required_evidence.min_independent_sources == 1
    # 调查 id 归会话所有，模型无法改写。
    assert updated.investigation_id == INV


def test_adding_a_sub_question_needs_bilingual_text() -> None:
    with pytest.raises(ObjectToolError) as excinfo:
        apply_question_action(_graph(), action="add", text_zh="只有中文", text_en="")
    assert excinfo.value.code == "missing_bilingual_text"


# --- 不得凭空造证 --------------------------------------------------------------


def test_citing_evidence_the_session_never_observed_is_refused() -> None:
    with pytest.raises(ObjectToolError) as excinfo:
        apply_question_action(
            _graph(),
            action="transition",
            question_id="q_root",
            status="satisfied",
            reason_zh="看到了",
            reason_en="seen it",
            evidence_ids=["obs_invented"],
            known_evidence_ids={"obs_real"},
        )
    assert excinfo.value.code == "unknown_evidence_id"


def test_a_refused_mutation_leaves_the_graph_untouched() -> None:
    """被拒绝的操作不得留下半个改动。"""

    graph = _graph()
    with pytest.raises(ObjectToolError):
        apply_question_action(
            graph,
            action="transition",
            question_id="q_root",
            status="satisfied",
            reason_zh="看到了",
            reason_en="seen it",
            evidence_ids=["obs_invented"],
            known_evidence_ids=set(),
        )
    assert graph.revision == 1
    assert graph.questions[0].status == "investigating"


# --- 领域状态机仍然说了算 ------------------------------------------------------


def test_an_illegal_status_transition_is_refused_with_a_reason() -> None:
    with pytest.raises(ObjectToolError) as excinfo:
        apply_question_action(
            _graph(),
            action="transition",
            question_id="q_root",
            status="pending",
            reason_zh="退回",
            reason_en="go back",
            evidence_ids=(),
            known_evidence_ids=set(),
        )
    assert excinfo.value.code == "question_update_rejected"
    assert "不允许" in excinfo.value.detail_zh


# --- 假设必须带着它的竞争解释 --------------------------------------------------


def test_a_hypothesis_always_comes_with_its_competing_explanation() -> None:
    graph = _graph()
    updated = apply_hypothesis_action(
        _hypothesis_set(),
        graph,
        action="add",
        statement_zh="是甲拿的",
        statement_en="A took it",
        alternative_zh="是乙拿的",
        alternative_en="B took it",
        evidence_ids=["obs_1"],
        known_evidence_ids={"obs_1"},
    )
    assert len(updated.hypotheses) == 2
    first, second = updated.hypotheses
    assert first.alternative_hypothesis_ids == (second.hypothesis_id,)
    assert second.alternative_hypothesis_ids == (first.hypothesis_id,)
    assert first.support_evidence_ids == ("obs_1",)
    # 反证关系：同一条证据对竞争解释是反证。
    assert second.counter_evidence_ids == ("obs_1",)


def test_supporting_a_hypothesis_without_evidence_is_refused() -> None:
    graph = _graph()
    updated = apply_hypothesis_action(
        _hypothesis_set(),
        graph,
        action="add",
        statement_zh="是甲拿的",
        statement_en="A took it",
        alternative_zh="是乙拿的",
        alternative_en="B took it",
        evidence_ids=["obs_1"],
        known_evidence_ids={"obs_1"},
    )
    with pytest.raises(ObjectToolError) as excinfo:
        apply_hypothesis_action(
            updated, graph,
            action="support",
            hypothesis_id=updated.hypotheses[0].hypothesis_id,
            evidence_ids=(),
            known_evidence_ids=set(),
        )
    assert excinfo.value.code == "evidence_required"


def test_an_undetermined_hypothesis_needs_a_falsifiable_next_action() -> None:
    graph = _graph()
    updated = apply_hypothesis_action(
        _hypothesis_set(),
        graph,
        action="add",
        statement_zh="是甲拿的",
        statement_en="A took it",
        alternative_zh="是乙拿的",
        alternative_en="B took it",
        evidence_ids=["obs_1"],
        known_evidence_ids={"obs_1"},
    )
    with pytest.raises(ObjectToolError) as excinfo:
        apply_hypothesis_action(
            updated, graph,
            action="undetermined",
            hypothesis_id=updated.hypotheses[0].hypothesis_id,
            unknown_zh="无法排除第三人",
            unknown_en="cannot rule out a third person",
            next_capability_id="",
            evidence_ids=(),
            known_evidence_ids=set(),
        )
    assert excinfo.value.code == "missing_next_action"


def test_the_hypothesis_set_survives_the_strict_snapshot_round_trip() -> None:
    """WorkingSet.hypothesis_set 是严格类型：多出来的字段不能进快照。"""

    graph = _graph()
    updated = apply_hypothesis_action(
        _hypothesis_set(),
        graph,
        action="add",
        statement_zh="是甲拿的",
        statement_en="A took it",
        alternative_zh="是乙拿的",
        alternative_en="B took it",
        evidence_ids=["obs_1"],
        known_evidence_ids={"obs_1"},
    )
    dumped = updated.model_dump(mode="python")
    assert "alternative_search" not in dumped
    assert HypothesisSet.model_validate(dumped).revision == updated.revision


# --- 会话在同一条 revision 通道上落地 -------------------------------------------


def _finished(result: dict, status: str = "succeeded") -> dict:
    return {
        "invocation_id": "call_1",
        "finished": {"payload": {"status": status, "result": result}},
    }


def test_the_session_picks_the_state_proposal_up_from_a_succeeded_call() -> None:
    graph = _graph()
    updated = apply_question_action(
        graph, action="add", text_zh="谁拿走了东西", text_en="who took it")
    hook = ToolObservationHook.__new__(ToolObservationHook)
    updates = hook._session_state_update([
        _finished({"session_state": {"question_graph": updated.model_dump(mode="json")}})
    ])
    assert updates["question_graph"].revision == updated.revision
    assert len(updates["question_graph"].questions) == 2


def test_a_failed_call_may_not_propose_state() -> None:
    graph = _graph()
    updated = apply_question_action(
        graph, action="add", text_zh="谁拿走了东西", text_en="who took it")
    hook = ToolObservationHook.__new__(ToolObservationHook)
    updates = hook._session_state_update([
        _finished(
            {"session_state": {"question_graph": updated.model_dump(mode="json")}},
            status="failed",
        )
    ])
    assert updates == {}


# --- 生产工具带 ---------------------------------------------------------------


def _scope(**overrides) -> SimpleNamespace:
    base = dict(
        lang="zh", db=None, settings=None, tenant_id="t", user_id="u",
        context={}, conversation_id="c", trace=[], coverage={}, coverage_cube=None,
        coverage_cube_key="k", evidence_budget={}, box=None, user_text="",
        deadline_monotonic=0.0, tool_execution_policy={}, tool_call_counts={},
        tool_success_counts={}, tool_policy_violations=[], cost_entries=[],
        visual_trackers={}, visual_track_results={},
        coverage_investigation_id=INV, coverage_question_id="q_root",
        session_context=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_the_state_tools_exist_only_in_the_session_tool_band() -> None:
    from panoptes.agent import agent_runtime

    session_tools = agent_runtime._make_tools(_scope(), "run_session", session_state=True)
    legacy_tools = agent_runtime._make_tools(_scope(), "run_legacy", session_state=False)
    assert "update_question_graph" in session_tools
    assert "update_hypotheses" in session_tools
    assert "update_question_graph" not in legacy_tools
    assert "update_hypotheses" not in legacy_tools


def test_the_state_tool_schema_exposes_real_types() -> None:
    """T183 的教训：Any 注解会让模型传不了参数。"""

    from panoptes.agent import agent_runtime

    tools = agent_runtime._make_tools(_scope(), "run_schema", session_state=True)
    params = tools["update_question_graph"].card.input_params
    assert params["properties"]["evidence_ids"]["type"] == "array"
    assert params["properties"]["action"]["type"] == "string"
    assert params["additionalProperties"] is False


def test_the_state_tool_refuses_outside_a_session_turn() -> None:
    from panoptes.agent import agent_runtime

    tools = agent_runtime._make_tools(_scope(), "run_outside", session_state=True)
    payload = json.loads(tools["update_question_graph"]._func(action="add"))
    assert payload["error"] == "session_state_unavailable"
    assert payload["detail_zh"] and payload["detail_en"]
