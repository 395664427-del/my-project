"""030 T074：Playbook 补丁（5 类 op / 白名单 / 原子失败 / diff / 高风险）。

覆盖契约 §7.0.3 的硬约束：
- `rename` 只改 `PlaybookNode.label`，且 zh/en 必填；
- `set` 白名单 + `params.<key>` 不得新增键 + 4KB 上限；
- `add` 类型必须在注册表、id 不重复、needs 存在且不形成环；
- `remove` 只能删叶子，不能删 `claim.emit` / `report.compose`；
- `reorder` 只写 `ui`，不改 DAG；
- 任一 op 失败 → 整体失败（原 IR 不变，绝不半应用）。
"""

from __future__ import annotations

import copy
import json

import pytest
from panoptes.agent.playbook import patch
from panoptes.scenario.playbooks.schema import PackFlow

from playbook_helpers import flow, payload


@pytest.fixture()
def ir() -> dict:
    """真实 IR 形态：走 `model_dump`，未显式写的字段按 schema 默认值补齐。"""
    assert payload()  # fixture 与直出 payload 同源，保留导入用于字段级断言
    return flow().model_dump(mode="json")


def _rename(node_id: str = "report", zh: str = "出报告", en: str = "Compose report") -> dict:
    return {"op": "rename", "node_id": node_id, "label": {"zh": zh, "en": en}}


# ---------------------------------------------------------------------------
# rename
# ---------------------------------------------------------------------------
class TestRename:
    def test_rename_only_touches_label(self, ir: dict):
        before = copy.deepcopy(ir)
        out = patch.apply_ops(ir, [_rename()])
        node = next(item for item in out["nodes"] if item["id"] == "report")
        assert node["label"] == {"zh": "出报告", "en": "Compose report"}
        # 只改 label：其余字段与顺序完全一致
        for old, new in zip(before["nodes"], out["nodes"], strict=True):
            assert {k: v for k, v in new.items() if k != "label"} == {
                k: v for k, v in old.items() if k != "label"}
        assert ir == before, "apply_ops 不能在入参上原地修改"
        PackFlow.model_validate(out)  # 补丁后仍是合法 IR

    @pytest.mark.parametrize("label", [
        {"zh": "只有中文"},
        {"en": "English only"},
        {"zh": "", "en": "empty zh"},
        "出报告",
    ])
    def test_rename_requires_both_languages(self, ir: dict, label):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "rename", "node_id": "report", "label": label}])
        assert exc.value.code in ("label_incomplete", "invalid_localized")
        assert exc.value.detail_zh and exc.value.detail_en

    def test_rename_unknown_node(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [_rename("ghost")])
        assert exc.value.code == "unknown_node"
        assert exc.value.details["known_nodes"]


