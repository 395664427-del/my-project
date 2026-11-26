"""030 内置 Playbook 加载与路径安全。"""

from __future__ import annotations

import pytest
import yaml

from panoptes.agent.playbook.lint import sop_lint
from panoptes.agent.playbook.validate import validate_flow
from panoptes.scenario.playbooks.loader import (
    PlaybookError,
    list_builtin,
    load_builtin,
    load_from_pack,
)

from playbook_helpers import payload

BUILTINS = ["flow_stats", "rail_intrusion", "road_debris", "traffic", "wrong_way", "zone_intrusion"]


def test_all_six_builtin_load_validate_and_lint():
    assert list_builtin() == BUILTINS
    for pack in BUILTINS:
        flow = load_builtin(pack)
        assert flow.pack_id == pack
        assert len(flow.semantic_hash()) == 64
        errors = [issue for issue in validate_flow(flow) if issue.severity == "error"]
        assert errors == [], (pack, [issue.code for issue in errors])
        lint_errors = [issue for issue in sop_lint(flow) if issue.severity == "error"]
        assert lint_errors == [], (pack, [issue.code for issue in lint_errors])


def test_builtin_missing_pack_raises():
    with pytest.raises(PlaybookError) as exc:
        load_builtin("no_such_pack")
    assert exc.value.code == "playbook_not_found"


def test_builtin_rejects_path_like_pack_id():
    with pytest.raises(PlaybookError):
        load_builtin("../traffic")


def test_external_pack_playbook_loads(tmp_path):
    target = tmp_path / "playbook.yaml"
    target.write_text(yaml.safe_dump(payload(), allow_unicode=True), encoding="utf-8")
    flow = load_from_pack(tmp_path)
    assert flow.flow_id == "demo.events"


def test_external_pack_path_traversal_rejected(tmp_path):
    with pytest.raises(PlaybookError) as exc:
        load_from_pack(tmp_path, "../playbook.yaml")
    assert exc.value.code == "playbook_path_invalid"


def test_external_pack_absolute_path_rejected(tmp_path):
    with pytest.raises(PlaybookError) as exc:
        load_from_pack(tmp_path, "/etc/passwd")
    assert exc.value.code == "playbook_path_invalid"


def test_external_pack_missing_file(tmp_path):
    with pytest.raises(PlaybookError) as exc:
        load_from_pack(tmp_path, "playbook.yaml")
    assert exc.value.code == "playbook_not_found"
