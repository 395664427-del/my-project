"""场景包租户覆盖（005 S7）与语言协商（FR-048）的单元测试。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from panoptes.platform.messages import negotiate_lang  # noqa: E402
from panoptes.scenario import loader  # noqa: E402
from panoptes.scenario.loader import ScenarioPackError  # noqa: E402


def test_apply_overrides_filters_event_types_without_mutating_original():
    pack = loader.load("traffic")
    before = [e.id for e in pack.event_types]
    narrow = loader.apply_overrides(pack, {"enabled_types": [before[0]]})
    assert [e.id for e in narrow.event_types] == [before[0]]
    assert [e.id for e in pack.event_types] == before, "原包被修改了（会污染同进程其他租户）"
    assert narrow.version == pack.version


def test_apply_overrides_rejects_empty_and_unknown_without_silence():
    pack = loader.load("traffic")
    with pytest.raises(ScenarioPackError):
        loader.apply_overrides(pack, {"enabled_types": []})
    with pytest.raises(ScenarioPackError):
        loader.apply_overrides(pack, {"enabled_types": ["does_not_exist"]})


def test_apply_overrides_ignores_unknown_threshold_keys():
    pack = loader.load("traffic")
    out = loader.apply_overrides(pack, {"thresholds": {"not_a_real_key": 1}})
    assert "not_a_real_key" not in out.thresholds
    assert out.thresholds == pack.thresholds


def test_negotiate_lang_precedence_is_user_then_tenant_then_header():
    # 显式 ?lang= 最高
    assert negotiate_lang(query="en", header="zh-CN", user_lang="zh",
                          tenant_lang="zh") == ("en", False)
    # 用户设置高于租户与浏览器头
    assert negotiate_lang(query=None, header="en-US", user_lang="en",
                          tenant_lang="zh")[0] == "en"
    # 租户默认高于浏览器头（中文部署里英文系统浏览器不该抢成英文）
    assert negotiate_lang(query=None, header="en-US,en;q=0.9", user_lang="",
                          tenant_lang="zh")[0] == "zh"
    # 只有浏览器头时它才是最后回落
    assert negotiate_lang(query=None, header="en-US", user_lang="",
                          tenant_lang="")[0] == "en"
    # 明确请求但不支持 → 回落并标记
    lang, fell = negotiate_lang(query="ja", header="ja", user_lang="", tenant_lang="zh")
    assert (lang, fell) == ("zh", True)


def test_disabled_event_type_is_skipped_not_fabricated():
    """租户禁用 abnormal_stop 后，P5 不得借用别的类型名，也不得因空指引崩溃。"""
    from panoptes.models.candidate import Candidate, CandidateSource
    from panoptes.models.profile import VideoProfile
    from panoptes.pipeline import p5_annotate

    pack = loader.load("traffic")
    ids = [e.id for e in pack.event_types]
    assert "abnormal_stop" in ids
    narrow = loader.apply_overrides(pack, {"enabled_types": [i for i in ids if i != "abnormal_stop"]})
    profile = VideoProfile(video_id="v_test", path="/tmp/x.mp4", n_frames=24, fps=24, width=320, height=240)
    item = p5_annotate.SolidifyInput(
        candidate=Candidate(t_start=0.0, t_end=1.0, source=CandidateSource.MODEL_SWEEP),
        source_type_id="abnormal_stop",
        model_quote="车辆在画面中停下",
        frames_for_evidence=["frames/f_0s.jpg"],
    )
    result = p5_annotate.solidify([item], profile, narrow)
    assert result.events == []
    assert any("未定型" in n for n in result.notes)
