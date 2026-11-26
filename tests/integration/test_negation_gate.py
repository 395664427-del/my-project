"""T042：四类否定反例经过账本→claim→answer 全链（合成状态，非真实长视频）。

覆盖：40 分钟只抽 12 帧、indexed-only、ROI 细看半覆盖、无效测量。断言：
- 答案必须带覆盖声明（含抽样帧数/密度）；
- 否定措辞被订正到最低证据等级，不能只说“没有”。
"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent.loop import coverage as cov_mod
from panoptes.agent.loop import service
from panoptes.agent.loop.state import InvestigationState

pytestmark = __import__("pytest").mark.integration


def _state(duration: float, *, cov: dict, obs: list[dict]) -> InvestigationState:
    state = InvestigationState.new(question="有没有异常", lang="zh", video_id="v1",
                                   duration_s=duration, fps_measured=25.0)
    state = state.start(first_op="catalog", coverage_ratio=1.0)
    return state.evolve(observations=obs, coverage=cov)


def _interpreted(t0: float, t1: float) -> dict:
    return {
        "observation_id": "obs_1", "op": "focus", "degraded": None,
        "span": {"t_start": t0, "t_end": t1},
        "frames": {"count": 8, "start": 0, "end": 8},
        "payload": {"fields": {"interpreted": True},
                    "summary": {"text": "画面看起来正常", "lang": "zh"}},
    }


def _synthesis() -> SimpleNamespace:
    return SimpleNamespace(ok=True, text_zh="画面里没有发现异常。",
                           text_en="No anomaly was found.")


def _run(duration: float, cov: dict, obs: list[dict]) -> dict:
    state = _state(duration, cov=cov, obs=obs)
    return service._finish(state, lang="zh",
                           plan={"mode": "direct", "reason_zh": "", "reason_en": "",
                                 "planner": "heuristic"},
                           synthesis=_synthesis())


def _merged(duration: float, delta: dict) -> dict:
    return cov_mod.merge(cov_mod.empty(duration), delta)


def test_40min_scan_12_frames_declares_density_and_samples_only() -> None:
    cov = _merged(2400.0, {"sampled": [{"t_start": 0.0, "t_end": 2400.0,
                                         "density": {"count": 12, "fps": 0.005}}]})
    answer = _run(2400.0, cov, [_interpreted(0.0, 2400.0)])
    joined = answer["claims"][0]["statement_zh"]
    assert "抽样未发现" in joined
    assert any("12 帧" in text for text in answer["limitations_zh"])


def test_indexed_only_is_index_wording() -> None:
    cov = _merged(60.0, {"indexed": [{"t_start": 0.0, "t_end": 60.0,
                                      "source": "catalog"}]})
    answer = _run(60.0, cov, [_interpreted(0.0, 60.0)])
    assert "索引未见" in answer["claims"][0]["statement_zh"]


def test_partial_roi_focus_is_visual_wording_with_unwatched_note() -> None:
    cov = _merged(20.0, {"inspected": [{"t_start": 2.0, "t_end": 8.0,
                                        "precision": "fine"}]})
    answer = _run(20.0, cov, [_interpreted(2.0, 8.0)])
    assert "视觉未见" in answer["claims"][0]["statement_zh"]
    assert any("未看" in text for text in answer["limitations_zh"])


def test_invalid_measurement_cannot_support_negative() -> None:
    cov = _merged(10.0, {"failed": [{"t_start": 0.0, "t_end": 10.0,
                                     "reason_code": "unavailable"}]})
    obs = [_interpreted(0.0, 10.0),
           {"observation_id": "obs_bad", "op": "measure", "degraded":
            {"reason_code": "box_overlap_unverified", "message_zh": "框重叠无法区分",
             "message_en": "box overlap cannot be distinguished"},
            "span": {"t_start": 0.0, "t_end": 10.0},
            "frames": {"count": 1, "start": 0, "end": 1},
            "payload": {"fields": {}}}]
    answer = _run(10.0, cov, obs)
    assert "取证失败" in answer["claims"][0]["statement_zh"]
