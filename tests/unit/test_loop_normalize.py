"""P0-1：schema 形态 → 端口形态的归一化（不得再把合法动作变成 unavailable）。"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import execute as execute_mod
from panoptes.agent.loop.normalize import normalize_args
from panoptes.agent.loop.ports import PortResult
from panoptes.agent.loop.service import budget_dims
from panoptes.agent.loop.state import InvestigationState
from panoptes.agent.loop.schema import ContractError


def test_focus_roi_array_becomes_xywh() -> None:
    args = normalize_args("focus", {"roi": [10, 20, 30, 40], "question": {"text": "他在做什么", "lang": "zh"}})
    assert args["roi"] == {"x": 10.0, "y": 20.0, "w": 30.0, "h": 40.0}
    assert args["question"] == "他在做什么"


def test_focus_roi_xyxy_becomes_xywh() -> None:
    args = normalize_args("focus", {"roi": {"x1": 10, "y1": 20, "x2": 40, "y2": 60}})
    assert args["roi"] == {"x": 10.0, "y": 20.0, "w": 30.0, "h": 40.0}


@pytest.mark.parametrize("bad", [[1, 2, 3], "left", {"x": 1}, [1, 2, "x", 4]])
def test_bad_roi_is_contract_error(bad) -> None:
    with pytest.raises(ContractError):
        normalize_args("focus", {"roi": bad})


def test_read_text_frames_become_int_list() -> None:
    assert normalize_args("read_text", {"frames": [10, 12, 14]})["frames"] == [10, 12, 14]
    assert normalize_args("read_text", {"frames": 7})["frames"] == [7]


def test_text_fields_become_strings() -> None:
    assert normalize_args("search_speech", {"query": {"text": "有人喊叫", "lang": "zh"}})["query"] == "有人喊叫"
    assert normalize_args("revisit", {"note": {"text": "复核", "lang": "zh"}})["note"] == "复核"
    assert normalize_args("review", {"question": {"text": "成立吗", "lang": "zh"}})["question"] == "成立吗"


def test_ascend_from_span_aliases_to_span() -> None:
    args = normalize_args("ascend", {"from_span": {"t_start": 10, "t_end": 16}, "parent_span": {"t_start": 0, "t_end": 60}, "reason_code": "insufficient"})
    assert args["span"] == {"t_start": 10, "t_end": 16}


class _FakePorts:
    calls: dict[str, object] = {}

    def focus(self, *, span, frames, fps, roi, question, lang="zh"):
        self.calls = {"span": span, "frames": frames, "fps": fps, "roi": roi, "question": question}
        return PortResult(ok=True, summary="ok", lang=lang, source_kind="vision", frames=frames)


def _state() -> InvestigationState:
    return InvestigationState.new(
        question="他在做什么", lang="zh", video_id="v1", duration_s=60.0,
        fps_measured=25.0, preset="standard", budget_dims=budget_dims(None, "standard"),
        threshold=0.8,
    )


def test_execute_passes_normalized_shapes_to_port() -> None:
    action = execute_mod.normalize_action({
        "op": "focus",
        "args": {
            "span": {"t_start": 10.0, "t_end": 16.0},
            "frames": 12,
            "roi": [10, 20, 30, 40],
            "question": {"text": "他在做什么", "lang": "zh"},
        },
        "why": {"text": "看交接", "lang": "zh"},
        "expect": {"text": "看清手部", "lang": "zh"},
        "purpose": "explore",
    })
    ports = _FakePorts()
    executed = execute_mod.execute(action, _state(), ports)  # type: ignore[arg-type]
    assert not executed.failed
    assert ports.calls["roi"] == {"x": 10.0, "y": 20.0, "w": 30.0, "h": 40.0}
    assert ports.calls["question"] == "他在做什么"
