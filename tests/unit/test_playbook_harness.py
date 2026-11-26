"""030 T075：harness 规则解析 + 五阶段作业。

边界（与实现一致，不许夸大）：
- 规则解析**不调用模型**：`engine="rule_based"`、`model_name=""`、tokens 恒 0；
- 认不出的指令返回 `status="unsupported"` 且 **ops 为空**（不把空补丁当成功）；
- 五阶段 `read_ir/generate_patch/validate/dry_run/diff` 逐步写状态，失败停在对应阶段；
- 作业写进 `playbook_harness_jobs`，但**不产生版本**、不发布、不移 live 指针。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from panoptes.agent.playbook import harness, store
from panoptes.platform.db import Database

from playbook_helpers import flow

pytestmark = pytest.mark.unit


@pytest.fixture()
def source():
    return flow()


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "harness.db")


def _ops(result: dict) -> list[dict]:
    assert result["status"] == "ok", result
    return result["ops"]


# ---------------------------------------------------------------------------
# propose：常用中英文指令
# ---------------------------------------------------------------------------
class TestPropose:
    @pytest.mark.parametrize("instruction", [
        "把最后的报告步骤改成需要人工确认",
        "把 report 改成需要人工确认",
        "给 report 加一个人工确认",
        "mark report as needs human confirmation",
    ])
    def test_checkpoint(self, source, instruction: str):
        ops = _ops(harness.propose(source, instruction))
        assert ops == [{"op": "set", "node_id": "report", "field": "checkpoint", "value": True}]

    def test_rename_chinese(self, source):
        ops = _ops(harness.propose(source, "把 report 标题改成出报告"))
        assert ops[0]["op"] == "rename"
        assert ops[0]["node_id"] == "report"
        assert ops[0]["label"]["zh"] == "出报告"
        assert ops[0]["label"]["en"], "英文名不能为空（rename 必须双语）"

    def test_rename_english_and_explicit_bilingual(self, source):
        ops = _ops(harness.propose(source, "rename report to 出报告 / Compose report"))
        assert ops[0]["label"] == {"zh": "出报告", "en": "Compose report"}
        assert harness.propose(source, "rename report to 出报告")["warnings"]

    def test_set_acceptance(self, source):
        result = harness.propose(source, "把 report 的 acceptance 改成必须人工复核")
        ops = _ops(result)
        assert ops[0]["field"] == "acceptance"
        assert ops[0]["value"]["zh"] == "必须人工复核"
        assert ops[0]["value"]["en"], "双语字段不能为空"
        # 规则引擎不翻译：英文沿用原值，必须显式告警
        assert [item["code"] for item in result["warnings"]] == ["translation_missing"]

    def test_remove_node(self, source):
        ops = _ops(harness.propose(source, "删除 evidence 节点"))
        assert ops == [{"op": "remove", "node_id": "evidence"}]
        assert _ops(harness.propose(source, "remove the evidence node")) == ops

    def test_add_human_confirm(self, source):
        ops = _ops(harness.propose(source, "增加一个 human.confirm 节点"))
        node = ops[0]["node"]
        assert ops[0]["op"] == "add"
        assert node["id"] == "report_confirm", "id 应是 <最后终端>_confirm"
        assert node["needs"] == ["report"], "needs 应指向最后终端"
        assert node["operator"] == "human"
        assert node["rationale"]["zh"] and node["rationale"]["en"]
        assert node["acceptance"]["zh"] and node["acceptance"]["en"]

    def test_add_reuses_unique_id(self, source):
        once = harness.propose(source, "增加一个 human.confirm 节点")["ops"][0]["node"]
        grown = harness.propose(
            flow(version="1.0.1", nodes=[*[n.model_dump() for n in source.nodes],
                                         {**once}]),
            "增加一个 human.confirm 节点")
        assert grown["status"] == "ok"
        assert grown["ops"][0]["node"]["id"] == "report_confirm_2"

    def test_add_unknown_type_is_unsupported(self, source):
        result = harness.propose(source, "增加一个外星人节点")
        assert result["status"] == "unsupported"
        assert result["ops"] == []
        assert result["code"] == "unsupported_instruction"

    def test_move_after_only_changes_display_order(self, source):
        ops = _ops(harness.propose(source, "把 evidence 放到 claim 后面"))
        assert ops[0]["op"] == "reorder"
        assert ops[0]["order"].index("evidence") == ops[0]["order"].index("claim") + 1
        assert sorted(ops[0]["order"]) == sorted(node.id for node in source.nodes)

    def test_compound_instruction_produces_two_ops(self, source):
        result = harness.propose(source, "把最后的报告步骤改名成出报告并标成需要人工确认")
        ops = _ops(result)
        assert [op["op"] for op in ops] == ["rename", "set"]
        assert ops[1]["field"] == "checkpoint"
        assert result["summary"]["zh"] and result["summary"]["en"]

    def test_unsupported_instruction_never_returns_empty_success(self, source):
        result = harness.propose(source, "让流程更聪明一点")
        assert result["status"] == "unsupported"
        assert result["code"] == "unsupported_instruction"
        assert result["ops"] == []
        assert result["detail_zh"] and result["detail_en"]
        assert result["supported"] and all(item["zh"] and item["en"] for item in result["supported"])

    def test_empty_instruction(self, source):
        result = harness.propose(source, "   ")
        assert result["status"] == "unsupported"
        assert result["code"] == "empty_instruction"

    def test_engine_and_zero_token(self, source):
        result = harness.propose(source, "把最后的报告步骤改成需要人工确认")
        assert result["engine"] == "rule_based"
        assert result["model"]["model_name"] == ""
        assert result["model"]["tokens_in"] == result["model"]["tokens_out"] == 0
        assert result["model"]["used_model"] is False

    def test_scope_violation_is_rejected(self, source):
        # scope 是「节点 + 下游子树」；input 不在 report 的子树里 → 越界拒绝
        result = harness.propose(source, "把 input 的 acceptance 改成先校验可解码",
                                 scope="node:report")
        assert result["status"] == "unsupported"
        assert result["code"] == "scope_violation"
        assert result["ops"] == []

    def test_scope_allows_subtree(self, source):
        ops = _ops(harness.propose(source, "把 report 标题改成出报告", scope="node:report"))
        assert ops[0]["node_id"] == "report"

    def test_max_ops(self, source):
        instruction = "把最后的报告步骤改名成出报告并标成需要人工确认"
        result = harness.propose(source, instruction, max_ops=1)
        assert result["status"] == "unsupported"
        assert result["code"] == "too_many_ops"


# ---------------------------------------------------------------------------
# run_job：五阶段 + 落库
# ---------------------------------------------------------------------------
class TestRunJob:
    def test_success_writes_all_stages_and_job(self, db: Database, source):
        job = harness.run_job(db, tenant_id="t1", user_id="u1", flow=source,
                              instruction="把最后的报告步骤改成需要人工确认",
                              base_version="1.0.0",
                              base_semantic_hash=source.semantic_hash())
        assert job["status"] == "succeeded"
        assert job["stage"] == "done"
        assert [step["name"] for step in job["steps"]] == list(harness.STAGES)
        assert all(step["status"] == "succeeded" for step in job["steps"])
        assert all(step["latency_ms"] >= 0 for step in job["steps"])
        assert job["proposed_version"] == "1.0.1"
        assert job["base_semantic_hash"] == source.semantic_hash()
        assert job["patch"]["ops"] == [{"op": "set", "node_id": "report",
                                        "field": "checkpoint", "value": True}]
        assert job["patch"]["engine"] == "rule_based"
        assert job["summary"]["zh"] and job["summary"]["en"]
        assert [item["path"] for item in job["high_risk"]] == ["nodes[report].checkpoint"]
        assert [(item["kind"], item["node_id"], item["field"])
                for item in job["diff"]["entries"]] == [("set", "report", "checkpoint")]
        assert job["dry_run"]["zero_token"] is True
        assert job["dry_run"]["model_calls"] == 0
        assert job["model"]["tokens_in"] == 0 and job["model"]["tokens_out"] == 0
        assert job["job_id"].startswith("hjb_")
        assert job["expires_at"] > job["created_at"]
        assert job["error"] is None

        # 作业落库且不产生版本（succeeded 只表示"可应用"）
        row = store.get_job(db, "t1", "u1", job["job_id"])
        assert row is not None and row["status"] == "succeeded"
        assert store.list_versions(db, "t1", source.flow_id) == []
        assert store.get_live(db, "t1", source.flow_id) is None

    def test_generate_patch_failure(self, db: Database, source):
        job = harness.run_job(db, tenant_id="t1", user_id="u1", flow=source,
                              instruction="让流程更聪明一点")
        assert job["status"] == "failed"
        assert job["stage"] == "generate_patch"
        assert job["error"]["code"] == "unsupported_instruction"
        assert job["error"]["detail_zh"] and job["error"]["detail_en"]
        steps = {step["name"]: step for step in job["steps"]}
        assert steps["read_ir"]["status"] == "succeeded"
        assert steps["generate_patch"]["status"] == "failed"
        assert steps["generate_patch"]["error"] == "unsupported_instruction"
        assert steps["validate"]["status"] == "pending"
        assert job["patch"]["ops"] == []
        assert job["proposed_version"] == ""

    def test_validate_failure_stops_before_dry_run(self, db: Database, source):
        # evidence 不是叶子（claim 依赖它）→ apply_ops 拒绝 → validate 阶段失败
        job = harness.run_job(db, tenant_id="t1", user_id="u1", flow=source,
                              instruction="删除 evidence 节点")
        assert job["status"] == "failed"
        assert job["stage"] == "validate"
        assert job["error"]["code"] == "node_in_use"
        steps = {step["name"]: step for step in job["steps"]}
        assert steps["generate_patch"]["status"] == "succeeded"
        assert steps["validate"]["status"] == "failed"
        assert steps["dry_run"]["status"] == "pending"
        assert steps["diff"]["status"] == "pending"
        assert store.list_versions(db, "t1", source.flow_id) == []

    def test_stale_base_fails_at_read_ir(self, db: Database, source):
        job = harness.run_job(db, tenant_id="t1", user_id="u1", flow=source,
                              instruction="把最后的报告步骤改成需要人工确认",
                              base_version="9.9.9")
        assert job["status"] == "failed"
        assert job["stage"] == "read_ir"
        assert job["error"]["code"] == "stale_base"
        assert job["steps"][0]["status"] == "failed"
        assert job["steps"][1]["status"] == "pending"

        job = harness.run_job(db, tenant_id="t1", user_id="u1", flow=source,
                              instruction="把最后的报告步骤改成需要人工确认",
                              base_semantic_hash="deadbeef")
        assert job["stage"] == "read_ir"
        assert job["error"]["code"] == "stale_base"

    def test_job_is_tenant_and_user_scoped(self, db: Database, source):
        job = harness.run_job(db, tenant_id="t1", user_id="u1", flow=source,
                              instruction="把最后的报告步骤改成需要人工确认")
        assert store.get_job(db, "t2", "u1", job["job_id"]) is None
        assert store.get_job(db, "t1", "u2", job["job_id"]) is None
        assert store.get_job(db, "t1", "u1", job["job_id"])["status"] == "succeeded"

    def test_job_view_exposes_error_and_high_risk(self, db: Database, source):
        job = harness.run_job(db, tenant_id="t1", user_id="u1", flow=source,
                              instruction="把 report 的 acceptance 改成需要人工复核")
        assert job["status"] == "succeeded"
        assert job["engine"] == "rule_based"
        assert job["high_risk"] == [], "acceptance 不是高风险参数"
        assert any(issue["code"] == "translation_missing" for issue in job["issues"])
        assert all(issue["zh"] and issue["en"] for issue in job["issues"])
        assert harness.expired(job) is False


# ---------------------------------------------------------------------------
# propose × apply 闭环（不经过 API）：补丁确实能落到 IR 上
# ---------------------------------------------------------------------------
def test_propose_then_apply_matches_expected_ir(source):
    from panoptes.agent.playbook import patch
    from panoptes.scenario.playbooks.schema import PackFlow

    result = harness.propose(source, "把最后的报告步骤改名成出报告并标成需要人工确认")
    candidate = PackFlow.model_validate(patch.apply_ops(source.model_dump(mode="json"),
                                                       result["ops"]))
    report = candidate.node("report")
    assert report is not None
    assert report.checkpoint is True
    assert report.label is not None and report.label.zh == "出报告"
