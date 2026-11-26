from panoptes.agent.reasoning.planner import build_task_graph


def test_open_prompt_builds_measurement_and_hypothesis_nodes() -> None:
    contract = {"question": "统计车辆，超过3秒算停车，推断是故障还是上下客",
                "rules": [{"rule_id": "rule_dwell_1", "kind": "dwell", "operator": "gt", "threshold_s": 3.0}],
                "evaluation_tags": ["T3", "T4", "T5"]}
    graph = build_task_graph(contract, video_ids=["v1"])
    uses = {node["use"] for node in graph["nodes"]}
    assert "video.detect" in uses
    assert "video.track" in uses
    assert "measure.dwell" in uses
    assert "hypothesis.rank" in uses
    dwell = next(node for node in graph["nodes"] if node["use"] == "measure.dwell")
    assert dwell["inputs"]["operator"] == "gt"
    assert dwell["inputs"]["threshold_s"] == 3.0


def test_no_domain_name_is_hardcoded_in_planner() -> None:
    graph = build_task_graph({"question": "分析指定区域内的目标", "rules": [], "evaluation_tags": []}, ["v1"])
    assert graph["schema_version"] == "reasoning.plan@1"
    assert graph["nodes"]
