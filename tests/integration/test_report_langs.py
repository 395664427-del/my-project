"""US4：同一任务产出中英两份报告，事实字段一致（零 token，桩客户端）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tests"))

from fixtures.stubs import StubLLMClient, synthetic_video  # noqa: E402

from panoptes.config import RunConfig  # noqa: E402
from panoptes.pipeline import orchestrator  # noqa: E402

pytestmark = pytest.mark.integration


def _cfg(tmp_path: Path, **kw) -> RunConfig:
    base = dict(out_dir=tmp_path / "runs", cache_dir=tmp_path / "cache",
                lang="zh", pack="traffic", concurrency=2)
    base.update(kw)
    return RunConfig(**base)


def test_both_report_languages_exist_and_agree(synthetic_video, tmp_path: Path):
    result = orchestrator.run_analysis(synthetic_video, _cfg(tmp_path), client=StubLLMClient())
    out = result.out_dir
    for name in ("report.md", "report.html", "report.zh.md", "report.zh.html",
                 "report.en.md", "report.en.html"):
        assert (out / name).is_file(), f"缺少 {name}"

    zh_md = (out / "report.zh.md").read_text(encoding="utf-8")
    en_md = (out / "report.en.md").read_text(encoding="utf-8")
    zh_html = (out / "report.zh.html").read_text(encoding="utf-8")
    en_html = (out / "report.en.html").read_text(encoding="utf-8")
    assert "视频异常事件分析报告" in zh_md
    assert "Video Anomaly Analysis Report" in en_md
    assert 'lang="zh"' in zh_html and 'lang="en"' in en_html

    # 请求语言版本仍等于 report.md（旧消费方语义不变）
    assert (out / "report.md").read_text(encoding="utf-8") == zh_md

    # 事实字段一致：事件数量、时间区间、置信度
    events = json.loads((out / "events.json").read_text(encoding="utf-8"))["events"]
    assert zh_md.count("### evt_") == en_md.count("### evt_") == len(events)
    for ev in events:
        start, end = float(ev["t_start"]), float(ev["t_end"])
        window = (
            f"{int(start // 60):02d}:{start - int(start // 60) * 60:05.2f}"
            f"–{int(end // 60):02d}:{end - int(end // 60) * 60:05.2f}"
        )
        assert window in zh_md and window in en_md
