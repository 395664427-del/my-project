"""058 P0-E 回归：跨机位 subject_key 共享（修融合恒不聚类）。

旧 bug：claim subject_key 默认逐源唯一 claim_id → (subject_key,event_type) 跨机位命中率 0%。
修复：区域调查（有 group_id）各源 claim 共享 region:{group_id}（zone_region），同区域观察
聚类为候选（非身份确认，confirmed 仍需三元组）；无 group_id 退回 claim_id 不假聚类；
显式 subject_key 优先保留。
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent import investigation  # noqa: E402


def _view(vid: str, claim_id: str, **claim_kw) -> dict:
    claim = {"claim_id": claim_id, "state": "suspected", "quote_zh": "有人停留",
             "t_start": 10.0, "t_end": 14.0, "evidence": []}
    claim.update(claim_kw)
    return {"video_id": vid, "claims": [claim]}


def test_region_group_shares_subject_key_across_cameras():
    views = [_view("v1", "claim_v1_obs"), _view("v2", "claim_v2_obs")]
    track = investigation._semantic_track_from_views(views, group_id="rg_x")  # noqa: SLF001
    keys = [c["subject_key"] for t in track for c in t["claims"]]
    assert keys == ["region:rg_x", "region:rg_x"], "同区域各源应共享 subject_key 才能跨机位聚类"
    assert all(c["subject_key_kind"] == "zone_region" for t in track for c in t["claims"])
    assert all(c["event_type"] == "observation" for t in track for c in t["claims"])


def test_no_group_falls_back_to_per_source_claim_id():
    track = investigation._semantic_track_from_views([_view("v1", "claim_v1_obs")], group_id="")  # noqa: SLF001
    claim = track[0]["claims"][0]
    assert claim["subject_key"] == "claim_v1_obs"
    assert claim["subject_key_kind"] == "track_local"


def test_explicit_subject_key_preserved():
    views = [_view("v1", "c1", subject_key="person_A", subject_key_kind="appearance_candidate")]
    track = investigation._semantic_track_from_views(views, group_id="rg_x")  # noqa: SLF001
    claim = track[0]["claims"][0]
    assert claim["subject_key"] == "person_A"
    assert claim["subject_key_kind"] == "appearance_candidate"


def test_negative_observation_excluded_from_events_and_surfaced():
    views = [_view("v1", "c1", quote_zh="未发现异常，站台正常。"),
             _view("v2", "c2", quote_zh="有人停留 10–14s。")]
    track = investigation._semantic_track_from_views(views, group_id="rg_x")  # noqa: SLF001
    assert track[0]["claims"] == [], "纯阴性观察不落融合事件"
    assert len(track[1]["claims"]) == 1, "阳性观察保留"
    negatives = investigation._negative_findings_from_views(views)  # noqa: SLF001
    assert len(negatives) == 1 and negatives[0]["source_id"] == "v1"


def test_negative_with_measurement_not_excluded():
    views = [_view("v1", "c1", quote_zh="未发现异常",
                   measurement={"tools": [{"tool": "detect_window"}]})]
    track = investigation._semantic_track_from_views(views, group_id="rg_x")  # noqa: SLF001
    assert len(track[0]["claims"]) == 1, "有判别式测量→不排除（有正证据）"


def test_confirmed_not_excluded_even_if_negative_wording():
    views = [_view("v1", "c1", quote_zh="未发现异常", state="confirmed")]
    track = investigation._semantic_track_from_views(views, group_id="rg_x")  # noqa: SLF001
    assert len(track[0]["claims"]) == 1


def test_dossier_coverage_passes_negative_findings():
    from panoptes.agent.session.region_fusion import build_region_dossier
    fusion = {"fused_events": [], "candidates": [], "region_coverage_gaps": [],
              "investigation_id": "inv_x", "group_id": "rg_x", "model_calls": 0}
    neg = [{"source_id": "v1", "quote_zh": "未发现异常"}]
    coverage = {"per_source": [], "region_gaps": [], "unexplained_periods": [],
                "negative_findings": neg}
    dossier = build_region_dossier(fusion, [], coverage, {}, lang="zh")
    assert dossier["coverage"]["negative_findings"] == neg, "阴性发现须显式进案卷覆盖，不静默丢弃"
