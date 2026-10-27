"""stats_pipeline 端到端单测（spec 013 T008）。

合成小视频（2 辆车：一辆全程静止、一辆匀速通过）+ 注入确定性假检测器，
不依赖真实权重：断言台账计数、停车段、报告与产物文件。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.pipeline.stats_pipeline import run_statistics  # noqa: E402
from panoptes.scenario.packs.flow_stats import PACK  # noqa: E402
from panoptes.scenario.schema import StatisticsSpec  # noqa: E402
from panoptes.smallmodel.types import Detection  # noqa: E402

pytestmark = pytest.mark.unit

W, H, FPS, SECONDS = 640, 360, 8.0, 8.0


class FakeDetector:
    """确定性假检测器：静止车 A、移动车 B、短暂行人 P（不入车辆台账）。"""

    def detect_tiled(self, frame, *, t_s, frame_index, grid=1, overlap=0.0):
        dets = [
            Detection(t_s=t_s, frame_index=frame_index, label="car", confidence=0.9,
                      bbox=(80.0, 80.0, 60.0, 40.0), source="fake"),
        ]
        x = 300.0 + 80.0 * t_s  # 匀速通过
        if x + 60 < W:
            dets.append(Detection(t_s=t_s, frame_index=frame_index, label="car",
                                  confidence=0.9, bbox=(x, 220.0, 60.0, 40.0),
                                  source="fake"))
        if 1.0 <= t_s <= 4.0:
            dets.append(Detection(t_s=t_s, frame_index=frame_index, label="person",
                                  confidence=0.8, bbox=(500.0, 150.0, 22.0, 55.0),
                                  source="fake"))
        return dets


@pytest.fixture(scope="module")
def synthetic_video(tmp_path_factory):
    path = tmp_path_factory.mktemp("videos") / "synthetic.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    assert writer.isOpened()
    for i in range(int(FPS * SECONDS)):
        frame = np.full((H, W, 3), (40, 40, 40), dtype=np.uint8)
        cv2.rectangle(frame, (80, 80), (140, 120), (200, 200, 200), -1)
        x = int(300 + 80 * (i / FPS))
        if x + 60 < W:
            cv2.rectangle(frame, (x, 220), (x + 60, 260), (120, 120, 220), -1)
        if 1.0 <= i / FPS <= 4.0:
            cv2.rectangle(frame, (500, 150), (522, 205), (80, 200, 80), -1)
        writer.write(frame)
    writer.release()
    return path


def test_run_statistics_end_to_end(synthetic_video, tmp_path):
    out = tmp_path / "run"
    result = run_statistics(synthetic_video, out_dir=out, pack=PACK, lang="zh",
                            detector=FakeDetector(), render_hud=False)

    assert result.summary["vehicle_count"] == 2
    rows = {r.vehicle_id: r for r in result.ledger}
    parked = [r for r in rows.values() if r.stopped]
    moving = [r for r in rows.values() if not r.stopped]
    assert len(parked) == 1 and len(moving) == 1
    assert parked[0].total_stop_s >= 3.0

    assert (out / "report.zh.md").is_file() and (out / "report.en.md").is_file()
    zh = (out / "report.zh.md").read_text(encoding="utf-8")
    assert "全量台账" in zh and "统计口径" in zh
    assert "误差与边界" in zh
    en = (out / "report.en.md").read_text(encoding="utf-8")
    assert "Full ledger" in en and "Known Biases" in en

    crops = list((out / "frames").glob("vehicle_*.jpg"))
    assert len(crops) >= 2  # 两辆车各有主截图
    pkg = (out / "player_package.json").read_text(encoding="utf-8")
    assert '"events": []' in pkg and "statistics" in pkg
    run_log = (out / "run_log.json").read_text(encoding="utf-8")
    assert '"calls"' in run_log and "flow_stats" in run_log


def test_run_statistics_is_deterministic(synthetic_video, tmp_path):
    kw = dict(pack=PACK, lang="zh", detector=FakeDetector(), render_hud=False)
    a = run_statistics(synthetic_video, out_dir=tmp_path / "a", **kw)
    b = run_statistics(synthetic_video, out_dir=tmp_path / "b", **kw)
    assert [r.as_dict() | {"crop": "", "stop_crop": ""} for r in a.ledger] == \
           [r.as_dict() | {"crop": "", "stop_crop": ""} for r in b.ledger]


def test_run_statistics_rejects_statistics_pack_missing(synthetic_video, tmp_path):
    from panoptes.pipeline.stats_pipeline import StatsError
    from panoptes.scenario.packs.traffic import PACK as TRAFFIC

    with pytest.raises(StatsError, match="statistics"):
        run_statistics(synthetic_video, out_dir=tmp_path / "c", pack=TRAFFIC,
                       lang="zh", detector=FakeDetector(), render_hud=False)


def test_spec_defaults_on_pack():
    spec: StatisticsSpec = PACK.stats
    assert spec is not None and spec.sample_fps == 2.0

def test_progress_file_closes_every_stage(synthetic_video, tmp_path):
    """每个阶段都必须有终态：只发 running 会让任务跑完后界面永远显示"进行中"。

    2026-10-26 实测故障：371 辆车的统计任务以 done 收尾，阶段条仍全停在 running。
    """
    import json

    from panoptes.platform.derive import flow_stages, progress_from_jsonl

    out = tmp_path / "run_progress"
    progress_path = tmp_path / "task_progress.jsonl"
    run_statistics(synthetic_video, out_dir=out, pack=PACK, lang="zh",
                   detector=FakeDetector(), render_hud=False, progress_path=progress_path)
    progress = progress_from_jsonl(progress_path.read_text(encoding="utf-8").splitlines())
    assert progress["ended"] is True and progress["end_state"] == "done"

    stages = flow_stages("statistics", progress)
    assert [k for k in stages] == ["scan", "ledger", "crops", "report", "hud"]
    for key in ("scan", "ledger", "crops", "report"):
        assert stages[key]["state"] == "done", key
        assert stages[key]["duration_s"] is not None, key
    # 本次没请求 HUD：已收尾的任务里它只能是 skipped，不能是 running/pending
    assert stages["hud"]["state"] == "skipped"
    facts = {ev["stage"]: ev.get("facts") for ev in progress["events"]}
    assert facts["scan"]["vehicle_tracks"] == 2
    assert facts["ledger"]["vehicles"] == 2