# ---------------------------------------------------------------------------
# set
# ---------------------------------------------------------------------------
class TestSet:
    def test_set_allowed_fields(self, ir: dict):
        out = patch.apply_ops(ir, [
            {"op": "set", "node_id": "report", "field": "checkpoint", "value": True},
            {"op": "set", "node_id": "report", "field": "acceptance",
             "value": {"zh": "必须人工复核", "en": "Human review required"}},
            {"op": "set", "node_id": "claim", "field": "on_failure.action", "value": "ask_user"},
            {"op": "set", "node_id": "skill", "field": "model.tier", "value": "fast"},
            {"op": "set", "node_id": "scope", "field": "when", "value": "duration_s > 0"},
        ])
        by_id = {node["id"]: node for node in out["nodes"]}
        assert by_id["report"]["checkpoint"] is True
        assert by_id["report"]["acceptance"]["zh"] == "必须人工复核"
        assert by_id["claim"]["on_failure"]["action"] == "ask_user"
        assert by_id["skill"]["model"]["tier"] == "fast"
        assert by_id["scope"]["when"] == "duration_s > 0"
        PackFlow.model_validate(out)

    def test_set_rejects_structural_fields(self, ir: dict):
        for field, value in (("id", "other"), ("type", "report.compose"), ("needs", []),
                             ("inputs", {}), ("params", {})):
            with pytest.raises(patch.PatchError) as exc:
                patch.apply_ops(ir, [{"op": "set", "node_id": "report", "field": field, "value": value}])
            assert exc.value.code in ("structurally_forbidden", "unsupported_field")

    def test_set_rejects_unknown_field_with_allowlist(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "set", "node_id": "report", "field": "layer_hint", "value": "x"}])
        assert exc.value.code == "unsupported_field"
        assert "checkpoint" in exc.value.details["allowed_fields"]

    def test_params_may_only_change_existing_keys(self, ir: dict):
        source = copy.deepcopy(ir)
        skill = next(node for node in source["nodes"] if node["id"] == "skill")
        skill["params"] = {"threshold": 0.4}
        out = patch.apply_ops(source, [
            {"op": "set", "node_id": "skill", "field": "params.threshold", "value": 0.6},
        ])
        assert next(n for n in out["nodes"] if n["id"] == "skill")["params"]["threshold"] == 0.6

        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(source, [
                {"op": "set", "node_id": "skill", "field": "params.shadow_threshold", "value": 0.9},
            ])
        assert exc.value.code == "params_key_unknown"
        assert exc.value.details["known_params"] == ["threshold"]
        assert source["nodes"][2]["params"] == {"threshold": 0.4}, "失败后不得半应用"

    def test_params_size_limit(self, ir: dict):
        source = copy.deepcopy(ir)
        next(node for node in source["nodes"] if node["id"] == "skill")["params"] = {"zones": [[0, 0]]}
        too_big = "x" * (patch.MAX_PARAMS_BYTES + 10)
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(source, [
                {"op": "set", "node_id": "skill", "field": "params.zones", "value": too_big},
            ])
        assert exc.value.code == "params_too_large"
        assert exc.value.details["limit"] == patch.MAX_PARAMS_BYTES

    @pytest.mark.parametrize("field,value,code", [
        ("checkpoint", "yes", "invalid_value"),
        ("order", "sometimes", "invalid_value"),
        ("layer", "semantic", "invalid_value"),
        ("operator", "robot", "invalid_value"),
        ("model.tier", "turbo", "invalid_value"),
        ("model.max_calls", 99, "invalid_value"),
        ("model.max_frames", -1, "invalid_value"),
        ("model.tool_allowlist", "ocr", "invalid_value"),
        ("on_failure.action", "explode", "invalid_value"),
        ("acceptance", {"zh": "只有中文"}, "label_incomplete"),
    ])
    def test_set_value_validation(self, ir: dict, field: str, value, code: str):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "set", "node_id": "report", "field": field, "value": value}])
        assert exc.value.code == code

    def test_set_requires_known_node(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "set", "node_id": "ghost", "field": "checkpoint", "value": True}])
        assert exc.value.code == "unknown_node"


# ---------------------------------------------------------------------------
# add
# ---------------------------------------------------------------------------
def _new_node(node_id: str = "report_confirm", node_type: str = "human.confirm",
              needs: list[str] | None = None) -> dict:
    return {
        "op": "add",
        "node": {
            "id": node_id,
            "type": node_type,
            "operator": "human",
            "layer": "free",
            "needs": ["report"] if needs is None else needs,
            "rationale": {"zh": "人工确认", "en": "Human confirmation"},
            "acceptance": {"zh": "已记录确认结果", "en": "Decision recorded"},
        },
    }


class TestAdd:
    def test_add_node_from_registry(self, ir: dict):
        out = patch.apply_ops(ir, [_new_node()])
        node = out["nodes"][-1]
        assert node["id"] == "report_confirm"
        assert node["type"] == "human.confirm"
        assert node["needs"] == ["report"]
        PackFlow.model_validate(out)

    def test_add_rejects_unknown_type(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [_new_node(node_type="ghost.node")])
        assert exc.value.code == "unknown_node_type"
        assert "video.input" in exc.value.details["registered"]

    def test_add_rejects_duplicate_id(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [_new_node(node_id="report")])
        assert exc.value.code == "duplicate_node"

    def test_add_rejects_missing_dependency(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [_new_node(needs=["ghost"])])
        assert exc.value.code == "missing_dependency"
        assert exc.value.details["missing"] == ["ghost"]

    def test_add_rejects_self_cycle(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [_new_node(needs=["report_confirm"])])
        assert exc.value.code == "cycle"

    def test_add_rejects_bad_operator_and_layer(self, ir: dict):
        for field, value in (("operator", "robot"), ("layer", "semantic")):
            op = _new_node()
            op["node"][field] = value
            with pytest.raises(patch.PatchError) as exc:
                patch.apply_ops(ir, [op])
            assert exc.value.code == "invalid_value"

    def test_add_requires_full_node_object(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "add", "node": "human.confirm"}])
        assert exc.value.code == "invalid_node"


