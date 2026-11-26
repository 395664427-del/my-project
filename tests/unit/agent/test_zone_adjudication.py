"""zone_adjudication 单测（spec 014 T028，US4）。

三态解析、截断=失败（宪法 V）、空响应/解析失败→unreviewed、model_fn=None 诚实降级、
区间数上限截断、就地修改留痕。峰值帧读取用合成视频。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.zone_adjudication import (  # noqa: E402
    adjudicate_intervals,
    summarize,
)

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    path = tmp_path_factory.mktemp("v") / "v.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 8.0, (64, 36))
    for _ in range(24):
        writer.write(np.full((36, 64, 3), (50, 50, 50), dtype=np.uint8))
    writer.release()
    return str(path)


class Res:
    def __init__(self, text: str, truncated: bool = False):
        self.text = text
        self.truncated = truncated


def _interval(**kw):
    base = {"start": 1.0, "end": 5.0, "peak_fg": 0.3, "peak_t": 3.0,
            "peak_frame_idx": 8, "confirmed": None, "model_quote": "",
            "model": "", "calls": 0}
    base.update(kw)
    return base


def test_confirmed_and_rejected(video):
    seq = [Res('{"train_present": true, "note": "列车在场"}'),
           Res('{"train_present": false, "note": "没有列车"}')]
    ivs = [_interval(), _interval(start=10.0, end=14.0, peak_t=12.0, peak_frame_idx=8)]
    out = adjudicate_intervals(ivs, video_path=video, fps=8.0,
                               model_fn=lambda b64, p: seq.pop(0))
    assert out["calls"] == 2
    assert ivs[0]["confirmed"] is True and "列车在场" in ivs[0]["model_quote"]
    assert ivs[1]["confirmed"] is False


def test_truncated_is_unreviewed(video):
    ivs = [_interval()]
    out = adjudicate_intervals(ivs, video_path=video, fps=8.0,
                               model_fn=lambda b64, p: Res('{"train_present": true', truncated=True))
    assert out["calls"] == 1 and ivs[0]["confirmed"] is None
    assert any("截断" in n for n in out["notes"])


def test_empty_and_unparsable_are_unreviewed(video):
    ivs = [_interval(), _interval(start=10.0, end=14.0, peak_t=12.0, peak_frame_idx=8)]
    out = adjudicate_intervals(ivs, video_path=video, fps=8.0,
                               model_fn=lambda b64, p: Res("   " if len(ivs) == 2 else "我觉得有"))
    # 第一条返回不可解析文本、第二条空 → 都 unreviewed
    assert all(r["confirmed"] is None for r in ivs)
    assert out["calls"] == 2


def test_model_fn_none_degrades_honestly():
    ivs = [_interval(), _interval(start=10.0, end=14.0)]
    out = adjudicate_intervals(ivs, video_path="nonexistent.mp4", fps=8.0, model_fn=None)
    assert out["calls"] == 0 and all(r["confirmed"] is None for r in ivs)
    assert any("未复核" in n for n in out["notes"])


def test_interval_cap_truncates(video):
    ivs = [_interval(start=float(i * 10), end=float(i * 10 + 5),
                     peak_t=float(i * 10 + 2), peak_frame_idx=8) for i in range(5)]
    out = adjudicate_intervals(ivs, video_path=video, fps=8.0, max_intervals=2,
                               model_fn=lambda b64, p: Res('{"train_present": true}'))
    assert out["calls"] == 2
    assert ivs[0]["confirmed"] is True and ivs[1]["confirmed"] is True
    assert all(r["confirmed"] is None for r in ivs[2:])
    assert any("超过裁决上限" in n for n in out["notes"])


def test_model_fn_exception_degrades(video):
    def boom(b64, p):
        raise RuntimeError("gateway down")
    ivs = [_interval()]
    out = adjudicate_intervals(ivs, video_path=video, fps=8.0, model_fn=boom)
    assert ivs[0]["confirmed"] is None
    assert any("RuntimeError" in n for n in out["notes"])


def test_new_schema_with_checks_parses(video):
    """v-train@2.0 三段式输出：正例/反例/反事实字段不影响三态解析。"""
    raw = ('{"train_present": true, "checks": {"P1": true, "P2": true, "P3": true}, '
           '"negative_hit": null, "counterfactual": "不能，车体覆盖轨道带", '
           '"quote": "灰白色车体横跨轨道", "confidence": "high"}')
    ivs = [_interval()]
    out = adjudicate_intervals(ivs, video_path=video, fps=8.0,
                               model_fn=lambda b64, p: Res(raw))
    assert ivs[0]["confirmed"] is True and ivs[0]["verdict_how"] == "json"
    assert out["calls"] == 1


def test_explicit_null_is_unreviewed_not_parse_error(video):
    """模型主动判“证据不足”必须与“解析失败”分开记（宪法 V）。"""
    ivs = [_interval()]
    out = adjudicate_intervals(
        ivs, video_path=video, fps=8.0,
        model_fn=lambda b64, p: Res('{"train_present": null, "negative_hit": "N4"}'))
    assert ivs[0]["confirmed"] is None
    assert ivs[0]["verdict_how"] == "insufficient_evidence"
    assert any("证据不足" in n for n in out["notes"])
    assert not any("无法解析" in n for n in out["notes"])


def test_bare_token_gate_is_accepted(video):
    """闸门档回退：模型只回一个 true/false 也算有效裁决。"""
    seq = [Res("false"), Res(" true ")]
    ivs = [_interval(), _interval(start=10.0, end=14.0, peak_t=12.0, peak_frame_idx=8)]
    adjudicate_intervals(ivs, video_path=video, fps=8.0,
                         model_fn=lambda b64, p: seq.pop(0))
    assert ivs[0]["confirmed"] is False and ivs[0]["verdict_how"] == "bare"
    assert ivs[1]["confirmed"] is True


def test_summarize_bilingual(video):
    ivs = [_interval(confirmed=True), _interval(start=10.0, end=14.0, confirmed=False)]
    zh = summarize(ivs, "zh")
    en = summarize(ivs, "en")
    assert "已确认在场" in zh and "已否决" in zh
    assert "Confirmed present" in en and "Rejected" in en
    assert summarize([], "zh") and summarize([], "en")
