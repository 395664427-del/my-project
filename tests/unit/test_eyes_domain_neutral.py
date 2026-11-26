"""049 T011: Unit tests for domain-neutral eyes.describe de-pollution (Constitution VII)."""
from __future__ import annotations

from panoptes.agent import eyes


def test_generic_eyes_describe_has_zero_dashcam_collision_or_scoreboard_pollution():
    for tool in ("scan", "dense_frames", "zoom"):
        ev = eyes.Evidence(tool=tool, frames_b64=["x", "y"], timestamps=[10.0, 20.0])
        zh = eyes.describe(ev, "zh")
        en = eyes.describe(ev, "en")
        for forbidden_zh in ("本车引擎盖", "行车记录仪", "四路分屏", "斑马线", "第三方车辆", "km/h", "记分牌", "比分"):
            assert forbidden_zh not in zh, f"generic zh polluted with {forbidden_zh!r} for {tool}"
        for forbidden_en in ("bottom hood", "dashcam", "crosswalk", "third-party vehicles", "km/h", "scoreboard"):
            assert forbidden_en not in en, f"generic en polluted with {forbidden_en!r} for {tool}"
        assert "禁止推断区域外" in zh
        assert "never infer outside" in en
        if tool != "zoom":
            assert "zoom" in zh.lower() and "zoom" in en.lower()


def test_contact_sheet_describe_explains_2x2_grid_and_forbids_thumbnail_verdicts():
    ev = eyes.Evidence(
        tool="scan",
        frames_b64=["s1", "s2"],
        timestamps=[0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 35.0],
        meta={"layout": "contact_sheet", "sheet_count": 2, "timepoint_count": 8},
    )
    zh = eyes.describe(ev, "zh")
    en = eyes.describe(ev, "en")
    assert "2×2" in zh and "宏观定位" in zh and "8 个时间点" in zh
    assert "2x2" in en and "coarse grid" in en and "8 timepoints" in en


def test_traffic_collision_domain_hint_preserves_seam_verification_card():
    zoom_ev = eyes.Evidence(tool="zoom", frames_b64=["x"], timestamps=[10.4, 13.8])
    zh = eyes.describe(zoom_ev, "zh", domain_hint="traffic_collision")
    en = eyes.describe(zoom_ev, "en", domain_hint="traffic_collision")
    assert "同深度地面接触" in zh and "确认发生物理接触" in zh
    assert "SAME road depth plane" in en and "CONFIRMED COLLISION" in en
