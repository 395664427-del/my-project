"""030 节点注册表：描述符、健康、版本冲突。"""

from __future__ import annotations

import pytest

from panoptes.capabilities import nodes as registry
from panoptes.capabilities.nodes import LocalizedText


def test_builtin_nodes_registered():
    registry.register_builtin_nodes()
    assert registry.get("video.input") is not None
    assert registry.get("skill.traffic") is not None
    assert registry.get("claim.emit") is not None
    assert registry.get("report.compose") is not None


def test_skill_ports_are_typed():
    registry.register_builtin_nodes()
    skill = registry.get("skill.rail_intrusion")
    assert skill is not None
    assert set(skill.outputs) == {"events", "coverage", "report"}
    assert skill.outputs["events"].type == "EventSet"
    assert skill.inputs["video"].type == "VideoRef"


def test_unknown_node_returns_none():
    assert registry.get("nope.unknown") is None


def test_set_health_updates_descriptor():
    registry.register_builtin_nodes()
    updated = registry.set_health("skill.traffic", "ready")
    assert updated.health == "ready"
    assert registry.get("skill.traffic").health == "ready"


def test_version_conflict_is_not_silently_overwritten():
    descriptor = registry.NodeDescriptor(
        type="test.example",
        display_name=LocalizedText(zh="测试", en="Test"),
        group="test",
    )
    registry.register(descriptor)
    with pytest.raises(ValueError):
        registry.register(descriptor.model_copy(update={"version": "2.0.0"}))