# ---------------------------------------------------------------------------
# remove
# ---------------------------------------------------------------------------
class TestRemove:
    def test_remove_leaf_node(self, ir: dict):
        grown = patch.apply_ops(ir, [_new_node()])
        out = patch.apply_ops(grown, [{"op": "remove", "node_id": "report_confirm"}])
        assert "report_confirm" not in [node["id"] for node in out["nodes"]]
        PackFlow.model_validate(out)

    def test_remove_rejects_non_leaf(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "remove", "node_id": "evidence"}])
        assert exc.value.code == "node_in_use"
        assert exc.value.details["dependents"] == ["claim"]

    @pytest.mark.parametrize("node_id,node_type", [("claim", "claim.emit"), ("report", "report.compose")])
    def test_remove_rejects_terminal_nodes(self, ir: dict, node_id: str, node_type: str):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "remove", "node_id": node_id}])
        assert exc.value.code == "terminal_protected"
        assert exc.value.details["type"] == node_type

    def test_remove_unknown_node(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "remove", "node_id": "ghost"}])
        assert exc.value.code == "unknown_node"


# ---------------------------------------------------------------------------
# reorder
# ---------------------------------------------------------------------------
class TestReorder:
    ORDER = ["scope", "input", "skill", "evidence", "claim", "report"]

    def test_reorder_writes_ui_only(self, ir: dict):
        out, ui = patch.apply_ops_with_ui(ir, [{"op": "reorder", "order": self.ORDER}])
        # DAG/节点顺序不变（reorder 只动展示顺序）
        assert [node["id"] for node in out["nodes"]] == [node["id"] for node in ir["nodes"]]
        assert out == ir
        assert ui["nodes"]["scope"]["order"] == 0
        assert ui["nodes"]["input"]["order"] == 1
        assert ui["nodes"]["report"]["order"] == 5
        PackFlow.model_validate(out)

    def test_reorder_keeps_existing_canvas_coordinates(self, ir: dict):
        source = copy.deepcopy(ir)
        source["ui"] = {"nodes": {"report": {"x": 320, "y": 180, "order": 9}}}
        out, ui = patch.apply_ops_with_ui(
            source, [{"op": "reorder", "order": list(reversed(self.ORDER))}])
        assert "ui" not in out, "返回的 IR 不能带 ui（PackFlow 是 extra=forbid）"
        assert ui["nodes"]["report"] == {"x": 320, "y": 180, "order": 0}

    @pytest.mark.parametrize("order", [
        ["input", "scope", "skill", "evidence", "claim"],                    # 少了 report
        ["input", "scope", "skill", "evidence", "claim", "report", "x"],     # 多了 x
        ["input", "input", "skill", "evidence", "claim", "report"],          # 重复
    ])
    def test_reorder_requires_exact_permutation(self, ir: dict, order: list[str]):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "reorder", "order": order}])
        assert exc.value.code == "invalid_order"


# ---------------------------------------------------------------------------
# 原子性 / 通用校验
# ---------------------------------------------------------------------------
class TestAtomicity:
    def test_any_failure_leaves_ir_untouched(self, ir: dict):
        before = copy.deepcopy(ir)
        ops = [_rename(), {"op": "set", "node_id": "report", "field": "bogus", "value": 1}]
        with pytest.raises(patch.PatchError):
            patch.apply_ops(ir, ops)
        assert ir == before

    def test_op_count_and_shape(self, ir: dict):
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "rename"}] * (patch.MAX_OPS + 1))
        assert exc.value.code == "too_many_ops"
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, ["rename"])
        assert exc.value.code == "invalid_op"
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops(ir, [{"op": "explode", "node_id": "report"}])
        assert exc.value.code == "unknown_op"
        with pytest.raises(patch.PatchError) as exc:
            patch.apply_ops({"flow_id": "demo.events"}, [_rename()])
        assert exc.value.code == "invalid_ir"


