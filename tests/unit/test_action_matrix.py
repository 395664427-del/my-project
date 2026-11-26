"""P0-1 契约矩阵：12 个 op 的**合法**动作必须穿过 schema → normalize → 端口。

这是 G1 的门禁之一：不能只测 focus 一个 op，就宣称"契约矩阵全绿"。
"""

from __future__ import annotations

from typing import Any

import pytest

from panoptes.agent.loop import execute as execute_mod
from panoptes.agent.loop.normalize import normalize_args
from panoptes.agent.loop.ports import PortResult
from panoptes.agent.loop.service import budget_dims
from panoptes.agent.loop.state import InvestigationState

_W = {"text": "看这一段", "lang": "zh"}
_SPAN = {"t_start": 0.0, "t_end": 10.0}

CASES: dict[str, dict[str, Any]] = {
    "catalog": {"span": _SPAN},
    "skim": {"span": _SPAN, "cue": _W, "max_candidates": 3},
    "scan": {"span": _SPAN},
    "focus": {"span": _SPAN, "frames": 8, "roi": [10, 20, 30, 40], "question": _W},
    "track": {"span": _SPAN, "entity_id": "ent_1", "classes": ["person"]},
    "measure": {"span": _SPAN, "metric": "gap", "entities": ["car", "car"]},
    "read_text": {"span": _SPAN, "frames": [1, 2, 3], "roi": [0, 0, 100, 50]},
    "search_speech": {"span": _SPAN, "query": _W, "max_hits": 5},
    "revisit": {"span": _SPAN, "note": _W, "previous_observation_id": "obs_1"},
    "ascend": {"from_span": _SPAN, "parent_span": {"t_start": 0.0, "t_end": 60.0},
               "reason_code": "insufficient"},
    "review": {"finding_id": "fnd_1", "evidence_ids": ["obs_1"], "question": _W},
    "answer": {"decision": "finish"},
}


def _action(op: str) -> dict[str, Any]:
    return execute_mod.normalize_action({
        "op": op,
        "args": dict(CASES[op]),
        "why": _W,
        "expect": _W,
        "purpose": "explore",
    })


@pytest.mark.parametrize("op", list(CASES))
def test_every_op_has_a_schema_valid_canonical_action(op: str) -> None:
    action = _action(op)
    assert action["op"] == op
    normalized = normalize_args(op, action["args"])
    assert isinstance(normalized, dict)


class RecordingPorts:
    def __init__(self) -> None:
        self.calls: dict[str, dict[str, Any]] = {}

    def _rec(self, name: str, kwargs: dict[str, Any]) -> PortResult:
        self.calls[name] = kwargs
        return PortResult(ok=True, summary="ok", lang="zh", source_kind="test", frames=1)

    def catalog(self, **kw): return self._rec("catalog", kw)
    def skim(self, **kw): return self._rec("skim", kw)
    def scan(self, **kw): return self._rec("scan", kw)
    def focus(self, **kw): return self._rec("focus", kw)
    def track(self, **kw): return self._rec("track", kw)
    def measure(self, **kw): return self._rec("measure", kw)
    def read_text(self, **kw): return self._rec("read_text", kw)
    def search_speech(self, **kw): return self._rec("search_speech", kw)
    def revisit(self, **kw): return self._rec("revisit", kw)
    def ascend(self, **kw): return self._rec("ascend", kw)
    def review(self, **kw): return self._rec("review", kw)


def _state() -> InvestigationState:
    return InvestigationState.new(
        question="q", lang="zh", video_id="v1", duration_s=60.0,
        fps_measured=25.0, preset="standard", budget_dims=budget_dims(None, "standard"),
        threshold=0.8,
    ).start(first_op="catalog", coverage_ratio=1.0)


@pytest.mark.parametrize("op", [o for o in CASES if o != "answer"])
def test_canonical_action_reaches_port_without_type_error(op: str) -> None:
    ports = RecordingPorts()
    executed = execute_mod.execute(_action(op), _state(), ports)  # type: ignore[arg-type]
    assert op in ports.calls, executed.observation
    assert executed.observation["op"] == op


def test_normalized_shapes_at_port_boundary() -> None:
    ports = RecordingPorts()
    state = _state()
    execute_mod.execute(_action("focus"), state, ports)  # type: ignore[arg-type]
    assert ports.calls["focus"]["roi"] == {"x": 10.0, "y": 20.0, "w": 30.0, "h": 40.0}
    assert ports.calls["focus"]["question"] == "看这一段"

    ports = RecordingPorts()
    execute_mod.execute(_action("read_text"), state, ports)  # type: ignore[arg-type]
    assert ports.calls["read_text"]["frames"] == [1, 2, 3]

    ports = RecordingPorts()
    execute_mod.execute(_action("ascend"), state, ports)  # type: ignore[arg-type]
    assert ports.calls["ascend"]["from_span"] == {"t_start": 0.0, "t_end": 10.0}
    assert ports.calls["ascend"]["parent_span"] == {"t_start": 0.0, "t_end": 60.0}
