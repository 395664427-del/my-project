"""zone_pipeline 端到端单测（spec 014 T008，US1）。

合成小视频（区域内滞留行人 + 区域外干扰目标）+ 注入确定性假检测器，
不依赖真实权重与网关：断言事件数/区间/截图对/报告/产物与失败路径。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.pipeline.zone_pipeline import ZoneError, run_zone_monitoring  # noqa: E402
from panoptes.scenario.packs.zone_intrusion import PACK  # noqa: E402
from panoptes.scenario.schema import ZoneIntrusionSpec  # noqa: E402
from panoptes.smallmodel.types import Detection  # noqa: E402

pytestmark = pytest.mark.unit

W, H, FPS, SECONDS = 640, 360, 8.0, 8.0
# 区域多边形用 1280×720 标准系（源 640×360 → 等比 ×2）
ZONES = [{"name": "corridor",
          "polygon": [(940, 480), (1160, 480), (1160, 220), (940, 220)]}]


class FakeDetector:
    """确定性假检测器：区域内滞留行人 + 区域外常驻干扰目标（植物假想）。"""

    def detect_tiled(self, frame, *, t_s, frame_index, grid=1, overlap=0.0):
        dets = []
        if 1.0 <= t_s <= 4.0:  # 区域内行人：脚点 (511, 205) 在多边形内
            dets.append(Detection(t_s=t_s, frame_index=frame_index, label="person",
                                  confidence=0.8, bbox=(500.0, 150.0, 22.0, 55.0),
                                  source="fake"))
        # 区域外常驻干扰（右下角"植物"）：会被跟踪确认但永不产生事件
        dets.append(Detection(t_s=t_s, frame_index=frame_index, label="person",
                              confidence=0.6, bbox=(540.0, 250.0, 60.0, 90.0),
                              source="fake"))
        return dets


@pytest.fixture(scope="module")
def synthetic_video(tmp_path_factory):
    path = tmp_path_factory.mktemp("videos") / "synthetic.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    assert writer.isOpened()
    for i in range(int(FPS * SECONDS)):
        frame = np.full((H, W, 3), (40, 40, 40), dtype=np.uint8)
        cv2.rectangle(frame, (470, 110), (580, 240), (60, 60, 60), -1)
        if 1.0 <= i / FPS <= 4.0:
            cv2.rectangle(frame, (500, 150), (522, 205), (80, 200, 80), -1)
        cv2.rectangle(frame, (540, 250), (600, 340), (90, 40, 60), -1)
        writer.write(frame)
    writer.release()
    return path


def test_run_zone_monitoring_end_to_end(synthetic_video, tmp_path):
    out = tmp_path / "run"
    result = run_zone_monitoring(synthetic_video, zones=ZONES, out_dir=out,
                                 pack=PACK, lang="zh", detector=FakeDetector(),
                                 render_hud=False)
    assert len(result.events) == 1
    ev = result.events[0]
    assert ev["zone"] == "corridor"
    assert ev["dwell_s"] >= 3.0
    assert ev["train_state"] == ""  # 合成视频无列车信号
    assert ev["crop"] and ev["context_frame"]
    # 区域外干扰目标被跟踪但不产事件
    assert any(t["hits"] >= 2 for t in result.tracks)
    assert all(e["zone"] == "corridor" for e in result.events)

    assert (out / "report.zh.md").is_file() and (out / "report.en.md").is_file()
    zh = (out / "report.zh.md").read_text(encoding="utf-8")
    assert "巡检结论" in zh and "事件时间线" in zh and "边界与诚实声明" in zh
    en = (out / "report.en.md").read_text(encoding="utf-8")
    assert "Patrol Conclusion" in en and "Event Timeline" in en
    assert (out / "ledger.json").is_file() and (out / "run_log.json").is_file()
    assert (out / "player_package.json").is_file()
    crops = list((out / "frames").glob("zone_corridor_*.jpg"))
    assert len(crops) >= 2  # 裁剪 + 全景成对
    pkg = (out / "player_package.json").read_text(encoding="utf-8")
    assert "monitoring" in pkg
    log = (out / "run_log.json").read_text(encoding="utf-8")
    assert "zone_intrusion" in log


def test_run_zone_monitoring_deterministic(synthetic_video, tmp_path):
    kw = dict(zones=ZONES, pack=PACK, lang="zh", detector=FakeDetector(),
              render_hud=False)
    a = run_zone_monitoring(synthetic_video, out_dir=tmp_path / "a", **kw)
    b = run_zone_monitoring(synthetic_video, out_dir=tmp_path / "b", **kw)
    assert a.events == b.events
    assert a.train_intervals == b.train_intervals


def test_zone_missing_fails_honestly(synthetic_video, tmp_path):
    with pytest.raises(ZoneError, match="zones"):
        run_zone_monitoring(synthetic_video, zones=[], out_dir=tmp_path / "z",
                            pack=PACK, lang="zh", detector=FakeDetector())


def test_wrong_pack_fails(synthetic_video, tmp_path):
    from panoptes.scenario.packs.traffic import PACK as TRAFFIC
    with pytest.raises(ZoneError, match="monitoring"):
        run_zone_monitoring(synthetic_video, zones=ZONES, out_dir=tmp_path / "w",
                            pack=TRAFFIC, lang="zh", detector=FakeDetector())


def test_video_too_long_fails_honestly(synthetic_video, tmp_path):
    short = PACK.model_copy(update={
        "zone": ZoneIntrusionSpec(max_duration_min=0.01)})
    with pytest.raises(ZoneError, match="video_too_long|too long|时长"):
        run_zone_monitoring(synthetic_video, zones=ZONES, out_dir=tmp_path / "l",
                            pack=short, lang="zh", detector=FakeDetector())


def test_suspected_train_state_without_adjudication(synthetic_video, tmp_path):
    # 未复核的候选列车区间与事件相交 → 事件标 suspected（诚实降级，不冒充确认）
    result = run_zone_monitoring(
        synthetic_video, zones=ZONES, out_dir=tmp_path / "s", pack=PACK,
        lang="zh", detector=FakeDetector(), render_hud=False,
        preset_intervals=[{"start": 1.0, "end": 6.0, "confirmed": None,
                           "peak_fg": 0.5, "peak_t": 3.0, "peak_frame_idx": 24}])
    assert result.events[0]["train_state"] == "suspected"

def test_progress_file_closes_every_stage(synthetic_video, tmp_path):
    """监测管线同样必须给每个阶段留终态（2026-10-26：0 事件任务跑完仍显示"进行中"）。"""
    from panoptes.platform.derive import flow_stages, progress_from_jsonl

    progress_path = tmp_path / "task_progress.jsonl"
    run_zone_monitoring(synthetic_video, zones=ZONES, out_dir=tmp_path / "p",
                        pack=PACK, lang="zh", detector=FakeDetector(),
                        render_hud=False, progress_path=progress_path)
    progress = progress_from_jsonl(progress_path.read_text(encoding="utf-8").splitlines())
    assert progress["ended"] is True and progress["end_state"] == "done"

    stages = flow_stages("monitoring", progress)
    for key in ("scan", "ledger", "crops", "report"):
        assert stages[key]["state"] == "done", key
        assert stages[key]["duration_s"] is not None, key
    assert stages["hud"]["state"] == "skipped"
    facts = {ev["stage"]: ev.get("facts") for ev in progress["events"]}
    assert facts["ledger"]["events"] == len(
        run_zone_monitoring(synthetic_video, zones=ZONES, out_dir=tmp_path / "q",
                            pack=PACK, lang="zh", detector=FakeDetector(),
                            render_hud=False).events)
