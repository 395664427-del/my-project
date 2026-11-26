"""P5 多源 e2e（033 T072 · **合成输入，不是真实多机位视频**）。

覆盖 P5 checkpoint 的三件事：

1. **三态合并**：一路命中（confirmed）+ 一路有效否定（rejected）→ `conflict`，
   双方原话并列保留，不投票不平均；
2. **失败不抵消**：第三路损坏（failed）不改变前两路的 inspected 覆盖，也不被写成
   "未发现"；失败时长单独计入 `failed_s`；
3. **两机位接力候选**：相机拓扑 + 通行时间 + 外观余弦 → `candidate_only=True` 的
   接力候选（不确认身份）；未知时钟偏移只扩大窗口、不硬断"不可能"。

**边界**：不读真实视频、不调模型/网关、没有多机位 GT；单视频执行体由 `run_child`
注入合成视图（T073 迁移骨架的注入点），不是 `loop.service.run_once` 的真实执行。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent import investigation
from panoptes.agent.loop import coverage as coverage_mod
from panoptes.agent.loop.camera_topology import (
    CameraEdge,
    CameraTopology,
    measured_offset,
    reid_candidates,
)


def _videos() -> list[dict]:
    return [
        {"id": "vA", "name": "camA", "duration_s": 20.0, "camera_id": "camA",
         "capture_time": "2026-01-01T00:00:00Z", "timezone": "UTC"},
        {"id": "vB", "name": "camB", "duration_s": 30.0, "camera_id": "camB",
         "capture_time": "2026-01-01T00:00:00Z", "timezone": "UTC"},
        {"id": "vC", "name": "camC", "duration_s": 40.0, "camera_id": "camC",
         "capture_time": "", "timezone": "UTC"},
    ]


def _coverage(duration: float, inspected_s: float | None = None) -> dict:
    """构造"看了 inspected_s 秒、其余未看"的覆盖；未知/细看不重叠，保证平账。"""
    cov = coverage_mod.empty(duration)
    if inspected_s is None:
        return cov
    covered = round(min(duration, max(0.0, inspected_s)), 6)
    cov["inspected"] = [{"t_start": 0.0, "t_end": covered}] if covered else []
    cov["unknown"] = ([{"t_start": covered, "t_end": duration}]
                      if covered < duration else [])
    return cov


def _claim(claim_id: str, key: str, state: str, *, zh: str, en: str,
           evidence=("frame:1",), t0: float = 1.0, t1: float = 2.0) -> dict:
    return {"claim_id": claim_id, "claim_key": key, "state": state,
            "statement_zh": zh, "statement_en": en,
            "evidence": list(evidence), "t_start": t0, "t_end": t1}


def _run_child_factory(*, a_failed: bool = False):
    def run_child(video, tasks):  # noqa: ANN001 - 合成注入
        video_id = video["id"]
        if video_id == "vA":
            if a_failed:
                return {"status": "failed", "duration_s": 20.0, "events": [],
                        "coverage": {}, "error_zh": "解码失败", "error_en": "decode failed"}
            return {
                "status": "completed", "duration_s": 20.0, "events": [],
                "coverage": _coverage(20.0, 10.0),
                "claims": [_claim("cA1", "bag_seen", "confirmed",
                                  zh="看到有人拿着黑色背包", en="a person carried the black bag",
                                  evidence=("frame:A100",), t0=8.0, t1=9.0)],
            }
        if video_id == "vB":
            return {
                "status": "completed", "duration_s": 30.0, "events": [],
                "coverage": _coverage(30.0, 30.0),
                "claims": [_claim("cB1", "bag_seen", "rejected",
                                  zh="全段没有看到黑色背包", en="no black bag in the whole video",
                                  evidence=("frame:B200",), t0=20.0, t1=21.0)],
            }
        return {"status": "failed", "duration_s": 40.0, "events": [], "coverage": {},
                "error_zh": "文件损坏，无法解码", "error_en": "corrupt file, cannot decode"}
    return run_child


def _investigate(run_child, *, videos=None, max_children=None, **kwargs) -> dict:
    return investigation.investigate(
        None, SimpleNamespace(var_dir="/tmp"), tenant_id="t1", user_id="u1",
        video_ids=[v["id"] for v in (videos or _videos())],
        videos=videos or _videos(), run_child=run_child,
        max_children=max_children, **kwargs)


# -- 三态合并 / 失败不抵消 ----------------------------------------------

def test_three_sources_conflict_with_failed_child_not_offset() -> None:
    answer = _investigate(_run_child_factory())
    assert answer["status"] == "ok"
    merge = answer["merge"]
    assert merge["overall_state"] == "conflict"
    assert merge["counts"]["conflict"] == 1
    verdict = merge["verdicts"][0]
    assert verdict["claim_key"] == "bag_seen"
    assert verdict["state"] == "conflict"
    # 冲突并列保留双方原话与证据（不投票/不平均）
    sources = {row["video_id"]: row for row in verdict["sources"]}
    assert sources["vA"]["state"] == "confirmed"
    assert sources["vB"]["state"] == "rejected"
    assert sources["vA"]["statement_zh"] and sources["vA"]["statement_en"]
    assert sources["vA"]["evidence"] == ["frame:A100"]
    assert sources["vB"]["evidence"] == ["frame:B200"]
    assert verdict["requires_review"] is True

    # 失败不抵消：A/B 的 inspected 覆盖仍在，C 的失败单独计入 failed
    coverage = merge["coverage"]
    assert coverage["duration_s"] == 90.0
    assert coverage["inspected_s"] == 40.0  # A 10s + B 30s
    assert coverage["failed_s"] == 40.0    # C 全片失败
    assert coverage["unwatched_s"] == 10.0  # A 剩余 10s
    assert coverage["balanced"] is True
    children = {row["video_id"]: row for row in answer["children"]}
    assert children["vC"]["status"] == "failed"
    assert "损坏" in children["vC"]["error_zh"] and children["vC"]["error_en"]
    assert "子勘查 vC 失败" in " ".join(answer["dossier"]["limitations"])
    # dossier 结构照旧（迁移只加视图字段，不换输出格式）
    dossier = answer["dossier"]
    for key in ("timeline", "candidate_links", "coverage_gaps", "unexplained_periods",
                "limitations", "evidence_coverage", "report", "videos", "search_status",
                "merge", "children", "migration"):
        assert key in dossier, key
    assert dossier["level"] == "A4"
    assert "身份确认" in dossier["report"]["zh"]
    assert "fault determination" in dossier["report"]["en"]


def test_single_negative_plus_failed_is_not_agreement() -> None:
    def run_child(video, tasks):  # noqa: ANN001
        if video["id"] == "vA":
            return {"status": "completed", "duration_s": 20.0, "events": [],
                    "coverage": _coverage(20.0, 20.0),
                    "claims": [_claim("cA1", "bag_seen", "rejected",
                                      zh="没有看到背包", en="no bag")]}
        return {"status": "failed", "duration_s": 30.0, "events": [], "coverage": {},
                "error_zh": "损坏", "error_en": "corrupt"}
    answer = _investigate(run_child, videos=_videos()[:2])
    assert answer["status"] == "ok"
    assert answer["merge"]["overall_state"] == "insufficient_evidence"
    assert answer["merge"]["counts"]["agree"] == 0
    assert answer["merge"]["counts"]["insufficient_evidence"] == 1
    verdict = answer["merge"]["verdicts"][0]
    assert verdict["state"] == "insufficient_evidence"
    assert "证据不足" in verdict["reason_zh"]
    assert answer["merge"]["coverage"]["failed_s"] == 30.0
    assert answer["merge"]["coverage"]["balanced"] is True


def test_all_children_failed_is_degraded_and_named() -> None:
    def run_child(video, tasks):  # noqa: ANN001
        return {"status": "failed", "duration_s": float(video["duration_s"]),
                "events": [], "coverage": {},
                "error_zh": f"{video['id']} 解码失败", "error_en": f"{video['id']} decode failed"}
    answer = _investigate(run_child, videos=_videos()[:2])
    assert answer["status"] == "degraded"
    assert answer["reason"] == "all_children_failed"
    assert answer["merge"]["overall_state"] == "insufficient_evidence"
    assert answer["merge"]["coverage"]["failed_s"] == 50.0  # 20 + 30
    assert answer["merge"]["coverage"]["balanced"] is True
    assert all(row["status"] == "failed" for row in answer["children"])
    # 失败也要点名，不能只给"整体不可用"
    names = {row["video_id"] for row in answer["children"]}
    assert names == {"vA", "vB"}


# -- 未提交视频 / for-each / 迁移标注 -----------------------------------

def test_unsubmitted_video_counts_as_unwatched() -> None:
    answer = _investigate(_run_child_factory(), max_children=2)
    assert answer["status"] == "ok"
    coverage = answer["merge"]["coverage"]
    assert coverage["duration_s"] == 90.0
    assert coverage["unwatched_s"] >= 40.0  # vC 未提交 → 至少 40s 未看
    assert coverage["balanced"] is True
    assert [row["video_id"] for row in answer["merge"]["children"]] == ["vA", "vB"]
    unsubmitted = [row for row in coverage["videos"] if row["status"] == "not_submitted"]
    assert [row["video_id"] for row in unsubmitted] == ["vC"]
    assert answer["migration"]["children_submitted"] == 2
    assert answer["migration"]["children_skipped"] == 1
    assert answer["dossier"]["videos"][2]["submitted"] is False


def test_for_each_runs_once_per_video_and_migration_is_honest() -> None:
    calls: list[str] = []

    def run_child(video, tasks):  # noqa: ANN001
        calls.append(video["id"])
        return {"status": "completed", "duration_s": float(video["duration_s"]),
                "events": [], "coverage": _coverage(float(video["duration_s"]), 0.0)}
    answer = _investigate(run_child)
    assert calls == ["vA", "vB", "vC"]  # 外层 for-each：每路一次
    assert answer["execution_mode"] == "for_each_dossier_view"
    # T073 迁移是骨架：for-each/merge 已接线，但真实执行器未接线，标注保留
    assert answer["execution_consistency"] == "bypass_pending_migration"
    migration = answer["migration"]
    assert migration["status"] == "for_each_skeleton"
    assert migration["for_each_wired"] is True and migration["merge_wired"] is True
    assert migration["executor"] == "injected"
    assert migration["pending_zh"], "未完成部分必须明说"
    assert any("真实子执行器未接" in item for item in migration["pending_zh"])
    assert answer["dossier"]["execution_consistency"] == "bypass_pending_migration"
    assert "for-each" in answer["execution_consistency_note"]["zh"]
    assert "migration" in answer["execution_consistency_note"]["en"].lower()


def test_default_executor_reads_artifacts_without_model_calls() -> None:
    answer = investigation.investigate(
        None, SimpleNamespace(var_dir="/tmp"), tenant_id="t1", user_id="u1",
        video_ids=["vA", "vB"], videos=_videos()[:2])
    assert answer["status"] == "ok"
    assert answer["migration"]["executor"] == "artifacts_only_skeleton"
    assert answer["migration"]["real_executor_wired"] is False
    assert answer["merge"]["overall_state"] == "insufficient_evidence"
    assert "没有已分析产物" in " ".join(answer["dossier"]["limitations"])
    coverage = answer["merge"]["coverage"]
    assert coverage["unwatched_s"] == 50.0 and coverage["balanced"] is True


# -- 两机位接力候选 ----------------------------------------------------

def _topology() -> CameraTopology:
    return CameraTopology(cameras=["camA", "camB"],
                          edges=[CameraEdge("camA", "camB", min_pass_s=5.0,
                                            max_pass_s=60.0)])


def _appearance(camera: str, track: str, t0: float, t1: float,
                evidence=("frame:1",)) -> dict:
    return {"camera_id": camera, "track_id": track, "t_start": t0, "t_end": t1,
            "embedding": [1.0, 0.0, 0.0], "evidence": list(evidence)}


def test_two_camera_relay_candidate_is_candidate_only() -> None:
    result = reid_candidates([
        _appearance("camA", "a1", 10.0, 12.0, ("frame:A10",)),
        _appearance("camB", "b1", 25.0, 27.0, ("frame:B25",)),
    ], topology=_topology(),
        offsets={("camA", "camB"): measured_offset(0, 0, confidence=0.9, window_ms=500.0)})
    assert result["available"] is True and result["count"] == 1
    candidate = result["candidates"][0]
    assert candidate["candidate_only"] is True and candidate["identity_claim"] is False
    assert candidate["from"]["camera_id"] == "camA"
    assert candidate["to"]["camera_id"] == "camB"
    assert candidate["reachability"]["verdict"] == "possible"
    assert candidate["reachability"]["reason_code"] == "within_pass_time"
    assert "仅候选" in candidate["reason_zh"]
    assert set(candidate["evidence"]) == {"frame:A10", "frame:B25"}


def test_relay_with_unknown_offset_is_not_hard_rejected() -> None:
    result = reid_candidates([
        _appearance("camA", "a1", 10.0, 12.0),
        _appearance("camB", "b1", 13.0, 15.0),  # 间隔 1s，短于最短通行 5s
    ], topology=_topology())  # 不提供 offset → 未知，窗口扩大
    assert result["count"] == 1 and result["excluded"] == []
    candidate = result["candidates"][0]
    assert candidate["offset"]["unknown"] is True
    assert candidate["reachability"]["verdict"] == "unknown"
    assert candidate["reachability"]["confidence"] == 0.0
    assert candidate["requires_human_review"] is True
    # 已知无偏移时才允许物理拒绝
    rejected = reid_candidates([
        _appearance("camA", "a1", 10.0, 12.0),
        _appearance("camB", "b1", 13.0, 15.0),
    ], topology=_topology(),
        offsets={("camA", "camB"): measured_offset(0, 0, confidence=1.0, window_ms=0.0)})
    assert rejected["count"] == 0
    assert rejected["excluded"][0]["reason_code"] == "too_fast"
