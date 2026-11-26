"""T041/T042：覆盖声明进答案；否定措辞按最低证据等级订正（FR-102..107）。"""

from __future__ import annotations

from panoptes.agent.loop import coverage as cov_mod
from panoptes.agent.loop import service
from panoptes.agent.loop.transitions import build_claim


def _cov(duration: float, delta: dict) -> dict:
    return cov_mod.merge(cov_mod.empty(duration), delta)


def _claim(text_zh: str, text_en: str, t0: float, t1: float) -> dict:
    return build_claim(statement_zh=text_zh, statement_en=text_en, t_start=t0, t_end=t1,
                       evidence=[{"observation_id": "obs_1"}], kind="conclusion")


def test_sampled_scan_cannot_say_absent() -> None:
    # 40 分钟只抽 12 帧：最典型的"抽样段不能说没有"。
    cov = _cov(2400.0, {"sampled": [{"t_start": 0.0, "t_end": 2400.0,
                                     "density": {"count": 12, "fps": 0.005}}]})
    claim = _claim("画面里没有发现异常。", "No anomaly was found.", 0.0, 2400.0)
    zh, en = service._apply_negative_guard([claim], cov)
    assert "抽样未发现" in claim["statement_zh"]
    assert "sampled frames" in claim["statement_en"]
    assert zh and en
    # 覆盖声明必须带帧数/秒数/密度（FR-106）。
    described = cov_mod.describe(cov, "zh")
    assert "12 帧" in described and "fps" in described


def test_indexed_only_says_index_not_absent() -> None:
    cov = _cov(60.0, {"indexed": [{"t_start": 0.0, "t_end": 60.0, "source": "catalog"}]})
    claim = _claim("未发现目标。", "Target not found.", 0.0, 60.0)
    service._apply_negative_guard([claim], cov)
    assert "索引未见" in claim["statement_zh"]


def test_invalid_measurement_blocks_negative_claim() -> None:
    cov = _cov(10.0, {"failed": [{"t_start": 0.0, "t_end": 10.0,
                                  "reason_code": "box_overlap_unverified"}]})
    claim = _claim("没有接触。", "No contact was found.", 0.0, 10.0)
    service._apply_negative_guard([claim], cov)
    assert "取证失败" in claim["statement_zh"]


def test_partial_inspection_uses_visual_wording() -> None:
    cov = _cov(20.0, {"inspected": [{"t_start": 0.0, "t_end": 10.0,
                                     "precision": "fine"}]})
    claim = _claim("没有异常。", "No anomaly.", 2.0, 8.0)
    service._apply_negative_guard([claim], cov)
    assert "视觉未见" in claim["statement_zh"]
    assert cov_mod.is_negative_ready(cov) is False  # 还有 10s 未看


def test_full_inspection_does_not_rewrite() -> None:
    cov = _cov(10.0, {"inspected": [{"t_start": 0.0, "t_end": 10.0,
                                     "precision": "fine"}]})
    claim = _claim("没有异常。", "No anomaly.", 0.0, 10.0)
    before = claim["statement_zh"]
    zh, en = service._apply_negative_guard([claim], cov)
    assert claim["statement_zh"] == before
    assert zh == [] and en == []
    assert cov_mod.is_negative_ready(cov) is True


def test_sampled_density_without_samples_is_unknown_not_zero() -> None:
    density = cov_mod.sampled_density(cov_mod.empty(10.0))
    assert density == {"frames": 0, "span_s": 0.0, "fps": None}
