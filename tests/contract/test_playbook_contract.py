"""030 契约：导出的 JSON Schema 必须与模型一致。"""

from __future__ import annotations

import json
from pathlib import Path

from panoptes.capabilities.nodes import NodeDescriptor
from panoptes.scenario.playbooks.loader import list_builtin, load_builtin
from panoptes.scenario.playbooks.schema import PackFlow

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "specs" / "030-scenario-playbook" / "contracts"


def test_packflow_schema_matches_model():
    exported = json.loads((CONTRACTS / "packflow.schema.json").read_text(encoding="utf-8"))
    assert exported == PackFlow.model_json_schema()


def test_node_descriptor_schema_matches_model():
    exported = json.loads((CONTRACTS / "node-descriptor.schema.json").read_text(encoding="utf-8"))
    assert exported == NodeDescriptor.model_json_schema()


def test_all_builtin_playbooks_load():
    assert len(list_builtin()) == 6
    for pack in list_builtin():
        flow = load_builtin(pack)
        assert isinstance(flow, PackFlow)
        assert flow.schema_version == "packflow@1"
