"""043 T146 domain terms live in scenario packs, never generic execution branches."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = importlib.util.spec_from_file_location(
    "domain_boundary_gate_043", ROOT / "scripts/check_session_architecture.py")
MODULE = importlib.util.module_from_spec(SCRIPT)
sys.modules[SCRIPT.name] = MODULE
SCRIPT.loader.exec_module(MODULE)


def test_generic_execution_has_no_domain_branch_or_manifest() -> None:
    baseline = json.loads(
        (ROOT / "specs/043-unified-investigation-session/contracts/architecture-baseline.json").read_text())
    findings = MODULE.domain_boundary_findings(ROOT, MODULE.source_paths(ROOT, baseline))
    assert findings == [], [item.as_dict() for item in findings]


def test_domain_scan_catches_pack_specific_branch_and_manifest(tmp_path) -> None:
    target = tmp_path / "src/panoptes/agent/loop/domain_bad.py"
    target.parent.mkdir(parents=True)
    target.write_text(
        'def choose(pack):\n'
        '    if pack == "traffic":\n'
        '        return {"collision": "analyze"}\n'
        '    return None\n',
        encoding="utf-8",
    )
    findings = MODULE.domain_boundary_findings(
        tmp_path, ["src/panoptes/agent/loop/domain_bad.py"])
    assert {item.rule for item in findings} == {"domain_execution_branch", "domain_manifest_in_core"}


def test_scenario_policies_remain_available_without_agent_side_duplicates() -> None:
    from panoptes.agent import eyes_tools, scene_guard

    assert scene_guard.fit("traffic", "road_traffic")
    assert not scene_guard.fit("traffic", "rail_transit")
    assert eyes_tools.scene_policy("rail_transit").prefer == "dense_frames"
    assert eyes_tools.scene_policy("unknown").prefer == "motion_map"
