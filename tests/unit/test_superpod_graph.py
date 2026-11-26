"""图校验：唯一 L0 根、祖先关系、L1/L2/L3 约束、范围包含、环。"""

from __future__ import annotations

import pytest

from panoptes.agent.superpod.graph import GraphError, TaskGraph, TaskNode


def _l0(graph: TaskGraph):
    return graph.add(TaskNode(node_id="L0.scan:video", kind="L0.scan", scope_kind="video",
                              scope={"t0": 0.0, "t1": 30.0}))


def test_valid_graph_and_topological_order():
    graph = TaskGraph()
    root = _l0(graph)
    graph.add(TaskNode(node_id="L1.segment:0", kind="L1.segment", scope_kind="segment",
                       scope={"t0": 0.0, "t1": 10.0}, parent_id=root.node_id, fps=1.0,
                       frames_per_call=10))
    graph.add(TaskNode(node_id="merge:video", kind="merge", scope_kind="video",
                       scope={"t0": 0.0, "t1": 30.0}, parent_id=root.node_id,
                       inputs=["L1.segment:0"]))
    graph.validate()
    assert [node.kind for node in graph.topological()] == ["L0.scan", "L1.segment", "merge"]


def test_exactly_one_l0_root():
    graph = TaskGraph()
    _l0(graph)
    graph.add(TaskNode(node_id="L1.segment:0", kind="L1.segment", scope_kind="segment",
                       scope={"t0": 0.0, "t1": 5.0}, parent_id="L0.scan:video", fps=1.0,
                       frames_per_call=5))
    graph.add(TaskNode(node_id="L0.scan:second", kind="L0.scan", scope_kind="video",
                       scope={"t0": 0.0, "t1": 30.0}))
    with pytest.raises(GraphError):
        graph.validate()


def test_l1_must_descend_from_l0():
    graph = TaskGraph()
    graph.add(TaskNode(node_id="L0.scan:video", kind="L0.scan", scope_kind="video",
                       scope={"t0": 0.0, "t1": 30.0}))
    graph.add(TaskNode(node_id="L1.orphan:0", kind="L1.segment", scope_kind="segment",
                       scope={"t0": 0.0, "t1": 5.0}, fps=1.0, frames_per_call=5))
    with pytest.raises(GraphError):
        graph.validate()


def test_l1_payload_limits():
    graph = TaskGraph()
    root = _l0(graph)
    graph.add(TaskNode(node_id="L1.fast:0", kind="L1.segment", scope_kind="segment",
                       scope={"t0": 0.0, "t1": 5.0}, parent_id=root.node_id, fps=4.0,
                       frames_per_call=20))
    with pytest.raises(GraphError):
        graph.validate()
    graph2 = TaskGraph()
    root2 = _l0(graph2)
    graph2.add(TaskNode(node_id="L1.heavy:0", kind="L1.segment", scope_kind="segment",
                        scope={"t0": 0.0, "t1": 30.0}, parent_id=root2.node_id, fps=2.0,
                        frames_per_call=60))
    with pytest.raises(GraphError):
        graph2.validate()


def test_l3_requires_sub_question_roi_and_trigger():
    graph = TaskGraph()
    root = _l0(graph)
    graph.add(TaskNode(node_id="L2.window:0", kind="L2.window", scope_kind="window",
                       scope={"t0": 1.0, "t1": 5.0}, parent_id=root.node_id,
                       frames_per_call=12))
    graph.add(TaskNode(node_id="L3.frame:0", kind="L3.frame_verify", scope_kind="frame",
                       scope={"t0": 2.0, "t1": 3.0}, parent_id="L2.window:0",
                       sub_question="是否接触？", roi={"x": 0, "y": 0, "w": 10, "h": 10}))
    with pytest.raises(GraphError):
        graph.validate()


def test_child_scope_must_be_inside_parent():
    graph = TaskGraph()
    root = _l0(graph)
    graph.add(TaskNode(node_id="L1.segment:0", kind="L1.segment", scope_kind="segment",
                       scope={"t0": 0.0, "t1": 10.0}, parent_id=root.node_id, fps=1.0,
                       frames_per_call=10))
    graph.add(TaskNode(node_id="L2.window:0", kind="L2.window", scope_kind="window",
                       scope={"t0": 9.0, "t1": 13.0}, parent_id="L1.segment:0",
                       frames_per_call=12))
    with pytest.raises(GraphError):
        graph.validate()


def test_cycle_is_rejected():
    graph = TaskGraph()
    root = _l0(graph)
    graph.add(TaskNode(node_id="merge:video", kind="merge", scope_kind="video",
                       scope={"t0": 0.0, "t1": 30.0}, parent_id=root.node_id,
                       inputs=["merge:video"]))
    graph.nodes["L0.scan:video"].parent_id = "merge:video"
    with pytest.raises(GraphError):
        graph.topological()


def test_duplicate_node_id_rejected():
    graph = TaskGraph()
    _l0(graph)
    with pytest.raises(GraphError):
        _l0(graph)