# ---------------------------------------------------------------------------
# diff
# ---------------------------------------------------------------------------
class TestDiff:
    def test_diff_covers_rename_set_params_add_remove(self, ir: dict):
        source = copy.deepcopy(ir)
        next(node for node in source["nodes"] if node["id"] == "skill")["params"] = {"threshold": 0.4}
        ops = [
            _rename(),
            {"op": "set", "node_id": "report", "field": "checkpoint", "value": True},
            {"op": "set", "node_id": "skill", "field": "params.threshold", "value": 0.6},
            _new_node(),
        ]
        after = patch.apply_ops(source, ops)
        entries = patch.diff(source, after)
        by_key = {(item["kind"], item["node_id"], item["field"]): item for item in entries}
        assert by_key[("rename", "report", "label")]["after"]["zh"] == "出报告"
        assert by_key[("set", "report", "checkpoint")]["before"] is False
        assert by_key[("set", "report", "checkpoint")]["after"] is True
        assert by_key[("set", "skill", "params.threshold")]["after"] == 0.6
        assert by_key[("add", "report_confirm", "")]["after"]["type"] == "human.confirm"
        for item in entries:
            assert item["text_zh"] and item["text_en"], item

        removed = patch.diff(after, patch.apply_ops(after, [{"op": "remove", "node_id": "report_confirm"}]))
        assert any(item["kind"] == "remove" and item["node_id"] == "report_confirm" for item in removed)

    def test_diff_detects_display_reorder_via_ui(self, ir: dict):
        order = ["report", "claim", "evidence", "skill", "scope", "input"]
        _out, ui = patch.apply_ops_with_ui(ir, [{"op": "reorder", "order": order}])
        entries = patch.diff({**ir, "ui": {}}, {**ir, "ui": ui})
        reorder = [item for item in entries if item["kind"] == "reorder"]
        assert len(reorder) == 1
        assert reorder[0]["after"] == order
        assert reorder[0]["text_zh"] and reorder[0]["text_en"]

    def test_diff_is_empty_for_identical_ir(self, ir: dict):
        assert patch.diff(ir, copy.deepcopy(ir)) == []

    def test_diff_flow_level_fields(self, ir: dict):
        after = copy.deepcopy(ir)
        after["budgets"]["max_frames"] = 8
        entries = patch.diff(ir, after)
        assert [(item["node_id"], item["field"]) for item in entries] == [("", "flow.budgets")]
        assert entries[0]["before"]["max_frames"] == 20


# ---------------------------------------------------------------------------
# 高风险 / 版本
# ---------------------------------------------------------------------------
class TestHighRisk:
    def test_high_risk_paths(self, ir: dict):
        source = copy.deepcopy(ir)
        next(node for node in source["nodes"] if node["id"] == "skill")["params"] = {
            "min_dwell_s": 3.0, "threshold": 0.4, "mode": "fast"}
        ops = [
            {"op": "set", "node_id": "report", "field": "checkpoint", "value": True},
            {"op": "set", "node_id": "skill", "field": "model.tier", "value": "strong"},
            {"op": "set", "node_id": "skill", "field": "params.min_dwell_s", "value": 1.0},
            {"op": "set", "node_id": "skill", "field": "params.threshold", "value": 0.5},
            {"op": "set", "node_id": "skill", "field": "params.mode", "value": "slow"},
        ]
        risks = patch.high_risk(ops)
        assert [item["path"] for item in risks] == [
            "nodes[report].checkpoint",
            "nodes[skill].model.tier",
            "nodes[skill].params.min_dwell_s",
            "nodes[skill].params.threshold",
        ]
        for item in risks:
            assert item["zh"] and item["en"] and item["field"]

    def test_high_risk_ignores_non_risk_ops(self, ir: dict):
        assert patch.high_risk([_rename()]) == []
        assert patch.high_risk([{"op": "set", "node_id": "report", "field": "when", "value": "x"}]) == []

    def test_high_risk_of_diff_keeps_before_after(self, ir: dict):
        after = patch.apply_ops(ir, [{"op": "set", "node_id": "report",
                                      "field": "checkpoint", "value": True}])
        risks = patch.high_risk_of_diff(patch.diff(ir, after))
        assert risks[0]["path"] == "nodes[report].checkpoint"
        assert risks[0]["before"] is False and risks[0]["after"] is True


class TestVersionHelpers:
    def test_bump_version(self):
        assert patch.bump_version("1.0.0") == "1.0.1"
        assert patch.bump_version("2.3.9") == "2.3.10"
        with pytest.raises(patch.PatchError) as exc:
            patch.bump_version("1.0")
        assert exc.value.code == "invalid_version"

    def test_version_tuple_sorts_numerically(self):
        assert patch.version_tuple("1.0.10") > patch.version_tuple("1.0.9")
        with pytest.raises(patch.PatchError):
            patch.version_tuple("v1")


def test_json_payload_is_serialisable(ir: dict):
    """补丁产物必须是纯 JSON（要落 ir_json/ui_json）。"""
    grown = patch.apply_ops(ir, [_new_node(), {"op": "set", "node_id": "report",
                                               "field": "checkpoint", "value": True}])
    assert json.loads(json.dumps(grown, ensure_ascii=False))["nodes"][-1]["id"] == "report_confirm"
