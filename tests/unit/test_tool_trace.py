"""T051 复合原语 trace：编排既有端口、每步入轨迹、失败不冒充“没有”。"""

from __future__ import annotations

from panoptes.agent.loop import execute as execute_mod
from panoptes.agent.loop import state as state_mod
from panoptes.agent.loop.ports import PortResult
from panoptes.agent.tools import trace as trace_tool


class FakePorts:
    def __init__(self, *, fail: tuple[str, ...] = ()) -> None:
        self.calls: list[str] = []
        self.fail = set(fail)

    def _r(self, op: str, *, fields=None, frames=1, lanes=None, degraded=None):
        self.calls.append(op)
        if op in self.fail:
            return PortResult.unavailable(
                f"{op}_unavailable", zh=f"{op} 不可用", en=f"{op} unavailable")
        result = PortResult(ok=True, frames=frames, fields=fields or {},
                            summary=f"{op} ok", source_ref=op)
        if lanes:
            result.coverage_delta = lanes
        if degraded:
            result.degraded = degraded
        return result

    def skim(self, *, span, cue, max_candidates=5, lang="zh"):
        return self._r("skim", fields={"candidates": [{"t_start": 2.0, "t_end": 4.0,
                                                       "score": 0.8}]},
                       lanes={"sampled": [{"t_start": span["t_start"],
                                            "t_end": span["t_end"],
                                            "density": {"count": 6, "fps": 1.0}}]})

    def track(self, *, span, entity_id, classes, lang="zh"):
        return self._r("track", fields={"tracks": [{"track_id": "t1", "t_start": 2.0,
                                                    "t_end": 4.0, "frames": 5}]},
                       lanes={"measured": [{"t_start": 2.0, "t_end": 4.0,
                                             "metric": "track", "method": "mot",
                                             "validity": "valid"}]})

    def measure(self, *, span, metric, entities, lang="zh"):
        return self._r("measure", fields={"value": 0.0, "unit": "px", "method": "gap_scan.v1",
                                          "validity": "valid"},
                       lanes={"measured": [{"t_start": 2.0, "t_end": 4.0,
                                             "metric": metric, "method": "gap_scan.v1",
                                             "validity": "valid"}]})

    def focus(self, *, span, frames, fps, roi, question, lang="zh"):
        return self._r("focus", fields={"summary": "two people"},
                       lanes={"inspected": [{"t_start": span["t_start"],
                                              "t_end": span["t_end"],
                                              "precision": "fine"}]})


def test_trace_runs_steps_in_order_and_merges_coverage() -> None:
    ports = FakePorts()
    result = trace_tool.run_trace(ports, span={"t_start": 0.0, "t_end": 10.0},
                                  cue="白色包", classes=["person", "bag"],
                                  entities=["e1", "e2"])
    assert result.ok and not result.failed
    steps = result.fields["trace"]["steps"]
    assert [step["op"] for step in steps] == ["skim", "track", "measure", "focus"]
    assert all(step["ok"] for step in steps)
    timeline = result.fields["trace"]["timeline"]
    assert timeline["segments"][0]["entity_id"] == "t1"
    assert timeline["no_identity_claim"] is True
    lanes = result.coverage_delta
    assert lanes["sampled"] and lanes["measured"] and lanes["inspected"]
    assert "复合取证" in result.summary


def test_trace_partial_failure_is_declared_not_hidden() -> None:
    ports = FakePorts(fail=("skim",))
    result = trace_tool.run_trace(ports, span={"t_start": 0.0, "t_end": 10.0},
                                  cue="包", classes=["bag"])
    assert result.ok is True
    assert result.failed and result.degraded["reason_code"] == "trace_partial"
    steps = result.fields["trace"]["steps"]
    assert steps[0]["ok"] is False and steps[0]["degraded"]
    assert steps[1]["ok"] is True  # 后续步骤仍执行
    assert result.fields["trace"]["candidates"] == []


def test_trace_all_failed_is_unavailable_not_absence() -> None:
    ports = FakePorts(fail=("skim", "track", "measure", "focus"))
    result = trace_tool.run_trace(ports, span={"t_start": 0.0, "t_end": 10.0},
                                  entities=["e1", "e2"])
    assert result.ok is False and result.failed
    assert result.degraded["reason_code"] == "trace_failed"
    assert "不能据此说没有目标" in result.degraded["message_zh"]


def test_trace_skips_measure_without_entity_pair() -> None:
    ports = FakePorts()
    result = trace_tool.run_trace(ports, span={"t_start": 0.0, "t_end": 10.0},
                                  entities=["only-one"])
    measure = [s for s in result.fields["trace"]["steps"] if s["op"] == "measure"][0]
    assert measure.get("skipped") is True
    assert measure["reason_code"] == "need_two_entities"
    assert "measure" not in ports.calls


def _state():
    state = state_mod.InvestigationState.new(question="包去哪了", lang="zh",
                                             video_id="v1", duration_s=10.0,
                                             fps_measured=25.0)
    return state.start(first_op="catalog", coverage_ratio=1.0)


def test_execute_trace_action_keeps_schema_and_trace_payload() -> None:
    ports = FakePorts()
    action = {"op": "trace",
              "args": {"span": {"t_start": 0.0, "t_end": 10.0},
                       "cue": {"text": "白色包", "lang": "zh"},
                       "classes": ["bag"], "entities": ["e1", "e2"]},
              "why": {"text": "找包的交接", "lang": "zh"},
              "expect": {"text": "看到交接", "lang": "zh"},
              "purpose": "explore"}
    action = execute_mod.normalize_action(action)
    executed = execute_mod.execute(action, _state(), ports)
    obs = executed.observation
    assert obs["op"] == "trace"
    assert obs["payload"]["fields"]["trace"]["steps"]
    assert obs["coverage_delta"]["sampled"]
    assert ports.calls == ["skim", "track", "measure", "focus"]
