"""报告可追溯与"缺原话只能进已知局限"（031 US2 / FR-004 / SC-004）。"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.pipeline.zone_pipeline import render_zone_report


class _Pack:
    id = "rail_intrusion"
    zone = SimpleNamespace(sample_fps=2.0)


def _render(intervals, lang="zh"):
    return render_zone_report(
        [], [], intervals,
        pack=_Pack(), lang=lang, duration_s=19.3, fps=48.0, width=1280, height=720,
        samples=39, elapsed_s=80.0, zones=[{"name": "track_band"}],
    )


def _iv(**kw):
    base = {"start": 1.0, "end": 5.0, "confirmed": True, "model_quote": "",
            "verdict_how": "json"}
    base.update(kw)
    return base


def test_quote_appears_in_train_section():
    report = _render([_iv(model_quote="灰白色车体横跨股道")])
    assert "原话" in report
    assert "灰白色车体横跨股道" in report


def test_missing_quote_moves_to_known_limitations():
    report = _render([_iv(model_quote="")])
    assert "缺少模型原话，仅进“已知局限”" in report


def test_unreviewed_reason_is_visible_and_not_counted_as_rejected():
    report = _render([_iv(confirmed=None, verdict_how="timeout", model_quote="")])
    assert "未复核" in report
    assert "网关超时" in report
    assert "未复核 **1**" in report
    assert "否决 **0**" in report
    assert "“未复核”不等于“没有发生”" in report


def test_counts_split_confirmed_rejected_unreviewed():
    report = _render([
        _iv(confirmed=True, model_quote="a"),
        _iv(start=6.0, end=8.0, confirmed=False, model_quote="b"),
        _iv(start=9.0, end=10.0, confirmed=None, verdict_how="truncated", model_quote=""),
    ])
    assert "确认 **1**" in report and "否决 **1**" in report and "未复核 **1**" in report
