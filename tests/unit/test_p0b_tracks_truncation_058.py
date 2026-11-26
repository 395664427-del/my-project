"""058 P0-B 回归：detect_window/track_window 的 tracks 与 detections 同口径裁切。

旧代码只裁 detections[:24] 漏裁 tracks（单次 43KB→累积膨胀主循环上下文，审计坐实）。
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.session.runtime import SessionRuntimeAdapter  # noqa: E402


def _adapter_with_result(result: dict) -> SessionRuntimeAdapter:
    adapter = object.__new__(SessionRuntimeAdapter)
    adapter._state_lock = threading.RLock()
    adapter._c0_observations = {}
    adapter._l0_candidate_windows = []
    adapter._ambiguity_hints = []
    adapter._zoom_call_count = 0

    class _WS:
        budget_ledger: dict = {}
        revision = 1

    class _Obs:
        working_set = _WS()

        def projection(self):
            return {"invocations": {"inv_x": {
                "execution_status": "succeeded",
                "plan_status": "executed",
                "planned": {"payload": {"confirmation": {}}},
                "finished": {"payload": {"result": result}},
                "observations": [],
                "coverage_delta": [],
            }}}

    adapter.observations = _Obs()
    return adapter


def test_tool_response_truncates_tracks_like_detections():
    big = {
        "tool": "detect_window",
        "detections": [{"i": i} for i in range(40)],
        "tracks": [{"track_id": i, "frames": [{"t": 0, "box": [0, 0, 1, 1]}] * 30}
                   for i in range(40)],
    }
    adapter = _adapter_with_result(big)
    resp = adapter._tool_response("inv_x", merged=False)
    res = resp["result"]
    assert len(res["detections"]) == 24
    assert res["detections_truncated_count"] == 40
    assert len(res["tracks"]) == 24
    assert res["tracks_truncated_count"] == 40


def test_tool_response_keeps_small_tracks_intact():
    small = {"tool": "detect_window",
             "detections": [{"i": i} for i in range(3)],
             "tracks": [{"track_id": i} for i in range(3)]}
    adapter = _adapter_with_result(small)
    res = adapter._tool_response("inv_x", merged=False)["result"]
    assert len(res["tracks"]) == 3
    assert "tracks_truncated_count" not in res
