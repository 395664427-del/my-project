"""站台拥挤管线单元测试（station_congestion）。

按仓库既有约定：用**合成视频 + 假检测器**，不依赖模型权重、不联网。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

import cv2  # noqa: E402

from panoptes.pipeline.station_pipeline import (  # noqa: E402
    StationBin,
    StationSample,
    StationWindow,
    _apply_verdict,
    _classify,
    _detect_train_windows,
    _parse_review,
    _smooth_occupancy,
    build_candidate_windows,
    run_station_analysis,
)
from panoptes.scenario.packs.station_congestion import PACK  # noqa: E402
from panoptes.smallmodel.types import Detection  # noqa: E402

pytestmark = pytest.mark.unit

FPS = 10.0
W, H = 320, 240
SECONDS = 30.0


class FakeDetector:
    """确定性假检测器：在 t∈[10,20] 期间"画面里"有 6 个人。"""

    def __init__(self, persons: int = 6, start: float = 10.0, end: float = 20.0) -> None:
        self.persons = persons
        self.start = start
        self.end = end

    def detect(self, frame, *, t_s: float, frame_index: int):  # noqa: ANN001, D102
        dets = []
        if self.start <= t_s <= self.end:
            for i in range(self.persons):
                dets.append(Detection(
                    t_s=t_s, frame_index=frame_index, label="person", confidence=0.8,
                    bbox=(40.0 + i * 30.0, 120.0, 20.0, 60.0), source="fake"))
        return dets

    @property
    def model_id(self) -> str:
        return "fake_detector"


@pytest.fixture(scope="module")
def synthetic_video(tmp_path_factory):  # noqa: ANN001, ANN201
    path = tmp_path_factory.mktemp("videos") / "station.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    assert writer.isOpened()
    for _ in range(int(FPS * SECONDS)):
        frame = np.full((H, W, 3), (40, 40, 40), dtype=np.uint8)
        cv2.rectangle(frame, (10, 200), (60, 230), (70, 70, 70), -1)
        writer.write(frame)
    writer.release()
    return path


# ----------------------------------------------------------------- 分级（相对基线）


def _bins(occ: list[int]) -> list[StationBin]:
    return [StationBin(t_s=i * 10.0, t_end=(i + 1) * 10.0, occ_peak=v,
                       occ_mean=float(v), activity=1.0) for i, v in enumerate(occ)]


def test_classify_is_relative_to_own_distribution() -> None:
    """整段等级取**中位数占用**（典型状态），峰值等级另报。

    口径回归：曾用"曾达到过的最高等级"定整段，实测 22 段素材里 21 段都是 crowded；
    改用 p90 也退化（p90 按定义 ≥ p85）。中位数才有区分度。
    """
    from panoptes.pipeline.station_pipeline import StationScan

    th = dict(PACK.thresholds)
    # 20 格空 + 4 格 12 人：中位占用 = 0 → 整段"无人"（这段大部分时间没人），
    # 但峰值等级是"严重拥挤"（那 4 格确实是）
    scan = StationScan(bins=_bins([0] * 20 + [12] * 4))
    _classify(scan, th)
    assert scan.overall_level == "empty"
    assert scan.peak_level == "crowded"
    assert scan.bins[-1].level == "crowded"
    assert scan.bins[0].level == "empty"
    assert scan.percentiles["occ_p97"] >= 12
    assert scan.percentiles["occ_p50"] == 0

    # 整段大部分时间是拥挤 → 整段等级才该是 crowded
    scan2 = StationScan(bins=_bins([0] * 4 + [12] * 20))
    _classify(scan2, th)
    assert scan2.overall_level == "crowded"
    assert scan2.peak_level == "crowded"


def test_classify_never_invents_crowded_from_single_detection() -> None:
    """人数地板：单个误检不能把整段抬成"严重拥挤"。"""
    from panoptes.pipeline.station_pipeline import StationScan

    scan = StationScan(bins=_bins([0] * 99 + [9]))
    _classify(scan, dict(PACK.thresholds))
    assert scan.bins[-1].level == "crowded"  # 9 ≥ 地板 8
    scan = StationScan(bins=_bins([0] * 99 + [3]))
    _classify(scan, dict(PACK.thresholds))
    assert scan.bins[-1].level != "crowded"


# ----------------------------------------------------------------- 占用平滑


def test_smooth_occupancy_kills_detection_flicker() -> None:
    samples = [StationSample(t_s=i * 0.5, persons=v) for i, v in enumerate([3, 3, 0, 3, 3, 3, 0, 3])]
    _smooth_occupancy(samples)
    assert [s.persons for s in samples] == [3, 3, 3, 3, 3, 3, 3, 3]


# ----------------------------------------------------------------- 门态解析


def test_parse_review_accepts_valid_json() -> None:
    raw = '{"train_present":"yes","psd_state":"open","car_load":"full","crowd_level":"high"}'
    out = _parse_review(raw)
    assert out["fields"]["train_present"] == "yes"
    assert out["fields"]["car_load"] == "full"


def test_parse_review_degrades_to_unknown_not_guess() -> None:
    out = _parse_review("I cannot tell, the doors are not visible.")
    assert out["fields"]["psd_state"] == "unknown"
    assert out["fields"]["car_load"] == "unknown"


def test_parse_review_ignores_illegal_values() -> None:
    out = _parse_review('{"psd_state":"maybe","car_load":"full"}')
    assert out["fields"]["psd_state"] == "unknown"
    assert out["fields"]["car_load"] == "full"


# ----------------------------------------------------------------- 判定


def test_apply_verdict_passive_retention() -> None:
    w = StationWindow(t_s=0, t_end=30, occ_peak=12, occ_before=12, occ_after=11)
    w.review = {"train_present": "yes", "psd_state": "open", "car_load": "full"}
    _apply_verdict(None, w, th=dict(PACK.thresholds))
    assert w.verdict == "passive_retention"
    assert "满载" in w.verdict_reason


def test_apply_verdict_boarded_ok() -> None:
    w = StationWindow(t_s=0, t_end=30, occ_peak=12, occ_before=12, occ_after=3)
    w.review = {"train_present": "yes", "psd_state": "open", "car_load": "full"}
    _apply_verdict(None, w, th=dict(PACK.thresholds))
    assert w.verdict == "boarded_ok"


def test_apply_verdict_unsure_when_evidence_missing() -> None:
    w = StationWindow(t_s=0, t_end=30, occ_peak=12, occ_before=12, occ_after=12)
    w.review = {"train_present": "unknown", "psd_state": "unknown", "car_load": "unknown"}
    _apply_verdict(None, w, th=dict(PACK.thresholds))
    assert w.verdict == "unsure"
    assert "门状态" in w.missing


# ----------------------------------------------------------------- 波次与候选窗口


def test_detect_train_windows_finds_activity_spike() -> None:
    from panoptes.pipeline.station_pipeline import StationScan

    scan = StationScan(bins=[StationBin(t_s=i * 10.0, t_end=(i + 1) * 10.0,
                                       occ_peak=1, activity=(9.0 if i == 12 else 1.0))
                              for i in range(30)])
    _detect_train_windows(scan, dict(PACK.thresholds))
    assert scan.train_windows
    a, b = scan.train_windows[0]
    assert a <= 120.0 <= b


def test_build_candidate_windows_merges_busy_bins() -> None:
    from panoptes.pipeline.station_pipeline import StationScan

    scan = StationScan(bins=_bins([0] * 5 + [9, 9, 9] + [0] * 5))
    _classify(scan, dict(PACK.thresholds))
    windows = build_candidate_windows(scan, dict(PACK.thresholds))
    assert len(windows) == 1
    assert windows[0].occ_peak == 9
    assert windows[0].t_s == 50.0


# ----------------------------------------------------------------- 端到端


def test_end_to_end_synthetic_video(synthetic_video, tmp_path) -> None:  # noqa: ANN001, ANN201
    from panoptes.pipeline.station_pipeline import scan_station

    out_dir = tmp_path / "out"
    log = run_station_analysis(
        synthetic_video,
        out_dir=out_dir,
        pack=PACK,
        lang="zh",
        render_hud=False,
        detector=FakeDetector(),
    )
    assert log["summary"]["occupancy_peak"] >= 6
    assert (out_dir / "station.json").exists()
    assert (out_dir / "report.md").exists()
    report = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "站台拥挤" in report
    # 无网关时必须如实写"未经复核"，不得给"上不了车"结论
    assert "未经" in report


def test_scan_station_rejects_unreadable_video(tmp_path) -> None:  # noqa: ANN001, ANN201
    from panoptes.pipeline.station_pipeline import StationError, scan_station

    with pytest.raises(StationError) as exc:
        scan_station(str(tmp_path / "nope.mp4"), pack=PACK)
    assert exc.value.code == "video_unreadable"
