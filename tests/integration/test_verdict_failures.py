"""故障注入：未复核永远不等于否决（031 US1 / SC-002 / SC-006）。

覆盖六类失败：超时、截断、空响应、无法解析、模型自判证据不足、判据冲突；
外加"同一候选两次裁决不一致"（FR-014）。
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from panoptes.agent.zone_adjudication import adjudicate_intervals

pytestmark = pytest.mark.integration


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


def _run(video, fn, **kw):
    ivs = [_interval()]
    out = adjudicate_intervals(ivs, video_path=video, fps=8.0, model_fn=fn, **kw)
    return ivs[0], out


def _timeout(b64, p):
    raise TimeoutError("gateway timeout")


def _truncated(b64, p):
    return Res('{"train_present": true, "checks": {"P1": tr', truncated=True)


def _empty(b64, p):
    return Res("   ")


def _garbage(b64, p):
    return Res("我觉得应该没有吧")


def _null(b64, p):
    return Res('{"train_present": null}')


def _conflict(b64, p):
    return Res(
        '{"train_present": true, "checks": {"P1": true, "P2": true, "P3": true},'
        ' "negative_hit": "N3", "quote": "汽车停在道口"}')


_FAILURES = {
    "timeout": (_timeout, "timeout"),
    "truncated": (_truncated, "truncated"),
    "empty": (_empty, "empty"),
    "garbage": (_garbage, "unparsable"),
    "null": (_null, "insufficient_evidence"),
    "conflict": (_conflict, "criteria_conflict"),
}


@pytest.mark.parametrize("case", sorted(_FAILURES))
def test_each_failure_is_unreviewed_with_its_own_reason(video, case):
    fn, reason = _FAILURES[case]
    row, out = _run(video, fn)
    assert row["confirmed"] is None, "未复核绝不能变成否决"
    assert row["verdict_how"] == reason
    assert row["verdict_record"]["final_state"] == "unreviewed"
    assert row["verdict_record"]["attempts"][0]["reason_code"] == reason


def test_inconsistent_attempts_are_all_kept(video):
    seq = [Res('{"train_present": true, "checks": {"P1": true, "P2": true, "P3": true},'
               ' "negative_hit": null, "quote": "灰色车体"}'),
           Res('{"train_present": false, "checks": {"P1": false, "P2": false, "P3": false},'
               ' "negative_hit": "N4", "quote": "只有行人和道砟"}')]
    ivs = [_interval()]
    adjudicate_intervals(ivs, video_path=video, fps=8.0,
                         model_fn=lambda b64, p: seq.pop(0),
                         recheck_confirmed=True)
    rec = ivs[0]["verdict_record"]
    assert rec["consistency"] == "inconsistent"
    assert rec["final_state"] is None
    assert len(rec["attempts"]) == 2
    assert ivs[0]["confirmed"] is None


def test_consistent_attempts_keep_final_state(video):
    same = '{"train_present": true, "checks": {"P1": true, "P2": true, "P3": true},' \
           ' "negative_hit": null, "quote": "灰色车体"}'
    ivs = [_interval()]
    adjudicate_intervals(ivs, video_path=video, fps=8.0,
                         model_fn=lambda b64, p: Res(same),
                         recheck_confirmed=True)
    rec = ivs[0]["verdict_record"]
    assert rec["consistency"] == "consistent"
    assert rec["final_state"] == "confirmed"
    assert ivs[0]["confirmed"] is True


def test_timeout_budget_is_explicit_and_does_not_block(video):
    """超时预算：超过 timeout_s 立即落 unreviewed(timeout)，不等待、不抛异常。"""
    import time

    def slow(b64, p):
        time.sleep(0.8)
        return Res('{"train_present": true}')

    ivs = [_interval()]
    started = time.perf_counter()
    out = adjudicate_intervals(ivs, video_path=video, fps=8.0,
                               model_fn=slow, timeout_s=0.05)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.6, "超时后不得等待模型返回"
    assert ivs[0]["confirmed"] is None
    assert ivs[0]["verdict_how"] == "timeout"
    assert ivs[0]["verdict_record"]["final_state"] == "unreviewed"
    assert any("预算" in n for n in out["notes"])
