"""场景适配门禁的纯函数部分（2026-11-01）。

只测「包 vs 场景」的判定与缓存读取，不测模型调用：
模型调用失败必须放行，这条由 `probe()` 返回 None 的约定保证。
"""

from __future__ import annotations

from panoptes.agent import scene_guard


def test_traffic_pack_rejects_rail_and_indoor() -> None:
    assert scene_guard.fit("traffic", "road_traffic") is True
    assert scene_guard.fit("traffic", "rail_transit") is False
    assert scene_guard.fit("traffic", "indoor_public") is False
    assert scene_guard.fit("traffic", "other") is False


def test_flow_stats_covers_people_scenes() -> None:
    assert scene_guard.fit("flow_stats", "road_traffic") is True
    assert scene_guard.fit("flow_stats", "rail_transit") is True
    assert scene_guard.fit("flow_stats", "indoor_public") is True
    assert scene_guard.fit("flow_stats", "other") is False


def test_zone_intrusion_accepts_every_domain() -> None:
    for domain in scene_guard.DOMAINS:
        assert scene_guard.fit("zone_intrusion", domain) is True


def test_unknown_pack_is_not_blocked() -> None:
    # 新增场景包没登记时不能误拦：判不出来/没登记的包一律放行。
    assert scene_guard.fit("some_future_pack", "rail_transit") is True
    assert scene_guard.fit("", "rail_transit") is True


def test_cached_reads_probe_from_media_meta() -> None:
    hit = {"domain": "rail_transit", "label_zh": "铁路/轨道", "label_en": "railway"}
    video = {"media_meta_json": '{"scene_probe": {"domain": "rail_transit"}}'}
    got = scene_guard.cached(None, None, "t", "u", video)
    assert got and got["domain"] == "rail_transit"
    # 没有缓存 / 域不合法 -> None（调用方据此放行）
    assert scene_guard.cached(None, None, "t", "u", {"media_meta_json": "{}"}) is None
    assert scene_guard.cached(
        None, None, "t", "u", {"media_meta_json": '{"scene_probe": {"domain": "nope"}}'}) is None
    assert hit["domain"] in scene_guard.DOMAINS
