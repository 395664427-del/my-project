"""进度 JSONL 的解析：阶段、时间戳、耗时要能被界面直接使用，且不编造未来耗时。"""

from panoptes.platform.derive import progress_from_jsonl, progress_to_stages


def _lines(*records: str) -> list[str]:
    return list(records)


def test_running_stage_and_observed_durations():
    progress = progress_from_jsonl(_lines(
        '{"stage":"start","state":"running","ts":100.0,"note":""}',
        '{"stage":"P0","state":"running","ts":100.2,"note":""}',
        '{"stage":"P0","state":"done","ts":100.5,"note":""}',
        '{"stage":"P3P4","state":"running","ts":101.0,"note":"连续校验与定量验证并行"}',
    ))
    assert progress["stage"] == "P3P4"
    assert progress["ended"] is False
    assert progress["started_ts"] == 100.0 and progress["updated_ts"] == 101.0
    stages = progress_to_stages(progress["stages"], progress)
    assert stages["P0"]["state"] == "done"
    assert stages["P0"]["duration_s"] == 0.3
    # 还在跑的阶段没有结束时间 → 耗时必须是 None（不拿"现在-开始"冒充实测耗时）
    assert stages["P3"]["state"] == "running"
    assert stages["P3"]["duration_s"] is None
    assert stages["P4"]["state"] == "running"
    assert stages["P3"]["parallel"] is True


def test_finished_stage_gets_duration_and_end_marker():
    progress = progress_from_jsonl(_lines(
        '{"stage":"P1","state":"running","ts":10.0,"note":""}',
        '{"stage":"P1","state":"done","ts":12.5,"note":"3 个窗口"}',
        '{"stage":"end","state":"done","ts":13.0,"note":"exit=0","exit_code":0}',
    ))
    assert progress["ended"] is True
    assert progress["end_state"] == "done"
    assert progress["stage"] == ""
    stages = progress_to_stages(progress["stages"], progress)
    assert stages["P1"]["duration_s"] == 2.5
    assert stages["P1"]["note"] == "3 个窗口"


def test_plan_and_pipeline_params_are_exposed_while_running():
    """运行中还没有 player_package.json 时，界面仍要能拿到窗口/步长/抽帧率。"""
    progress = progress_from_jsonl(_lines(
        '{"stage":"P0","state":"done","ts":1.0,"note":"",'
        '"plan":{"window_s":5.0,"stride_s":2.0,"fps":10,"width":640},'
        '"pipeline":{"focus_fps":13,"continuity_fps":8,"continuity_max_frames":90,'
        '"measurement_fps":10,"concurrency":3,"parallel":["P3","P4"]}}',
        '{"stage":"P1","state":"running","ts":1.1,"note":""}',
    ))
    assert progress["plan"]["window_s"] == 5.0
    assert progress["pipeline"]["continuity_max_frames"] == 90
    assert progress["pipeline"]["parallel"] == ["P3", "P4"]


def test_bad_lines_are_skipped_and_empty_progress_is_empty():
    assert progress_from_jsonl([]) == {
        "stage": "", "stages": {}, "note": "", "ended": False, "end_state": "",
        "started_ts": None, "updated_ts": None, "ended_ts": None,
        "stage_started": {}, "stage_ended": {}, "stage_notes": {}, "events": [],
        "plan": None, "pipeline": None,
    }
    progress = progress_from_jsonl(_lines(
        "not json",
        '{"stage":"P2","state":"running","ts":1}',
        "{broken",
    ))
    assert progress["stage"] == "P2"
    assert progress["stages"] == {"P2": "running"}
    assert progress["events"] == [{"stage": "P2", "state": "running", "ts": 1.0, "note": ""}]


def test_execution_events_keep_facts_and_budget_decisions():
    """执行过程时间线只读引擎写入的事实：阶段产出计数与预算决策都不能丢。"""
    progress = progress_from_jsonl(_lines(
        '{"stage":"P1","state":"running","ts":10.0,"note":""}',
        '{"stage":"P1","state":"done","ts":12.5,"note":"3 个窗口",'
        '"facts":{"windows":3,"candidates":1,"spikes":7,"parse_failures":0}}',
        '{"stage":"budget","state":"decision","ts":12.6,"note":"阶段前预算检查",'
        '"decision":{"phase":"checkpoint","action":"degrade","step":"reduce_fps"},'
        '"facts":{"calls":8,"call_budget":10,"input_tokens":1200,"token_budget":4000}}',
        '{"stage":"end","state":"done","ts":13.0,"note":"exit=0",'
        '"facts":{"exit_code":0,"events":2}}',
    ))
    events = progress["events"]
    assert events[0]["state"] == "running"
    assert events[1]["duration_s"] == 2.5
    assert events[1]["facts"]["candidates"] == 1
    assert events[2]["decision"]["action"] == "degrade"
    assert events[2]["facts"]["call_budget"] == 10
    assert events[3]["facts"]["exit_code"] == 0


def test_failed_end_marks_current_stage_failed():
    progress = progress_from_jsonl(_lines(
        '{"stage":"P3P4","state":"running","ts":1.0,"note":""}',
        '{"stage":"end","state":"failed","ts":2.0,"note":"boom"}',
    ))
    assert progress["ended"] is True
    assert progress["end_state"] == "failed"
    assert progress["stages"]["P3P4"] == "failed"
    assert progress["stage_ended"]["P3P4"] == 2.0
